"""ZTE ZXROS (nos ``zxr-os``), fidelity: shape. Interface / IPv4 / OSPF only.

Two-node OSPF golden (``tests/golden/zxr-os/ospf2-*.cfg``), the bundle scope for the ZTE
switches, and the shape-level console. Regenerate goldens with NETGEO_UPDATE_GOLDEN=1.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from pathlib import Path

import pytest

from app.models import Interface, Node, Nos
from app.services import configgen

_GOLDEN = Path(__file__).parent / "golden" / "zxr-os"
_BUNDLES = configgen._CONFIGGEN_DIR.parent / "network" / "devices" / "bundles"


def _node(name: str, lo: str, link: str, speed: int, rid: str) -> Node:
    ifs = [("Loopback0", [f"{lo}/32"], 1000), ("eth0", [f"{link}/30"], speed), ("eth1", [], speed)]
    return Node(
        id=f"n-{name}", project_id="p", name=name, kind="router", nos="zxr-os",
        interfaces=[Interface(id=f"{name}-{i}", node_id=f"n-{name}", name=n, ip=ip, speed=s)
                    for i, (n, ip, s) in enumerate(ifs)],
        intent={"ospf": {"process_id": 10, "router_id": rid,
                         "networks": [{"prefix": f"{lo}/32", "area": 0}, {"prefix": f"{link}/30", "area": 0}]}},
    )


R1 = _node("ZTE-R1", "10.255.0.1", "10.0.0.1", 10000, "10.255.0.1")
R2 = _node("ZTE-R2", "10.255.0.2", "10.0.0.2", 100000, "10.255.0.2")


@pytest.mark.parametrize("node", [R1, R2], ids=lambda n: n.name)
def test_two_node_ospf_golden(node: Node):
    out = configgen.render(node, "zxr-os")
    golden = _GOLDEN / f"ospf2-{node.name.lower()}.cfg"
    if os.environ.get("NETGEO_UPDATE_GOLDEN"):
        golden.parent.mkdir(parents=True, exist_ok=True)
        golden.write_text(out, encoding="utf-8", newline="\n")
    assert out == golden.read_text(encoding="utf-8")


def test_only_sourced_statements_are_emitted():
    out = configgen.render(R1, "zxr-os")
    assert "interface xgei-1/1/0/1\n ip address 10.0.0.1 255.255.255.252\n" in out
    assert "router ospf 10\n router-id 10.255.0.1\n! network 10.255.0.1/32 skipped: ZXROS loopback naming is not sourced\n network 10.0.0.0 0.0.0.3 area 0\n" in out
    assert "\ninterface Loopback0" not in out and "! interface Loopback0 skipped" in out
    # nothing outside hostname / interface / ip address / router ospf / router-id / network
    allowed = re.compile(r"^(?:!.*|hostname \S+|interface \S+| ip address \S+ \S+|router ospf \d+| router-id \S+| network \S+ \S+ area \S+)$")
    assert all(allowed.match(line) for line in out.splitlines()), out


def test_enum_and_registry_rows():
    assert Nos("zxr-os") is Nos.zxr_os
    t = configgen.targets()["zxr-os"]
    assert t["oracle"] == "none" and t["release_notes"].startswith("https://")


def test_bundle_scopes_zxros_to_the_ztes_switches_only():
    bundle = json.loads((_BUNDLES / "zte.json").read_text(encoding="utf-8"))
    (target,) = bundle["nos_profile"]["targets"]
    assert (target["nos_id"], target["dialect_level"], target["oracle_level"], target["byoi_kind"]) == ("zxr-os", "shape", "none", None)
    assert target["devices"] and set(target["devices"]) <= set(bundle["devices"])
    assert all(d.startswith("switches:") for d in target["devices"])  # no OLT, no ONU
    schema = json.loads((_BUNDLES / "schema.json").read_text(encoding="utf-8"))
    enum = schema["properties"]["nos_profile"]["oneOf"][1]["properties"]["targets"]["items"]["properties"]["dialect_level"]["enum"]
    assert "shape" in enum


@pytest.mark.parametrize("node", [R1, R2], ids=lambda n: n.name)
def test_every_network_is_covered_by_an_emitted_interface(node: Node):
    out = configgen.render(node, "zxr-os")
    addrs = [ipaddress.ip_address(m[1]) for m in re.finditer(r"^ ip address (\S+) \S+$", out, re.MULTILINE)]
    nets = re.findall(r"^ network (\S+) (\S+) area \S+$", out, re.MULTILINE)
    assert nets and addrs
    for base, wild in nets:
        mask = ".".join(str(255 - int(o)) for o in wild.split("."))
        net = ipaddress.ip_network(f"{base}/{mask}")
        assert any(a in net for a in addrs), f"network {base} {wild} has no emitted interface"
    assert "! network 10.255.0." in out and "skipped: ZXROS loopback naming is not sourced" in out
    assert " router-id 10.255.0." in out
