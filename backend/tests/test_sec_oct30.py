"""30 Oct hardening: gzip bomb, streamed body cap, archive paths, console escapes,
private file modes, log redaction, production docs, launcher native-session wiring."""
from __future__ import annotations

import gzip
import logging
import os
import stat

import pytest

from app.api import maps
from app.core.fileio import write_private_text
from app.core.logging import RedactSecretsFilter, install_secret_redaction
from app.main import MaxBodySizeMiddleware
from app.services.device_pack_archive import _safe_path
from engine.emulation.podman_adaptor import shell_escape_attempt


# -- L1 -------------------------------------------------------------------------
def test_bounded_gunzip_accepts_normal_and_rejects_bomb():
    payload = os.urandom(2048)
    assert maps.bounded_gunzip(gzip.compress(payload)) == payload
    bomb = gzip.compress(b"\0" * (maps.MAX_TILE_BYTES + 1), compresslevel=9)
    assert len(bomb) < 20_000
    with pytest.raises(ValueError):
        maps.bounded_gunzip(bomb)
    with pytest.raises(ValueError):
        maps.bounded_gunzip(b"not gzip")


@pytest.mark.parametrize("accept", ["gzip", ""])
async def test_tile_route_rejects_bomb_both_encodings(client, monkeypatch, accept):
    bomb = gzip.compress(b"\0" * (maps.MAX_TILE_BYTES + 1), compresslevel=9)
    monkeypatch.setattr(maps.offline_maps, "get_tile", lambda z, x, y: (bomb, "application/x-protobuf", True))
    resp = await client.get("/api/maps/tiles/1/1/1", headers={"Accept-Encoding": accept})
    assert resp.status_code == 422


async def test_tile_route_still_serves_normal_gzip_tile(client, monkeypatch):
    blob = gzip.compress(b"tile" * 100)
    monkeypatch.setattr(maps.offline_maps, "get_tile", lambda z, x, y: (blob, "application/x-protobuf", True))
    resp = await client.get("/api/maps/tiles/1/1/1", headers={"Accept-Encoding": "identity"})
    assert resp.status_code == 200 and resp.content == b"tile" * 100


# -- L4 -------------------------------------------------------------------------
async def test_chunked_body_over_limit_is_cut_off(client, monkeypatch):
    monkeypatch.setattr("app.main._MAX_BODY_BYTES", 4096)

    async def chunks():
        for _ in range(8):  # 8 KiB, no Content-Length (chunked)
            yield b"x" * 1024

    resp = await client.post("/api/projects", content=chunks(), headers={"Content-Type": "application/json"})
    assert resp.status_code == 413


async def test_chunked_body_under_limit_passes(client):
    async def chunks():
        yield b'{"name": "ok"}'

    resp = await client.post("/api/projects", content=chunks(), headers={"Content-Type": "application/json"})
    assert resp.status_code != 413


async def test_middleware_counts_received_bytes():
    sent = []

    async def app(scope, receive, send):
        while True:
            msg = await receive()
            if not msg.get("more_body"):
                break

    messages = iter([{"type": "http.request", "body": b"a" * 3000, "more_body": True},
                     {"type": "http.request", "body": b"a" * 3000, "more_body": False}])

    async def receive():
        return next(messages)

    async def send(msg):
        sent.append(msg)

    import app.main as main

    old = main._MAX_BODY_BYTES
    main._MAX_BODY_BYTES = 4096
    try:
        await MaxBodySizeMiddleware(app)({"type": "http", "path": "/x", "headers": []}, receive, send)
    finally:
        main._MAX_BODY_BYTES = old
    assert sent[0]["status"] == 413


# -- L5 -------------------------------------------------------------------------
@pytest.mark.parametrize("name", [
    "manifest.json::$DATA", "assets/a:b.glb", "C:/x.glb", "assets/CON.glb", "assets/nul", "assets/com1.txt",
    "assets/LPT9.glb", "assets/x.glb.", "assets/ x.glb", "/abs.glb", "a\\b.glb", "../x", "a//b", "", "assets/é.glb",
    "assets/x\x00.glb",
])
def test_safe_path_rejects(name):
    assert not _safe_path(name)


@pytest.mark.parametrize("name", ["assets/chassis.glb", "devices/olt.json", "assets/Cisco_C9300-48P.v2.glb", "a+b/c.png"])
def test_safe_path_accepts(name):
    assert _safe_path(name)


# -- L8 -------------------------------------------------------------------------
@pytest.mark.parametrize("cmd", [
    "start-shell", "start-shell bash", "START-SHELL", "start-sh", "sta", "do start-shell", "!sh", "! id",
])
def test_shell_escapes_blocked(cmd):
    assert shell_escape_attempt(cmd)


@pytest.mark.parametrize("cmd", ["show ip route static", "show running-config", "ping 10.0.0.1", "configure terminal", "st"])
def test_ordinary_commands_allowed(cmd):
    assert not shell_escape_attempt(cmd)


# -- L9 -------------------------------------------------------------------------
def test_private_file_is_0600_and_dir_0700(tmp_path):
    target = tmp_path / "newdir" / "auth.json"
    old = os.umask(0o022)
    try:
        write_private_text(target, "{}")
        write_private_text(target, '{"a": 1}')  # replace path
    finally:
        os.umask(old)
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    assert target.read_text() == '{"a": 1}'
    assert not list(target.parent.glob("*.tmp"))


def test_private_file_ignores_stale_loose_tmp(tmp_path):
    target = tmp_path / "state.json"
    stale = tmp_path / "state.tmp"
    stale.write_text("old")
    stale.chmod(0o666)
    write_private_text(target, "new")
    assert stat.S_IMODE(target.stat().st_mode) == 0o600


# -- L3 -------------------------------------------------------------------------
def test_access_log_redacts_ws_token():
    """Own handlers on the real loggers: uvicorn's config (run by launcher tests)
    sets propagate=False, so caplog is not reliable here."""
    from uvicorn.logging import AccessFormatter

    install_secret_redaction()
    seen: list[str] = []

    class Capture(logging.Handler):
        def __init__(self, formatter):
            super().__init__(logging.INFO)
            self.setFormatter(formatter)

        def emit(self, record):
            seen.append(self.format(record))

    err, acc = logging.getLogger("uvicorn.error"), logging.getLogger("uvicorn.access")
    handlers = [(err, Capture(logging.Formatter("%(message)s"))),
                (acc, Capture(AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s')))]
    old = [(lg, lg.level, lg.disabled) for lg, _ in handlers]
    for lg, h in handlers:
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        lg.disabled = False
    try:
        err.info('%s - "WebSocket %s" [accepted]', "127.0.0.1:1", "/ws/topology?project=1&token=eyJabc.def.ghi")
        acc.info('%s - "%s %s HTTP/%s" %d', "127.0.0.1:1", "GET",
                 "/api/auth/setup/claim?token=SECRETX&native=NSECRET&next=/", "1.1", 303)
    finally:
        for (lg, h), (_, level, disabled) in zip(handlers, old):
            lg.removeHandler(h)
            lg.setLevel(level)
            lg.disabled = disabled
    text = "\n".join(seen)
    assert len(seen) == 2
    assert "eyJabc" not in text and "SECRETX" not in text and "NSECRET" not in text
    assert "project=1" in text and text.count("[redacted]") >= 3


def test_redact_filter_is_noop_for_clean_records():
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "GET %s", ("/api/health",), None)
    assert RedactSecretsFilter().filter(record) and record.getMessage() == "GET /api/health"


# -- production docs -------------------------------------------------------------
@pytest.mark.parametrize("env,expected", [("production", 404), ("development", 200)])
async def test_docs_only_outside_production(monkeypatch, env, expected):
    from httpx import ASGITransport, AsyncClient

    import app.main as main

    monkeypatch.setattr(main.settings, "ENVIRONMENT", env)
    fresh = main.create_app()
    async with AsyncClient(transport=ASGITransport(app=fresh), base_url="http://test") as ac:
        assert (await ac.get("/openapi.json")).status_code == expected
        assert (await ac.get("/docs")).status_code == expected


# -- launcher wiring --------------------------------------------------------------
def _fake_uvicorn(captured):
    class Config:
        def __init__(self, app, **kwargs):
            captured["kwargs"] = kwargs

    class Server:
        def __init__(self, config):
            self.should_exit = False

        def run(self):
            return None

    return type("Uvicorn", (), {"Config": Config, "Server": Server})


@pytest.mark.parametrize("mode,native", [("native-offline", True), ("headless", False)])
def test_launcher_enables_native_session_only_for_native_offline(monkeypatch, mode, native):
    from urllib.parse import parse_qs, urlsplit

    from app.core import native_session
    from tests.test_launcher import launcher

    captured: dict = {}
    monkeypatch.setattr(launcher, "_bundled_backend", lambda: (_fake_uvicorn(captured), object()))
    monkeypatch.setattr(launcher, "_mount_frontend", lambda _app: None)
    monkeypatch.setattr(launcher, "_wait_until_ready", lambda *a, **k: True)
    url, server, thread = launcher._start_local_backend("127.0.0.1", 8127, mode)
    try:
        query = parse_qs(urlsplit(url).query)
        assert captured["kwargs"]["proxy_headers"] is False
        assert native_session.native_session_enabled() is native
        if native:
            secret = query["native"][0]
            assert secret != query["token"][0] and native_session.verify_native_claim(secret)
            assert "NETGEO_NATIVE" not in "".join(os.environ)  # in-process only, never env
            assert secret not in os.environ.values()
        else:
            assert "native" not in query
    finally:
        thread.join(timeout=1)
        launcher._stop_uvicorn(server, thread)
    assert native_session.native_session_enabled() is False


def _directives(policy: str) -> dict[str, str]:
    return {d.split(" ", 1)[0]: d for d in (p.strip() for p in policy.split(";")) if d}


@pytest.mark.parametrize("origin,ws", [("https://eng.example:8443", "wss://eng.example:8443"),
                                       ("http://192.0.2.7:8090", "ws://192.0.2.7:8090")])
def test_remote_mode_csp_matches_engine_policy_plus_engine_origin(origin, ws):
    from app.main import CONTENT_SECURITY_POLICY
    from tests.test_launcher import launcher

    remote = _directives(launcher._remote_csp(origin))
    engine = _directives(CONTENT_SECURITY_POLICY.decode())
    assert remote.keys() == engine.keys()
    for name in engine.keys() - {"connect-src", "img-src"}:
        assert remote[name] == engine[name], name
    assert origin in remote["connect-src"] and ws in remote["connect-src"] and origin in remote["img-src"]
    for tile_host in ("https://server.arcgisonline.com", "https://nominatim.openstreetmap.org"):
        assert tile_host in remote["connect-src"]
    assert "ws: wss:" not in remote["connect-src"]  # only the configured engine, not any socket


def test_remote_frontend_serves_security_headers(tmp_path, monkeypatch):
    from urllib.request import urlopen

    from tests.test_launcher import launcher

    (tmp_path / "index.html").write_text("<html></html>")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    url, server, thread = launcher._start_remote_frontend("https://eng.example:8443")
    try:
        with urlopen(url) as response:
            assert "eng.example:8443" in response.headers["Content-Security-Policy"]
            assert response.headers["X-Frame-Options"] == "DENY"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
    finally:
        launcher._stop_static_server(server, thread)
