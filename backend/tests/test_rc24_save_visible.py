"""RC24 T-08: a failed disk write is visible on the write that caused it, and can be retried."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.store import get_repo


@pytest.fixture
def broken_store(tmp_path):
    repo = get_repo()
    old = (repo._state_path, repo._save_error, repo._dirty)
    repo._state_path = Path(__file__) / "nope" / "state.json"  # under a regular file: unwritable on every OS, like permission denied / disk full
    yield repo, tmp_path / "state.json"
    repo._state_path, repo._save_error, repo._dirty = old


async def test_failed_write_is_flagged_on_the_response_and_retry_saves(client, broken_store):
    repo, good = broken_store
    r = await client.post("/api/projects", json={"name": "Lab"})
    assert r.status_code in (200, 201)
    assert r.headers.get("x-netgeo-save-error")
    # reads stay clean; the banner is driven by writes and the health poll
    assert "x-netgeo-save-error" not in (await client.get("/api/projects")).headers

    still = await client.post("/api/system/save")
    assert still.json()["last_save_ok"] is False

    repo._state_path = good  # the user freed space / fixed permissions
    ok = await client.post("/api/system/save")
    assert ok.json() == {"last_save_ok": True, "error": None}
    assert "x-netgeo-save-error" not in ok.headers
    assert any(p["name"] == "Lab" for p in json.loads(good.read_text())["_projects"])


async def test_clean_write_has_no_flag(client):
    r = await client.post("/api/projects", json={"name": "Ok"})
    assert "x-netgeo-save-error" not in r.headers
