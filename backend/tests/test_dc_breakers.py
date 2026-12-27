"""A -48 V breaker switched off takes down what it alone feeds, and closing it brings that back."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api import device_types as dt
from app.api import physical
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import Project, Rack
from app.services import panel
from app.services.power_graph import implied_dc_feeds, open_feeds, without_supply
from app.store import get_repo
from tests.test_dc_supply import DEV, node, rack

PID = "p"


def lost(nodes, racks):
    return without_supply(nodes, racks, DEV, {}, [])


def test_every_breaker_on_the_way_cuts_the_feed():
    sw, plant, unit = node("sw", "sw", "r1"), node("p1", "rect", "r2"), node("dcdu", "pdu", "r1", 9)
    far = [rack("r1", "dc"), rack("r2")]
    feeds = implied_dc_feeds([sw, plant], far, DEV, None, [])
    far[1].breakers["rack:r1:A"] = False                       # the feeder of side A, at the rectifier
    assert open_feeds(feeds, [sw, plant], far) == {"dc-auto:sw:fixed1"} and lost([sw, plant], far) == set()
    far[0].breakers["load:sw:fixed2"] = False                  # and the other supply, at the rack's own distribution
    assert lost([sw, plant], far) == {"sw"}
    own = [rack("r1", "dc"), rack("r2")]
    own[1].breakers["node:dcdu"] = False                       # everything behind the distribution unit
    assert lost([sw, plant, unit], own) == {"sw"}


def test_a_device_with_a_mains_supply_as_well_stays_up(monkeypatch):
    from app.services import power_graph
    racks = [rack("r1", "mixed"), rack("r2")]
    racks[0].breakers["load:sw:fixed1"] = False
    real = power_graph.psu_inlets
    monkeypatch.setattr(power_graph, "psu_inlets", lambda n, d, c: [{**i, "domain": "ac" if i["slot"] == "fixed2" else "dc"} for i in real(n, d, c)])
    assert lost([node("sw", "sw", "r1"), node("p1", "rect", "r2")], racks) == set()


@pytest.fixture()
def client(monkeypatch):
    repo = get_repo()
    for mod in (physical, dt):
        monkeypatch.setattr(mod, "device_index", lambda: DEV)
    monkeypatch.setattr(physical, "load_catalog", dict)
    panel.reset()
    panel._catalog.update(t=panel._clock(), devices=DEV, modules={})
    repo._projects[PID] = Project(id=PID, name="p")
    for n in (node("sw", "sw", "r1"), node("p1", "rect", "r2")):
        repo._nodes[n.id] = n
    for k in (Rack(id="r1", project_id=PID, name="R1", power_domain="dc"), Rack(id="r2", project_id=PID, name="R2")):
        repo._racks[k.id] = k
    with TestClient(app, headers={"Authorization": f"Bearer {create_access_token(sub='testadmin', role='admin', secret=get_settings().SECRET_KEY, expires_in=3600)}"}) as c:
        yield c
    for table, ids in ((repo._projects, [PID]), (repo._nodes, ["sw", "p1"]), (repo._racks, ["r1", "r2"])):
        for i in ids:
            table.pop(i, None)
    panel.reset()


def test_the_switch_goes_down_with_its_last_breaker_and_comes_back(client):
    throw = lambda circuit, on, at="r1": client.post(f"/api/racks/{at}/breakers", json={"circuit": circuit, "on": on})
    power = lambda: client.get("/api/nodes/sw").json()["power_state"]
    assert throw("load:sw:fixed1", False).json()["breakers"] == {"load:sw:fixed1": False}
    assert power() == "on"
    panel._graph.clear()
    leds = client.get(f"/api/projects/{PID}/panel-state?nodes=sw,p1").json()["nodes"]
    assert (leds["sw"]["leds"]["psu1"], leds["sw"]["leds"]["psu2"]) == ("amber", "green")
    assert "480 W" not in leds["p1"]["screen"]["lines"] and "300 W" in leds["p1"]["screen"]["lines"]   # what hangs on it, typical
    assert throw("rack:r1:B", False, "r2").status_code == 200
    assert power() == "off"
    r = client.post("/api/nodes/sw/power", json={"state": "on"})
    assert (r.status_code, r.json()["error"]["code"] if "error" in r.json() else r.json().get("code")) == (409, "supply_off")
    assert throw("rack:r1:B", True, "r2").json()["breakers"] == {}
    assert power() == "on"


def test_a_spare_one_is_off_until_somebody_closes_it(client):
    post = lambda **b: client.post("/api/racks/r2/breakers", json=b)
    assert post(circuit="spare:p1:7", on=True).json()["breakers"] == {"spare:p1:7": True}
    assert post(circuit="spare:p1:7", on=False).json()["breakers"] == {}
    assert post(circuit="load:nobody:fixed1", on=False).status_code == 422
    assert post(circuit="fuse:x", on=False).status_code == 422
    assert client.post("/api/racks/none/breakers", json={"circuit": "battery:p1", "on": False}).status_code == 404


def test_a_draw_nobody_published_is_not_shown_as_zero(client):
    DEV["dark"] = DEV["sw"].model_copy(update={"id": "dark", "power_watts_idle": None, "power_watts_max": None})
    repo = get_repo()
    try:
        repo._nodes["sw"] = repo._nodes["sw"].model_copy(update={"device_type_id": "dark"})
        panel._graph.clear()
        lines = client.get(f"/api/projects/{PID}/panel-state?nodes=p1").json()["nodes"]["p1"]["screen"]["lines"]
    finally:
        DEV.pop("dark")
    assert "LOAD NOT PUBLISHED" in lines and "0 W" not in lines
