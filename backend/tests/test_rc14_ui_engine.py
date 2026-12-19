from __future__ import annotations

import pytest

from app.exceptions.base import Conflict, ValidationError
from app.models import Node, Rack
from app.store.memory import MemoryRepository
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.dialects import dialect_banner, for_nos
from engine.netstack.device import Host
from engine.netstack.routing import Router


def _session(nos: str) -> CliSession:
    net = Network(seed=1)
    router = net.add_device(Router("r1", nos=nos))
    host = net.add_device(Host("h1"))
    net.connect(
        "lan",
        net.add_iface(router, "eth0", ["10.0.0.1/24"]),
        net.add_iface(host, "eth0", ["10.0.0.2/24"]),
        delay=0.02,
    )
    net.start()
    return CliSession(net, router)


def test_vendor_nos_aliases_and_console_fallbacks_are_explicit():
    assert for_nos("sr-os").name == "sros"
    assert for_nos("cisco-nx-os").name == "nxos"
    assert for_nos("cisco-ios-xe").name == "iosxe"
    assert dialect_banner("fortios") == "Fortinet FortiOS dialect"   # RC24 N-05: own first-lab CLI
    assert dialect_banner("panos") == "Palo Alto PAN-OS dialect"
    assert dialect_banner("forgeos") == "NetGeo OS dialect"   # QA 18 Dec P3-7: the default OS is not "unavailable"
    assert "FRRouting" in dialect_banner("frr")
    assert _session("frr").execute("show version").startswith("FRRouting 10.0.1")


def test_every_dialect_ping_reports_link_delay_both_ways():
    commands = {
        "frr": "ping 10.0.0.2 1",
        "ios": "ping 10.0.0.2 repeat 1",
        "iosxr": "ping ipv4 10.0.0.2 repeat 1",
        "nxos": "ping 10.0.0.2 count 1",
        "eos": "ping 10.0.0.2 repeat 1",
        "junos": "ping 10.0.0.2 count 1",
        "routeros": "/ping 10.0.0.2 count=1",
        "vrp": "ping -c 1 10.0.0.2",
        "sros": "ping 10.0.0.2 count 1",
        "srl": "ping 10.0.0.2 network-instance default -c 1",
    }
    for nos, command in commands.items():
        output = _session(nos).execute(command)
        assert "80" in output, (nos, output)


async def test_user_facing_rack_errors_are_english():
    repo = MemoryRepository(state_path="")
    project = await repo.create_project("p")
    rack = await repo.add_rack(Rack(id="r", project_id=project.id, name="R1", ru_height=10))
    a = await repo.add_node(Node(id="a", project_id=project.id, name="sw1", kind="switch"))
    b = await repo.add_node(Node(id="b", project_id=project.id, name="sw2", kind="switch"))
    await repo.update_node(a.id, {"rack_id": rack.id, "ru_start": 9, "ru_span": 2})
    with pytest.raises(ValidationError, match="does not fit rack"):
        await repo.update_node(b.id, {"rack_id": rack.id, "ru_start": 5, "ru_span": 8})
    with pytest.raises(Conflict, match="conflicts with 'sw1'"):
        await repo.update_node(b.id, {"rack_id": rack.id, "ru_start": 9, "ru_span": 1})
