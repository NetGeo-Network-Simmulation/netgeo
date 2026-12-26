"""Every command block of network/cheatsheets/*.md runs in the simulator, and does what its heading says."""
import re
from pathlib import Path

import pytest

from app.models.schemas import Interface, Link, Node, Project, Topology
from app.services import netlab
from app.services.cliwriteback import node_patch
from engine.netstack.lag import LagInterface

SHEETS = sorted(p for p in (Path(__file__).resolve().parents[2] / "network" / "cheatsheets").glob("*.md") if p.name != "README.md")
REFUSED = re.compile(r"^\s*(%|\^)|error|unknown action|unrecognized|invalid|bad command|expected end of command|^MINOR|not recognized|"
                     r"command not found|not implemented|not permitted|syntax", re.IGNORECASE | re.MULTILINE)
IOS = ("enable", "configure terminal")
PEER = {
    "static": ("ip route 10.1.0.0 255.255.255.0 10.0.0.1",),
    "ospf": ("router ospf 1", "network 10.0.0.0 0.255.255.255 area 0"),
    "bgp": ("router bgp 65002", "neighbor 10.0.0.1 remote-as 65001", "network 10.2.0.0 mask 255.255.255.0"),
    "nat": (),  # no way back to the LAN: only a translated source gets an answer
}


def _sheet(path):
    text = path.read_text(encoding="utf-8")
    meta = dict(kv.split("=", 1) for kv in re.match(r"<!-- (.*?) -->", text)[1].split())
    return meta, {m[1]: m[2].splitlines() for m in re.finditer(r"```text (\w+)\n(.*?)```", text, re.DOTALL)}


def _node(nid, nos, ports, kind="router", **kw):
    if ":" in nos:
        nos, kw = "forgeos", {**kw, "device_type_id": nos}
    return Node(id=nid, project_id="p", name=nid.upper(), kind=kind, nos=nos,
                interfaces=[Interface(id=f"{nid}{k}", node_id=nid, name=p, ip=ip) for k, (p, ip) in enumerate(ports)], **kw)


def _lab(nodes, links):
    return netlab.LabManager().get(Topology(project=Project(id="p", name="x"), nodes=nodes,
                                            links=[Link(id=f"l{k}", project_id="p", a_iface=a, b_iface=b) for k, (a, b) in enumerate(links)]))


def _type(lab, nid, lines):
    """Type the lines; a refusal is a failure of the sheet. Returns the session and all output."""
    s, out = lab.session_for(nid), []
    for ln in lines:
        said = s.execute(ln)
        out.append(said)
        rest = "\n".join(x for x in said.splitlines() if "NetGeo" not in x and "Codes:" not in x)
        looks = ln.split()[0].lstrip("/") in ("show", "display", "get", "ping", "execute", "info", "cat", "ls", "ps", "ifconfig", "ip", "history", "netstat") or "print" in ln or "export" in ln
        assert not (re.search(r"^\s*(%|\^(?!down))|not recognized|command not found|parse error|not implemented|expected end|Unrecognized", rest, re.MULTILINE)
                    if looks else REFUSED.search(rest)), f"{ln!r} -> {said[:300]}"
    return s, "\n".join(out)


ROUTED = [p for p in SHEETS if "wan=" in p.read_text(encoding="utf-8") and not p.name.startswith("pc-")]


def _routed(meta, peer):
    nodes = [_node("x", meta["nos"], [(meta["wan"], []), (meta["lan"], [])], meta["kind"]),
             _node("y", "ios", [("GigabitEthernet0/0", ["10.0.0.2/24"]), ("GigabitEthernet0/1", ["10.2.0.1/24"])]),
             _node("h", "frr", [("eth0", ["10.1.0.9/24"])], "host", intent={"gateway": "10.1.0.1"}),
             _node("k", "frr", [("eth0", ["10.2.0.9/24"])], "host", intent={"gateway": "10.2.0.1"})]
    links = [("x0", "y0"), ("x1", "h0"), ("y1", "k0")]
    lab = _lab(nodes, links)
    if peer:
        s, _ = _type(lab, "y", (*IOS, *peer, "end"))
        nodes[1] = nodes[1].model_copy(update=node_patch(nodes[1], s.device, s) or {})
    return nodes, links, lab


@pytest.mark.parametrize("way", ["static", "ospf", "bgp", "nat"])
@pytest.mark.parametrize("sheet", ROUTED, ids=lambda p: p.stem)
def test_two_lans_reach_each_other(sheet, way):
    meta, blocks = _sheet(sheet)
    if way not in blocks:
        pytest.skip("no example on this page")
    nodes, links, lab = _routed(meta, PEER[way])
    _type(lab, "x", blocks["address"])
    lab.net.run_for(60)
    assert lab.net.ping("H", "10.2.0.9", count=2).as_dict()["received"] == 0  # not before the block is typed
    s, _ = _type(lab, "x", blocks[way])
    for again in (False, True):  # and again after Stop/Play, from what was stored
        lab.net.run_for(90)
        assert lab.net.ping("H", "10.2.0.9", count=3).as_dict()["received"] == 3, f"after Stop/Play: {again}"
        nodes[0] = nodes[0].model_copy(update=node_patch(nodes[0], s.device, s) or {})
        lab = _lab(nodes, links)
        s = lab.session_for("x")


@pytest.mark.parametrize("sheet", ROUTED, ids=lambda p: p.stem)
def test_basics_gateway_and_show(sheet):
    meta, blocks = _sheet(sheet)
    _nodes, _links, lab = _routed(meta, PEER["ospf"])
    _type(lab, "x", blocks["basics"])
    _type(lab, "x", blocks["address"])
    _type(lab, "x", blocks["ospf"])
    if "gateway" in blocks:
        _type(lab, "x", blocks["gateway"])
        lab.net.run_for(60)
        assert lab.net.ping("H", "10.1.0.254", count=2).as_dict()["received"] == 2
    lab.net.run_for(90)
    _s, out = _type(lab, "x", blocks["show"])
    assert "10.2.0.0" in out


@pytest.mark.parametrize("sheet", [p for p in ROUTED if "switch=-" not in p.read_text(encoding="utf-8")], ids=lambda p: p.stem)
def test_vlan_and_link_aggregation(sheet):
    meta, blocks = _sheet(sheet)
    ports = meta["switch"].split(",")
    nodes = [_node("x", meta["nos"], [(p, []) for p in ports], "switch"),
             *(_node(n, "frr", [("eth0", [f"10.0.0.{k}/24"])], "host") for k, n in enumerate(("a", "b", "c"), 1))]
    lab = _lab(nodes, [("x0", "a0"), ("x1", "b0"), ("x2", "c0")])
    s, _ = _type(lab, "x", blocks["vlan"])
    lab.net.run_for(60)
    assert lab.net.ping("A", "10.0.0.2", count=2).as_dict()["received"] == 2
    assert lab.net.ping("A", "10.0.0.3", count=2).as_dict()["received"] == 0  # untagged on the trunk: another VLAN
    assert {i.access_vlan for n, i in s.device.interfaces.items() if n in ports[:2]} == {10}
    s, _ = _type(_lab([nodes[0]], []), "x", blocks["lag"])
    assert any(isinstance(i, LagInterface) for i in s.device.interfaces.values())


@pytest.mark.parametrize("os", ["linux", "windows"])
def test_virtual_pc(os):
    _meta, blocks = _sheet(next(p for p in SHEETS if p.stem == f"pc-{os}"))
    nodes = [_node("pc", "forgeos", [("eth0", [])], "host", os=os),
             _node("r", "ios", [("GigabitEthernet0/0", ["10.1.0.1/24"]), ("GigabitEthernet0/1", ["10.2.0.1/24"])]),
             _node("k", "frr", [("eth0", ["10.2.0.9/24"])], "host", intent={"gateway": "10.2.0.1"})]
    lab = _lab(nodes, [("pc0", "r0"), ("r1", "k0")])
    _type(lab, "r", (*IOS, "ip dhcp pool LAN", "network 10.1.0.0 255.255.255.0", "default-router 10.1.0.1", "end"))
    s = lab.session_for("pc")
    _type(lab, "pc", blocks["dhcp"][:-1])
    assert s.device.interfaces["eth0"].ips and str(s.device.default_gateway) == "10.1.0.1"  # a lease, until the last line gives it back
    _type(lab, "pc", blocks["dhcp"][-1:])
    for name, block in blocks.items():
        if name != "dhcp":
            _type(lab, "pc", block)
    if os == "linux":
        assert lab.net.tcp_connect("K", "10.1.0.9", 80).state == "ESTABLISHED"  # nginx listens
    assert lab.net.ping("PC", "10.2.0.9", count=2).as_dict()["received"] == 2


def test_powershell_stays_open_until_exit():
    lab = _lab([_node("pc", "forgeos", [("eth0", ["10.1.0.9/24"])], "host", os="windows")], [])
    s = lab.session_for("pc")
    assert "'Get-NetIPAddress' is not recognized" in s.execute("Get-NetIPAddress")  # cmd.exe
    s.execute("powershell")
    assert s.prompt.startswith("PS C:")
    assert "10.1.0.9" in s.execute("Get-NetIPAddress") and "Ethernet adapter" in s.execute("ipconfig")
    assert "is not recognized as the name of a cmdlet" in s.execute("Get-Nothing")
    s.execute("exit")
    assert not s.prompt.startswith("PS")
