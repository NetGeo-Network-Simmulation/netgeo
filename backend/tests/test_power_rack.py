"""Rectifiers and batteries stand in a rack of their own: said when they do not, planned so, and moved out on request."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api import physical
from app.api.device_types import DeviceType
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import Project, Rack
from app.services.auto_rack import plan
from app.services.rack_power import rack_power
from app.store import get_repo
from tests.test_dc_supply import DEV as BASE
from tests.test_dc_supply import node, rack

DEV = {**BASE, "bat": DeviceType(id="bat", name="bat", category="power", power_source={"kind": "battery"}, physical={"ru": 2, "weight_kg": 24}),
       "rect": BASE["rect"].model_copy(update={"physical": {"ru": 5}}), "sw": BASE["sw"].model_copy(update={"physical": {"ru": 1}})}
PID = "pr"


def codes(nodes):
    return [w["code"] for w in rack_power(rack("r1", "dc"), nodes, DEV, {}, [], [rack("r1", "dc")])["warnings"]]


def test_a_plant_beside_network_gear_is_said():
    assert "power_shares_rack" in codes([node("sw", "sw", "r1"), node("p", "rect", "r1", 5)])
    assert "power_shares_rack" not in codes([node("b", "bat", "r1"), node("p", "rect", "r1", 5)])
    assert "power_shares_rack" not in codes([node("sw", "sw", "r1"), node("d", "pdu", "r1", 5)])   # a distribution unit belongs there


def test_auto_rack_keeps_them_apart_when_there_is_a_rack_to_spare():
    loose = [n.model_copy(update={"rack_id": None, "ru_start": None, "kind": "switch"}) for n in (node("sw", "sw", "x"), node("p", "rect", "x"), node("b", "bat", "x"))]
    where = lambda racks: {p["node_id"]: p["rack_id"] for p in plan(loose, racks, DEV, {})["placements"]}
    two = where([Rack(id="a", project_id="p", name="A"), Rack(id="b", project_id="p", name="B")])
    assert two["p"] == two["b"] != two["sw"]
    assert set(where([Rack(id="a", project_id="p", name="A")]).values()) == {"a"}


@pytest.fixture()
def client(monkeypatch):
    repo = get_repo()
    monkeypatch.setattr(physical, "device_index", lambda: DEV)
    monkeypatch.setattr(physical, "load_catalog", dict)
    repo._projects[PID] = Project(id=PID, name="p")
    mine = [node("sw", "sw", "k1", 30), node("p1", "rect", "k1", 20), node("b1", "bat", "k1", 10), node("b2", "bat", "k1", 8)]
    for n, span in zip(mine, (1, 5, 2, 2), strict=True):
        repo._nodes[n.id] = n.model_copy(update={"project_id": PID, "ru_span": span})
    repo._racks["k1"] = Rack(id="k1", project_id=PID, name="R1", enclosure_profile="apc")
    with TestClient(app, headers={"Authorization": f"Bearer {create_access_token(sub='testadmin', role='admin', secret=get_settings().SECRET_KEY, expires_in=3600)}"}) as c:
        yield c
    repo._projects.pop(PID, None)
    for table in (repo._nodes, repo._racks):
        for k in [k for k, v in table.items() if v.project_id == PID]:
            table.pop(k)


def test_the_plant_moves_to_its_own_rack(client):
    new = client.post("/api/racks/k1/separate-power").json()
    assert (new["name"], new["power_domain"], new["enclosure_profile"]) == ("R1 power", "dc", "apc")
    at = {i: (n := client.get(f"/api/nodes/{i}").json()) and (n["rack_id"], n["ru_start"]) for i in ("sw", "p1", "b1", "b2")}
    assert at == {"sw": ("k1", 30), "b1": (new["id"], 1), "b2": (new["id"], 3), "p1": (new["id"], 20)}
    assert get_repo()._racks["k1"].power_domain == "dc"   # its switch still takes -48 V
    assert client.post("/api/racks/k1/separate-power").status_code == 422
