"""Per-user UI prefs survive a new browser origin (RC3 R13/R19)."""
import pytest

from app.api import ui_prefs
from app.core.config import get_settings


@pytest.mark.asyncio
async def test_prefs_round_trip_merge_delete_and_persist(client, anon_client, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_PREFS_STORE", str(tmp_path / "prefs.json"))
    assert (await client.get("/api/ui-prefs")).json() == {"prefs": {}}
    await client.put("/api/ui-prefs", json={"prefs": {"netgeo.theme": "light", "netgeo.onboarding.done": "true"}})
    r = await client.put("/api/ui-prefs", json={"prefs": {"netgeo.onboarding.done": None, "ng.dock.u.p": "{}"}})
    assert r.json()["prefs"] == {"netgeo.theme": "light", "ng.dock.u.p": "{}"}
    assert ui_prefs.load("testadmin")["netgeo.theme"] == "light"          # read back from the file, not memory
    assert (await client.put("/api/ui-prefs", json={"prefs": {"k": "x" * 70_000}})).status_code == 422
    assert (await anon_client.get("/api/ui-prefs")).status_code == 401
