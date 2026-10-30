"""Security leftovers: trusted-proxy client IP (L2), cleartext remote engine (L7),
production Redis password."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.core.clientip import client_ip
from app.core.config import Settings
from app.main import app

STRONG = "x" * 40
GATEWAY = "172.18.0.5"
_spec = importlib.util.spec_from_file_location(
    "netgeo_launcher_leftovers", Path(__file__).resolve().parents[2] / "packaging" / "launcher.py"
)
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


# ---- L2: client IP behind a gateway ------------------------------------------

@pytest.fixture()
def trusted(monkeypatch):
    monkeypatch.setenv("NETGEO_TRUSTED_PROXIES", "172.16.0.0/12, ::1")


def test_proxy_headers_ignored_by_default(monkeypatch):
    monkeypatch.delenv("NETGEO_TRUSTED_PROXIES", raising=False)
    assert client_ip(GATEWAY, {"x-forwarded-for": "203.0.113.9"}) == GATEWAY
    assert client_ip("127.0.0.1", {"x-real-ip": "203.0.113.9"}) == "127.0.0.1"


def test_untrusted_peer_cannot_spoof(trusted):
    assert client_ip("198.51.100.7", {"x-forwarded-for": "203.0.113.9"}) == "198.51.100.7"


def test_trusted_peer_takes_rightmost_untrusted_hop(trusted):
    # client-supplied "1.2.3.4" is on the left; the gateway appended the real peer.
    assert client_ip(GATEWAY, {"x-forwarded-for": "1.2.3.4, 203.0.113.9"}) == "203.0.113.9"
    # extra trusted hop (second proxy) on the right is skipped
    assert client_ip(GATEWAY, {"x-forwarded-for": "203.0.113.9, 172.18.0.9"}) == "203.0.113.9"


def test_trusted_peer_real_ip_fallback_and_garbage(trusted):
    assert client_ip(GATEWAY, {"x-real-ip": "203.0.113.9"}) == "203.0.113.9"
    assert client_ip(GATEWAY, {}) == GATEWAY
    assert client_ip(GATEWAY, {"x-forwarded-for": "203.0.113.9, not-an-ip"}) == GATEWAY


def test_bad_cidr_trusts_nothing(monkeypatch):
    monkeypatch.setenv("NETGEO_TRUSTED_PROXIES", "garbage")
    assert client_ip(GATEWAY, {"x-forwarded-for": "203.0.113.9"}) == GATEWAY


async def _login_status(peer: str, xff: str | None, user: str = "nobody") -> int:
    headers = {"X-Forwarded-For": xff} if xff else {}
    async with AsyncClient(transport=ASGITransport(app=app, client=(peer, 4000)), base_url="http://test") as ac:
        resp = await ac.post("/api/auth/login", json={"username": user, "password": "wrong-pass"}, headers=headers)
    return resp.status_code


async def test_login_limit_is_per_real_client_behind_gateway(trusted):
    """Ten failures from client A trip A's limit only; client B behind the same gateway still gets in."""
    codes = [await _login_status(GATEWAY, "203.0.113.9") for _ in range(11)]
    assert codes[-1] == 429
    assert await _login_status(GATEWAY, "203.0.113.10") != 429


async def test_login_limit_ignores_spoofed_xff_without_trusted_proxy(monkeypatch):
    monkeypatch.delenv("NETGEO_TRUSTED_PROXIES", raising=False)
    codes = [await _login_status("198.51.100.7", f"10.0.0.{i}") for i in range(11)]
    assert codes[-1] == 429  # rotating XFF does not dodge the limit


# ---- L7: cleartext remote engine ---------------------------------------------

@pytest.mark.parametrize("origin", [
    "https://engine.example.com", "https://10.0.0.5:8443", "http://127.0.0.1:8000",
    "http://localhost:8000", "http://[::1]:8000",
])
def test_remote_origin_always_ok(origin):
    assert launcher._normalize_engine_origin(origin) == origin


@pytest.mark.parametrize("origin", [
    "http://engine.example.com", "http://203.0.113.9:8000", "http://10.0.0.5:8000",
    "http://192.168.1.2", "http://100.100.1.1:8090", "http://host.ts.net", "http://[fd00::1]:8000",
    "http://172.32.0.1",  # just outside 172.16/12
])
def test_cleartext_remote_refused_by_default(origin):
    with pytest.raises(SystemExit, match="https://"):
        launcher._normalize_engine_origin(origin)


@pytest.mark.parametrize("origin", [
    "http://10.0.0.5:8000", "http://172.16.3.4", "http://192.168.1.2", "http://100.100.1.1:8090",
    "http://host.ts.net:8090", "http://[fd00::1]:8000",
])
def test_cleartext_lan_allowed_when_opted_in(origin):
    assert launcher._normalize_engine_origin(origin, True) == origin


@pytest.mark.parametrize("origin", ["http://engine.example.com", "http://203.0.113.9", "http://172.32.0.1"])
def test_cleartext_public_never_allowed(origin):
    with pytest.raises(SystemExit, match="https://"):
        launcher._normalize_engine_origin(origin, True)


def test_cli_flag_and_stored_profile_carry_the_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("NETGEO_RUNTIME_CONFIG", str(tmp_path / "runtime.json"))
    monkeypatch.delenv("NETGEO_ALLOW_INSECURE_LAN", raising=False)
    args = ["--engine-origin", "http://10.0.0.5:8000"]
    with pytest.raises(SystemExit):
        launcher._load_runtime_profile(args)
    profile = launcher._load_runtime_profile(args + ["--allow-insecure-lan"])
    assert profile == {"mode": "native-remote", "engineOrigin": "http://10.0.0.5:8000", "allowInsecureLan": True}
    launcher._save_runtime_profile(profile)
    assert launcher._load_runtime_profile([]) == profile
    # a stored http profile without the opt-in falls back to offline instead of crashing
    launcher._save_runtime_profile({"mode": "native-remote", "engineOrigin": "http://10.0.0.5:8000"})
    assert launcher._load_runtime_profile([])["mode"] == "native-offline"


def test_ui_switch_requires_explicit_opt_in(monkeypatch, tmp_path):
    control = tmp_path / "switch.json"
    window = type("Window", (), {"destroy": lambda self: None})()
    bridge = launcher._WindowBridge(control)
    bridge.bind(window)
    monkeypatch.setattr(bridge, "_run_on_gui_thread", lambda callback: callback())
    monkeypatch.setattr(launcher, "_check_remote_health", lambda _origin: "1.0")
    with pytest.raises(RuntimeError, match="https://"):
        bridge.switch_runtime_profile("native-remote", "http://10.0.0.5:8000")
    assert not control.exists()
    bridge.switch_runtime_profile("native-remote", "http://10.0.0.5:8000", True)
    assert launcher._validated_switch_command(json.loads(control.read_text())) == {
        "mode": "native-remote", "engineOrigin": "http://10.0.0.5:8000", "allowInsecureLan": True,
    }
    # a tampered control file without the flag cannot smuggle cleartext in
    with pytest.raises(SystemExit):
        launcher._validated_switch_command({"mode": "native-remote", "engineOrigin": "http://10.0.0.5:8000"})


# ---- Redis password in production ----------------------------------------------

def test_production_refuses_networked_redis_without_password():
    with pytest.raises(ValidationError, match="REDIS_URL has no password"):
        Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=STRONG, REDIS_URL="redis://redis:6379/0")


def test_production_accepts_password_or_loopback_redis():
    Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=STRONG, REDIS_URL="redis://:s3cret@redis:6379/0")
    Settings(_env_file=None, ENVIRONMENT="production", SECRET_KEY=STRONG)  # default loopback URL
    Settings(_env_file=None, ENVIRONMENT="development", REDIS_URL="redis://redis:6379/0")


def test_prod_compose_requires_and_uses_redis_password():
    text = (Path(__file__).resolve().parents[2] / "infra" / "docker-compose.prod.yml").read_text()
    assert "--requirepass" in text
    assert "REDIS_PASSWORD:?" in text
    assert "redis://redis:6379" not in text
