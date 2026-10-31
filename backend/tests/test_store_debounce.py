"""Audit must-fix #3: persistence is debounced (<=1 write/s), flushed on demand/shutdown."""
from __future__ import annotations

import json
import os
import time

from app.models import ConfigArtifact, Node
from app.store import memory as mem
from app.store.memory import MemoryRepository


def _count_writes(monkeypatch):
    calls = []
    real = mem.write_private_text
    monkeypatch.setattr(mem, "write_private_text", lambda p, t: (calls.append(1), real(p, t))[1])
    return calls


async def test_burst_of_edits_is_coalesced(tmp_path, monkeypatch):
    calls = _count_writes(monkeypatch)
    repo = MemoryRepository(state_path=tmp_path / "s.json", flush_interval=0.3)
    proj = await repo.create_project("p")
    for i in range(50):
        await repo.add_node(Node(id=f"n{i}", project_id=proj.id, name=f"R{i}"))
    time.sleep(0.8)  # noqa: ASYNC251  # blocking on purpose: lets the debounce timer thread fire
    assert len(calls) <= 3  # 51 edits, not 51 full rewrites
    repo.flush()
    assert len(json.loads((tmp_path / "s.json").read_text())["_nodes"]) == 50


async def test_flush_persists_pending_edits(tmp_path):
    repo = MemoryRepository(state_path=tmp_path / "s.json", flush_interval=60)
    proj = await repo.create_project("p")
    await repo.create_project("q")  # second edit lands inside the wait window
    repo.flush()  # what the lifespan shutdown calls
    assert {p.id for p in await MemoryRepository(state_path=tmp_path / "s.json").list_projects()} >= {proj.id}
    assert len(await MemoryRepository(state_path=tmp_path / "s.json").list_projects()) == 2


async def test_failed_flush_keeps_old_file(tmp_path, monkeypatch):
    path = tmp_path / "s.json"
    repo = MemoryRepository(state_path=path, flush_interval=60)
    await repo.create_project("p")
    repo.flush()
    before = path.read_text()
    await repo.create_project("q")
    monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("disk full")))
    repo.flush()
    assert path.read_text() == before and not list(tmp_path.glob("*.tmp"))
    assert repo.save_status()["last_save_ok"] is False
    monkeypatch.undo()
    repo.flush()  # still dirty -> retried
    assert len(json.loads(path.read_text())["_projects"]) == 2


async def test_add_config_skips_identical_content(tmp_path):
    repo = MemoryRepository(state_path=None)
    a = ConfigArtifact(id="c1", node_id="n", vendor="cisco", content="hostname R1")
    b = ConfigArtifact(id="c2", node_id="n", vendor="cisco", content="hostname R1")
    c = ConfigArtifact(id="c3", node_id="n", vendor="cisco", content="hostname R2")
    assert (await repo.add_config(a)).id == "c1"
    assert (await repo.add_config(b)).id == "c1"
    assert (await repo.add_config(c)).id == "c3"
    assert [x.id for x in await repo.configs_for_node("n")] == ["c1", "c3"]
