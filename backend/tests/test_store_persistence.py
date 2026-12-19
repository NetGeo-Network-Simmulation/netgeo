"""S2 PERSIST-01: MemoryRepository must survive a backend restart.

Uses an explicit ``state_path`` (never the real ``~/.config/netgeo/``) so
these tests stay hermetic — see conftest's NETGEO_STATE_STORE="" default too.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

from app.models import Node, Site
from app.store.memory import MemoryRepository, NotFound


async def test_restart_reloads_identical_entities(tmp_path):
    """Create project/site/node, drop the repo, reload from the same file."""
    state_file = tmp_path / "state.json"
    repo1 = MemoryRepository(state_path=state_file)

    proj = await repo1.create_project("Lab", "desc")
    site = await repo1.add_site(Site(id="s1", project_id=proj.id, name="HQ"))
    node = await repo1.add_node(Node(id="n1", project_id=proj.id, name="Edge1", site_id=site.id))

    # Simulate a process restart: throw away the instance, load a fresh one
    # pointed at the same file.
    repo2 = MemoryRepository(state_path=state_file)

    got_proj = await repo2.get_project(proj.id)
    got_site = await repo2.get_site(site.id)
    got_node = await repo2.get_node(node.id)
    assert got_proj.id == proj.id and got_proj.name == "Lab"
    assert got_site.id == site.id and got_site.name == "HQ"
    assert got_node.id == node.id and got_node.site_id == site.id


async def test_node_device_type_id_persists_across_restart(tmp_path):
    """N4: a node created from the device library keeps its device_type_id
    after a save/reload — the rack faceplate needs it to still be there."""
    state_file = tmp_path / "state.json"
    repo1 = MemoryRepository(state_path=state_file)

    proj = await repo1.create_project("Lab", "desc")
    node = await repo1.add_node(
        Node(
            id="n1",
            project_id=proj.id,
            name="sw1",
            device_type_id="switches:cisco-c9300-48p-access",
        )
    )
    assert node.device_type_id == "switches:cisco-c9300-48p-access"

    repo2 = MemoryRepository(state_path=state_file)
    got_node = await repo2.get_node(node.id)
    assert got_node.device_type_id == "switches:cisco-c9300-48p-access"


async def test_site_structure_fields_persist_across_restart(tmp_path):
    """Slice 4: structure_type/mount_location/camouflage/height_agl_m survive
    a save/reload, same pattern as device_type_id above."""
    state_file = tmp_path / "state.json"
    repo1 = MemoryRepository(state_path=state_file)

    proj = await repo1.create_project("Lab", "desc")
    site = await repo1.add_site(
        Site(
            id="s1",
            project_id=proj.id,
            name="Tower-1",
            structure_type="guyed-mast",
            mount_location="ground",
            camouflage=True,
            height_agl_m=60.0,
        )
    )
    assert site.structure_type == "guyed-mast"

    repo2 = MemoryRepository(state_path=state_file)
    got_site = await repo2.get_site(site.id)
    assert got_site.structure_type == "guyed-mast"
    assert got_site.mount_location == "ground"
    assert got_site.camouflage is True
    assert got_site.height_agl_m == 60.0


async def test_legacy_node_without_device_type_id_field_still_loads(tmp_path):
    """A state.json written before N4 has no `device_type_id` key at all on
    its node entries — must load fine, defaulting to None, not crash."""
    state_file = tmp_path / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "_projects": [{"id": "p1", "name": "Lab", "description": ""}],
                "_nodes": [{"id": "n1", "project_id": "p1", "name": "Edge1"}],
            }
        ),
        encoding="utf-8",
    )

    repo = MemoryRepository(state_path=state_file)

    node = await repo.get_node("n1")
    assert node.device_type_id is None


async def test_legacy_node_and_site_without_outdoor_fields_still_load(tmp_path):
    """A state.json written before the outdoor-placement vocabulary has no
    `mount`/`structure_type` keys at all — must load fine, defaulting to None."""
    state_file = tmp_path / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "_projects": [{"id": "p1", "name": "Lab", "description": ""}],
                "_sites": [{"id": "s1", "project_id": "p1", "name": "HQ"}],
                "_nodes": [{"id": "n1", "project_id": "p1", "name": "Edge1"}],
            }
        ),
        encoding="utf-8",
    )

    repo = MemoryRepository(state_path=state_file)

    node = await repo.get_node("n1")
    site = await repo.get_site("s1")
    assert node.mount is None
    assert site.structure_type is None


async def test_node_mount_persists_across_restart(tmp_path):
    state_file = tmp_path / "state.json"
    repo1 = MemoryRepository(state_path=state_file)

    proj = await repo1.create_project("Lab", "desc")
    node = await repo1.add_node(
        Node(
            id="n1",
            project_id=proj.id,
            name="rru1",
            mount={"type": "pole", "height_agl_m": 9.0},
        )
    )
    assert node.mount.type == "pole"

    repo2 = MemoryRepository(state_path=state_file)
    got_node = await repo2.get_node(node.id)
    assert got_node.mount.type == "pole"
    assert got_node.mount.height_agl_m == 9.0


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows has no POSIX mode bits: os.chmod(0o600) only toggles read-only and st_mode reads back 0o666",
)
async def test_state_file_is_atomic_and_0600(tmp_path):
    state_file = tmp_path / "state.json"
    repo = MemoryRepository(state_path=state_file)
    await repo.create_project("P")

    assert state_file.is_file()
    assert not state_file.with_suffix(".tmp").exists()  # no half-written temp left behind
    assert (os.stat(state_file).st_mode & 0o777) == 0o600


async def test_corrupt_state_file_starts_empty_and_warns(tmp_path, caplog):
    state_file = tmp_path / "state.json"
    state_file.write_text("{not valid json", encoding="utf-8")

    with caplog.at_level("WARNING"):
        repo = MemoryRepository(state_path=state_file)

    assert await repo.list_projects() == []
    assert any("corrupt" in r.message for r in caplog.records)
    # corrupt file is rescued to state.corrupt-<UTC timestamp>, not silently overwritten later
    (corrupt_file,) = tmp_path.glob("state.corrupt-*")
    assert not state_file.exists()
    assert corrupt_file.read_text(encoding="utf-8") == "{not valid json"

    # A later mutation writes a fresh state.json without touching the rescue copy.
    await repo.create_project("P")
    assert state_file.is_file()
    assert corrupt_file.read_text(encoding="utf-8") == "{not valid json"


async def test_second_corruption_never_overwrites_first_backup(tmp_path):
    state_file = tmp_path / "state.json"
    for text in ("{first", "{second"):
        state_file.write_text(text, encoding="utf-8")
        MemoryRepository(state_path=state_file)
    assert sorted(p.read_text() for p in tmp_path.glob("state.corrupt-*")) == ["{first", "{second"]


async def test_unknown_field_on_one_entity_does_not_hide_the_others(tmp_path):
    """Audit #6: rollback after a newer release wrote an extra field must not empty the app."""
    state_file = tmp_path / "state.json"
    state_file.write_text(
        json.dumps(
            {
                "_projects": [
                    {"id": "p1", "name": "Lab", "description": "", "from_the_future": 1},
                    {"id": "p2", "name": "Other"},
                ],
                "_nodes": [
                    {"id": "n1", "project_id": "p2", "name": "R1",
                     "interfaces": [{"id": "i1", "node_id": "n1", "name": "eth0", "new_iface_field": True}]},
                    {"id": "bad", "name": "no project_id"},  # truly broken -> only this one is skipped
                ],
            }
        ),
        encoding="utf-8",
    )

    repo = MemoryRepository(state_path=state_file)

    assert {p.id for p in await repo.list_projects()} == {"p1", "p2"}
    assert (await repo.get_node("n1")).interfaces[0].name == "eth0"
    with pytest.raises(NotFound):
        await repo.get_node("bad")
    assert list(tmp_path.glob("state.corrupt-*"))  # the original is kept for the skipped entity


async def test_missing_state_file_starts_empty_silently(tmp_path, caplog):
    state_file = tmp_path / "does-not-exist.json"
    with caplog.at_level("WARNING"):
        repo = MemoryRepository(state_path=state_file)
    assert await repo.list_projects() == []
    assert caplog.records == []


async def test_state_path_none_disables_persistence(tmp_path):
    """Empty NETGEO_STATE_STORE (test default) means no file is ever written."""
    repo = MemoryRepository(state_path="")
    await repo.create_project("P")
    assert list(tmp_path.iterdir()) == []


# --- ADF-01 (#8): orphan link pruning ------------------------------------------
def _two_nodes(pid):
    from app.models import Interface
    return [Node(id=n, project_id=pid, name=n, interfaces=[Interface(id=f"{n}-e0", node_id=n, name="e0")])
            for n in ("a", "b")]


async def test_delete_node_prunes_its_links(tmp_path):
    from app.models import Link
    repo = MemoryRepository(state_path=tmp_path / "s.json")
    p = await repo.create_project("P")
    for n in _two_nodes(p.id):
        await repo.add_node(n)
    await repo.add_link(Link(id="l1", project_id=p.id, a_iface="a-e0", b_iface="b-e0"))
    await repo.delete_node("a")
    assert (await repo.topology(p.id)).links == []


async def test_removing_interface_prunes_link(tmp_path):
    from app.models import Link
    repo = MemoryRepository(state_path=tmp_path / "s.json")
    p = await repo.create_project("P")
    for n in _two_nodes(p.id):
        await repo.add_node(n)
    await repo.add_link(Link(id="l1", project_id=p.id, a_iface="a-e0", b_iface="b-e0"))
    await repo.update_node("a", {"interfaces": []})
    assert (await repo.topology(p.id)).links == []


async def test_load_prunes_dangling_link_and_reports_count(tmp_path):
    from app.models import Link
    f = tmp_path / "s.json"
    repo = MemoryRepository(state_path=f)
    p = await repo.create_project("P")
    for n in _two_nodes(p.id):
        await repo.add_node(n)
    await repo.add_link(Link(id="ok", project_id=p.id, a_iface="a-e0", b_iface="b-e0"))
    data = json.loads(f.read_text())
    data["_links"].append({**data["_links"][0], "id": "ghost", "b_iface": "gone"})
    f.write_text(json.dumps(data))
    r2 = MemoryRepository(state_path=f)
    assert r2.pruned_on_load == 1
    assert [l.id for l in (await r2.topology(p.id)).links] == ["ok"]
    assert MemoryRepository(state_path=f).pruned_on_load == 0  # idempotent, and persisted


async def test_delete_node_frees_neighbour_port_and_drops_configs(tmp_path):
    from app.models import ConfigArtifact, Link
    repo = MemoryRepository(state_path=tmp_path / "s.json")
    p = await repo.create_project("P")
    for n in _two_nodes(p.id):
        await repo.add_node(n)
    await repo.add_link(Link(id="l1", project_id=p.id, a_iface="a-e0", b_iface="b-e0"))
    repo._mark_iface("b-e0", "l1")  # what the link API does on create
    await repo.add_config(ConfigArtifact(id="c1", node_id="a", vendor="x", content="hostname a"))
    await repo.delete_node("a")
    assert (await repo.get_node("b")).interfaces[0].peer_link_id is None
    assert await repo.configs_for_node("a") == []
    assert "c1" not in repo._configs


# --- Audit must-fix #1: failed saves are visible, server composes persist state ---
async def test_failed_save_is_reported_and_logged(caplog):
    repo = MemoryRepository(state_path=f"{__file__}/nope/state.json")  # under a regular file: unwritable on every OS
    with caplog.at_level("ERROR"):
        await repo.create_project("lost")  # still no crash
    st = repo.save_status()
    assert st["last_save_ok"] is False and st["error"]
    assert any(r.levelname == "ERROR" for r in caplog.records)


async def test_health_reports_store(client):
    body = (await client.get("/api/health")).json()
    assert body["store"]["last_save_ok"] is True


def test_server_composes_persist_state_in_shared_volume():
    import pathlib

    import yaml

    infra = pathlib.Path(__file__).resolve().parents[2] / "infra"
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        env = yaml.safe_load((infra / name).read_text())["services"]["backend"]["environment"]
        assert env["NETGEO_STATE_STORE"] == "/var/lib/netgeo/state.json"


def test_prod_compose_runs_single_backend_replica():
    import pathlib

    import yaml

    p = pathlib.Path(__file__).resolve().parents[2] / "infra" / "docker-compose.prod.yml"
    assert yaml.safe_load(p.read_text())["services"]["backend"]["deploy"]["replicas"] == 1


# --- P0 (QA 1.3.0-RC2): an acknowledged create must be on disk before add_node returns ---
async def test_acknowledged_creates_are_durable_with_default_debounce(tmp_path):
    import asyncio

    state_file = tmp_path / "state.json"
    repo = MemoryRepository(state_path=state_file, flush_interval=1.0)  # production default
    proj = await repo.create_project("Lab")
    nodes = await asyncio.gather(
        *(repo.add_node(Node(id=f"n{i}", project_id=proj.id, name=f"PA-{i}")) for i in range(9))
    )
    # lab writeback racing creates, then a "kill": no flush(), read straight from a fresh repo
    await repo.update_node("n0", {"name": "renamed"})
    await repo.add_node(Node(id="late", project_id=proj.id, name="late"))
    fresh = MemoryRepository(state_path=state_file)
    names = {n.name for n in fresh.project_nodes(proj.id)}
    assert {n.name for n in nodes} <= names | {"PA-0"} and "late" in names and len(names) == 10
