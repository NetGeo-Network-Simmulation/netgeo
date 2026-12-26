"""PostgresRepository keeps every field MemoryRepository persists (state.json parity).

The mapping tests run against sync SQLite, so they need no Postgres. The repository
round-trip needs ``aiosqlite`` (not a project dependency) and skips without it. Neither is
a live-Postgres test: the store is not wired into ``get_repo()``.
"""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import (
    Activity,
    Cable,
    ConfigArtifact,
    FiberPath,
    GradeResult,
    ImportSnapshot,
    Interface,
    Link,
    Node,
    PowerFeed,
    Project,
    Rack,
    RfStudy,
    Scenario,
    Site,
    TelemetrySample,
)
from app.store import memory
from app.store import postgres as pg

COLUMN_MODELS = {Project: pg.ProjectRow, Node: pg.NodeRow, Link: pg.LinkRow,
                 Scenario: pg.ScenarioRow, ConfigArtifact: pg.ConfigRow}

NODE = Node(
    id="n1", project_id="p", name="core", kind="router", nos="srl", nos_type="ixr-6e", mode="emul",
    x=1.5, y=2.5, lat=-2.98, lon=104.75, status="running", config_ref="c1",
    radio={"tx_power_dbm": 23.0, "max_range_m": 900.0},
    interfaces=[Interface(id="i1", node_id="n1", name="ethernet-1/1")],
    rack_id="r1", ru_start=3, ru_span=2, site_id="s1", intent={"ospf": {"area": 0}},
    device_type_id="routers:x", mount={"type": "pole", "height_agl_m": 12.0},
    installed_modules=[{"part": "sfp-10g", "port": "ethernet-1/1", "occupies": ["1"], "licenses": ["L"],
                        "prev_speed": 1000}],
)

LINK = Link(id="l1", project_id="p", a_iface="i1", b_iface="i2", type="fiber", bandwidth=10000, delay=1.5,
            loss=0.01, mtu=9000, status="down")

WHEN = datetime(2026, 1, 2, 3, 4, 5)  # noqa: DTZ001  # naive: SQLite drops tzinfo, Postgres timestamptz keeps it
SAMPLES = [
    Project(id="p", name="P", description="d", version=3, mode="mixed", created_at=WHEN),
    NODE,
    LINK,
    Scenario(id="sc", project_id="p", name="s", steps=[{"order": 1, "action": "ping", "params": {"a": 1}}],
             expected_outcomes=["ok"]),
    ConfigArtifact(id="c1", node_id="n1", vendor="srl", content="set /", generated_at=WHEN),
]

SITE = Site(id="s1", project_id="p", name="DC", region="r", lat=-3.0, lon=104.7, structure_type="monopole",
            mount_location="rooftop", camouflage=True, height_agl_m=30.0)
RACK = Rack(id="r1", project_id="p", site_id="s1", name="rk", ru_height=24, enclosure_profile="rittal")
CABLE = Cable(id="cb", project_id="p", link_id="l1", media="cat6", length_m=12.5, label="x",
              transceivers=({"vendor": "v", "sku": "s", "connector": "lc-duplex", "head_family": "sfp-lc"}, None),
              cable_profile="prof", stock_length_m=15.0)
SNAPSHOT = ImportSnapshot(id="im", node_id="n1", project_id="p", vendor="srl", text="cfg")
FEED = PowerFeed(id="pf", project_id="p", from_node_id="n1", from_outlet="iec-c19", from_outlet_group="b2",
                 to_node_id="n2", to_psu="psu1", side="B", phase="L2", label="B feed")
DOCS = [
    SITE, RACK, CABLE, FEED,
    FiberPath(id="f1", project_id="p", name="path",
              elements=[{"kind": "splitter", "split_ratio": 8, "loss_db": 10.5, "label": "s"}]),
    RfStudy(id="rf", project_id="p", name="st", kind="coverage", request={"a": 1}, result={"b": [2]}),
    Activity(id="a1", name="act", instructions="do", initial={"x": 1}, answer={"y": 2}, locked_ui=["palette"],
             checks=[{"kind": "ping", "weight": 2.0, "node": "a", "peer": "b"}], time_limit_s=600),
    GradeResult(id="g1", activity_id="a1", student="me", score_pct=50.0, earned_weight=1.0, total_weight=2.0,
                elapsed_s=12.0, within_time=True,
                items=[{"label": "l", "passed": True, "weight": 1.0, "reason": "r"}]),
    SNAPSHOT,
    TelemetrySample(iface_id="i1", project_id="p", node_id="n1", oper_status="up", in_bps=1.0, ts=WHEN),
]


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    pg.Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_every_memory_persisted_entity_has_a_postgres_home():
    homes = set(COLUMN_MODELS) | set(pg._DOCS)
    assert {model for _, model, _ in memory._PERSISTED} <= homes


@pytest.mark.parametrize("model_cls", COLUMN_MODELS)
def test_column_model_has_a_column_per_field(model_cls):
    cols = {c.name for c in COLUMN_MODELS[model_cls].__table__.columns}
    assert set(model_cls.model_fields) <= cols, "field with no column would be dropped"


@pytest.mark.parametrize("model", SAMPLES, ids=lambda m: type(m).__name__)
def test_column_model_round_trips(session, model):
    row_cls = COLUMN_MODELS[type(model)]
    session.add(pg._row(row_cls, model))
    session.commit()
    session.expire_all()
    assert pg._out(type(model), session.get(row_cls, model.id)) == model


@pytest.mark.parametrize("model", DOCS, ids=lambda m: type(m).__name__)
def test_document_model_round_trips(session, model):
    row = pg._doc_row(model)
    session.add(row)
    session.commit()
    session.expire_all()
    key = getattr(model, pg._DOCS[type(model)][1][0])
    assert pg._doc_out(type(model), session.get(type(row), key)) == model


def test_installed_modules_none_and_empty_stay_distinct(session):
    for nid, mods in (("none", None), ("empty", [])):
        session.add(pg._row(pg.NodeRow, NODE.model_copy(update={"id": nid, "installed_modules": mods})))
    session.commit()
    session.expire_all()
    assert pg._node_out(session.get(pg.NodeRow, "none")).installed_modules is None
    assert pg._node_out(session.get(pg.NodeRow, "empty")).installed_modules == []


def test_model_field_without_column_fails_loudly():
    class Extra(Node):
        brand_new: int = 1

    with pytest.raises(TypeError):
        pg._row(pg.NodeRow, Extra(id="x", project_id="p", name="x"))


@pytest.mark.asyncio
async def test_repository_round_trip_through_the_async_surface():
    pytest.importorskip("aiosqlite")
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(pg.Base.metadata.create_all)
    repo = pg.PostgresRepository(async_sessionmaker(engine, expire_on_commit=False))

    proj = await repo.create_project("P")
    node = NODE.model_copy(update={"project_id": proj.id})
    await repo.add_node(node)
    assert await repo.get_node(node.id) == node
    dup = await repo.add_node(node.model_copy(update={"id": "n2", "interfaces": []}))
    assert dup.name == "core1"  # the store keeps names unique

    cleared = await repo.update_node(node.id, {"lat": None, "mount": None, "ru_start": 5, "installed_modules": []})
    assert (cleared.lat, cleared.mount, cleared.ru_start, cleared.installed_modules) == (None, None, 5, [])
    assert cleared.nos_type == "ixr-6e" and cleared.radio == node.radio  # untouched fields survive a patch

    link = await repo.add_link(LINK.model_copy(update={"project_id": proj.id}))
    site = await repo.add_site(SITE.model_copy(update={"project_id": proj.id}))
    await repo.add_rack(RACK.model_copy(update={"project_id": proj.id}))
    await repo.add_cable(CABLE.model_copy(update={"project_id": proj.id, "link_id": link.id}))
    assert (await repo.update_site(site.id, {"height_agl_m": 40.0})).height_agl_m == 40.0
    other = await repo.add_node(NODE.model_copy(update={"id": "n3", "project_id": proj.id, "interfaces": [], "name": "pdu"}))
    feed = await repo.add_power_feed(FEED.model_copy(update={"project_id": proj.id, "from_node_id": node.id, "to_node_id": other.id}))
    assert (await repo.update_power_feed(feed.id, {"side": "A"})).side == "A"
    assert [f.id for f in (await repo.export_project(proj.id))["power_feeds"]] == ["pf"]
    with pytest.raises(memory.NotFound):
        await repo.add_power_feed(FEED.model_copy(update={"id": "bad", "to_node_id": "ghost"}))

    topo = await repo.topology(proj.id)
    assert topo.project.mode == "pure-emul"  # derived from the nodes, never stored
    assert [s.id for s in topo.sites] == ["s1"] and [r.id for r in topo.racks] == ["r1"]
    assert [c.id for c in topo.cables] == ["cb"]
    assert topo.links[0].delay > link.delay  # cable propagation folded in, as MemoryRepository does

    await repo.save_import_snapshot(SNAPSHOT.model_copy(update={"project_id": proj.id, "text": "v1"}))
    await repo.save_import_snapshot(SNAPSHOT.model_copy(update={"project_id": proj.id, "text": "v2"}))
    assert (await repo.get_import_snapshot("n1")).text == "v2"

    await repo.delete_node(node.id)  # cascades link, cable, snapshot
    assert (await repo.export_project(proj.id))["cables"] == []
    assert await repo.get_import_snapshot("n1") is None
    assert await repo.list_power_feeds(proj.id) == []  # the feed went with its node
    await repo.delete_project(proj.id)
    with pytest.raises(memory.NotFound):
        await repo.get_project(proj.id)
    await engine.dispose()


def test_migrations_match_the_orm():
    """0002 creates the tables; later migrations ADD COLUMN to them (0003 power_state) or CREATE a new one (0004 power_feeds)."""
    folder = Path(__file__).resolve().parents[2] / "infra" / "db" / "migrations"
    later = "\n".join(p.read_text(encoding="utf-8") for p in sorted(folder.glob("00[0-9][0-9]_*.up.sql"))
                      if not p.name.startswith(("0001", "0002")))
    sql = (folder / "0002_store_full_model.up.sql").read_text(encoding="utf-8") + later
    for table in pg.Base.metadata.sorted_tables:
        block = re.search(rf"CREATE TABLE IF NOT EXISTS {table.name} \((.*?)\n\);", sql, re.DOTALL)
        assert block, f"migration lacks table {table.name}"
        declared = {line.split()[0] for line in block.group(1).splitlines()
                    if line.strip() and not line.strip().startswith(("PRIMARY", "FOREIGN"))}
        for alter in re.finditer(rf"ALTER TABLE {table.name}\s+(.*?);", later, re.DOTALL):
            declared |= set(re.findall(r"ADD COLUMN IF NOT EXISTS (\w+)", alter.group(1)))
        assert declared == {c.name for c in table.columns}, table.name
