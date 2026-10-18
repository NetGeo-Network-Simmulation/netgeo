"""VB-2: saved nodes keep resolving when a core category pack and its vendor bundle swap places.

Alias rule: `<pack>:<id>` (category pack) and `<vendor>:<id>` (its vendor bundle) are one device. The loader's
dedupe lists it once (core wins); a node saved against either id resolves to the one listed device, at project
load, on project import, and in the backend lookups (`device_index`).
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.api import device_types as dt
from app.api import modules, projects
from app.models.schemas import Node
from app.services import archive as archive_svc
from app.services.device_pack_archive import install_archive
from app.store.memory import MemoryRepository

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_vendor_pack as bvp  # noqa: E402

PACKS = ROOT / "network/devices/packs"
VENDOR = "cisco"
BUNDLE = json.loads((ROOT / f"network/devices/bundles/{VENDOR}.json").read_text(encoding="utf-8"))
PACK, BARE = BUNDLE["devices"][0].split(":", 1)
CORE, BUNDLED = f"{PACK}:{BARE}", f"{VENDOR}:{BARE}"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(dt, "_PACKS_DIR", PACKS)
    monkeypatch.setattr(dt, "_USER_PACKS_DIR", tmp_path / "installed")
    monkeypatch.setattr(dt, "_USER_PACKS_STATE_FILE", tmp_path / "installed/enabled.json")
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "bundled-state.json")
    monkeypatch.setattr(dt, "get_repo", lambda: SimpleNamespace(_nodes={}))
    install_archive(bvp.build(VENDOR, "public", tmp_path / "out"), tmp_path / "installed", set())
    dt._set_pack_enabled(VENDOR, True)
    return tmp_path


def core(on: bool) -> None:
    packs = {r.split(":", 1)[0] for r in BUNDLE["devices"]}
    dt._save_pack_overrides({p: on for p in packs}, dt._PACKS_STATE_FILE)


def listed() -> list[str]:
    return [t.id for t in asyncio.run(dt.list_device_types()) if t.id.endswith(":" + BARE) and t.id.split(":")[0] in (PACK, VENDOR)]


def save_node(state: Path, device_type_id: str) -> tuple[str, str]:
    repo = MemoryRepository(state)
    project = asyncio.run(repo.create_project("p"))
    node = asyncio.run(repo.add_node(Node(id="n1", project_id=project.id, name="r1", kind="router", device_type_id=device_type_id)))
    return project.id, node.id


def reload(state: Path) -> Node:
    return asyncio.run(MemoryRepository(state).get_node("n1"))


def test_bundle_id_saved_then_core_pack_wins_the_dedupe(env):
    core(False)
    assert listed() == [BUNDLED]
    save_node(env / "state.json", BUNDLED)
    core(True)
    assert listed() == [CORE]
    assert reload(env / "state.json").device_type_id == CORE
    assert dt.device_index()[BUNDLED] is not None and dt.device_index()[BUNDLED].id == CORE


def test_core_id_saved_then_only_the_bundle_lists_the_device(env):
    core(True)
    save_node(env / "state.json", CORE)
    core(False)
    assert listed() == [BUNDLED]
    assert reload(env / "state.json").device_type_id == BUNDLED
    assert dt.device_index()[CORE].id == BUNDLED


def test_an_id_that_is_already_listed_or_unknown_is_left_alone(env):
    core(True)
    save_node(env / "a.json", CORE)
    assert reload(env / "a.json").device_type_id == CORE
    save_node(env / "b.json", "nosuchpack:nosuchdevice")
    assert reload(env / "b.json").device_type_id == "nosuchpack:nosuchdevice"
    assert "nosuchpack:nosuchdevice" not in dt.device_index()
    core(False)
    dt._set_pack_enabled(VENDOR, False)  # neither namespace lists the device: nothing to resolve to
    assert listed() == [] and CORE not in dt.device_index() and BUNDLED not in dt.device_index()
    assert reload(env / "a.json").device_type_id == CORE


def test_backend_lookups_resolve_the_alias(env):
    core(True)
    node = Node(id="n", project_id="p", name="r", kind="router", device_type_id=BUNDLED)
    assert modules._device(node).id == CORE


@pytest.mark.parametrize("saved, now_core, expected", [(BUNDLED, True, CORE), (CORE, False, BUNDLED)])
def test_project_import_resolves_the_alias(env, saved, now_core, expected):
    core(not now_core)
    pid, _ = save_node(env / "export.json", saved)
    body = archive_svc.build_archive(asyncio.run(MemoryRepository(env / "export.json").export_project(pid)))
    core(now_core)
    target = MemoryRepository(env / "target.json")
    project = asyncio.run(projects.import_archive(body, target))
    assert [n.device_type_id for n in target._nodes.values() if n.project_id == project.id] == [expected]
