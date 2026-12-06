"""The ``bird`` kind: registry, spawn, ping, config push, console and the clear refusals.

No podman: recording fakes are injected into the real PodmanAdaptor / EmulLabManager
(same approach as test_ovs_kind.py and test_ovs_lab.py). The real FRR<->BIRD ping is
in test_bird_e2e.py.
"""
from __future__ import annotations

import ipaddress

import pytest

from app.exceptions.base import SimulationError
from app.models import Nos
from app.services.emul_lab import (
    BIRD_CAPTURE_UNSUPPORTED,
    EmulLabManager,
    get_emul_lab_manager,
)
from app.store import get_repo
from engine.emulation.kinds import KINDS, ROUTING_KINDS, is_routing
from engine.emulation.podman_adaptor import (
    BIRD_CONF,
    BIRD_SOCKET,
    LocalImageMissing,
    QuotaExceeded,
)
from engine.netstack.device import Device
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with, owned
from tests.test_ovs_lab import LabClient, LabContainer, _link, _node

BIRDC = ["birdc", "-s", BIRD_SOCKET]


def bird_device(n=1):
    return Device(name=f"b{n}", node_id=f"b{n}", nos="bird", mode="emul")


class BirdBox(FakeContainer):
    """Scriptable container: `fail` maps an argv prefix to a nonzero exit code."""

    def __init__(self, name="netgeo-b1", fail=None, configure_out=b"Reconfigured\n"):
        super().__init__(name, {"netgeo.managed": "true", "netgeo.project": "p",
                                "netgeo.lab": "l", "netgeo.kind": "bird"})
        self.execs: list[list[str]] = []
        self.uploads: list[tuple[str, bytes]] = []
        self.fail, self.configure_out = fail or [], configure_out
        self.configure_calls = 0

    def put_archive(self, path, data):
        self.uploads.append((path, data))
        return True

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        configure = argv == [*BIRDC, "configure"]
        self.configure_calls += configure
        failing = any(argv[:len(prefix)] == prefix for prefix in self.fail)
        # a failing `configure` fails only the first time; the rollback reload succeeds
        if failing and not (configure and self.configure_calls > 1):
            return 1, (b"", b"boom")
        return 0, ((self.configure_out if configure else b""), None)


class BirdLabContainer(LabContainer):
    """LabContainer that also speaks bird: `configure` confirms, uploads succeed."""

    def put_archive(self, path, data):
        return True

    def exec_run(self, argv, demux=False):
        if argv == [*BIRDC, "configure"]:
            self.execs.append(list(argv))
            return 0, (b"Reconfigured\n", None)
        return super().exec_run(argv, demux)


class BirdLabClient(LabClient):
    def create(self, image, name, labels, **_):
        self.store[name] = BirdLabContainer(name, labels)
        return self.store[name]


@pytest.fixture
def lab(monkeypatch):
    manager = get_emul_lab_manager()
    monkeypatch.setattr(manager, "_holds_lease", lambda: True)
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr(manager, "_labs", {})
    fake = BirdLabClient()
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor",
                        lambda **kw: adaptor_with(fake, lease_guard=lambda: True))
    return fake


def box_adaptor(box):
    return adaptor_with(FakeClient([box]), lease_guard=lambda: True)


# --- registry / enum ---------------------------------------------------------
def test_bird_is_a_valid_nos_and_routing_kind():
    assert Nos("bird") is Nos.bird and "bird" in KINDS
    assert ROUTING_KINDS == ("frr", "bird", "vyos", "srl", "eos")
    assert is_routing("bird") and is_routing(Nos.frr.value) and not is_routing("ovs")


def test_bird_kind_registered_local_free_minimal_caps():
    spec = KINDS["bird"]
    assert spec.image.startswith("localhost/netgeo/bird:")
    assert spec.license_class == "free" and not spec.bundlable  # never pulled
    assert spec.caps == ["NET_ADMIN", "NET_RAW"]  # no SYS_ADMIN, no privileged
    assert 0 < spec.mem_limit_mb <= 96


async def test_spawn_bird_creates_container_with_kind_label_and_minimal_caps():
    created = {}

    class Recording(FakeClient):
        def create(self, image, name, labels, **kw):
            created.update(image=image, labels=labels, **kw)
            return super().create(image, name, labels)

    handle = await adaptor_with(Recording()).spawn(bird_device())
    assert created["image"] == KINDS["bird"].image
    assert created["labels"]["netgeo.kind"] == "bird"
    assert created["cap_add"] == ["NET_ADMIN", "NET_RAW"]
    assert created["mem_limit"] == f"{KINDS['bird'].mem_limit_mb}m"
    assert handle.meta["kind"] == "bird"


async def test_bird_nodes_count_toward_node_cap_and_ram_budget():
    with pytest.raises(QuotaExceeded, match="MAX_EMUL_NODES_PER_PROJECT"):
        await adaptor_with(FakeClient([owned("netgeo-x", kind="bird")]),
                           max_nodes_per_project=1).spawn(bird_device())
    # running bird reserves 64 MB; + new frr 96 = 160 > 150. A stopped bird holds no RAM.
    frr = Device(name="r", node_id="n", nos="frr", mode="emul")
    with pytest.raises(QuotaExceeded, match="EMUL_RAM_BUDGET_MB"):
        await adaptor_with(FakeClient([owned("netgeo-x", kind="bird")]), ram_budget_mb=150).spawn(frr)
    await adaptor_with(FakeClient([owned("netgeo-x", kind="bird", status="exited")]),
                       ram_budget_mb=150).spawn(frr)


async def test_missing_local_bird_image_is_reported_unsupported_not_pulled():
    client = FakeClient()
    client.images = type("I", (), {
        "exists": staticmethod(lambda _: False),
        "pull": staticmethod(lambda _: pytest.fail("a local-only image must never be pulled")),
    })()
    with pytest.raises(LocalImageMissing, match="unsupported.*packaging/nos/bird"):
        await adaptor_with(client).spawn(bird_device())
    assert not client.store  # refused before create


async def test_reconciler_also_removes_orphaned_bird(monkeypatch):
    router = owned("netgeo-b", kind="bird")
    manager = EmulLabManager()
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr("app.services.emul_lab.socket_reachable", lambda: True)
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", lambda **_: adaptor_with(FakeClient([router])))
    assert await manager.reconcile_stale() == 1
    assert router.removed


# --- API / pure-sim ----------------------------------------------------------
async def test_bird_node_accepted_by_api_in_both_modes_and_is_a_plain_sim_router(client):
    emul = (await client.post("/api/projects", json={"name": "BirdEmul"})).json()["id"]
    assert (await _node(client, emul, "b-emul", "router", "bird"))["nos"] == "bird"
    pid = (await client.post("/api/projects", json={"name": "BirdSim"})).json()["id"]
    # pure-sim: nos is a label (as for frr/ovs), so a bird router pings like any sim router
    h = await _node(client, pid, "h1", "host", "forgeos", mode="sim", ip="10.0.0.1/24")
    r = await _node(client, pid, "r1", "router", "bird", mode="sim", ip="10.0.0.2/24")
    await _link(client, pid, h["interfaces"][0]["id"], r["interfaces"][0]["id"])
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "h1", "dst": "10.0.0.2", "count": 1})
    assert resp.status_code == 200, resp.text
    assert "path" not in resp.json() and resp.json()["received"] == 1


# --- addressing / ping through the real adaptor + manager --------------------
async def _mesh(client):
    """b1 (bird) and f1 (frr), one port each."""
    pid = (await client.post("/api/projects", json={"name": "BirdLab"})).json()["id"]
    return pid, {n: await _node(client, pid, n, "router", nos) for n, nos in (("b1", "bird"), ("f1", "frr"))}


async def _ping(client, pid, src, dst):
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": src, "dst": dst, "count": 2})
    assert resp.status_code == 200, resp.text
    assert resp.json()["path"] == "emulation" and resp.json()["received"] == 2
    return resp.json()


def _link_address(box):
    """The /29 address `box` was given on its one link network (the ping target of its peer)."""
    nets = box.attrs["NetworkSettings"]["Networks"]
    assert len(nets) == 1, nets
    return next(iter(nets.values()))["IPAddress"]


async def test_ping_frr_to_bird_and_back_and_bird_to_bird_direct(client, lab):
    pid, n = await _mesh(client)
    await _link(client, pid, n["f1"]["interfaces"][0]["id"], n["b1"]["interfaces"][0]["id"])
    await _ping(client, pid, "f1", "b1")
    await _ping(client, pid, "b1", "f1")
    b1, f1 = (lab.store[f"netgeo-{n[k]['id']}"] for k in ("b1", "f1"))
    assert next(e for e in f1.execs if e[0] == "ping")[-1] == _link_address(b1)
    assert next(e for e in b1.execs if e[0] == "ping")[-1] == _link_address(f1)
    assert {c.labels["netgeo.kind"] for c in lab.store.values()} == {"frr", "bird"}

    pid2 = (await client.post("/api/projects", json={"name": "BirdBird"})).json()["id"]
    b1 = await _node(client, pid2, "b1", "router", "bird")
    b2 = await _node(client, pid2, "b2", "router", "bird")
    await _link(client, pid2, b1["interfaces"][0]["id"], b2["interfaces"][0]["id"])
    await _ping(client, pid2, "b1", "b2")


async def test_ping_between_bird_and_frr_through_ovs_uses_one_segment(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdOvs"})).json()["id"]
    b1 = await _node(client, pid, "b1", "router", "bird")
    b2 = await _node(client, pid, "b2", "router", "bird")
    f1 = await _node(client, pid, "f1", "router", "frr")
    sw = await _node(client, pid, "sw", "switch", "ovs", ports=("p1", "p2", "p3"))
    for i, router in enumerate((b1, b2, f1)):
        await _link(client, pid, router["interfaces"][0]["id"], sw["interfaces"][i]["id"])
    await _ping(client, pid, "b1", "b2")
    await _ping(client, pid, "b1", "f1")
    await _ping(client, pid, "f1", "b2")

    def segment(node):
        box = lab.store[f"netgeo-{node['id']}"]
        return [ipaddress.ip_interface(e[3]) for e in box.execs if e[:3] == ["ip", "addr", "add"]]

    ips = [segment(r)[0] for r in (b1, b2, f1)]
    assert len({i.ip for i in ips}) == 3 and len({i.network for i in ips}) == 1  # one subnet, no clash
    b1_ping = next(e for e in lab.store[f"netgeo-{b1['id']}"].execs if e[0] == "ping")
    assert b1_ping[-1] == str(ips[1].ip)
    assert not any(e[0] == "ovs-vsctl" for r in (b1, b2, f1) for e in lab.store[f"netgeo-{r['id']}"].execs)


async def test_ping_rejects_switch_endpoint_but_names_both_routing_kinds(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdBad"})).json()["id"]
    b1 = await _node(client, pid, "b1", "router", "bird")
    sw = await _node(client, pid, "sw", "switch", "ovs")
    await _link(client, pid, b1["interfaces"][0]["id"], sw["interfaces"][0]["id"])
    resp = await client.post(f"/api/lab/{pid}/ping", json={"src": "b1", "dst": "sw", "count": 1})
    assert resp.status_code == 422 and "routing nodes (frr, bird, vyos, srl, eos)" in resp.text
    assert not lab.store


async def test_bird_node_must_be_kind_router(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdKind"})).json()["id"]
    f1 = await _node(client, pid, "f1", "router", "frr")
    bad = await _node(client, pid, "bad", "switch", "bird")
    await _link(client, pid, f1["interfaces"][0]["id"], bad["interfaces"][0]["id"])
    topo = await get_repo().topology(pid)
    with pytest.raises(SimulationError, match="kind must be 'router'"):
        await get_emul_lab_manager()._get(topo)
    assert not lab.store


# --- config push -------------------------------------------------------------
async def test_push_config_validates_then_swaps_then_reconfigures():
    box = BirdBox()
    result = await box_adaptor(box).push_config("b1", "router id 1.1.1.1;\nprotocol device { }\n")
    assert result == {"applied": True, "verified": True}

    path, archive = box.uploads[0]
    assert path == "/etc" and b"router id 1.1.1.1;" in archive
    staged = next(e for e in box.execs if e[:2] == ["bird", "-p"])[-1]
    steps = [e for e in box.execs if e[0] in ("bird", "birdc", "mv")]
    assert steps == [["bird", "-p", "-c", staged], ["mv", staged, BIRD_CONF],
                     [*BIRDC, "configure"], [*BIRDC, "show", "status"]]
    assert box.execs[-1] == ["rm", "-f", staged, f"{staged}.backup"]  # nothing left behind


async def test_push_config_rejected_by_bird_dash_p_never_touches_the_live_file():
    box = BirdBox(fail=[["bird", "-p"]])
    with pytest.raises(RuntimeError, match="rejected"):
        await box_adaptor(box).push_config("b1", "protocol nonsense {")
    assert not any(e[0] == "mv" or e[0] == "birdc" for e in box.execs)
    assert box.execs[-1][:2] == ["rm", "-f"]


async def test_failed_reload_restores_the_previous_file_and_reloads_again():
    box = BirdBox(fail=[[*BIRDC, "configure"]])
    with pytest.raises(RuntimeError, match="rejected"):
        await box_adaptor(box).push_config("b1", "protocol device { }\n")
    moves = [e for e in box.execs if e[0] == "mv"]
    assert moves[0][2] == BIRD_CONF and moves[1][1].endswith(".backup") and moves[1][2] == BIRD_CONF
    assert [e for e in box.execs if e == [*BIRDC, "configure"]] == [[*BIRDC, "configure"]] * 2


async def test_configure_output_without_reconfigure_confirmation_is_a_failure():
    with pytest.raises(RuntimeError, match="rejected"):
        await box_adaptor(BirdBox(configure_out=b"Config file error\n")).push_config("b1", "protocol device { }\n")


async def test_push_config_refuses_bad_input_and_foreign_container():
    with pytest.raises(ValueError, match="CLI"):
        await adaptor_with(FakeClient()).push_config("b1", "x", "yaml")
    with pytest.raises(ValueError, match="nonempty"):
        await box_adaptor(BirdBox()).push_config("b1", "   ")
    foreign = BirdBox()
    foreign.labels["netgeo.project"] = "other"
    with pytest.raises(PermissionError, match="ownership"):
        await box_adaptor(foreign).push_config("b1", "protocol device { }")
    assert not foreign.execs and not foreign.uploads


async def test_api_apply_pushes_the_generated_bird_template(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdApply"})).json()["id"]
    body = {"project_id": pid, "name": "b1", "kind": "router", "nos": "bird", "mode": "emul",
            "interfaces": [{"id": "", "node_id": "", "name": "eth1", "ip": []}],
            "intent": {"ospf": {"router_id": "1.1.1.1", "networks": [{"prefix": "10.0.0.0/24", "area": 0}]},
                       "static_routes": [{"prefix": "192.0.2.0/24", "next_hop": "10.0.0.2"}]}}
    node = (await client.post("/api/nodes", json=body)).json()
    art = await client.post("/api/configs/generate", json={"node_id": node["id"]})
    assert art.status_code == 201, art.text
    text = art.json()["content"]
    assert art.json()["vendor"] == "bird"
    assert "router id 1.1.1.1;" in text and "route 192.0.2.0/24 via 10.0.0.2;" in text
    assert "protocol ospf v2 netgeo" in text and "area 0.0.0.0 {" in text

    resp = await client.post(f"/api/projects/{pid}/nodes/{node['id']}/configs/{art.json()['id']}/apply")
    assert resp.status_code == 200, resp.text
    assert resp.json()["applied"] is True and resp.json()["verified"] is True
    execs = lab.store[f"netgeo-{node['id']}"].execs
    assert [e[1:3] for e in execs if e[0] == "bird"] == [["-p", "-c"]]
    assert [*BIRDC, "configure"] in execs


async def test_api_apply_refuses_artifact_of_another_vendor(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdVendor"})).json()["id"]
    node = await _node(client, pid, "b1", "router", "bird")
    art = await client.post("/api/configs/generate", json={"node_id": node["id"], "vendor": "frr"})
    resp = await client.post(f"/api/projects/{pid}/nodes/{node['id']}/configs/{art.json()['id']}/apply")
    assert resp.status_code == 422 and "own routing kind (frr, bird, vyos, srl, eos)" in resp.text
    assert not lab.store


# --- console / PTY / capture -------------------------------------------------
async def test_console_command_uses_birdc():
    box = BirdBox()
    await box_adaptor(box).command("b1", "show protocols all")
    assert box.execs == [[*BIRDC, "show", "protocols", "all"]]
    with pytest.raises(ValueError, match="one nonempty"):
        await box_adaptor(box).command("b1", "show a\nshow b")


async def test_manager_routes_console_to_a_bird_node(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdCli"})).json()["id"]
    b1 = await _node(client, pid, "b1", "router", "bird")
    topo = await get_repo().topology(pid)
    await get_emul_lab_manager().command(topo, b1["id"], "show status")
    assert [*BIRDC, "show", "status"] in lab.store[f"netgeo-{b1['id']}"].execs


async def test_pty_opens_birdc_for_bird_and_vtysh_for_frr(monkeypatch):
    opened = []

    class FakePty:
        @staticmethod
        def open(container, argv, cols, rows, connect):
            opened.append(argv)
            return object()

    monkeypatch.setattr("engine.emulation.podman_adaptor.PtyExec", FakePty)
    frr = BirdBox("netgeo-f1")
    frr.labels["netgeo.kind"] = "frr"
    await adaptor_with(FakeClient([BirdBox(), frr]), lease_guard=lambda: True).open_pty("b1")
    await adaptor_with(FakeClient([BirdBox(), frr]), lease_guard=lambda: True).open_pty("f1")
    assert opened == [BIRDC, ["vtysh"]]


async def test_pty_supported_for_bird_not_for_ovs(client, monkeypatch):
    pid = (await client.post("/api/projects", json={"name": "BirdPty"})).json()["id"]
    b1 = await _node(client, pid, "b1", "router", "bird")
    sw = await _node(client, pid, "sw", "switch", "ovs")
    topo = await get_repo().topology(pid)
    monkeypatch.setattr("app.services.emul_lab.socket_reachable", lambda: True)
    manager = EmulLabManager()
    assert manager.pty_supported(topo, b1["id"]) and not manager.pty_supported(topo, sw["id"])


async def test_capture_on_bird_is_a_clear_422_without_building_a_lab(client, lab):
    pid = (await client.post("/api/projects", json={"name": "BirdCap"})).json()["id"]
    b1 = await _node(client, pid, "b1", "router", "bird")
    f1 = await _node(client, pid, "f1", "router", "frr")
    await _link(client, pid, f1["interfaces"][0]["id"], b1["interfaces"][0]["id"])
    resp = await client.post(f"/api/lab/{pid}/emul-captures", json={
        "node_id": b1["id"], "interface_id": b1["interfaces"][0]["id"]})
    assert resp.status_code == 422 and BIRD_CAPTURE_UNSUPPORTED in resp.text
    assert not lab.store
