"""The ``srl`` kind: Nokia SR Linux as a bring-your-own-image (BYOI) NOS.

No podman and no SR Linux image on the authoring host: every container below is a recording
fake, so these tests prove NetGeo's own logic only. Whether a real SR Linux boots under rootless
podman, accepts the script and commits it is UNVERIFIED (see packaging/nos/srl/README.md).
"""
from __future__ import annotations

import io
import json
import re
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from podman.errors import APIError

from app.models import Nos
from engine.emulation import podman_adaptor
from engine.emulation.ip_alloc import link_subnet
from engine.emulation.kinds import (
    KINDS,
    SRL_CHASSIS,
    SRL_DEFAULT_TYPE,
    check_nos_type,
    is_routing,
    routing_kinds,
    srl_chassis,
    srl_port_name,
    srl_topology,
)
from engine.emulation.podman_adaptor import (
    PUSH_STRATEGIES,
    SRL_CLI,
    ImageNotLocal,
    LicenseMissing,
    PodmanAdaptor,
    QuotaExceeded,
    UnknownKind,
)
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device
from tests.test_byoi import (  # noqa: F401  (fixtures are used by name)
    IMAGE_ID,
    PING,
    lab,
    register,
    store,
)
from tests.test_configgen_golden import _GOLDEN
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with
from tests.test_ovs_lab import _link, _node

PACKAGING = Path(__file__).resolve().parents[2] / "packaging" / "nos"
SET_LINES = ("set / system name host-name r1\n"
             "set / interface ethernet-1/1 admin-state enable\n"
             'set / network-instance default protocols bgp neighbor 10.0.0.2 description "to (r2)"\n')
COMMITTED = "All changes have been committed. Leaving candidate mode.\n"
SRL = Device(name="s1", node_id="s1", nos="srl", mode="emul")


# --- registry -----------------------------------------------------------------------
def test_srl_is_a_valid_nos_and_a_byoi_only_routing_kind():
    spec = KINDS["srl"]
    assert Nos("srl") is Nos.srl and is_routing("srl") and "srl" in routing_kinds()
    assert (spec.license_class, spec.bundlable, spec.requires_ack) == ("eula", False, True)
    assert spec.image == ""  # no tag in code: the user's registered image ID is the only image
    assert spec.push_strategy in PUSH_STRATEGIES and spec.console_cmd == ("sr_cli",)
    assert spec.config_format == "cli" and spec.capture_image is None


def test_srl_run_flags_are_the_ones_containerlab_and_nokia_use():
    spec = KINDS["srl"]
    assert spec.privileged and spec.user == "0:0" and spec.env == {"SRLINUX": "1"}
    assert spec.sysctls == {  # containerlab nodes/srl/srl.go `srlSysctl`
        "net.ipv4.ip_forward": "0",
        "net.ipv6.conf.all.disable_ipv6": "0",
        "net.ipv6.conf.all.accept_dad": "0",
        "net.ipv6.conf.default.accept_dad": "0",
        "net.ipv6.conf.all.autoconf": "0",
        "net.ipv6.conf.default.autoconf": "0",
    }
    assert spec.command[:3] == ("sudo", "-E", "bash") and spec.command[-1].endswith("/opt/srlinux/bin/sr_linux")
    assert "/.dockerenv" in spec.command[-1]  # containerlab: needed for non-docker runtimes (podman)
    assert not spec.devices  # containerlab hands SR Linux none
    assert spec.mem_limit_mb >= 2048 and spec.boot_timeout_s >= 300


def test_packaging_readme_ships_and_links_only_official_pages_with_no_download_command():
    text = (PACKAGING / "srl" / "README.md").read_text(encoding="utf-8")
    hosts = {m.group(1) for m in re.finditer(r"https?://([^/\s)>]+)", text)}
    assert hosts <= {"github.com", "documentation.nokia.com", "learn.srlinux.dev"}, hosts
    assert not re.search(r"(?i)\b(docker|podman)\s+pull\b|\bcurl\b|\bwget\b|ghcr\.io", text)
    assert "never downloads" in text.replace("**", "") and "pull" in text  # says it, gives no command
    assert not (PACKAGING / "srl" / "build.sh").exists()  # nothing here builds or fetches an image
    # the numbers the README quotes are the registry's
    assert str(KINDS["srl"].mem_limit_mb // 1024) in text and "EMUL_RAM_BUDGET_MB" in text


# --- spawn: BYOI only, never pulled -----------------------------------------------------
async def test_spawn_without_a_registered_image_is_refused_before_anything_is_created():
    client = FakeClient()
    client.images = type("I", (), {"exists": staticmethod(lambda _: pytest.fail("no image was registered")),
                                   "pull": staticmethod(lambda _: pytest.fail("SR Linux must never be pulled"))})()
    with pytest.raises(RuntimeError, match="user-registered image"):
        await adaptor_with(client, ram_budget_mb=4096).spawn(SRL)
    assert not client.store


async def test_a_registered_image_that_vanished_is_refused_and_never_pulled():
    client = FakeClient()
    client.images = type("I", (), {"exists": staticmethod(lambda _: False),
                                   "pull": staticmethod(lambda _: pytest.fail("SR Linux must never be pulled"))})()
    adaptor = adaptor_with(client, ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID})
    with pytest.raises(ImageNotLocal, match="packaging/nos/srl/README.md"):
        await adaptor.spawn(SRL)
    assert not client.store


async def test_spawn_runs_the_pinned_image_id_with_the_documented_flags():
    seen = {}

    class Recording(FakeClient):
        def create(self, image, name, labels, **kw):
            seen.update(image=image, **kw)
            return super().create(image, name, labels)

    await adaptor_with(Recording(), ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID}).spawn(SRL)
    spec = KINDS["srl"]
    assert seen["image"] == IMAGE_ID and seen["privileged"] is True and seen["user"] == "0:0"
    assert seen["sysctls"] == spec.sysctls and seen["environment"] == {"SRLINUX": "1"}
    assert seen["command"] == list(spec.command) and seen["mem_limit"] == "2048m"
    assert "devices" not in seen and "volumes" not in seen


class _Recording(FakeClient):
    """Remembers create() kwargs and every put_archive() as {path: text}."""

    def __init__(self):
        super().__init__()
        self.seen, self.files = {}, {}

    def create(self, image, name, labels, **kw):
        self.seen.update(kw)
        container = super().create(image, name, labels)

        def put_archive(directory, data):
            with tarfile.open(fileobj=io.BytesIO(data)) as tar:
                for member in tar.getmembers():
                    self.files[f"{directory}/{member.name}"] = tar.extractfile(member).read().decode()
            return True

        container.put_archive = put_archive
        return container


async def test_a_chosen_chassis_is_written_as_the_topology_file_before_the_node_starts():
    client = _Recording()
    node = Device(name="s1", node_id="s1", nos="srl", mode="emul", nos_type="ixr-d2l")
    await adaptor_with(client, ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID}).spawn(node)
    topo = yaml.safe_load(client.files["/tmp/topology.yml"])
    assert topo["chassis_configuration"]["chassis_type"] == 72 and topo["modular"] is False
    assert re.fullmatch(r"1a:b0(:[0-9a-f]{2}){4}", topo["chassis_configuration"]["base_mac"])
    assert "volumes" not in client.seen  # nothing is bind-mounted without a licence


async def test_the_default_chassis_writes_no_topology_file_and_two_nodes_get_two_macs():
    client = _Recording()
    await adaptor_with(client, ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID}).spawn(SRL)
    assert client.files == {}  # the image's own default (7220 IXR-D3L, measured)
    assert srl_topology("ixr-d3l", "a") != srl_topology("ixr-d3l", "b")


async def test_a_licensed_chassis_is_refused_without_a_licence_file_and_mounts_it_with_one():
    node = Device(name="s1", node_id="s1", nos="srl", mode="emul", nos_type="ixr-6e")
    client = _Recording()
    with pytest.raises(LicenseMissing, match="EMUL_SRL_LICENSE_FILE"):
        await adaptor_with(client, ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID}).spawn(node)
    assert not client.store  # refused before anything was created
    await adaptor_with(client, ram_budget_mb=4096, image_overrides={"srl": IMAGE_ID},
                       srl_license="/home/u/license.key").spawn(node)
    assert client.seen["volumes"] == {"/home/u/license.key": {"bind": "/opt/srlinux/etc/license.key", "mode": "ro"}}
    assert yaml.safe_load(client.files["/tmp/topology.yml"])["modular"] is True


def test_nos_type_is_only_valid_for_a_known_srl_chassis():
    check_nos_type("srl", None), check_nos_type("ios", None), check_nos_type("srl", "ixr-6e")
    with pytest.raises(ValueError, match="only defined for srl"):
        check_nos_type("frr", "ixr-d3l")
    with pytest.raises(ValueError, match="unknown SR Linux type"):
        check_nos_type("srl", "ixr-nope")


def test_only_the_7250_types_claim_ipvpn_and_the_measured_d_types_have_none():
    assert {t for t, c in SRL_CHASSIS.items() if c.ipvpn} == {"ixr-6", "ixr-6e", "ixr-6e-gen3-qsfpdd"}
    assert all(c.licensed for c in SRL_CHASSIS.values() if c.ipvpn)  # none of them runs unlicensed
    assert not any(c.licensed for t, c in SRL_CHASSIS.items() if t.startswith("ixr-d"))
    assert SRL_DEFAULT_TYPE in SRL_CHASSIS and not srl_chassis(None).ipvpn


async def test_the_default_ram_budget_refuses_srl_and_says_which_setting_to_raise():
    client = FakeClient()
    with pytest.raises(QuotaExceeded, match="EMUL_RAM_BUDGET_MB"):
        await adaptor_with(client, image_overrides={"srl": IMAGE_ID}).spawn(SRL)  # default budget 1536 MB
    assert not client.store


async def test_an_unregistered_kind_is_still_unknown():
    with pytest.raises(UnknownKind):
        await adaptor_with(FakeClient()).spawn(Device(name="x", node_id="x", nos="sros", mode="emul"))


# --- the lab gate (acceptance: refuses without an ack) ---------------------------------------
async def test_lab_refuses_srl_without_an_image_then_without_the_ack(client, store, lab):  # noqa: F811
    pid = (await client.post("/api/projects", json={"name": "Srl"})).json()["id"]
    a = await _node(client, pid, "s1", "router", "srl")
    b = await _node(client, pid, "s2", "router", "srl")
    await _link(client, pid, a["interfaces"][0]["id"], b["interfaces"][0]["id"])
    probe = lambda: client.post(PING.format(pid), json={"src": "s1", "dst": "s2", "count": 1})

    no_image = await probe()
    assert no_image.status_code == 422 and no_image.json()["error"]["code"] == "BYOI_IMAGE_REQUIRED"

    row = (await register(client, kind="srl")).json()
    assert (row["kind"], row["license_class"], row["eula_ack"]) == ("srl", "eula", None)
    no_ack = await probe()
    assert no_ack.status_code == 403 and no_ack.json()["error"]["code"] == "BYOI_ACK_REQUIRED"
    assert not lab.store and not lab.created_from  # refused before any container existed
    assert store.pulled == []


# --- config script ------------------------------------------------------------------------
def test_script_lines_keep_set_and_delete_and_drop_comments():
    lines = PodmanAdaptor._srl_lines("# Generated\n\n" + SET_LINES + "delete / interface ethernet-1/9\n")
    assert lines[0] == "set / system name host-name r1" and lines[-1] == "delete / interface ethernet-1/9"
    assert len(lines) == 4 and not any(ln.startswith("#") for ln in lines)


@pytest.mark.parametrize("bad", [
    "bash rm -rf /", "quit", "commit now", "enter candidate", "tools system configuration save",
    "info from running /", "set system name host-name x",  # no `/` root: not a flat line
    "set / system name host-name x | bash", "set / a; commit now", "set / a & b", "set / a `id`", "set / a $(id)",
    "set / a > /tmp/x", "set / a \\", 'set / description "open', "set / a\x07b",
])
def test_script_refuses_anything_but_plain_set_delete_lines(bad):
    with pytest.raises(ValueError, match="plain set/delete"):
        PodmanAdaptor._srl_lines(SET_LINES + bad + "\n")


def test_script_needs_at_least_one_line():
    with pytest.raises(ValueError, match="no set/delete"):
        PodmanAdaptor._srl_lines("# only a comment\n\n")


def test_the_generated_golden_passes_the_filter():
    PodmanAdaptor._srl_lines((_GOLDEN / "srl" / "pe1.cfg").read_text(encoding="utf-8"))


# --- push ------------------------------------------------------------------------------------
class SrlBox(FakeContainer):
    """Scriptable SR Linux: `runs` feeds the output of each `sr_cli -ed < file` run in order."""

    def __init__(self, runs=("", COMMITTED), ready=("running\n", "loaded initial configuration\n")):
        super().__init__("netgeo-s1", {"netgeo.managed": "true", "netgeo.project": "p",
                                       "netgeo.lab": "l", "netgeo.kind": "srl"})
        self.runs, self.ready = list(runs), ready
        self.boot_log = "Finish  Commit of initial factory configuration finished successfully in 5776 milliseconds"
        self.polls = 0
        self.execs: list[list[str]] = []
        self.files: dict[str, str] = {}
        self.scripts: list[list[str]] = []  # contents of every script that was run, in order

    def put_archive(self, path, data):
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            for m in tar.getmembers():
                assert m.mode == 0o600  # the script holds config: private to the container user
                self.files[f"{path}/{m.name}"] = tar.extractfile(m).read().decode()
        return True

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        if argv[:2] == ["timeout", "10"] and argv[2] == SRL_CLI:  # mgmt_server state probe
            self.polls += 1
            return 0, (self.ready[0].encode() if self.polls > 1 else b"starting\n", None)
        if argv[0] == "cat":
            return 0, (self.ready[1].encode(), None)
        if argv[0] == "grep":  # the management server's log
            return 0, (self.boot_log.encode(), None)
        if argv[0] == "bash":
            command = argv[2]
            if "discard now" in command and "<" not in command:  # the cleanup run
                return 0, (b"", None)
            self.scripts.append(self.files[command.split("< ")[1]].splitlines())
            out = self.runs.pop(0)
            return (124 if out == "TIMEOUT" else 1 if out.startswith("EXIT") else 0), (out.encode(), None)
        return 0, (b"", None)


def pushed(box, config=SET_LINES):
    return adaptor_with(FakeClient([box]), lease_guard=lambda: True)._push_config("s1", config)


@pytest.fixture(autouse=True)
def _fast_sleep(monkeypatch):
    monkeypatch.setattr(podman_adaptor.time, "sleep", lambda _s: None)


def test_push_waits_for_ready_then_validates_before_it_commits():
    box = SrlBox()
    assert pushed(box) == {"applied": True, "validated": True}
    assert box.polls == 2  # first poll: not running yet
    lines = SET_LINES.splitlines()
    assert box.scripts == [[*lines, "commit validate", "discard now"], [*lines, "commit now"]]
    runs = [a for a in box.execs if a[0] == "bash"]
    assert all(a[1] == "-c" and re.fullmatch(rf"timeout 120 {SRL_CLI} -ed < /tmp/\.netgeo-[0-9a-f]{{32}}\.cli", a[2]) for a in runs)
    removed = [a for a in box.execs if a[:2] == ["rm", "-f"]]
    assert sorted(a[2] for a in removed) == sorted(box.files)  # no script is left behind
    assert box.execs.index(next(a for a in box.execs if a[0] == "cat")) < box.execs.index(runs[0])


def test_a_validation_error_never_reaches_the_commit():
    box = SrlBox(runs=["Error: Unknown token 'bogus'.\n"])
    with pytest.raises(RuntimeError, match="SR Linux rejected configuration"):
        pushed(box)
    assert len(box.scripts) == 1 and "commit now" not in "".join(box.scripts[0])
    assert [a for a in box.execs if a[:2] == ["rm", "-f"]]


@pytest.mark.parametrize("commit_out", ["Error: Validation failed\n", "", "EXIT nonzero"])
def test_a_failed_commit_raises_and_discards_the_candidate(commit_out):
    box = SrlBox(runs=["", commit_out])
    with pytest.raises(RuntimeError, match="SR Linux commit failed"):
        pushed(box)
    assert any(a[0] == "bash" and a[2] == f"timeout 30 {SRL_CLI} -ed discard now" for a in box.execs)


def test_a_hung_sr_cli_is_cut_off_with_a_clear_error_and_the_candidate_is_discarded():
    box = SrlBox(runs=["", "TIMEOUT"])
    with pytest.raises(RuntimeError, match=r"SR Linux commit failed: sr_cli did not return within 120 s"):
        pushed(box)
    assert any(a[0] == "bash" and a[2] == f"timeout 30 {SRL_CLI} -ed discard now" for a in box.execs)


def test_the_cli_error_line_is_part_of_the_rejection():
    box = SrlBox(runs=["At line 24: Parsing error: While parsing 'afi-safi': Wrong value\n"])
    with pytest.raises(RuntimeError, match=r"rejected configuration: At line 24: Parsing error: While parsing 'afi-safi'"):
        pushed(box)


def test_a_node_whose_own_first_commit_failed_is_restarted_once_and_then_pushed():
    box = SrlBox()
    box.boot_log = "Finish  Commit of initial factory configuration failed in 33016 milliseconds"
    box.restart = lambda timeout=None: setattr(box, "boot_log", "Commit of initial factory configuration finished")
    assert pushed(box) == {"applied": True, "validated": True}
    assert ["rm", "-f", podman_adaptor._SRL_READY_FILE, podman_adaptor._SRL_MGMT_LOG] in box.execs  # old files cannot pass the retry


def test_a_restart_that_errors_in_netavark_still_leaves_the_node_started():
    box = SrlBox()
    box.boot_log = "Finish  Commit of initial factory configuration failed in 33016 milliseconds"
    started = []

    def restart(timeout=None):
        box.boot_log = "Commit of initial factory configuration finished"
        box.status = "exited"
        raise APIError("500 Server Error: netavark: failed to delete container veth eth0")

    box.restart, box.start = restart, lambda: (started.append(1), setattr(box, "status", "running"))
    assert pushed(box) == {"applied": True, "validated": True}
    assert started == [1]


def test_a_node_whose_first_commit_fails_again_is_refused_instead_of_hanging_later():
    box = SrlBox()
    box.boot_log = "Finish  Commit of initial factory configuration failed in 33016 milliseconds"
    restarts = []
    box.restart = lambda timeout=None: restarts.append(1)
    with pytest.raises(RuntimeError, match="first commit failed while booting twice"):
        pushed(box)
    assert restarts == [1] and not box.scripts  # one restart only; nothing was loaded into it


def test_a_ready_node_is_not_probed_again_for_each_port():
    srl = WiredContainer("netgeo-s1", "srl")
    adaptor = adaptor_with(ApiClient([srl]), lease_guard=lambda: True)
    adaptor._srl_wait_ready(srl)
    adaptor._srl_wait_ready(srl)
    assert len([a for a in srl.execs if a[0] == "cat"]) == 1


def test_push_gives_up_if_sr_linux_never_finishes_booting(monkeypatch):
    monkeypatch.setitem(KINDS, "srl", replace(KINDS["srl"], boot_timeout_s=1.0))
    box = SrlBox(ready=("starting\n", ""))
    with pytest.raises(RuntimeError, match="did not finish booting"):
        pushed(box)
    assert not box.files and all(a[0] in ("timeout", "cat") for a in box.execs)


def test_unsafe_config_is_refused_before_touching_the_container():
    box = SrlBox()
    with pytest.raises(ValueError, match="plain set/delete"):
        pushed(box, "set / a; bash")
    assert not box.execs and not box.files


# --- data-port wiring --------------------------------------------------------------------------
@pytest.mark.parametrize(("native", "linux"), [
    ("ethernet-1/1", "e1-1"), ("ethernet-1/32", "e1-32"), ("ethernet-2/7", "e2-7"),
    ("ethernet-1/3/2", "e1-3-2"),  # breakout form: UNVERIFIED against a real breakout port
])
def test_native_port_name_maps_to_the_linux_interface_sr_linux_looks_for(native, linux):
    assert srl_port_name(native) == linux
    assert KINDS["srl"].port_name is srl_port_name
    assert all(spec.port_name is None for name, spec in KINDS.items() if name not in ("srl", "eos"))


@pytest.mark.parametrize("name", ["eth0", "system0", "lo1", "GigabitEthernet0/0", "ethernet-1", "ethernet-1/x"])
def test_anything_but_a_native_data_port_is_refused(name):
    with pytest.raises(ValueError, match="ethernet-<slot>/<port>"):
        srl_port_name(name)


class WiredContainer(FakeContainer):
    """Answers `ip -4 addr show` with the address the last connect gave it, and the SR Linux readiness probes."""

    def __init__(self, name, kind, tools=("python3",)):
        super().__init__(name, {"netgeo.managed": "true", "netgeo.project": "p", "netgeo.lab": "l",
                                "netgeo.kind": kind})
        self.address, self.execs, self.tools = None, [], tools

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        if argv[:2] == ["ip", "-4"]:
            return 0, (f"2: eth1@if9: <UP> mtu 1500\n    inet {self.address}/29 scope global eth1\n".encode(), None)
        if argv[:2] == ["timeout", "10"]:
            return 0, (b"running\n", None)
        if argv[0] == "cat":
            return 0, (b"loaded initial configuration\n", None)
        return (0 if argv[0] in self.tools else 127), (b"", None)


class NamedNetwork:
    name = "netgeo-link-l1"

    def connect(self, container, ipv4_address):
        container.address = ipv4_address


class ApiClient(FakeClient):
    def __init__(self, containers):
        super().__init__(containers)
        self.posts: list[tuple[str, dict]] = []
        self.networks = type("N", (), {"create": staticmethod(lambda *a, **k: NamedNetwork())})()
        client = self

        class _Api:
            @staticmethod
            def post(path, data, headers):
                body = json.loads(data)
                client.posts.append((path, body))
                for c in client.store.values():
                    if c.id == body["container"]:
                        c.address = body["static_ips"][0]
                return type("R", (), {"raise_for_status": staticmethod(lambda: None)})()

        self.api = _Api()


def _wire(adaptor, a_node, a_name, b_node, b_name, link="l1"):
    return adaptor.wire_link(
        LinkModel(id=link, a_iface="ia", b_iface="ib"),
        InterfaceModel(id="ia", node_id=a_node, name=a_name),
        InterfaceModel(id="ib", node_id=b_node, name=b_name),
    )


async def test_an_sr_linux_endpoint_is_attached_under_its_e1_n_name_after_it_is_ready():
    frr, srl = WiredContainer("netgeo-r1", "frr"), WiredContainer("netgeo-s1", "srl")
    client = ApiClient([frr, srl])
    adaptor = adaptor_with(client, lease_guard=lambda: True)
    await _wire(adaptor, "r1", "eth1", "s1", "ethernet-1/2")

    _, _, ip_a, ip_b = link_subnet("l1")
    assert client.posts == [("/networks/netgeo-link-l1/connect",
                             {"container": "netgeo-s1", "static_ips": [ip_b], "interface_name": "e1-2"})]
    assert frr.address == ip_a  # the FRR end went through podman-py's connect, as before
    assert any(a[:2] == ["timeout", "10"] for a in srl.execs)  # readiness was checked before the hot-plug


async def test_the_linux_peer_of_an_sr_linux_port_gets_tx_checksum_offload_turned_off():
    frr, srl = WiredContainer("netgeo-r1", "frr"), WiredContainer("netgeo-s1", "srl")
    adaptor = adaptor_with(ApiClient([frr, srl]), lease_guard=lambda: True)
    await _wire(adaptor, "r1", "eth1", "s1", "ethernet-1/1")

    tx_off = [a for a in frr.execs if a[0] == "python3"]
    assert len(tx_off) == 1 and tx_off[0][1] == "-c" and tx_off[0][-1] == "eth1"
    assert [a for a in frr.execs if a[0] == "ethtool"] == [["ethtool", "-K", "eth1", "tx", "off"]]  # tried first
    assert not [a for a in srl.execs if a[0] in ("ethtool", "python3")]  # SR Linux's own end is its datapath
    assert adaptor._srl_links == {"l1"}


async def test_without_ethtool_or_python_the_wiring_still_succeeds_and_says_so(caplog):
    bird = WiredContainer("netgeo-b1", "bird", tools=())
    adaptor = adaptor_with(ApiClient([bird, WiredContainer("netgeo-s1", "srl")]), lease_guard=lambda: True)
    with caplog.at_level("WARNING"):
        await _wire(adaptor, "b1", "eth1", "s1", "ethernet-1/1")
    assert "TX checksum offload left on" in caplog.text


async def test_a_link_between_other_kinds_is_wired_exactly_as_before():
    r1, r2 = WiredContainer("netgeo-r1", "frr"), WiredContainer("netgeo-r2", "frr")
    client = ApiClient([r1, r2])
    adaptor = adaptor_with(client, lease_guard=lambda: True)
    await _wire(adaptor, "r1", "eth1", "r2", "eth1")
    assert not client.posts and adaptor._srl_links == set()
    assert not [a for c in (r1, r2) for a in c.execs if a[0] in ("ethtool", "python3")]


async def test_a_name_that_is_not_a_data_port_is_refused_before_anything_is_attached():
    srl = WiredContainer("netgeo-s1", "srl")
    client = ApiClient([WiredContainer("netgeo-r1", "frr"), srl])
    with pytest.raises(ValueError, match="ethernet-<slot>/<port>"):
        await _wire(adaptor_with(client, lease_guard=lambda: True), "r1", "eth1", "s1", "system0")
    assert not client.posts


def test_offload_is_redone_after_a_restart_only_for_links_that_touch_sr_linux():
    frr = WiredContainer("netgeo-r1", "frr")
    frr.attrs = {"NetworkSettings": {"Networks": {"netgeo-link-l1": {"IPAddress": "10.201.1.2"},
                                                  "netgeo-link-other": {"IPAddress": "10.201.9.2"}}}}
    frr.address = "10.201.1.2"
    adaptor = adaptor_with(FakeClient([frr]), lease_guard=lambda: True)

    adaptor._tx_off_links(frr)
    assert not frr.execs  # no SR Linux link in this lab: nothing to redo, FRR pushes behave as before

    adaptor._srl_links = {"l1"}
    adaptor._tx_off_links(frr)
    assert [a[-1] for a in frr.execs if a[0] == "python3"] == ["eth1"]  # only l1, not the unrelated link


def test_the_lab_wires_the_name_config_gen_writes_for_an_sr_linux_port_and_leaves_other_kinds_alone():
    from app.models import Interface, Node
    from app.services.emul_lab import EmulLabManager

    def node(nos, *names):
        return Node(id="n", project_id="p", name="n", kind="router", nos=nos,
                    interfaces=[Interface(id=f"i{k}", node_id="n", name=n) for k, n in enumerate(names)])

    srl = node("srl", "GigabitEthernet0/0", "ethernet-1/7", "eth3")
    assert [EmulLabManager._port_name(srl, i) for i in srl.interfaces] == ["ethernet-1/1", "ethernet-1/7", "ethernet-1/4"]
    frr = node("frr", "GigabitEthernet0/0")
    assert EmulLabManager._port_name(frr, frr.interfaces[0]) == "GigabitEthernet0/0"  # untouched


async def test_nos_type_round_trips_via_the_node_api_and_bad_pairs_are_422(client):
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    body = {"project_id": pid, "name": "s1", "kind": "router", "nos": "srl"}
    assert (await client.post("/api/nodes", json={**body, "nos_type": "ixr-nope"})).status_code == 422
    assert (await client.post("/api/nodes", json={**body, "nos": "frr", "nos_type": "ixr-6e"})).status_code == 422
    node = (await client.post("/api/nodes", json={**body, "nos_type": "ixr-6e"})).json()
    assert node["nos_type"] == "ixr-6e"
    renamed = await client.patch(f"/api/nodes/{node['id']}", json={"name": "s2"})
    assert renamed.json()["nos_type"] == "ixr-6e"  # an unrelated PATCH keeps it
    assert (await client.patch(f"/api/nodes/{node['id']}", json={"nos": "frr"})).status_code == 422  # would orphan it
    assert (await client.patch(f"/api/nodes/{node['id']}", json={"nos_type": "ixr-d3l"})).json()["nos_type"] == "ixr-d3l"
    cleared = await client.patch(f"/api/nodes/{node['id']}", json={"nos": "frr", "nos_type": None})
    assert (cleared.json()["nos"], cleared.json()["nos_type"]) == ("frr", None)


def _l3vpn_topo(nos: str, nos_type: str | None, *, vrfs: bool = True, bgp: bool = True):
    from app.models import Node, Project, Topology

    intent = {**({"vrfs": [{"name": "CUST-A", "rd": "65000:100"}]} if vrfs else {}),
              **({"bgp": {"asn": 65000, "router_id": "10.255.255.1"}} if bgp else {})}
    node = Node(id="pe", project_id="p", name="pe1", kind="router", nos=nos, nos_type=nos_type, mode="emul", intent=intent)
    return Topology(project=Project(id="p", name="P", mode="pure-emul"), nodes=[node])


def test_l3vpn_on_a_7220_chassis_is_refused_before_anything_is_spawned():
    from app.services.emul_lab import UnsupportedOnChassis, check_l3vpn_chassis

    for nos_type in (None, "ixr-d3l", "ixr-d5"):  # None = the image default, a 7220 IXR-D3L
        with pytest.raises(UnsupportedOnChassis) as err:
            check_l3vpn_chassis(_l3vpn_topo("srl", nos_type))
        assert err.value.code == "unsupported_on_chassis" and err.value.status_code == 422
        assert "7250 IXR" in err.value.message and "licensed" in err.value.message and "pe1" in err.value.message


async def test_the_lab_refuses_before_it_takes_the_lease_or_touches_podman():
    from app.services.emul_lab import EmulLabManager, UnsupportedOnChassis

    manager = EmulLabManager()  # no lease, no podman: any other path would raise EmulationLeaseUnavailable / try the socket
    with pytest.raises(UnsupportedOnChassis):
        await manager._get(_l3vpn_topo("srl", "ixr-d3l"))
    assert not manager._labs


def test_l3vpn_checks_leave_everything_else_alone():
    from app.services.emul_lab import check_l3vpn_chassis

    for topo in (
        _l3vpn_topo("srl", "ixr-6e"), _l3vpn_topo("srl", "ixr-6"), _l3vpn_topo("srl", "ixr-6e-gen3-qsfpdd"),  # IP-VPN chassis
        _l3vpn_topo("srl", "ixr-d3l", vrfs=False), _l3vpn_topo("srl", "ixr-d3l", bgp=False),  # no L3VPN asked for
        _l3vpn_topo("frr", None), _l3vpn_topo("bird", None),  # other NOS
    ):
        check_l3vpn_chassis(topo)


def test_config_export_still_works_on_a_7220_and_says_the_l3vpn_lines_are_not_live_verified():
    from app.services import configgen

    out = configgen.render(_l3vpn_topo("srl", "ixr-d3l").nodes[0], "srl")
    assert "# L3VPN lines: schema-checked against SR Linux YANG, not live-verified" in out.splitlines()
    assert "l3vpn-ipv4-unicast" not in out.replace("# L3VPN (bgp-ipvpn, bgp-vpn, l3vpn-ipv4-unicast)", "")
