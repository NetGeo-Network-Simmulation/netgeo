"""SEC-1 auth hardening: weak SECRET_KEY refusal, Host allow-list (DNS rebinding),
one-time first-run setup token, CSP header, launcher key persistence."""
from __future__ import annotations

import importlib.util
import os
import stat
from pathlib import Path

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from starlette.websockets import WebSocketDisconnect

from app.core import security as sec
from app.core.config import Settings
from app.core.setup_token import current_setup_token, init_setup_token
from app.main import app

STRONG = "x" * 40
REPO = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("netgeo_launcher_sec", REPO / "packaging" / "launcher.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


@pytest_asyncio.fixture
async def anon():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac


# ---- SECRET_KEY validation ---------------------------------------------------

def _templates_keys() -> list[str]:
    keys = []
    for rel in ("backend/.env.example", "infra/.env.prod.example"):
        for line in (REPO / rel).read_text().splitlines():
            if line.startswith("SECRET_KEY="):
                keys.append(line.split("=", 1)[1].strip())
    return keys


@pytest.mark.parametrize("key", ["change-me", "short", "a" * 31, "ganti-dengan-random-32+char",
                                 "change-me-in-production", "Change-Me-" + "x" * 40])
def test_production_refuses_weak_or_published_key(key):
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=key)


def test_every_shipped_template_key_is_refused_in_production():
    keys = _templates_keys()
    assert keys, "template parse found no SECRET_KEY lines"
    for key in keys:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=key)


def test_production_accepts_strong_key_and_dev_only_warns(capsys):
    Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=STRONG)
    assert "SECURITY WARNING" not in capsys.readouterr().err
    Settings(_env_file=None, ENVIRONMENT="development", SECRET_KEY="change-me")
    assert "SECURITY WARNING" in capsys.readouterr().err


# ---- Host header allow-list --------------------------------------------------

async def test_host_check_disabled_by_default(anon):
    assert (await anon.get("/api/health")).status_code == 200


async def test_host_check_rejects_foreign_host_http(monkeypatch, anon):
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "127.0.0.1:8123,localhost:8123,[::1]:8123")
    for host, status in [("127.0.0.1:8123", 200), ("localhost:8123", 200), ("[::1]:8123", 200),
                         ("LOCALHOST:8123", 200),
                         ("evil.example", 400), ("evil.example:8123", 400),
                         ("127.0.0.1:9999", 400), ("127.0.0.1", 400),
                         ("127.0.0.1.evil.example:8123", 400), ("", 400)]:
        r = await anon.get("/api/health", headers={"Host": host})
        assert r.status_code == status, (host, r.status_code)
    r = await anon.get("/api/health", headers={"Host": "evil.example"})
    assert r.json()["error"]["code"] == "INVALID_HOST"


async def test_host_entry_without_port_matches_any_port(monkeypatch, anon):
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "netgeo.lan")
    assert (await anon.get("/api/health", headers={"Host": "netgeo.lan:8090"})).status_code == 200
    assert (await anon.get("/api/health", headers={"Host": "other.lan"})).status_code == 400


def test_host_check_covers_websocket_upgrade(monkeypatch):
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "127.0.0.1:8123")
    client = TestClient(app, raise_server_exceptions=False, base_url="http://evil.example")
    with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect("/ws/topology"):
        pass
    assert exc.value.code == 1008


def test_websocket_origin_must_be_an_allowed_host(monkeypatch):
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "127.0.0.1:8123")
    client = TestClient(app, raise_server_exceptions=False, base_url="http://127.0.0.1:8123")
    with pytest.raises(WebSocketDisconnect) as exc, client.websocket_connect("/ws/topology", headers={"Origin": "http://evil.com"}):
        pass
    assert exc.value.code == 1008


async def test_native_cors_reflects_only_the_engines_own_origin(monkeypatch, anon):
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "127.0.0.1:8123,localhost:8123")
    for origin, ok in (("http://127.0.0.1:8123", True), ("http://127.0.0.1:1234", False)):
        r = await anon.get("/api/health", headers={"Host": "127.0.0.1:8123", "Origin": origin})
        assert (r.headers.get("access-control-allow-origin") == origin) is ok, origin


# ---- One-time setup token ----------------------------------------------------

async def _fresh_install(monkeypatch):
    sec._users.clear()
    return init_setup_token("")[0]


async def test_setup_requires_token(monkeypatch, anon):
    token = await _fresh_install(monkeypatch)
    body = {"username": "surya", "password": "SuperSecret1"}
    r = await anon.post("/api/auth/setup", json=body)
    assert r.status_code == 403
    r = await anon.post("/api/auth/setup", json={**body, "setup_token": token + "x"})
    assert r.status_code == 403
    assert sec.is_setup_required()


async def test_setup_token_via_header_then_invalidated(monkeypatch, anon):
    token = await _fresh_install(monkeypatch)
    body = {"username": "surya", "password": "SuperSecret1"}
    r = await anon.post("/api/auth/setup", json=body, headers={"X-Setup-Token": token})
    assert r.status_code == 200, r.text
    # Used up: account exists, and the token no longer verifies even if replayed.
    from app.core.setup_token import verify_setup_token
    assert not verify_setup_token(token)
    sec._users.clear()
    r = await anon.post("/api/auth/setup", json=body, headers={"X-Setup-Token": token})
    assert r.status_code == 403


async def test_claim_cookie_makes_unchanged_setup_form_work(monkeypatch, anon):
    token = await _fresh_install(monkeypatch)
    r = await anon.get("/api/auth/setup/claim", params={"token": token, "next": "/?a=1"})
    assert r.status_code == 303 and r.headers["location"] == "/?a=1"
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    # Same body the frontend sends today (no token field); httpx jar replays the cookie.
    r = await anon.post("/api/auth/setup", json={"username": "surya", "password": "SuperSecret1"},
                        cookies={"netgeo_setup": token})
    assert r.status_code == 200, r.text


async def test_claim_wrong_token_no_cookie_and_no_open_redirect(monkeypatch, anon):
    await _fresh_install(monkeypatch)
    r = await anon.get("/api/auth/setup/claim", params={"token": "nope", "next": "//evil.example"})
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert "set-cookie" not in r.headers
    r = await anon.get("/api/auth/setup/claim", params={"token": "nope", "next": "https://evil.example"})
    assert r.headers["location"] == "/"
    r = await anon.get("/api/auth/setup/claim", params={"token": "nope", "next": "/\\evil.example"})
    assert r.headers["location"] == "/"


def test_configured_setup_token_is_used():
    assert init_setup_token("my-fixed-token") == ("my-fixed-token", False)
    assert current_setup_token() == "my-fixed-token"


# ---- CSP ----------------------------------------------------------------------

async def test_csp_header_on_responses_but_not_swagger(anon):
    r = await anon.get("/api/health")
    csp = r.headers["content-security-policy"]
    for needle in ("default-src 'self'", "object-src 'none'", "frame-ancestors 'none'",
                   "worker-src 'self' blob:", "https://*.tile.openstreetmap.org", "ws:"):
        assert needle in csp
    assert "'unsafe-eval'" not in csp and "script-src 'self' 'wasm-unsafe-eval'" in csp
    assert "content-security-policy" not in (await anon.get("/docs")).headers


# ---- Launcher key persistence ---------------------------------------------------

def test_launcher_generates_persists_0600_and_reuses_key(monkeypatch, tmp_path):
    monkeypatch.setenv("NETGEO_RUNTIME_CONFIG", str(tmp_path / "cfg" / "runtime.json"))
    first = launcher._load_or_create_secret_key()
    path = tmp_path / "cfg" / "secret_key"
    assert len(first) >= 48 and path.read_text() == first
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert launcher._load_or_create_secret_key() == first  # persisted -> stable
    path.write_text("short")  # corrupt -> regenerated
    assert launcher._load_or_create_secret_key() != first


def test_launcher_overrides_weak_env_key_but_keeps_strong(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("NETGEO_RUNTIME_CONFIG", str(tmp_path / "runtime.json"))
    monkeypatch.setenv("ENVIRONMENT", "development")  # the launcher sets "production" when unset, which would outlive this test
    monkeypatch.setenv("SECRET_KEY", "change-me")
    launcher._ensure_secret_key()
    key = os.environ["SECRET_KEY"]
    assert key != "change-me" and len(key) >= 32
    assert key not in capsys.readouterr().out  # never printed
    monkeypatch.setenv("SECRET_KEY", STRONG)
    launcher._ensure_secret_key()
    assert os.environ["SECRET_KEY"] == STRONG


def test_launcher_host_allowlist_is_additive_and_revocable(monkeypatch):
    monkeypatch.delenv("NETGEO_ALLOWED_HOSTS", raising=False)
    a, b = launcher._loopback_hosts(1111), launcher._loopback_hosts(2222)
    launcher._allow_hosts(a)
    launcher._allow_hosts(b)
    launcher._revoke_hosts(a)
    assert os.environ["NETGEO_ALLOWED_HOSTS"].split(",") == b
    launcher._revoke_hosts(b)
    assert "NETGEO_ALLOWED_HOSTS" not in os.environ
