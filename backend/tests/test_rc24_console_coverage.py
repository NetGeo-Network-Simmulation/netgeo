"""RC24 console coverage (QA rc23 N-17, N-09, N-04, N-05, N-14, N-28): common commands answer from the live sim.

Every check goes through :class:`CliSession` (the console path the WebSocket and Telnet share), on labs whose BGP / OSPF /
switching state is real, so a table that renders rows only does so because the simulation has them.
"""
from __future__ import annotations

import re

import pytest

from app.models import Interface, Node, Project, Topology
from app.services import netlab
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import DhcpPool, Router
from engine.netstack.switching import Switch


def _bgp_lab(nos1: str = "ios", nos2: str = "frr", if1: str = "GigabitEthernet0/0", if2: str = "eth0"):
    net = Network(seed=1)
    r1 = net.add_device(Router("r1", nos=nos1))
    r2 = net.add_device(Router("r2", nos=nos2))
    net.connect("x", net.add_iface(r1, if1, ["10.0.0.1/30"]), net.add_iface(r2, if2, ["10.0.0.2/30"]))
    OspfProcess(r1, router_id="1.1.1.1", hello_interval=0.5)
    OspfProcess(r2, router_id="2.2.2.2", hello_interval=0.5)
    b1 = BgpProcess(r1, asn=65000, router_id="1.1.1.1", keepalive_interval=1.0)
    b1.add_neighbor("10.0.0.2", 65001)
    b1.advertise_network("192.0.2.0/24")
    b2 = BgpProcess(r2, asn=65001, router_id="2.2.2.2", keepalive_interval=1.0)
    b2.add_neighbor("10.0.0.1", 65000)
    b2.advertise_network("198.51.100.0/24")
    net.start()
    net.run_for(20.0)
    return net, r1, r2


def _priv(s: CliSession) -> CliSession:
    s.execute("enable")
    return s


# ----------------------------- N-17 item 1 / N-09: BGP table -------------------------------------------
def test_ios_show_ip_bgp_lists_local_and_learned_paths():
    net, r1, _ = _bgp_lab()
    s = _priv(CliSession(net, r1))
    out = s.execute("show ip bgp")
    assert out.startswith("BGP table version is 3, local router ID is 1.1.1.1\n")
    assert re.search(r"^ \*>  192\.0\.2\.0/24 +0\.0\.0\.0 +0 +32768 i$", out, re.MULTILINE)
    assert re.search(r"^ \*>  198\.51\.100\.0/24 +10\.0\.0\.2 +0 +0 65001 i$", out, re.MULTILINE)
    assert s.execute("show bgp ipv4 unicast") == out
    adv = s.execute("show ip bgp neighbors 10.0.0.2 advertised-routes")
    assert "192.0.2.0/24" in adv and "198.51.100.0/24" not in adv and adv.endswith("Total number of prefixes 1 \n")
    assert s.execute("show ip bgp neighbors 10.0.0.2 received-routes") == "% Inbound soft reconfiguration not enabled on 10.0.0.2\n"
    assert "BGP state = Established" in s.execute("show ip bgp neighbors 10.0.0.2")
    assert "Paths: (1 available, best #1)" in s.execute("show ip bgp 198.51.100.0")
    route = s.execute("show ip route bgp")
    assert re.search(r"^B +198\.51\.100\.0/24 \[20/\d+\] via 10\.0\.0\.2", route, re.MULTILINE) and "is directly connected" not in route


def test_frr_and_eos_and_junos_and_vrp_bgp_tables():
    net, r1, r2 = _bgp_lab()
    frr = CliSession(net, r2)
    out = frr.execute("show ip bgp")
    assert out.startswith("BGP table version is 3, local router ID is 2.2.2.2, vrf id 0\nDefault local pref 100, local AS 65001\n")
    assert re.search(r"^ \*>  192\.0\.2\.0/24 +10\.0\.0\.1 .* 65000 i$", out, re.MULTILINE) and "Displayed  2 routes and 2 total paths" in out
    assert "192.0.2.0/24" in frr.execute("show ip route bgp") and "C>" not in frr.execute("show ip route bgp")
    r1.nos = "eos"
    assert "Router identifier 1.1.1.1, local AS number 65000" in _priv(CliSession(net, r1)).execute("show ip bgp")
    r1.nos = "junos"
    j = CliSession(net, r1)
    adv = j.execute("show route advertising-protocol bgp 10.0.0.2")
    assert re.search(r"^\* 192\.0\.2\.0/24 +Self +I$", adv, re.MULTILINE)
    rcv = j.execute("show route receive-protocol bgp 10.0.0.2")
    assert re.search(r"^\* 198\.51\.100\.0/24 +10\.0\.0\.2 +65001 I$", rcv, re.MULTILINE)
    r1.nos = "vrp"
    v = CliSession(net, r1)
    assert " BGP Local router ID is 1.1.1.1" in v.execute("display bgp routing-table")
    assert "Total Number of Routes: 2" in v.execute("display bgp routing-table")


def test_bgp_commands_without_bgp_answer_like_the_device():
    net = Network(seed=1)
    r = net.add_device(Router("r", nos="ios"))
    net.start()
    s = _priv(CliSession(net, r))
    assert s.execute("show ip bgp") == "% BGP not active\n"
    assert s.execute("show ip bgp neighbors 1.1.1.1 advertised-routes") == "% BGP not active\n"


def test_clear_ip_bgp_resets_then_reestablishes():
    net, r1, _ = _bgp_lab()
    s = _priv(CliSession(net, r1))
    assert s.execute("clear ip bgp *") == ""
    p = s._proc("bgp")
    assert next(iter(p.peers.values())).state != "established"
    net.run_for(30.0)
    assert next(iter(p.peers.values())).state == "established"
    assert s.execute("clear ip bgp * soft") == ""


# ----------------------------- N-28: prefix-list config reaches the BGP peer -------------------------------
def test_ios_prefix_list_filters_advertisements():
    net, r1, r2 = _bgp_lab()
    s = _priv(CliSession(net, r1))
    s.execute("conf t")
    assert s.execute("ip prefix-list ONLY-DOC seq 5 permit 203.0.113.0/24") == ""
    assert s.execute("ip prefix-list BAD seq 5 permit 10.0.0.0/8 ge 4").startswith("% Invalid prefix range")
    assert s.execute("router bgp 65000") == ""
    assert s.execute("neighbor 10.0.0.2 prefix-list ONLY-DOC out") == ""
    s.execute("end")
    net.run_for(5.0)
    assert "192.0.2.0/24" not in CliSession(net, r2).execute("show ip bgp")       # filtered on the wire
    assert s.execute("show ip prefix-list") == "ip prefix-list ONLY-DOC: 1 entries\n   seq 5 permit 203.0.113.0/24\n"
    s.execute("conf t")
    assert s.execute("ip route 10.9.9.0 255.255.255.0 Null0 name TEST") == ""
    assert s.execute("ip route 10.8.8.0 255.255.255.0 10.0.0.2 tag 7 name VIA-R2") == ""
    s.execute("end")
    run = s.execute("show running-config")
    assert "ip route 10.9.9.0 255.255.255.0 Null0 name TEST" in run and "ip route 10.8.8.0 255.255.255.0 10.0.0.2 tag 7 name VIA-R2" in run
    assert re.search(r"^S +10\.8\.8\.0/24 \[1/0\] via 10\.0\.0\.2$", s.execute("show ip route static"), re.MULTILINE)


# ----------------------------- N-17 items 2-6: L2 tables and OSPF LSDB -------------------------------------
def test_ios_l2_tables_and_ospf_database():
    net, r1, _ = _bgp_lab()
    s = _priv(CliSession(net, r1))
    db = s.execute("show ip ospf database")
    assert "OSPF Router with ID (1.1.1.1) (Process ID 1)" in db and "Router Link States (Area 0)" in db
    assert re.search(r"^2\.2\.2\.2 +2\.2\.2\.2 +1 +0x8000", db, re.MULTILINE)

    snet = Network(seed=1)
    sw = snet.add_device(Switch("SW1", nos="ios"))
    h = snet.add_device(Router("h", nos="ios"))
    a = snet.add_iface(sw, "GigabitEthernet1/0/1")
    t = snet.add_iface(sw, "GigabitEthernet1/0/2")
    t.vlan_mode, t.trunk_vlans = "trunk", {10, 20}
    snet.connect("l", a, snet.add_iface(h, "GigabitEthernet0/0", ["192.168.1.1/24"]))
    snet.connect("t", t, snet.add_iface(snet.add_device(Switch("SW2", nos="ios")), "GigabitEthernet1/0/1"))
    snet.start()
    snet.run_for(5.0)
    c = _priv(CliSession(snet, sw))
    st = c.execute("show interfaces status")
    assert re.search(r"^Gi1/0/1 +connected +1 +a-full +a-1000 ", st, re.MULTILINE) and re.search(r"^Gi1/0/2 +connected +trunk ", st, re.MULTILINE)
    tr = c.execute("show interfaces trunk")
    assert re.search(r"^Gi1/0/2 +on +802\.1q +trunking +1$", tr, re.MULTILINE) and re.search(r"^Gi1/0/2 +10,20$", tr, re.MULTILINE)
    sp = c.execute("show interfaces Gi1/0/2 switchport")
    assert "Administrative Mode: trunk" in sp and "Trunking VLANs Enabled: 10,20" in sp
    assert "Spanning tree instance(s) for vlan 99 does not exist." in c.execute("show spanning-tree vlan 99")
    assert c.execute("show spanning-tree summary").startswith("Switch is in rapid-pvst mode\n")
    assert c.execute("show lldp neighbors") == "% LLDP is not enabled\n"     # IOS-XE default
    assert c.execute("show vrrp") == ""                                       # nothing configured: empty, no fake row
    assert c.execute("show ntp status") == "%NTP is not enabled.\n"


def test_eos_and_nxos_switch_tables():
    net = Network(seed=1)
    sw = net.add_device(Switch("leaf1", nos="eos"))
    net.connect("l", net.add_iface(sw, "Ethernet1"), net.add_iface(net.add_device(Switch("leaf2", nos="eos")), "Ethernet1"))
    net.start()
    net.run_for(5.0)
    s = _priv(CliSession(net, sw))
    assert s.execute("show mac address-table").startswith("          Mac Address Table")
    assert s.execute("show spanning-tree").startswith("MST0\n  Spanning tree enabled protocol mstp")
    assert "Number of channels in use: 0" in s.execute("show port-channel summary")
    assert "state               :          Disabled" in s.execute("show mlag")
    assert re.search(r"^leaf2 +Et1 ", s.execute("show lldp neighbors"), re.MULTILINE) or "leaf2" in s.execute("show lldp neighbors")
    s.execute("configure")
    assert s.execute("spanning-tree mode mstp") == ""
    sw.nos = "nxos"
    n = CliSession(net, sw)
    assert "Invalid command" in n.execute("show ip bgp")                 # feature bgp off: not in the parse tree
    n.execute("configure terminal")
    n.execute("feature bgp")
    n.execute("end")
    assert n.execute("show ip bgp") == ""                                # feature on, no router bgp: nothing to list


# ----------------------------- N-04: Junos ? as an input line and exact -------------------------------------
def test_junos_question_line_and_route_exact():
    net, r1, _ = _bgp_lab()
    r1.nos = "junos"
    s = CliSession(net, r1)
    help_ = s.execute("show route ?")
    assert help_.startswith("Possible completions:") and "advertising-protocol" in help_ and "syntax error" not in help_
    ex = s.execute("show route 10.0.0.0/30 exact")
    assert ex.startswith("inet.0: 1 destinations") and "10.0.0.0/30" in ex
    assert s.execute("show route 10.0.0.0/8 exact").startswith("inet.0: 0 destinations")
    assert s.execute("show system uptime").startswith("Current time: ")
    assert "OSPF database, Area 0.0.0.0" in s.execute("show ospf database")


# ----------------------------- N-14 / item 10: DHCP pools and RouterOS menus -------------------------------
def test_dhcp_pool_views_and_routeros_menus():
    net = Network(seed=1)
    r = net.add_device(Router("gw", nos="routeros"))
    net.add_iface(r, "ether1", ["192.168.88.1/24"])
    pool = DhcpPool(network=__import__("ipaddress").IPv4Network("192.168.88.0/24"), gateway=__import__("ipaddress").IPv4Address("192.168.88.1"))
    pool.allocate("02:00:00:00:00:01")
    r.dhcp_pools.append(pool)
    net.start()
    s = CliSession(net, r)
    lease = s.execute("/ip dhcp-server lease print")
    assert re.search(r"^0 D 192\.168\.88\.10 +02:00:00:00:00:01 +dhcp1 +bound$", lease, re.MULTILINE)
    refused = s.execute("/ip firewall mangle add chain=prerouting action=mark-routing new-routing-mark=x")
    assert refused.startswith("failure: /ip firewall mangle is not simulated in NetGeo")       # never a rule with no effect
    assert s.execute("/ip firewall mangle print") == "" and "firewall mangle" not in s.execute("/export")
    assert s.execute("/ip firewall filter add chain=input action=accept protocol=icmp") == ""  # enforced since RC24 (acl path)
    assert "firewall filter" in s.execute("/export")
    assert s.execute("/ip dns set servers=8.8.8.8") == ""
    assert "servers: 8.8.8.8" in s.execute("/ip dns print")
    assert "routeros" in s.execute("/system package print")
    assert "SEQ HOST" in s.execute("/tool ping 192.168.88.1 count=1")
    assert "bad command name" in s.execute("/ip frobnicate print")
    r.nos = "ios"
    i = _priv(CliSession(net, r))
    dp = i.execute("show ip dhcp pool")
    assert " Leased addresses               : 1" in dp and "192.168.88.10" in dp


# ----------------------------- N-05: FortiOS / PAN-OS / VyOS first lab --------------------------------------
def _fw_nodes():
    return [
        Node(id="fg", project_id="p", name="FG1", kind="firewall", nos="forgeos", device_type_id="firewalls:fortinet-fortigate-120g-utm",
             interfaces=[Interface(id="fg0", node_id="fg", name="port1"), Interface(id="fg1", node_id="fg", name="port2")]),
        Node(id="pa", project_id="p", name="PA1", kind="firewall", nos="forgeos", device_type_id="firewalls:paloalto-pa560-ngfw",
             interfaces=[Interface(id="pa0", node_id="pa", name="ethernet1/1")]),
        Node(id="vy", project_id="p", name="VY1", kind="router", nos="vyos",
             interfaces=[Interface(id="vy0", node_id="vy", name="eth0"), Interface(id="vy1", node_id="vy", name="eth1")]),
    ]


def _fw_topo(*changed):
    from app.models.schemas import Link
    new = {n.id: n for n in changed}
    nodes = [new.get(n.id, n) for n in _fw_nodes()]
    links = [Link(id="a", project_id="p", a_iface="fg0", b_iface="vy0"), Link(id="b", project_id="p", a_iface="pa0", b_iface="vy1")]
    return netlab.LabManager().get(Topology(project=Project(id="p", name="fw"), nodes=nodes, links=links))


def test_fortios_panos_vyos_first_lab_pings_end_to_end():
    lab = _fw_topo()
    fg, pa, vy = (lab.session_for(n) for n in ("fg", "pa", "vy"))
    assert fg.prompt == "FG1 # " and pa.prompt == "admin@PA1> " and vy.prompt == "vyos@VY1:~$ "
    for line in ("config system interface", "edit port1", "set ip 10.1.0.1 255.255.255.0", "set allowaccess ping", "next", "end",
                 "config router static", "edit 1", "set gateway 10.1.0.2", "set device port1", "next", "end"):
        assert fg.execute(line) == "", line
    assert "set ip 10.1.0.1 255.255.255.0" in fg.execute("show system interface port1")
    assert re.search(r"^S\* +0\.0\.0\.0/0 \[10/0\] via 10\.1\.0\.2, port1$", fg.execute("get router info routing-table all"), re.MULTILINE)
    assert fg.execute("get system status").startswith("Version: FortiGate-")
    assert fg.execute("get frobnicate") == "command parse error before 'frobnicate'\nCommand fail. Return code -61\n"
    assert pa.execute("configure") == "Entering configuration mode\n[edit]\n" and pa.prompt == "admin@PA1# "
    for line in ("set deviceconfig system hostname EDGE", "set network interface ethernet ethernet1/1 layer3 ip 10.2.0.1/24",
                 "set network virtual-router default interface ethernet1/1"):
        assert pa.execute(line) == "", line
    assert pa.execute("commit").endswith("Configuration committed successfully\n")
    assert pa.execute("exit") == "Exiting configuration mode\n" and pa.prompt == "admin@EDGE> "
    assert "hostname: EDGE" in pa.execute("show system info") and "Unknown command" in pa.execute("frobnicate")
    assert vy.execute("configure") == "[edit]\n" and vy.prompt == "vyos@VY1# "
    for line in ("set interfaces ethernet eth0 address 10.1.0.2/24", "set interfaces ethernet eth1 address 10.2.0.2/24"):
        assert vy.execute(line) == ""
    assert "Set failed" in vy.execute("set frobnicate x y")
    assert vy.execute("commit") == "" and vy.execute("save").endswith("Done\n")
    assert vy.execute("exit") == "exit\n"
    assert re.search(r"^eth0 +10\.1\.0\.2/24 +u/u", vy.execute("show interfaces"), re.MULTILINE)
    assert "0% packet loss" in fg.execute("execute ping 10.1.0.2")
    assert "0% packet loss" in pa.execute("ping host 10.2.0.2")
    assert "0% packet loss" in vy.execute("ping 10.1.0.1 count 2")


def test_fortios_end_saves_the_entry_and_loopbacks_come_and_go():
    from app.services.cliwriteback import node_patch

    lab = _fw_topo()
    fg, vy = lab.session_for("fg"), lab.session_for("vy")

    def run(*lines):
        return "".join(fg.execute(ln) for ln in lines)

    assert run("config system interface", "edit port1", "set ip 10.1.0.1 255.255.255.0", "end") == ""  # no `next`
    assert run("config system interface", 'edit "lo1"', "set type loopback", "set ip 10.9.9.9 255.255.255.255", "next", "end") == ""
    for line in ("configure", "set interfaces ethernet eth0 address 10.1.0.2/24",
                 "set protocols static route 10.9.9.9/32 next-hop 10.1.0.1", "commit", "exit"):
        vy.execute(line)
    assert "0% packet loss" in vy.execute("ping 10.9.9.9 count 2")
    shown = fg.execute("show system interface lo1")
    assert "set type loopback" in shown and "set ip 10.9.9.9 255.255.255.255" in shown

    assert run("config system interface", "edit port2", "set status down", "end") == ""  # a port without an address too
    assert not fg.device.interfaces["port2"].enabled and "set status down" in fg.execute("show system interface port2")
    node = next(n for n in _fw_nodes() if n.id == "fg")
    patch = node_patch(node, fg.device, fg)
    again = _fw_topo(node.model_copy(update=patch)).session_for("fg")
    assert str(again.device.interfaces["lo1"].ips[0]) == "10.9.9.9/32" and not again.device.interfaces["port2"].enabled
    # the port switched on in the UI stays on although the stored console text says down
    ports = [i.model_copy(update={"admin_enabled": True}) for i in patch["interfaces"]]
    assert _fw_topo(node.model_copy(update={**patch, "interfaces": ports})).session_for("fg").device.interfaces["port2"].enabled

    assert run("config system interface", "edit port2", "set status up", "end") == "" and fg.device.interfaces["port2"].enabled
    assert "does not exist" in run("config system interface", "edit prot1", "set ip 1.1.1.1/32", "end")
    assert "only a loopback" in run("config system interface", "delete port1") and "port1" in fg.device.interfaces
    assert run("delete lo1", "end") == "" and "lo1" not in fg.device.interfaces
    assert "10.9.9.9" not in fg.execute("get router info routing-table all")


PA_BASE = ("set network interface ethernet ethernet1/1 layer3 ip 10.2.0.1/24", "set network interface loopback units loopback.1 ip 10.8.8.8/32",
           "set network virtual-router default routing-table ip static-route r1 destination 0.0.0.0/0",
           "set network virtual-router default routing-table ip static-route r1 nexthop ip-address 10.2.0.2")
VY_BASE = ("set interfaces ethernet eth0 address 10.2.0.1/24", "set interfaces dummy dum0 address 10.8.8.8/32",
           "set protocols static route 0.0.0.0/0 next-hop 10.2.0.2")


@pytest.mark.parametrize("nid,port,lo,base,down,undo", [
    ("pa", "ethernet1/1", "loopback.1", PA_BASE, "network interface ethernet ethernet1/1 link-state down",
     ("network interface ethernet ethernet1/1 layer3 ip", "network interface loopback units loopback.1",
      "network virtual-router default routing-table ip static-route r1")),
    ("vy", "eth0", "dum0", VY_BASE, "interfaces ethernet eth0 disable",
     ("interfaces ethernet eth0 address", "interfaces dummy dum0", "protocols static route 0.0.0.0/0")),
])
def test_a_commit_takes_deletes_and_shutdowns_into_the_sim(nid, port, lo, base, down, undo):
    from app.services.cliwriteback import node_patch

    s = _fw_topo().session_for(nid)
    dev = s.device

    def commit(*lines):
        return [s.execute(ln) for ln in (*lines, "commit")][-1]

    def statics(d):
        return [(str(r.prefix), str(r.next_hop)) for r in d.routes if r.source == "static"]

    s.execute("configure")
    assert "fail" not in commit(*base, f"set {down}")
    assert not dev.interfaces[port].enabled and lo in dev.interfaces and statics(dev) == [("0.0.0.0/0", "10.2.0.2")]
    node = next(n for n in _fw_nodes() if n.id == nid)
    patch = node_patch(node, dev, s)
    assert not _fw_topo(node.model_copy(update=patch)).session_for(nid).device.interfaces[port].enabled
    on = [i.model_copy(update={"admin_enabled": True}) for i in patch["interfaces"]]  # switched on in the UI afterwards
    ui = _fw_topo(node.model_copy(update={**patch, "interfaces": on})).session_for(nid)
    assert ui.device.interfaces[port].enabled and statics(ui.device) == [("0.0.0.0/0", "10.2.0.2")]

    commit(f"delete {down}", *(f"delete {u}" for u in undo))
    assert dev.interfaces[port].enabled and dev.interfaces[port].ips == [] and lo not in dev.interfaces and dev.routes == []
    ghost = base[0].replace(port, port[:-1] + "99")
    assert "does not exist" in commit(ghost) and "99" in s.execute("show")  # refused, still in the candidate


def test_fortios_unset_and_abort_and_vyos_ipv6():
    lab = _fw_topo()
    fg, vy = lab.session_for("fg"), lab.session_for("vy")
    for ln in ("config system interface", "edit port1", "set ip 10.1.0.1/24", "next", "edit port1", "unset ip", "end"):
        assert fg.execute(ln) == "", ln
    assert fg.device.interfaces["port1"].ips == [] and "set ip" not in fg.execute("show system interface port1")
    for ln in ("config router static", "edit 5", "set gateway 10.1.0.2", "abort"):
        assert fg.execute(ln) == "", ln
    assert "edit 5" not in fg.execute("show router static")
    for ln in ("configure", "set interfaces ethernet eth0 address 10.1.0.2/24", "set interfaces ethernet eth0 address 2001:db8::1/64", "commit"):
        vy.execute(ln)
    eth0 = vy.device.interfaces["eth0"]
    assert [str(i) for i in eth0.ips6] == ["2001:db8::1/64"] and "2001:db8::1/64" in vy.execute("run show interfaces")
    vy.execute("delete interfaces ethernet eth0 address 2001:db8::1/64")
    vy.execute("commit")
    assert eth0.ips6 == [] and [str(i) for i in eth0.ips] == ["10.1.0.2/24"]


def test_deleting_a_route_of_the_stored_topology_removes_it():
    routed = [n.model_copy(update={"intent": {"static_routes": [{"prefix": "10.50.0.0/16", "next_hop": "10.2.0.2"}]}}) for n in _fw_nodes()]
    lab = _fw_topo(*routed)
    for nid, lines in (("fg", ("config router static", "delete 1", "end")),
                       ("pa", ("configure", "delete network virtual-router default routing-table ip static-route route1", "commit")),
                       ("vy", ("configure", "delete protocols static route 10.50.0.0/16", "commit"))):
        s = lab.session_for(nid)
        assert any(str(r.prefix) == "10.50.0.0/16" for r in s.device.routes), nid
        for ln in lines:
            s.execute(ln)
        assert not any(str(r.prefix) == "10.50.0.0/16" for r in s.device.routes), nid


@pytest.mark.parametrize("nos,banner", [("fortios", "Fortinet FortiOS dialect"), ("panos", "Palo Alto PAN-OS dialect"), ("vyos", "VyOS dialect")])
def test_banners_name_the_native_cli(nos, banner):
    from engine.netstack.cli.dialects import dialect_banner

    assert dialect_banner(nos) == banner
