"""auto_mdix link evaluation (C7-D, UX-BE item 2)."""
from __future__ import annotations

import pytest

from app.api.device_types import DeviceType
from app.models import Cable, Interface, Link, LinkStatus, Node, Project, Topology
from app.services import device_pack_archive as pack
from app.services import physical
from app.services.physical import apply_physical, mdix_findings
from tests.ux_support import link, node, project


def dev(did, auto):
    port = {"pattern": "ge{n}", "count": 4, "type": "eth", "speed_mbps": 1000}
    if auto is not None:
        port["auto_mdix"] = auto
    return DeviceType(id=did, name=did, ports=[port])


def topo(wiring, kind_a="switch", kind_b="switch", dt_a=None, dt_b=None, status="up"):
    def n(nid, kind, dt):
        return Node(id=nid, project_id="p", name=nid, kind=kind, device_type_id=dt,
                    interfaces=[Interface(id=f"{nid}-i", node_id=nid, name="ge0")])
    return Topology(
        project=Project(id="p", name="p"), nodes=[n("a", kind_a, dt_a), n("b", kind_b, dt_b)],
        links=[Link(id="l", project_id="p", a_iface="a-i", b_iface="b-i", status=status)],
        cables=[Cable(id="c", project_id="p", link_id="l", media="cat6", wiring=wiring)])


@pytest.fixture
def devices(monkeypatch):
    table = {d.id: d for d in (dev("x:off", False), dev("x:on", True), dev("x:unk", None))}
    monkeypatch.setattr(physical, "pack_devices", lambda: table)


def test_both_fixed_polarity_and_mismatched_goes_down(devices):
    t = topo("straight", dt_a="x:off", dt_b="x:off")  # straight between two switches
    found = mdix_findings(t)["l"]
    assert found.verdict == "down" and "MDIX mismatch" in found.message
    assert apply_physical(t).links[0].status == LinkStatus.errored


def test_crossover_between_unlike_ends_goes_down(devices):
    t = topo("crossover", kind_b="router", dt_a="x:off", dt_b="x:off")
    assert mdix_findings(t)["l"].verdict == "down"


def test_unknown_stays_up_with_cek_mdix_lint(devices):
    for a, b in ((None, None), ("x:unk", "x:off"), ("x:off", "x:unk")):
        t = topo("straight", dt_a=a, dt_b=b)
        found = mdix_findings(t)["l"]
        assert found.verdict == "unknown" and found.message.startswith("cek MDIX")
        assert apply_physical(t).links[0].status == LinkStatus.up


def test_one_auto_mdix_end_fixes_the_mismatch(devices):
    assert mdix_findings(topo("straight", dt_a="x:on", dt_b="x:off")) == {}


def test_matching_pinout_or_no_wiring_is_silent(devices):
    assert mdix_findings(topo("straight", kind_b="router", dt_a="x:off", dt_b="x:off")) == {}
    assert mdix_findings(topo("crossover", dt_a="x:off", dt_b="x:off")) == {}
    assert mdix_findings(topo(None, dt_a="x:off", dt_b="x:off")) == {}
    assert mdix_findings(topo("rollover", dt_a="x:off", dt_b="x:off")) == {}


def test_admin_down_is_not_overridden(devices):
    assert apply_physical(topo("straight", dt_a="x:off", dt_b="x:off", status="admin_down")).links[0].status == "admin_down"


def test_pack_validator_wants_a_bool():
    findings: list[str] = []
    pack.check_device("p", "f.json", {"id": "d", "display_name": "d", "vendor": "v", "kind": "switch",
                                      "ports": [{"pattern": "ge{n}", "type": "eth", "auto_mdix": "yes"}]}, findings)
    assert any("auto_mdix must be true/false" in f for f in findings)
    findings.clear()
    pack.check_device("p", "f.json", {"id": "d", "display_name": "d", "vendor": "v", "kind": "switch",
                                      "ports": [{"pattern": "ge{n}", "type": "eth", "auto_mdix": False}]}, findings)
    assert not findings


@pytest.mark.asyncio
async def test_plant_endpoint_reports_verdict_and_lint(client):
    pid = await project(client)
    a, b = await node(client, pid, "sw-a"), await node(client, pid, "sw-b")
    lk = await link(client, pid, a, "eth0", b, "eth0")
    r = await client.post("/api/cables", json={"project_id": pid, "link_id": lk["id"], "wiring": "straight"})
    assert r.status_code == 201
    plant = (await client.get(f"/api/projects/{pid}/plant")).json()
    assert plant["links"][lk["id"]]["mdix"] == "unknown"
    assert [(x["code"], x["link_id"]) for x in plant["lint"]] == [("check_mdix", lk["id"])]
    assert plant["lint"][0]["message"].startswith("cek MDIX")
    # topology still reads the link as up
    topo_json = (await client.get(f"/api/projects/{pid}/topology")).json()
    assert topo_json["links"][0]["status"] == "up"


def test_no_pack_marks_auto_mdix_true_without_evidence():
    import json
    from pathlib import Path
    root = Path(pack.__file__).resolve().parents[3] / "network" / "devices" / "packs"
    for f in root.glob("*/devices/*.json"):
        for d in json.loads(f.read_text(encoding="utf-8"))["devices"]:
            for p in d.get("ports") or []:
                assert "auto_mdix" not in p, f"{d['id']}: auto_mdix needs a V-evidence PR, not a guess"
