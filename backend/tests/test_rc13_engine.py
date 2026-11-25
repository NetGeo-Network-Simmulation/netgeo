"""RC13 fix-round regressions for protocol IDs, RouterOS rows, and CLI output."""
from __future__ import annotations

import re

import pytest

from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.protocols.bgp import BgpProcess
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.routing import Router


@pytest.mark.parametrize("nos", ["frr", "ios", "junos", "routeros"])
def test_rc13_ea_ospf_uses_shared_automatic_router_id_rule(nos):
    net = Network(seed=13)
    r1 = net.add_device(Router("R1", nos=nos))
    r2 = net.add_device(Router("R2", nos=nos))
    net.connect(
        "up",
        net.add_iface(r1, "eth0", ["9.9.9.9/30"]),
        net.add_iface(r2, "eth0", ["9.9.9.10/30"]),
    )
    net.add_iface(r1, "eth1", ["10.10.10.1/30"])  # addressed but not operational
    net.add_iface(r1, "lo0", ["6.6.6.6/32"])
    net.add_iface(r1, "lo1", ["7.7.7.7/32"])
    proc = OspfProcess(r1, hello_interval=1.0)
    net.start()
    assert proc.router_id == "7.7.7.7"

    net2 = Network(seed=14)
    left = net2.add_device(Router("L", nos=nos))
    right = net2.add_device(Router("R", nos=nos))
    net2.connect(
        "up",
        net2.add_iface(left, "eth0", ["9.9.9.1/30"]),
        net2.add_iface(right, "eth0", ["9.9.9.2/30"]),
    )
    net2.add_iface(left, "eth1", ["10.10.10.1/30"])  # higher, but down
    fallback = OspfProcess(left, hello_interval=1.0)
    net2.start()
    assert fallback.router_id == "9.9.9.1"


def test_rc13_ec_routeros_ospf_instance_shows_version_and_effective_id():
    net = Network(seed=15)
    ros = net.add_device(Router("ROS", nos="routeros"))
    peer = net.add_device(Router("P", nos="ios"))
    net.connect(
        "core",
        net.add_iface(ros, "ether1", ["10.0.13.1/30"]),
        net.add_iface(peer, "eth0", ["10.0.13.2/30"]),
    )
    net.add_iface(ros, "lo0", ["1.1.1.1/32"])
    net.start()
    cli = CliSession(net, ros)
    assert cli.execute("/routing ospf instance add name=default") == ""
    assert cli.execute("/routing ospf area add name=backbone area-id=0.0.0.0 instance=default") == ""
    assert cli.execute(
        "/routing ospf interface-template add area=backbone "
        "networks=10.0.13.0/30,1.1.1.1/32"
    ) == ""

    out = cli.execute("/routing ospf instance print")
    assert "VERSION" in out and "ROUTER-ID" in out
    row = next(line for line in out.splitlines() if "default" in line and "Columns:" not in line)
    assert row.split()[-2:] == ["2", "1.1.1.1"]


def test_rc13_x01_routeros_default_bgp_template_is_builtin_and_exported_with_set():
    net = Network(seed=16)
    ros = net.add_device(Router("ROS", nos="routeros"))
    net.add_iface(ros, "ether1", [])
    net.start()
    cli = CliSession(net, ros)

    listed = cli.execute("/routing bgp template print")
    assert "NAME" in listed and re.search(r"^\s*0\s+\S*default", listed, re.MULTILINE)
    assert cli.execute("/routing bgp template set default as=65001") == ""
    listed = cli.execute("/routing bgp template print")
    assert re.search(r"^\s*0\s+\S*default\s+65001", listed, re.MULTILINE)
    exported = cli.execute("/export")
    assert "/routing bgp template set default as=65001" in exported
    assert "/routing bgp template add name=default" not in exported


def test_rc13_x02_junos_ospf_overview_and_interface_are_operational():
    net = Network(seed=17)
    r1 = net.add_device(Router("R1", nos="junos"))
    r2 = net.add_device(Router("R2", nos="junos"))
    net.connect(
        "core",
        net.add_iface(r1, "ge-0/0/0", ["10.0.0.1/30"]),
        net.add_iface(r2, "ge-0/0/0", ["10.0.0.2/30"]),
    )
    OspfProcess(r1, router_id="1.1.1.1", hello_interval=1.0)
    OspfProcess(r2, router_id="2.2.2.2", hello_interval=1.0)
    net.run_for(5.0)
    cli = CliSession(net, r1)

    overview = cli.execute("show ospf overview")
    assert "Instance: master" in overview
    assert "Router ID: 1.1.1.1" in overview
    assert "Area: 0.0.0.0" in overview
    interfaces = cli.execute("show ospf interface")
    assert interfaces.splitlines()[0].split()[:5] == ["Interface", "State", "Area", "DR", "ID"]
    row = next(line for line in interfaces.splitlines() if line.startswith("ge-0/0/0.0"))
    assert row.split()[1:4] == ["PointToPoint", "0.0.0.0", "0.0.0.0"]
    assert row.split()[-1] == "1"


def test_rc13_x02_frr_bgp_neighbor_detail_uses_live_session():
    net = Network(seed=18)
    r1 = net.add_device(Router("R1", nos="frr"))
    r2 = net.add_device(Router("R2", nos="frr"))
    net.connect(
        "core",
        net.add_iface(r1, "eth0", ["10.0.0.1/30"]),
        net.add_iface(r2, "eth0", ["10.0.0.2/30"]),
    )
    left = BgpProcess(r1, asn=65000, router_id="1.1.1.1", keepalive_interval=1.0)
    left.add_neighbor("10.0.0.2", 65001)
    right = BgpProcess(r2, asn=65001, router_id="2.2.2.2", keepalive_interval=1.0)
    right.add_neighbor("10.0.0.1", 65000)
    right.advertise_network("198.51.100.0/24")
    net.run_for(10.0)

    out = CliSession(net, r1).execute("show ip bgp neighbors 10.0.0.2")
    assert "BGP neighbor is 10.0.0.2, remote AS 65001, local AS 65000, external link" in out
    assert "BGP state = Established" in out
    assert "remote router ID 2.2.2.2" in out
    assert "1 accepted prefixes" in out


def test_rc13_x02_junos_ping_uses_reply_ttl_and_simulated_rtt():
    net = Network(seed=19)
    r1 = net.add_device(Router("R1", nos="junos"))
    r2 = net.add_device(Router("R2", nos="junos"))
    r3 = net.add_device(Router("R3", nos="junos"))
    net.connect(
        "one",
        net.add_iface(r1, "ge-0/0/0", ["10.0.12.1/30"]),
        net.add_iface(r2, "ge-0/0/0", ["10.0.12.2/30"]),
        delay=0.002,
    )
    net.connect(
        "two",
        net.add_iface(r2, "ge-0/0/1", ["10.0.23.2/30"]),
        net.add_iface(r3, "ge-0/0/0", ["10.0.23.3/30"]),
        delay=0.002,
    )
    r1.add_static_route("10.0.23.0/30", "10.0.12.2")
    r3.add_static_route("10.0.12.0/30", "10.0.23.2")

    out = CliSession(net, r1).execute("ping 10.0.23.3 count 1")
    reply = next(line for line in out.splitlines() if line.startswith("64 bytes from"))
    ttl = int(re.search(r"ttl=(\d+)", reply).group(1))
    ms = float(re.search(r"time=([\d.]+) ms", reply).group(1))
    assert ttl == 63
    assert ms > 0.003
