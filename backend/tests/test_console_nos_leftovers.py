"""IOS-XR HSRP/VRRP and bundles, Junos ``next term``, ``send-community``, a second NAT outside port, MTU notes."""
import pytest

from engine.netstack.lag import LagInterface
from tests.test_console_l2_redundancy import _IOS, _again, _lab, _n, _say


@pytest.mark.parametrize("kind", ["hsrp", "vrrp"])
def test_xr_gateway_redundancy_and_bundle(kind):
    nodes = [_n("x", "iosxr", [("GigabitEthernet0/0/0/0", []), ("GigabitEthernet0/0/0/1", [])]),
             _n("b", "ios", [("GigabitEthernet0/1", []), ("GigabitEthernet0/2", [])])]
    links = [("x0", "b0"), ("x1", "b1")]
    lab = _lab(nodes, links)
    _say(lab, "b", (*_IOS, "interface GigabitEthernet0/1", "channel-group 1 mode active", "interface GigabitEthernet0/2",
                    "channel-group 1 mode active", "end"))
    said, s = _say(lab, "x", (
        "configure", "interface Bundle-Ether1", "ipv4 address 10.0.0.2 255.255.255.0",
        "interface GigabitEthernet0/0/0/0", "bundle id 1 mode active", "interface GigabitEthernet0/0/0/1", "bundle id 1 mode active",
        f"router {kind}", "interface Bundle-Ether1", "address-family ipv4", f"{kind} 1", "priority 120", "preempt",
        "address 10.0.0.254", "commit", "end"))
    assert not said
    lag = s.device.interfaces["Bundle-Ether1"]
    assert isinstance(lag, LagInterface) and str(lag.ips[0]) == "10.0.0.2/24"
    lab.net.run_for(60)
    brief = s.execute(f"show {kind} brief")
    assert "10.0.0.254" in brief and "120 P" in brief, brief
    assert "Active links: 2 of 2" in s.execute("show bundle")
    lab = _again(nodes, links, "x", s)
    s = lab.session_for("x")
    lab.net.run_for(60)
    assert "10.0.0.254" in s.execute(f"show {kind} brief")
    assert isinstance(s.device.interfaces["Bundle-Ether1"], LagInterface)


def _bgp_pair(nos, x_lines):
    nodes = [_n("x", nos, [("ge-0/0/0" if nos == "junos" else "GigabitEthernet0/0", ["10.0.0.1/24"]),
                           ("ge-0/0/1" if nos == "junos" else "GigabitEthernet0/1", ["9.9.9.1/24"])]),
             _n("b", "ios", [("GigabitEthernet0/0", ["10.0.0.2/24"])]), _n("h", "frr", [("eth0", ["9.9.9.2/24"])], "host")]
    lab = _lab(nodes, [("x0", "b0"), ("x1", "h0")])
    _say(lab, "b", (*_IOS, "router bgp 65002", "neighbor 10.0.0.1 remote-as 65001", "end"))
    _, s = _say(lab, "x", x_lines)
    return lab, s


def _got(lab):
    lab.net.run_for(60)
    p = next(p for p in lab.session_for("b").device.processes if p.proto == "bgp")
    return next((a for n, (a, _f) in p.best_paths().items() if str(n) == "9.9.9.0/24"), None)


def test_junos_next_term_keeps_the_sets_and_default_action_rejects():
    pol = "set policy-options policy-statement OUT"
    lab, s = _bgp_pair("junos", (
        "configure", "set routing-options autonomous-system 65001", "set protocols bgp group B type external",
        "set protocols bgp group B neighbor 10.0.0.2 peer-as 65002", "set policy-options community C members 65001:7",
        f"{pol} term a from protocol direct", f"{pol} term a from route-filter 9.9.9.0/24 exact", f"{pol} term a then community add C",
        f"{pol} term a then next term", f"{pol} term b then metric 77", f"{pol} term b then accept",
        "set protocols bgp group B export OUT", "commit"))
    a = _got(lab)
    assert a and a.med == 77 and a.communities == ("65001:7",)  # Junos sends communities by default
    for ln in ("delete policy-options policy-statement OUT term b", f"{pol} then reject", "commit"):
        s.execute(ln)
    assert _got(lab) is None


@pytest.mark.parametrize("extra, sent", [((), ()), (("neighbor 10.0.0.2 send-community extended",), ()),
                                         (("neighbor 10.0.0.2 send-community both",), ("65001:7",))])
def test_ios_sends_communities_only_when_told(extra, sent):
    lab, _ = _bgp_pair("ios", (
        *_IOS, "route-map T permit 10", "set community 65001:7", "exit", "router bgp 65001", "neighbor 10.0.0.2 remote-as 65002",
        "network 9.9.9.0 mask 255.255.255.0", "neighbor 10.0.0.2 route-map T out", *extra, "end"))
    a = _got(lab)
    assert a and a.communities == sent


@pytest.mark.parametrize(("statements", "seen_by_b"), [
    # IOS translates to the interface the statement names, whichever outside port the packet leaves by
    (["ip nat inside source list 1 interface GigabitEthernet0/1 overload"], "100.0.1.1"),
    (["route-map ISP1 permit 10", "match interface GigabitEthernet0/1", "route-map ISP2 permit 10", "match interface GigabitEthernet0/2", "exit",
      "ip nat inside source route-map ISP2 interface GigabitEthernet0/2 overload",
      "ip nat inside source route-map ISP1 interface GigabitEthernet0/1 overload"], "100.0.2.1")])
def test_a_second_nat_outside_port(statements, seen_by_b):
    nodes = [_n("r", "ios", [("GigabitEthernet0/0", ["192.168.1.1/24"]), ("GigabitEthernet0/1", ["100.0.1.1/24"]),
                             ("GigabitEthernet0/2", ["100.0.2.1/24"])]),
             _n("h", "frr", [("eth0", ["192.168.1.10/24"])], "host", intent={"gateway": "192.168.1.1"}),
             _n("a", "frr", [("eth0", ["100.0.1.2/24"])], "host"),
             _n("b", "frr", [("eth0", ["100.0.2.2/24"])], "host", intent={"gateway": "100.0.2.1"})]
    links = [("r0", "h0"), ("r1", "a0"), ("r2", "b0")]
    lab = _lab(nodes, links)
    said, s = _say(lab, "r", (
        *_IOS, "access-list 1 permit 192.168.1.0 0.0.0.255", "interface GigabitEthernet0/0", "ip nat inside",
        "interface GigabitEthernet0/1", "ip nat outside", "interface GigabitEthernet0/2", "ip nat outside", "exit", *statements, "end"))
    for live in (lab, _again(nodes, links, "r", s)):
        for dst in ("100.0.1.2", "100.0.2.2"):
            assert live.net.ping("H", dst, count=2).as_dict()["received"] == 2, said
        used = {str(b.outside_ip) for b in live.net.devices["R"]._nat_bindings}
        assert used == {"100.0.1.1", seen_by_b}
    assert "GigabitEthernet0/2" in live.session_for("r").execute("show ip nat statistics")


@pytest.mark.parametrize("nos, line, note", [
    ("ios", "ipv6 mtu 1400", "`ipv6 mtu` is not simulated"), ("zxr-os", "ip nat outside", "% Invalid input")])
def test_unsimulated_lines_say_so(nos, line, note):
    lab = _lab([_n("x", nos, [("GigabitEthernet0/0", [])])], [])
    s = lab.session_for("x")
    for ln in (*_IOS, "interface GigabitEthernet0/0"):
        s.execute(ln)
    assert note in s.execute(line)


def test_eos_mtu_bounds_the_link():
    nodes = [_n("x", "eos", [("Ethernet1", ["10.0.0.1/24"])]), _n("b", "frr", [("eth0", ["10.0.0.2/24"])], "host")]
    lab = _lab(nodes, [("x0", "b0")])
    _say(lab, "x", (*_IOS, "interface Ethernet1", "mtu 1400", "end"))
    assert lab.session_for("x").device.interfaces["Ethernet1"].attachment.mtu == 1400


@pytest.mark.asyncio
@pytest.mark.parametrize("nos, lines", [
    ("ios", ("enable", "configure terminal", "hostname {}")),
    ("vrp", ("system-view", "sysname {}")),
    ("junos", ("configure", "set system host-name {}", "commit")),
    ("routeros", ("/system identity set name={}",)),
    ("firewalls:fortinet-fortigate-120g-utm", ("config system global", "set hostname {}", "end")),
    ("firewalls:paloalto-pa560-ngfw", ("configure", "set deviceconfig system hostname {}", "commit")),
    ("vyos", ("configure", "set system host-name {}", "commit")),
    ("sros", ("edit-config global", "/configure system name {}", "commit")),
])
async def test_a_typed_hostname_renames_the_node_when_the_name_is_free(client, nos, lines):
    pid = (await client.post("/api/projects", json={"name": "host"})).json()["id"]
    kind = {"nos": "forgeos", "kind": "firewall", "device_type_id": nos} if ":" in nos else {"nos": nos}
    n = (await client.post("/api/nodes", json={"project_id": pid, "name": "r1", **kind})).json()
    await client.post("/api/nodes", json={"project_id": pid, "name": "taken"})

    async def say(name):
        out = ""
        for ln in lines:
            body = {"node": n["id"], "command": ln.format(name)}
            out += (await client.post(f"/api/lab/{pid}/cli", json=body)).json()["output"]
        return out, (await client.get(f"/api/nodes/{n['id']}")).json()["name"]

    out, name = await say("edge1")
    assert name == "edge1", out
    out, name = await say("TAKEN")
    assert name == "edge1" and "already named" in out, out
    out, name = await say("edge2")  # the live lab follows the new name
    assert name == "edge2", out
