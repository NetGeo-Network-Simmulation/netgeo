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
    await repo.add_node(Node(id="n0", project_id=proj.id, name="R0"))  # creates are write-through
    calls.clear()
    for i in range(50):  # drag/writeback-style edits are the coalesced path
        await repo.update_node("n0", {"x": float(i)})
    time.sleep(0.8)  # noqa: ASYNC251  # blocking on purpose: lets the debounce timer thread fire
    assert len(calls) <= 3  # 50 edits, not 50 full rewrites
    repo.flush()
    assert json.loads((tmp_path / "s.json").read_text())["_nodes"][0]["x"] == 49.0


async def test_flush_persists_pending_edits(tmp_path):
    repo = MemoryRepository(state_path=tmp_path / "s.json", flush_interval=60)
    proj = await repo.create_project("p")
    await repo.create_project("q")  # second edit lands inside the wait window
    repo.flush()  # what the lifespan shutdown calls
    assert {p.id for p in await MemoryRepository(state_path=tmp_path / "s.json").list_projects()} >= {proj.id}
    assert len(await MemoryRepository(state_path=tmp_path / "s.json").list_projects()) == 2


async def test_failed_flush_keeps_old_file(tmp_path, monkeypatch):
    path = tmp_path / "s.json"
    # flush_interval=0: every save flushes synchronously, so no state-flush worker
    # thread exists. With a worker, the lazy edit woke it and its own (failing) flush
    # could still be mid-write, its .tmp on disk, while the asserts below ran (the
    # 1-in-3 flake); the worker path itself is covered by test_burst_of_edits_is_coalesced.
    repo = MemoryRepository(state_path=path, flush_interval=0)
    await repo.create_project("p")
    await repo.add_node(Node(id="n1", project_id=(await repo.list_projects())[0].id, name="R"))
    before = path.read_text()
    monkeypatch.setattr(os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("disk full")))
    await repo.update_node("n1", {"x": 5.0})   # its flush fails
    repo.flush()                               # and so does an explicit one
    assert path.read_text() == before and not list(tmp_path.glob("*.tmp"))
    assert repo.save_status()["last_save_ok"] is False
    monkeypatch.undo()
    repo.flush()  # still dirty -> retried
    assert json.loads(path.read_text())["_nodes"][0]["x"] == 5.0


async def test_add_config_skips_identical_content(tmp_path):
    repo = MemoryRepository(state_path=None)
    a = ConfigArtifact(id="c1", node_id="n", vendor="cisco", content="hostname R1")
    b = ConfigArtifact(id="c2", node_id="n", vendor="cisco", content="hostname R1")
    c = ConfigArtifact(id="c3", node_id="n", vendor="cisco", content="hostname R2")
    assert (await repo.add_config(a)).id == "c1"
    assert (await repo.add_config(b)).id == "c1"
    assert (await repo.add_config(c)).id == "c3"
    assert [x.id for x in await repo.configs_for_node("n")] == ["c1", "c3"]
