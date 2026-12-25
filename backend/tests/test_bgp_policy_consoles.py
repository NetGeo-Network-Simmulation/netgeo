"""BGP policies typed on the Junos, VRP, NX-OS and EOS consoles steer the route like on IOS, and survive Stop/Play."""
import pytest

from tests.test_console_l2_redundancy import _IOS, _again, _lab, _n, _say

LP, DENY = "local-pref", "deny"
CASES = {
    "junos": (("ge-0/0/0", "ge-0/0/1", "ge-0/0/2"),
              ("configure", "set routing-options autonomous-system 65001", "set routing-options router-id 1.1.1.1",
               "set protocols bgp group B type external", "set protocols bgp group B neighbor 10.0.12.2 peer-as 65002",
               "set protocols bgp group C type external", "set protocols bgp group C neighbor 10.0.13.2 peer-as 65003", "commit", "exit"),
              {LP: ("configure", "set policy-options policy-statement IN term a from route-filter 9.9.9.0/24 orlonger",
                    "set policy-options policy-statement IN term a then local-preference 200", "set policy-options policy-statement IN term a then accept",
                    "set protocols bgp group C import IN", "commit", "exit"),
               DENY: ("configure", "delete policy-options policy-statement IN term a then",
                      "set policy-options policy-statement IN term a then reject", "commit", "exit"),
               "off": ("configure", "delete protocols bgp group C import", "commit", "exit")}),
    "vrp": (("GigabitEthernet0/0/1", "GigabitEthernet0/0/2", "GigabitEthernet0/0/3"),
            ("system-view", "bgp 65001", "router-id 1.1.1.1", "peer 10.0.12.2 as-number 65002", "peer 10.0.13.2 as-number 65003", "return"),
            {LP: ("system-view", "ip ip-prefix NINE index 10 permit 9.9.9.0 24 greater-equal 24 less-equal 32", "route-policy IN permit node 10",
                  "if-match ip-prefix NINE", "apply local-preference 200", "quit", "route-policy IN permit node 20", "quit",
                  "bgp 65001", "peer 10.0.13.2 route-policy IN import", "return"),
             DENY: ("system-view", "undo route-policy IN permit node 10", "route-policy IN deny node 10", "if-match ip-prefix NINE", "return"),
             "off": ("system-view", "bgp 65001", "undo peer 10.0.13.2 route-policy IN import", "return")}),
    "nxos": (("Ethernet1/1", "Ethernet1/2", "Ethernet1/3"),
             ("configure terminal", "feature bgp", "router bgp 65001", "router-id 1.1.1.1", "neighbor 10.0.12.2", "remote-as 65002",
              "address-family ipv4 unicast", "exit", "exit", "neighbor 10.0.13.2", "remote-as 65003", "address-family ipv4 unicast", "end"),
             {LP: ("configure terminal", "ip prefix-list NINE seq 5 permit 9.9.9.0/24 le 32", "route-map IN permit 10",
                   "match ip address prefix-list NINE", "set local-preference 200", "exit", "router bgp 65001", "neighbor 10.0.13.2",
                   "address-family ipv4 unicast", "route-map IN in", "end", "clear ip bgp * soft in")}),
    "eos": (("Ethernet1", "Ethernet2", "Ethernet3"),
            (*_IOS, "router bgp 65001", "router-id 1.1.1.1", "neighbor 10.0.12.2 remote-as 65002", "neighbor 10.0.13.2 remote-as 65003", "end"),
            {LP: (*_IOS, "ip prefix-list NINE seq 5 permit 9.9.9.0/24 le 32", "route-map IN permit 10", "match ip address prefix-list NINE",
                  "set local-preference 200", "exit", "router bgp 65001", "neighbor 10.0.13.2 route-map IN in", "end", "clear ip bgp * soft in")}),
}


def _net(nos):
    ports = CASES[nos][0]
    nodes = [_n("x", nos, list(zip(ports, (["10.0.12.1/24"], ["10.0.13.1/24"], ["10.0.99.1/24"]))))]
    for k, nid in enumerate("bc"):
        nodes.append(_n(nid, "ios", [("GigabitEthernet0/0", [f"10.0.1{k + 2}.2/24"]), ("GigabitEthernet0/1", ["9.9.9.1/24"])]))
    links = [("x0", "b0"), ("x1", "c0")]
    lab = _lab(nodes, links)
    for k, (nid, asn) in enumerate((("b", 65002), ("c", 65003))):
        _, s = _say(lab, nid, (*_IOS, "interface Loopback9", "ip address 9.9.9.9 255.255.255.255", "exit", f"router bgp {asn}",
                                  f"bgp router-id {k + 2}.{k + 2}.{k + 2}.{k + 2}", f"neighbor 10.0.1{k + 2}.1 remote-as 65001",
                                  "network 9.9.9.9 mask 255.255.255.255", "end"))
        _patch(nodes, nid, s)
    return nodes, links


def _patch(nodes, nid, s):
    from app.services.cliwriteback import node_patch
    nodes[:] = [n.model_copy(update=node_patch(n, s.device, s) or {}) if n.id == nid else n for n in nodes]


def _hop(lab, dev, secs=40):
    lab.net.run_for(secs)
    r = next((r for r in dev.routes if str(r.prefix) == "9.9.9.9/32"), None)
    return r and str(r.next_hop)


@pytest.mark.parametrize("nos", CASES)
def test_an_import_policy_moves_the_best_path(nos):
    _ports, base, acts = CASES[nos]
    nodes, links = _net(nos)
    lab = _lab(nodes, links)
    said, s = _say(lab, "x", base)
    assert _hop(lab, s.device) == "10.0.12.2", said     # a tie: the lower router-id wins
    said, s = _say(lab, "x", acts[LP])
    assert _hop(lab, s.device, 10) == "10.0.13.2", said
    lab = _again(nodes, links, "x", s)
    s = lab.session_for("x")
    assert _hop(lab, s.device) == "10.0.13.2"
    if DENY in acts:
        said, s = _say(lab, "x", acts[DENY])
        assert _hop(lab, s.device, 10) == "10.0.12.2", said
        peer = next(q for q in next(p for p in s.device.processes if p.proto == "bgp").peers.values() if str(q.ip) == "10.0.13.2")
        assert not peer.rib_in
        said, s = _say(lab, "x", acts["off"])
        lab.net.run_for(10)
        assert peer.route_map_in is None and peer.rib_in, said


OUT = {
    "junos": ("configure", "set policy-options policy-statement OUT term d from protocol direct", "set policy-options policy-statement OUT term d from route-filter 10.0.99.0/24 exact",
              "set policy-options policy-statement OUT term d then metric 77", "set policy-options policy-statement OUT term d then as-path-prepend \"65001 65001\"",
              "set policy-options policy-statement OUT term d then accept", "set protocols bgp group B export OUT", "commit", "exit"),
    "vrp": ("system-view", "route-policy OUT permit node 10", "apply cost 77", "apply as-path 65001 65001 additive", "quit", "bgp 65001",
            "network 10.0.99.0 255.255.255.0", "peer 10.0.12.2 route-policy OUT export", "return"),
}


@pytest.mark.parametrize("nos", OUT)
def test_an_export_policy_sets_med_and_prepends(nos):
    nodes, links = _net(nos)
    nodes.append(_n("h", "frr", [("eth0", ["10.0.99.2/24"])], "host"))
    links.append(("x2", "h0"))
    lab = _lab(nodes, links)
    _say(lab, "x", CASES[nos][1])
    said, s = _say(lab, "x", OUT[nos])
    lab.net.run_for(40)
    peer = next(iter(next(p for p in lab.session_for("b").device.processes if p.proto == "bgp").peers.values()))
    got = {str(k): (a.med, list(a.as_path)) for k, a in peer.rib_in.items()}
    assert got.get("10.0.99.0/24") == (77, [65001, 65001, 65001]), (got, said, s.runcfg.lines)


def test_junos_tags_a_route_and_matches_the_tag():
    nodes, links = _net("junos")
    lab = _lab(nodes, links)
    _say(lab, "x", CASES["junos"][1])
    said, s = _say(lab, "x", ("configure", "set policy-options community RED members 65001:100", "set policy-options policy-statement IN term a then community add RED",
                              "set policy-options policy-statement IN term a then accept", "set protocols bgp group C import IN", "commit", "exit"))
    peer = next(q for q in next(p for p in s.device.processes if p.proto == "bgp").peers.values() if str(q.ip) == "10.0.13.2")
    lab.net.run_for(40)
    assert [a.communities for a in peer.rib_in.values()] == [("65001:100",)], said
    lab.session_for("c").execute("enable\nconfigure terminal")
    for ln in ("route-map T permit 10", "set community 65001:100", "exit", "router bgp 65003", "neighbor 10.0.13.1 send-community",
               "neighbor 10.0.13.1 route-map T out", "end"):
        lab.session_for("c").execute(ln)
    said, s = _say(lab, "x", ("configure", "delete policy-options policy-statement IN", "set policy-options policy-statement IN term a from community RED",
                              "set policy-options policy-statement IN term a then reject", "commit", "exit"))
    lab.net.run_for(10)
    assert not peer.rib_in, said


def test_a_condition_the_sim_lacks_matches_nothing():
    nodes, links = _net("eos")
    lab = _lab(nodes, links)
    _say(lab, "x", CASES["eos"][1])
    lines = [ln.replace("match ip address prefix-list NINE", "match metric 5") for ln in CASES["eos"][2][LP]]
    said, s = _say(lab, "x", lines)
    assert any("NetGeo" in x for x in said), said
    lab.net.run_for(10)
    peer = next(q for q in next(p for p in s.device.processes if p.proto == "bgp").peers.values() if str(q.ip) == "10.0.13.2")
    assert not peer.rib_in   # the only entry never matches, so the implicit deny applies
