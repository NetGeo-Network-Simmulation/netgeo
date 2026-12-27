"""Self-update endpoint tests.

Covers the v0.4.1 fixes:
  * APP_VERSION is a code constant — a stale env var must NOT override it
    (the "Current: 0.1 forever" bug from stamped .env files).
  * POST /update/apply works with just the admin session when UPDATE_TOKEN
    is unset, and enforces the X-Update-Token header when it is set.
  * /update/check reports can_apply/token_required for the UI.
"""
from __future__ import annotations

import pytest

from app.core import config as config_mod
from app.core.config import Settings, get_settings
from app.services import updater

# ---- Version source of truth -------------------------------------------------

def test_app_version_ignores_environment(monkeypatch):
    """A stamped APP_VERSION env var (old install.sh behaviour) is ignored."""
    monkeypatch.setenv("APP_VERSION", "0.1")
    fresh = Settings(_env_file=None)
    assert fresh.APP_VERSION == config_mod.APP_VERSION
    assert fresh.APP_VERSION != "0.1"


def test_check_uses_code_version(monkeypatch):
    """updater.check() compares against the code constant."""
    monkeypatch.setattr(
        updater, "_latest_release",
        lambda repo: {"version": "v99.0.0", "notes": "", "url": "", "published_at": ""},
    )
    payload = updater.check()
    assert payload["current"].split("-")[0] == config_mod.APP_VERSION
    assert payload["update_available"] is True
    assert payload["token_required"] is False


def test_check_reports_token_required(monkeypatch):
    monkeypatch.setattr(get_settings(), "UPDATE_TOKEN", "sekrit")
    monkeypatch.setattr(
        updater, "_latest_release",
        lambda repo: {"version": "v99.0.0", "notes": "", "url": "", "published_at": ""},
    )
    payload = updater.check()
    assert payload["token_required"] is True


# ---- POST /update/apply guards ------------------------------------------------

@pytest.fixture
def _mock_apply(monkeypatch):
    """Never run the real updater (it would hit GitHub / spawn processes)."""
    monkeypatch.setattr(updater, "apply", lambda: {"state": "queued", "message": "mocked"})


async def test_apply_requires_auth(anon_client, _mock_apply):
    resp = await anon_client.post("/api/update/apply")
    assert resp.status_code == 401


async def test_apply_allowed_with_session_when_no_token_configured(client, _mock_apply):
    """UPDATE_TOKEN unset → the admin session alone is sufficient (no more 403)."""
    resp = await client.post("/api/update/apply")
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "queued"


async def test_apply_enforces_token_when_configured(client, _mock_apply, monkeypatch):
    monkeypatch.setattr(get_settings(), "UPDATE_TOKEN", "sekrit")

    resp = await client.post("/api/update/apply")
    assert resp.status_code == 401

    resp = await client.post("/api/update/apply", headers={"X-Update-Token": "wrong"})
    assert resp.status_code == 401

    resp = await client.post("/api/update/apply", headers={"X-Update-Token": "sekrit"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["state"] == "queued"


# ---- Opt-in automatic update check (SignPath privacy policy) -----------------

def _no_network(monkeypatch):
    """Fail loudly on any outbound HTTP attempt; return the call log."""
    calls: list[str] = []

    def _boom(*a, **k):
        calls.append(str(a[0]))
        raise AssertionError("unexpected outbound call")

    monkeypatch.setattr("urllib.request.urlopen", _boom)
    return calls


def test_auto_check_default_off(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "NETGEO_PREFS_STORE", "")
    monkeypatch.setattr(s, "NETGEO_AUTO_UPDATE_CHECK", False)
    assert updater.auto_check_enabled() is False


def test_auto_check_env_default_for_headless(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "NETGEO_PREFS_STORE", "")
    monkeypatch.setattr(s, "NETGEO_AUTO_UPDATE_CHECK", True)
    assert updater.auto_check_enabled() is True
    assert Settings(_env_file=None, NETGEO_AUTO_UPDATE_CHECK="1").NETGEO_AUTO_UPDATE_CHECK is True
    assert Settings(_env_file=None).NETGEO_AUTO_UPDATE_CHECK is False


def test_auto_check_choice_persists_and_wins_over_env(monkeypatch, tmp_path):
    s = get_settings()
    prefs = tmp_path / "preferences.json"
    monkeypatch.setattr(s, "NETGEO_PREFS_STORE", str(prefs))
    monkeypatch.setattr(s, "NETGEO_AUTO_UPDATE_CHECK", True)
    updater.set_auto_check(False)  # existing install that explicitly opted out
    assert updater.auto_check_enabled() is False
    assert prefs.stat().st_mode & 0o777 == 0o600
    updater.set_auto_check(True)
    assert updater.auto_check_enabled() is True
    prefs.write_text("not json")  # corrupt file -> fall back to env default
    assert updater.auto_check_enabled() is True


async def test_startup_makes_no_outbound_call(monkeypatch):
    """App lifespan (and the settings read the UI does on load) never touch GitHub."""
    from app.main import app

    calls = _no_network(monkeypatch)
    monkeypatch.setattr(get_settings(), "NETGEO_PREFS_STORE", "")
    monkeypatch.setattr(get_settings(), "NETGEO_AUTO_UPDATE_CHECK", False)
    async with app.router.lifespan_context(app):
        assert updater.auto_check_enabled() is False
    assert calls == []


async def test_settings_endpoint_roundtrip_makes_no_call(client, monkeypatch, tmp_path):
    calls = _no_network(monkeypatch)
    monkeypatch.setattr(get_settings(), "NETGEO_PREFS_STORE", str(tmp_path / "p.json"))
    monkeypatch.setattr(get_settings(), "NETGEO_AUTO_UPDATE_CHECK", False)
    assert (await client.get("/api/update/settings")).json() == {"auto_check": False, "asked": False}
    resp = await client.put("/api/update/settings", json={"auto_check": True})
    assert resp.json() == {"auto_check": True, "asked": True}
    assert (await client.get("/api/update/settings")).json() == {"auto_check": True, "asked": True}
    assert calls == []


async def test_settings_endpoint_requires_auth(anon_client):
    assert (await anon_client.get("/api/update/settings")).status_code == 401
    assert (await anon_client.put("/api/update/settings", json={"auto_check": True})).status_code == 401


async def test_manual_check_still_contacts_github(client, monkeypatch):
    """'Check now' is user-initiated and works regardless of the opt-in."""
    hits: list[str] = []
    monkeypatch.setattr(get_settings(), "NETGEO_AUTO_UPDATE_CHECK", False)
    monkeypatch.setattr(
        updater, "_get_json",
        lambda url: hits.append(url) or ({"tag_name": "v99.0.0"} if url.endswith("latest") else [{"tag_name": "v99.0.0"}]),
    )
    resp = await client.get("/api/update/check")
    assert resp.json()["update_available"] is True
    assert len(hits) == 1


@pytest.mark.parametrize("channel, latest, offered", [
    ("alpha.2", "v1.3.0", True), ("alpha.2", "v1.2.125.2", False), ("alpha.2", "v1.3.0-alpha.2", False), ("alpha.2", "v1.3.0-alpha.1", False),
    ("alpha.2", "v1.3.0-alpha.10", True), ("alpha.2", "v1.3.0-beta.1", True), ("stable", "v1.3.0", False), ("stable", "v1.3.1", True)])
def test_an_alpha_is_offered_newer_alphas_and_the_finished_build(monkeypatch, channel, latest, offered):
    monkeypatch.setattr(config_mod, "APP_VERSION", "1.3.0")
    monkeypatch.setattr(updater, "APP_CHANNEL", channel)
    monkeypatch.setattr(updater, "_latest_release", lambda repo: {"version": latest, "notes": "", "url": "", "published_at": ""})
    assert updater.check()["update_available"] is offered


def test_an_alpha_reads_the_release_list_and_takes_the_highest(monkeypatch):
    urls: list[str] = []
    listed = [{"tag_name": "v1.2.126"}, {"tag_name": "v1.3.0-alpha.3"}, {"tag_name": "v1.3.0-alpha.2"}, {"tag_name": "v1.4.0", "draft": True}]
    monkeypatch.setattr(updater, "APP_CHANNEL", "alpha.2")
    monkeypatch.setattr(updater, "_get_json", lambda url: urls.append(url) or listed)
    assert updater._latest_release("o/r")["version"] == "v1.3.0-alpha.3"
    monkeypatch.setattr(updater, "APP_CHANNEL", "stable")
    monkeypatch.setattr(updater, "_get_json", lambda url: urls.append(url) or {"tag_name": "v1.2.126"})
    assert updater._latest_release("o/r")["version"] == "v1.2.126"
    assert "per_page" in urls[0] and urls[1].endswith("/latest")


@pytest.mark.parametrize("latest, frozen, host, can", [
    ("v99.0.0", False, True, True), ("v99.0.0", True, True, False), ("v99.0.0", False, False, False), ("v99.0.0-alpha.1", False, True, False)])
def test_only_a_server_install_applies_an_update_itself(monkeypatch, tmp_path, latest, frozen, host, can):
    s = get_settings()
    trigger = tmp_path / ("" if host else "missing") / "update.request"
    monkeypatch.setattr(s, "UPDATE_TRIGGER_FILE", str(trigger))
    monkeypatch.setattr(s, "UPDATE_STATUS_FILE", str(tmp_path / "update.status"))
    monkeypatch.setattr(updater.sys, "frozen", frozen, raising=False)
    monkeypatch.setattr(updater, "_latest_release", lambda repo: {"version": latest, "notes": "", "url": "https://x/r", "published_at": ""})
    assert updater.check()["can_apply"] is can
    done = updater.apply()
    assert done["state"] == ("queued" if can else "error") and trigger.exists() is can
    assert can or "https://x/r" in done["message"]
