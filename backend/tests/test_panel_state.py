"""Panel-state API: ports / LEDs / screens, buttons, WS deltas, cost."""
from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app.api.device_types import DeviceType
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.models import Interface, Link, Node, PowerFeed, Project
from app.services import panel
from app.store import get_repo
from tests.power_graph_support import ups

PID = "pp"


@pytest.fixture(autouse=True)
def _fresh():
    panel.reset()
    r = get_repo()
    r._iface_idx = None
    yield
    panel.reset()
    r._iface_idx = None


def seed(repo, n=2, ports=2, device="sw", speed=1000, bandwidth=1000):
    """n nodes in a chain: n{i}.p1 <-> n{i+1}.p0. Direct dict writes (no event loop needed)."""
    repo._projects[PID] = Project(id=PID, name="p")
    for i in range(n):
        ifs = [Interface(id=f"n{i}-{p}", node_id=f"n{i}", name=f"p{p}", speed=speed) for p in range(ports)]
        repo._nodes[f"n{i}"] = Node(id=f"n{i}", project_id=PID, name=f"n{i}", interfaces=ifs, device_type_id=device)
    for i in range(n - 1):
        lk = Link(id=f"l{i}", project_id=PID, a_iface=f"n{i}-1", b_iface=f"n{i + 1}-0", bandwidth=bandwidth)
        repo._links[lk.id] = lk
        for nid, name in ((f"n{i}", "p1"), (f"n{i + 1}", "p0")):
            node = repo._nodes[nid]
            node.interfaces = [x.model_copy(update={"peer_link_id": lk.id}) if x.name == name else x for x in node.interfaces]
    repo._iface_idx = None
    return repo


def put_devices(*devs):
    panel._catalog.update(t=panel._clock(), devices={d.id: d for d in devs}, modules={})


async def state(ids, repo=None):
    return await panel.panel_state(repo or get_repo(), PID, ids)


# --- ports ------------------------------------------------------------------------------------------------------------
async def test_speed_code_table():
    assert [panel.speed_code(x) for x in (0, 10, 100, 1000, 10000, 25000, 40000, 100000, 400000)] == [0, 1, 2, 3, 4, 5, 6, 7, 7]


async def test_link_up_speed_is_min_of_port_peer_and_cable():
    seed(get_repo(), speed=10000, bandwidth=1000)
    s = (await state(["n0", "n1"]))["nodes"]
    assert s["n0"]["ports"]["p1"] == [1, 0, 3, 1]          # cabled, 10G ports on a 1G cable -> 1G
    assert s["n0"]["ports"]["p0"] == [0, 0, 0, 0]          # no cable
    assert s["n1"]["ports"]["p0"] == [1, 0, 3, 1]


async def test_link_down_cases():
    repo = seed(get_repo(), n=3)
    repo._links["l0"] = repo._links["l0"].model_copy(update={"status": "down"})
    s = (await state(["n0", "n1", "n2"]))["nodes"]
    assert s["n0"]["ports"]["p1"][0] == 0 and s["n1"]["ports"]["p1"][0] == 1
    repo._links["l0"] = repo._links["l0"].model_copy(update={"status": "up"})
    # admin-down on the far end takes the near end down too
    n1 = repo._nodes["n1"]
    n1.interfaces = [i.model_copy(update={"admin_enabled": False}) if i.name == "p0" else i for i in n1.interfaces]
    repo._iface_idx = None                                     # direct writes bypass _save(), which drops the index
    s = (await state(["n0", "n1"]))["nodes"]
    assert s["n0"]["ports"]["p1"][0] == 0 and s["n1"]["ports"]["p0"][0] == 0
    # peer chassis off -> link down
    n1.interfaces = [i.model_copy(update={"admin_enabled": True}) for i in n1.interfaces]
    repo._iface_idx = None
    repo._nodes["n1"] = n1.model_copy(update={"power_state": "off"})
    s = (await state(["n0", "n1"]))["nodes"]
    assert s["n0"]["ports"]["p1"][0] == 0
    assert s["n1"]["power"] == "off" and set(map(tuple, s["n1"]["ports"].values())) == {(0, 0, 0, 0)}
    assert s["n1"]["leds"]["sys"] == "off" and s["n1"]["leds"]["fan"] == "off"


async def test_half_duplex_from_intent():
    repo = seed(get_repo())
    repo._nodes["n0"] = repo._nodes["n0"].model_copy(update={"intent": {"duplex": {"p1": "half"}}})
    assert (await state(["n0"]))["nodes"]["n0"]["ports"]["p1"][3] == 0


class _FakeNet:
    def __init__(self):
        self.now = 12.5
        self.devices_by_id = {}


class _FakeLab:
    def __init__(self):
        self.net = _FakeNet()


async def test_activity_buckets_from_counter_deltas(monkeypatch):
    seed(get_repo())
    lab, clock = _FakeLab(), [100.0]
    ifc = type("I", (), {})()
    ifc.counters = type("C", (), {"rx_frames": 0, "tx_frames": 0})()
    lab.net.devices_by_id["n0"] = type("D", (), {"interfaces": {"p1": ifc}})()
    monkeypatch.setattr(panel, "_clock", lambda: clock[0])
    monkeypatch.setattr(panel, "get_lab_manager", lambda: type("M", (), {"peek": lambda self, pid: lab})())

    async def act():
        return (await state(["n0"]))["nodes"]["n0"]["ports"]["p1"][1]

    assert await act() == 0                                    # first sample primes the counters
    for frames, expect in ((2, 1), (0, 0), (10, 2), (40, 3), (0, 0)):    # per 0.25 s: 8/s, idle, 40/s, 160/s, idle
        clock[0] += 0.25
        ifc.counters.rx_frames += frames
        assert await act() == expect, frames
    clock[0] += 0.1                                            # inside the sample window: same answer for every client
    ifc.counters.rx_frames += 1000
    assert await act() == 0
    assert (await state(["n0"]))["t"] == 12.5


# --- LEDs / screen ----------------------------------------------------------------------------------------------------
async def test_psu_leds_follow_the_feed_graph():
    repo = seed(get_repo(), n=2)
    srv = DeviceType(id="srv", name="srv", power_watts_idle=300, power_watts_max=400,
                     slots=[{"id": f"psu{i}", "slot_type": "psu", "accepts": ["psu"]} for i in (1, 2)],
                     power_provenance={"typical_w": "V", "max_w": "V"})
    put_devices(srv, ups("u"))
    repo._nodes["n0"] = repo._nodes["n0"].model_copy(update={"device_type_id": "srv"})
    repo._nodes["n1"] = repo._nodes["n1"].model_copy(update={"device_type_id": "u"})
    # no feeds: every supply of a powered chassis is green
    leds = (await state(["n0"]))["nodes"]["n0"]["leds"]
    assert (leds["psu1"], leds["psu2"], leds["sys"], leds["uid"]) == ("green", "green", "green", "off")
    # psu1 from the UPS, psu2 from a utility
    repo._power_feeds["f1"] = PowerFeed(id="f1", project_id=PID, to_node_id="n0", from_node_id="n1", side="A")
    repo._power_feeds["f2"] = PowerFeed(id="f2", project_id=PID, to_node_id="n0", from_utility="PLN", side="B")
    s = (await state(["n0", "n1"]))["nodes"]
    assert s["n0"]["leds"]["psu1"] == "green" and s["n0"]["leds"]["psu2"] == "green"
    # switch the UPS off: its supply goes amber, the utility-fed one stays green, the box degrades to amber
    panel._graph.clear()
    repo._nodes["n1"] = repo._nodes["n1"].model_copy(update={"power_state": "off"})
    s = (await state(["n0", "n1"]))["nodes"]
    assert (s["n0"]["leds"]["psu1"], s["n0"]["leds"]["psu2"], s["n0"]["leds"]["sys"]) == ("amber", "green", "amber")
    assert s["n0"]["power"] == "on" and s["n1"]["power"] == "off"
    # both feeds dead -> the consumer is dark
    repo._power_feeds["f2"] = PowerFeed(id="f2", project_id=PID, to_node_id="n0", from_node_id="n1", side="B")
    panel._graph.clear()
    s = (await state(["n0"]))["nodes"]["n0"]
    assert s["power"] == "off" and s["leds"]["psu1"] == "off" and s["leds"]["sys"] == "off"


async def test_ups_screen_shows_load_runtime_source_battery():
    repo = seed(get_repo(), n=2)
    srv = DeviceType(id="srv", name="srv", power_watts_idle=300, power_watts_max=400, power_provenance={"typical_w": "V", "max_w": "V"})
    put_devices(srv, ups("u"))
    repo._nodes["n1"] = repo._nodes["n1"].model_copy(update={"device_type_id": "u", "name": "UPS-A"})
    repo._nodes["n0"] = repo._nodes["n0"].model_copy(update={"device_type_id": "srv"})
    repo._power_feeds["f1"] = PowerFeed(id="f1", project_id=PID, to_node_id="n0", from_node_id="n1", side="A")
    repo._power_feeds["f0"] = PowerFeed(id="f0", project_id=PID, to_node_id="n1", from_utility="PLN", side="A")
    scr = (await state(["n1", "n0"]))["nodes"]
    lines = scr["n1"]["screen"]["lines"]
    assert lines[0] == "UPS-A" and lines[1].startswith("LOAD ") and lines[1] != "LOAD --"
    assert lines[2].startswith("RUNTIME ") and lines[3] == "INPUT MAINS" and lines[4] == "BATT 100%"
    assert scr["n0"]["screen"] is None                       # a plain server has no screen
    assert scr["n1"]["leds"]["sys"] == "green" and scr["n1"]["leds"]["batt"] == "off"
    # mains lost -> battery: the graph row says so; LED amber, source and BATT follow the discharge
    clock = [panel._clock()]
    row = panel._graph[PID][1]["n1"]
    on_batt = {**row, "state": "battery", "on_battery": True}
    panel._graph[PID] = (clock[0], {**panel._graph[PID][1], "n1": on_batt})
    s = (await state(["n1"]))["nodes"]["n1"]
    assert s["leds"]["sys"] == "amber" and s["screen"]["lines"][3] == "INPUT BATTERY" and s["screen"]["lines"][4] == "BATT 100%"
    mins = on_batt["typical"]["runtime"]["runtime_min"]
    panel._rt["n1"].batt_since = panel._clock() - mins * 30          # half the runtime gone
    panel._graph[PID] = (panel._clock(), panel._graph[PID][1])
    assert (await state(["n1"]))["nodes"]["n1"]["screen"]["lines"][4] == "BATT 50%"


async def test_switch_screen_only_when_the_device_declares_one():
    repo = seed(get_repo())
    plain = DeviceType(id="sw", name="sw")
    lcd = DeviceType(id="swl", name="swl", physical={"screen": {"kind": "lcd"}})
    put_devices(plain, lcd)
    assert (await state(["n0"]))["nodes"]["n0"]["screen"] is None
    repo._nodes["n0"] = repo._nodes["n0"].model_copy(update={"device_type_id": "swl"})
    assert (await state(["n0"]))["nodes"]["n0"]["screen"]["lines"] == ["n0", "PORTS UP 1/2"]


async def test_display_keys_turn_pages_and_show_no_invented_figure(client):
    repo = seed(get_repo())
    put_devices(ups("u"), DeviceType(id="swl", name="SW-9", vendor="Acme", power_watts_max=90, physical={"screen": True}))
    repo._nodes["n0"] = repo._nodes["n0"].model_copy(update={"device_type_id": "swl"})
    url = f"/api/projects/{PID}/nodes/n0/panel-action"

    async def shown():
        return (await state(["n0"]))["nodes"]["n0"]["screen"]["lines"]
    assert (await client.post(url, json={"button": "down"})).status_code == 200
    assert (await shown())[0] == "ADDRESSES"
    await client.post(url, json={"button": "down"})
    assert await shown() == ["POWER DRAW", "MAX 90 W"]
    await client.post(url, json={"button": "down"})
    assert await shown() == ["ABOUT", "Acme", "SW-9"]
    await client.post(url, json={"button": "down"})
    assert (await shown())[0] == "n0"                                                # round to the first page
    await client.post(url, json={"button": "up"})
    assert (await shown())[0] == "ABOUT"
    await client.post(url, json={"button": "esc"})
    assert (await shown())[0] == "n0"
    repo._nodes["n0"] = repo._nodes["n0"].model_copy(update={"device_type_id": "u"})
    await client.post(url, json={"button": "down"})
    assert (await shown())[0] == "LOAD, TYPICAL"
    await client.post(url, json={"button": "ok"})
    assert (await shown())[0] == "LOAD, MAXIMUM"


async def test_mode_button_steps_the_port_lights(client):
    seed(get_repo())
    url = f"/api/projects/{PID}/nodes/n0/panel-action"
    for vendor, steps in (("Cisco", ["speed", "duplex", None]), ("MikroTik", ["dark", None])):
        panel.reset()
        put_devices(DeviceType(id="sw", name="sw", vendor=vendor, physical={"buttons": ["Mode"]}))
        for want in steps:
            assert (await client.post(url, json={"button": "mode"})).json()["applied"] is True
            assert (await state(["n0"]))["nodes"]["n0"]["leds"].get("mode") == want


async def test_unknown_foreign_nodes_are_left_out():
    seed(get_repo())
    r = await state(["n0", "ghost"])
    assert set(r["nodes"]) == {"n0"}


# --- HTTP -------------------------------------------------------------------------------------------------------------
async def test_get_panel_state_http(client):
    seed(get_repo())
    r = await client.get(f"/api/projects/{PID}/panel-state", params={"nodes": "n0,n1"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"t", "nodes"} and body["nodes"]["n0"]["power"] == "on"
    assert body["nodes"]["n0"]["ports"]["p1"] == [1, 0, 3, 1]
    assert set(body["nodes"]["n0"]) == {"power", "ports", "leds", "screen"}
    assert (await client.get("/api/projects/nope/panel-state?nodes=a")).status_code == 404
    too_many = ",".join(f"x{i}" for i in range(501))
    r = await client.get(f"/api/projects/{PID}/panel-state", params={"nodes": too_many})
    assert r.status_code == 422 and r.json()["error"]["code"] == "too_many_nodes"
    assert (await client.get(f"/api/projects/{PID}/panel-state", params={"nodes": ",".join(f"x{i}" for i in range(500))})).status_code == 200


async def test_panel_state_requires_auth(anon_client):
    assert (await anon_client.get(f"/api/projects/{PID}/panel-state")).status_code == 401


# --- buttons ----------------------------------------------------------------------------------------------------------
async def test_power_button_toggles_and_boots(client, monkeypatch, caplog):
    seed(get_repo())
    caplog.set_level("INFO", logger="netgeo.audit")
    url = f"/api/projects/{PID}/nodes/n0/panel-action"
    r = await client.post(url, json={"button": "power"})
    assert r.status_code == 200 and r.json()["power_state"] == "off"
    assert (await state(["n0"]))["nodes"]["n0"]["power"] == "off"
    r = await client.post(url, json={"button": "power"})
    assert r.json()["power_state"] == "on" and r.json()["booting_s"] == panel.BOOT_S
    assert (await state(["n0", "n1"]))["nodes"]["n0"]["power"] == "booting"
    assert (await state(["n1"]))["nodes"]["n1"]["ports"]["p0"][0] == 0     # peer sees the booting box as down
    assert any("panel.action" in m and "button=power" in m for m in caplog.messages)
    panel.stop_boot("n0")
    assert (await state(["n0"]))["nodes"]["n0"]["power"] == "on"


async def test_reset_button_link_down_then_up(client, monkeypatch):
    seed(get_repo())
    clock = [1000.0]
    monkeypatch.setattr(panel, "_clock", lambda: clock[0])
    r = await client.post(f"/api/projects/{PID}/nodes/n0/panel-action", json={"button": "reset"})
    assert r.status_code == 200
    s = (await state(["n0"]))["nodes"]["n0"]
    assert s["power"] == "booting" and s["leds"]["sys"] == "blink" and s["ports"]["p1"][0] == 0
    clock[0] += panel.BOOT_S + 1
    s = (await state(["n0"]))["nodes"]["n0"]
    assert s["power"] == "on" and s["ports"]["p1"][0] == 1 and s["leds"]["sys"] == "green"


async def test_reset_refused_when_off_and_events_emitted(client):
    from app.services.events import get_bus
    seed(get_repo())
    got = []
    async with get_bus().subscription(PID) as ev:
        await client.post(f"/api/projects/{PID}/nodes/n0/panel-action", json={"button": "reset"})
        got.append(await asyncio.wait_for(anext(ev), 2))
    assert got[0] == {"type": "node.panel", "node_id": "n0", "phase": "booting", "boot_s": panel.BOOT_S}
    await client.post(f"/api/projects/{PID}/nodes/n1/panel-action", json={"button": "power"})
    r = await client.post(f"/api/projects/{PID}/nodes/n1/panel-action", json={"button": "reset"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "powered_off"


async def test_uid_toggles_flag_and_led(client):
    seed(get_repo())
    url = f"/api/projects/{PID}/nodes/n0/panel-action"
    assert (await client.post(url, json={"button": "uid"})).json()["uid_led"] is True
    assert (await state(["n0"]))["nodes"]["n0"]["leds"]["uid"] == "blink"
    assert get_repo().peek_node("n0").uid_led is True
    assert (await client.post(url, json={"button": "uid"})).json()["uid_led"] is False


async def test_unknown_or_undeclared_buttons_are_409(client):
    seed(get_repo())
    url = f"/api/projects/{PID}/nodes/n0/panel-action"
    r = await client.post(url, json={"button": "eject"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "unknown_button"
    assert (await client.post(url, json={"button": "down"})).status_code == 409      # no display, so no keys to turn its pages
    put_devices(DeviceType(id="sw", name="sw", physical={"buttons": ["Mode", "Power"]}))
    ok = await client.post(url, json={"button": "mode"})
    assert ok.status_code == 200 and ok.json()["applied"] is True
    assert (await client.post(url, json={"button": "reset"})).status_code == 409    # pack lists only mode+power
    put_devices(DeviceType(id="sw", name="sw", device_class="patch-panel-copper"))
    assert (await client.post(url, json={"button": "power"})).status_code == 409    # passive
    assert (await client.post(f"/api/projects/{PID}/nodes/ghost/panel-action", json={"button": "power"})).status_code == 404
    assert (await client.post("/api/projects/other/nodes/n0/panel-action", json={"button": "power"})).status_code == 404


# --- cost -------------------------------------------------------------------------------------------------------------
async def test_bench_1000_nodes_fast_and_loop_stays_responsive(capsys):
    repo = seed(get_repo(), n=1000, ports=24)
    ids = [f"n{i}" for i in range(1000)]
    await state(ids)                                           # warm the iface index

    # best of 3 with the GC off: a gen-2 collection over the suite's big heap is process noise, not request cost
    import gc
    gc.collect()
    gc.disable()
    try:
        times = {}
        for label, po in (("full", False), ("ports", True)):
            ts = []
            for _ in range(3):
                t0 = time.perf_counter()
                r = await panel.panel_state(repo, PID, ids, ports_only=po)
                ts.append((time.perf_counter() - t0) * 1000)
            times[label] = min(ts)
    finally:
        gc.enable()
    ms, ms_ports = times["full"], times["ports"]
    assert len(r["nodes"]) == 1000

    gaps, stop = [], False

    async def heartbeat():
        last = time.perf_counter()
        while not stop:
            await asyncio.sleep(0)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    hb = asyncio.create_task(heartbeat())
    big = seed(get_repo(), n=5000, ports=4)
    t1 = time.perf_counter()
    await state([f"n{i}" for i in range(5000)], big)
    ms5k = (time.perf_counter() - t1) * 1000
    stop = True
    await hb
    with capsys.disabled():
        print(f"\nPANEL BENCH 1000 nodes x24 ports: full={ms:.1f}ms ports_only={ms_ports:.1f}ms | "
              f"5000 nodes x4: {ms5k:.1f}ms max loop gap {max(gaps) * 1000:.1f}ms")
    assert ms < 400 and ms_ports < 400
    assert max(gaps) < 0.15


async def test_no_pack_reads_per_request(monkeypatch):
    seed(get_repo())
    await state(["n0"])
    from app.api import device_types as dt
    monkeypatch.setattr(dt, "device_index", lambda: pytest.fail("pack index re-read"))
    monkeypatch.setattr(dt, "_load_enabled_pack_modules", lambda: pytest.fail("module catalog re-read"))
    for _ in range(5):
        await state(["n0"])


# --- WebSocket --------------------------------------------------------------------------------------------------------
def test_ws_panel_sub_deltas_are_coalesced(monkeypatch):
    monkeypatch.setattr(panel, "PANEL_INTERVAL_S", 0.15)
    token = create_access_token(sub="testadmin", role="admin", secret=get_settings().SECRET_KEY, expires_in=3600)
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    pid = client.post("/api/projects", json={"name": "ws", "description": ""}).json()["id"]
    global PID
    old, PID = PID, pid
    try:
        repo = seed(get_repo(), n=3)
    finally:
        PID = old
    with client.websocket_connect(f"/ws/topology?project={pid}&token={token}") as ws:
        ws.receive_json()
        ws.receive_json()                                       # snapshot, wireless.plan
        ws.send_text('{"type":"panel-sub","nodes":["n0","n1","ghost"]}')
        base = ws.receive_json()
        assert base["type"] == "panel" and set(base["d"]) == {"n0", "n1"}      # baseline; n2 not subscribed
        assert base["d"]["n0"]["ports"]["p1"] == [1, 0, 3, 1]
        # flap down/up faster than the push period: nothing to report
        l0 = repo._links["l0"]
        repo._links["l0"] = l0.model_copy(update={"status": "down"})
        repo._links["l0"] = l0
        # a real change, and an unsubscribed node's change
        repo._links["l1"] = repo._links["l1"].model_copy(update={"status": "down"})     # n1.p1 <-> n2.p0
        repo._links["l0"] = l0.model_copy(update={"status": "down", "bandwidth": 100})
        repo._links["l0"] = l0.model_copy(update={"bandwidth": 100})
        frame = ws.receive_json()
        assert frame["type"] == "panel"
        assert frame["d"] == {"n0": {"ports": {"p1": [1, 0, 2, 1]}},
                              "n1": {"ports": {"p0": [1, 0, 2, 1], "p1": [0, 0, 0, 0]}}}
        ws.send_text("ping")
        assert ws.receive_text() == "pong"                      # nothing else was queued behind the frame
        ws.send_text('{"type":"panel-sub","nodes":[]}')
        time.sleep(0.4)
        ws.send_text("ping")
        assert ws.receive_text() == "pong"                      # unsubscribed: silence
