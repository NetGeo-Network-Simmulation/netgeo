"""RC22 F-06: `default-information originate` typed at the IOS console reaches the neighbour as an O*E2 0.0.0.0/0."""
from __future__ import annotations

from app.models import Interface, Link, Node, Project, Topology
from app.services.netlab import build_network
from engine.netstack.cli import CliSession


def _lab():
    def node(i, name, ip):
        return Node(id=f"n{i}", project_id="p", name=name, kind="router", nos="ios",
                    interfaces=[Interface(id=f"n{i}-e", node_id=f"n{i}", name="Gi0/0", ip=[ip])])
    nodes = [node(0, "edge", "10.0.0.1/30"), node(1, "core", "10.0.0.2/30")]
    topo = Topology(project=Project(id="p", name="p"), nodes=nodes, links=[Link(id="l", project_id="p", a_iface="n0-e", b_iface="n1-e")])
    return build_network(topo)


def _cfg(net, name, *lines):
    s = CliSession(net, net.find_device(name))
    for line in ("enable", "conf t", "router ospf 1", "network 10.0.0.0 0.0.0.3 area 0", *lines, "end"):
        assert not s.execute(line).startswith("%"), line
    return s


def test_default_information_originate_gives_neighbour_a_default_route():
    net = _lab()
    edge = _cfg(net, "edge", "default-information originate")
    core = _cfg(net, "core")
    net.start()
    net.run_for(60)
    core_dev = net.find_device("core")
    assert not any(r.prefix.prefixlen == 0 for r in core_dev.routes)  # nothing to originate without a default route
    for line in ("conf t", "ip route 0.0.0.0 0.0.0.0 10.0.0.9", "end"):
        edge.execute(line)
    net.run_for(80)
    defaults = [r for r in core_dev.routes if r.prefix.prefixlen == 0]
    assert defaults and defaults[0].source == "ospf", defaults
    assert "O*E2" in core.execute("show ip route")
