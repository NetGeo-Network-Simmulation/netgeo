"""FRR emulation puts the VRF ports of an frr.conf into kernel VRF devices (fake container, no podman)."""
from __future__ import annotations

import pytest

from app.models import Interface, Node
from app.services import configgen
from engine.emulation.podman_adaptor import (
    PodmanAdaptor,
    _running_contains,
    frr_vrf_plan,
)

VRF_INTENT = {"vrfs": [{"name": "CUST-A", "rd": "65000:100", "import": ["65000:100"], "export": ["65000:100"],
                        "interfaces": ["eth1"]},
                       {"name": "CUST-B", "rd": "65000:200", "table": 777, "interfaces": ["eth2"]}]}


def _render(intent: dict) -> str:
    ifaces = [Interface(id=f"r:{n}", node_id="r", name=n, ip=[f"10.0.{i}.1/24"]) for i, n in enumerate(("eth1", "eth2", "eth3"))]
    return configgen.render(Node(id="r", project_id="p", name="r", kind="router", nos="frr", interfaces=ifaces, intent=intent), "frr")


class FakeBox:
    """Just enough of a container: an `ip link` table, /etc/frr/frr.conf, and a restart that can wipe the VRFs."""

    def __init__(self, config: str, ports=("eth1", "eth2", "eth3"), restart_wipes_vrfs=True):
        self.config, self.restart_wipes_vrfs = config, restart_wipes_vrfs
        self.links = {p: {"master": None} for p in ports}
        self.log: list[list[str]] = []

    def restart(self, timeout=None):
        self.log.append(["restart"])
        if self.restart_wipes_vrfs:
            self.links = {n: {"master": None} for n, l in self.links.items() if "table" not in l}

    def exec_run(self, argv, demux=True):
        ok = lambda out="": (0, (out.encode(), b""))
        if argv == ["/usr/lib/frr/frrinit.sh", "stop"]:  # in-container FRR restart
            self.restart()
            return ok()
        self.log.append(argv)
        bad = lambda out: (1, (b"", out.encode()))
        if argv[:2] == ["vtysh", "-c"]:
            return ok("mgmtd zebra staticd bgpd")
        if argv[0] == "vtysh":
            return ok()
        if argv[:2] == ["cat", "/etc/frr/frr.conf"]:
            return ok(self.config)
        if argv[0] in ("sed", "grep"):  # daemons file: enabling and the readiness probe
            return ok()
        assert argv[0] == "ip" and argv[1] == "link", argv
        if argv[2] == "show":
            return ok() if argv[3] in self.links else bad("does not exist")
        if argv[2] == "add":
            if argv[3] in self.links:
                return bad("File exists")
            assert argv[4:6] == ["type", "vrf"] and argv[6] == "table"
            self.links[argv[3]] = {"master": None, "table": int(argv[7])}
            return ok()
        if argv[2] == "set" and argv[4] == "up":
            return ok() if argv[3] in self.links else bad("Cannot find device")
        if argv[2] == "set" and argv[4] == "master":
            if argv[3] not in self.links or argv[5] not in self.links:
                return bad("Cannot find device")
            self.links[argv[3]]["master"] = argv[5]
            return ok()
        raise AssertionError(argv)

    def ip_calls(self):
        return [a for a in self.log if a[0] == "ip" and a[2] != "show"]


def test_plan_reuses_the_tables_config_gen_assigned():
    tables, ports = frr_vrf_plan(_render(VRF_INTENT))
    assert tables == {"CUST-A": 101, "CUST-B": 777}  # default 100 + position, explicit vrf.table wins
    assert sorted(ports) == [("eth1", "CUST-A"), ("eth2", "CUST-B")]


def test_plan_of_a_vrf_free_or_hand_written_config():
    assert frr_vrf_plan(_render({})) == ({}, [])
    assert frr_vrf_plan("vrf X\n exit-vrf\ninterface eth9 vrf X\n") == ({"X": 101}, [("eth9", "X")])  # no marker: 100 + position


def test_bind_creates_the_devices_and_enslaves_the_ports():
    box = FakeBox(_render(VRF_INTENT))
    PodmanAdaptor._bind_vrfs(box, box.config)
    assert box.links["CUST-A"]["table"] == 101 and box.links["CUST-B"]["table"] == 777
    assert box.links["eth1"]["master"] == "CUST-A" and box.links["eth2"]["master"] == "CUST-B"
    assert box.links["eth3"]["master"] is None


def test_bind_is_idempotent():
    box = FakeBox(_render(VRF_INTENT))
    PodmanAdaptor._bind_vrfs(box, box.config)
    box.log.clear()
    PodmanAdaptor._bind_vrfs(box, box.config)
    assert not [a for a in box.log if a[2] == "add"]  # devices already there, nothing re-added
    assert box.links["eth1"]["master"] == "CUST-A"


def test_a_config_without_vrfs_runs_no_ip_command():
    box = FakeBox(_render({}))
    PodmanAdaptor._bind_vrfs(box, box.config)
    assert box.log == []


def test_a_missing_port_fails_loudly():
    box = FakeBox(_render(VRF_INTENT), ports=("eth1",))
    with pytest.raises(RuntimeError, match="VRF binding failed.*eth2"):
        PodmanAdaptor._bind_vrfs(box, box.config)


@pytest.mark.parametrize("wipes", [True, False])
def test_apply_file_binds_after_the_restart_and_before_vtysh_b(wipes):
    """A push restarts FRR (which can recreate the netns, losing the VRFs); binding happens in between."""
    box = FakeBox(_render(VRF_INTENT), restart_wipes_vrfs=wipes)
    PodmanAdaptor._bind_vrfs(box, box.config)  # state left by an earlier push
    box.log.clear()
    assert PodmanAdaptor._apply_file(box) == (0, "")
    order = [a[0] if a[0] != "vtysh" else a[1] for a in box.log]
    assert order.index("cat") < order.index("restart") < order.index("-b")  # config is read first: it names the daemons to enable
    bind_at = [i for i, a in enumerate(box.log) if a[0] == "ip"]
    assert bind_at and order.index("restart") < min(bind_at) and max(bind_at) < order.index("-b")
    assert box.links["eth1"]["master"] == "CUST-A" and box.links["CUST-A"]["table"] == 101


# `show running-config` of a PE as FRR 10.7.1 printed it live (captured from the l3vpn lab, pe1).
PE1_RUNNING = """Building configuration...

Current configuration:
!
frr version 10.7.1_git
frr defaults traditional
hostname pe1
domainname localdomain
!
vrf CUST-A
 ip route 192.168.1.1/32 10.201.72.194
exit-vrf
!
interface eth1
 ip address 10.201.72.195/29
exit
!
interface eth2
 ip address 10.201.102.170/29
exit
!
interface lo
 ip address 10.255.255.1/32
exit
!
router bgp 65000
 bgp router-id 10.255.255.1
 neighbor 10.255.255.2 remote-as 65000
 neighbor 10.255.255.2 update-source lo
 !
 address-family ipv4 vpn
  neighbor 10.255.255.2 activate
 exit-address-family
exit
!
router bgp 65000 vrf CUST-A
 !
 address-family ipv4 unicast
  redistribute connected
  redistribute static
  label vpn export auto
  rd vpn export 65000:100
  rt vpn both 65000:100
  export vpn
  import vpn
 exit-address-family
exit
!
router ospf
 ospf router-id 10.255.255.1
 network 10.201.102.168/29 area 0
 network 10.255.255.1/32 area 0
exit
!
mpls ldp
 router-id 10.255.255.1
 !
 address-family ipv4
  discovery transport-address 10.255.255.1
  !
  interface eth2
  exit
  !
 exit-address-family
 !
exit
!
end
"""


def test_running_verification_accepts_how_frr_prints_an_l3vpn_pe():
    """FRR rewrites a PE's config when it prints it (vrf on the interface, route into the vrf stanza, rt both, ...)."""
    from tests.test_l3vpn_frr_live import _node
    pe1 = configgen.render(_node("pe1", {"l3v-ce1-pe1": "eth1", "l3v-pe1-pe2": "eth2"}), "frr")
    assert _running_contains(pe1, PE1_RUNNING)
    assert not _running_contains(pe1, PE1_RUNNING.replace("rd vpn export 65000:100", "rd vpn export 65000:999"))
    assert not _running_contains(pe1, PE1_RUNNING.replace(" ip route 192.168.1.1/32 10.201.72.194\n", ""))
