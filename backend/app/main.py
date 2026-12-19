"""NetGeo backend entrypoint.

FastAPI app assembling the §4 REST surface, the WebSocket endpoints, the shared
error envelope, CORS, JWT authentication (RB-01), and in-process rate limiting
(RB-14) — mirroring the secureops/storagehub app factory style.

Run:  uvicorn app.main:app --reload --port 8000 --ws websockets
Smoke: python -c "from app.main import app; print('netgeo backend imports OK')"
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException

from app.api import api_router
from app.api.ws import router as ws_router
from app.core.clientip import client_ip
from app.core.config import APP_CHANNEL, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, install_secret_redaction
from app.core.security import (
    check_rate_limit,
    configure_auth_store,
    init_admin_user,
    is_setup_required,
)
from app.core.setup_token import init_setup_token
from app.store import get_repo

logger = logging.getLogger(__name__)

settings = get_settings()


# ---------------------------------------------------------------------------
# RB-14: In-process rate-limit middleware
# ---------------------------------------------------------------------------

# Rules: (path, method, max_calls_per_window, window_seconds)
_RATE_LIMIT_RULES: list[tuple[str, str, int, float]] = [
    ("/api/auth/login", "POST", 10, 60.0),    # brute-force guard on login
    ("/api/update/apply", "POST", 5, 60.0),   # update trigger guard (RB-05)
]

_RATE_LIMITED_BODY = json.dumps(
    {"success": False, "error": {"code": "RATE_LIMITED", "message": "Too many requests. Please try again later."}}
).encode()


class RateLimitMiddleware:
    """Per-IP sliding-window rate limiter implemented as pure ASGI middleware.

    No external dependencies (no Redis, no slowapi). Uses the in-process
    sliding-window log from ``app.core.security.check_rate_limit``.

    Applied only to the endpoints listed in _RATE_LIMIT_RULES to avoid
    adding overhead to every request.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            method = scope.get("method", "")
            for rule_path, rule_method, max_calls, window in _RATE_LIMIT_RULES:
                if path == rule_path and method == rule_method:
                    client_ip = self._client_ip(scope)
                    key = f"rl:{rule_path}:{client_ip}"
                    if not check_rate_limit(key, max_calls, window):
                        await self._send_429(send)
                        return
                    break
        await self.app(scope, receive, send)

    @staticmethod
    def _client_ip(scope: dict) -> str:
        """Best-effort source IP from the ASGI scope.

        The TCP peer, unless it is a configured trusted proxy (see
        ``app.core.clientip``): spoofed X-Forwarded-For cannot dodge limits.
        """
        client = scope.get("client")
        return client_ip(client[0] if client else None, Headers(scope=scope))

    @staticmethod
    async def _send_429(send: Any) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 429,
                "headers": [
                    [b"content-type", b"application/json"],
                    [b"retry-after", b"60"],
                ],
            }
        )
        await send({"type": "http.response.body", "body": _RATE_LIMITED_BODY})


# ---------------------------------------------------------------------------
# Request body size cap (resource-exhaustion guard)
# ---------------------------------------------------------------------------

# Every write path takes a bounded JSON body; a project archive is the largest
# legitimate one. 16 MiB comfortably fits a big project while stopping an
# OOM-scale paste/upload before any handler parses it.
_MAX_BODY_BYTES = 16 * 1024 * 1024

_BODY_TOO_LARGE = json.dumps(
    {"success": False, "error": {"code": "BODY_TOO_LARGE", "message": "Request body too large."}}
).encode()


# Upload routes legitimately carry far more than a JSON body. Each gets its own
# cap (handler-side limits still apply); everything else keeps the 16 MiB cap.
_UPLOAD_BODY_LIMITS: dict[str, int] = {
    "/api/device-packs/install": 65 * 1024 * 1024,           # MAX_ARCHIVE (64 MiB) + multipart framing
    "/api/maps/offline-map/upload": 4 * 1024**3 + 1024 * 1024,  # MAX_OFFLINE_MAP_BYTES + framing
}


def _body_limit(path: str) -> int:
    return _UPLOAD_BODY_LIMITS.get(path, _MAX_BODY_BYTES)


class MaxBodySizeMiddleware:
    """Cap request bodies (pure ASGI): by declared ``Content-Length`` up front, and
    by counting the bytes actually received, so a chunked upload (no length header)
    is cut off at the limit instead of being spooled to disk without bound.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = _body_limit(scope.get("path", ""))
        for key, value in scope.get("headers", []):
            if key == b"content-length":
                try:
                    too_big = int(value) > limit
                except ValueError:
                    too_big = False
                if too_big:
                    await self._reject(send)
                    return
                break

        received = 0
        started = False

        async def counting_receive() -> dict:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # HTTPException so FastAPI's body parsing re-raises it as-is
                    # (any other exception there becomes a generic 400).
                    raise HTTPException(status_code=413, detail="Request body too large.")
            return message

        async def tracking_send(message: dict) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except HTTPException as exc:
            if exc.status_code != 413 or started:
                raise
            await self._reject(send)

    @staticmethod
    async def _reject(send: Any) -> None:
        await send({
            "type": "http.response.start",
            "status": 413,
            "headers": [[b"content-type", b"application/json"]],
        })
        await send({"type": "http.response.body", "body": _BODY_TOO_LARGE})


# ---------------------------------------------------------------------------
# Host header allow-list (DNS-rebinding guard)
# ---------------------------------------------------------------------------

_HOST_REJECTED = json.dumps(
    {"success": False, "error": {"code": "INVALID_HOST", "message": "Invalid host header."}}
).encode()


def _allowed_hosts() -> frozenset[str]:
    """Allow-list from NETGEO_ALLOWED_HOSTS, re-read per request.

    The native launcher binds a fresh random port on every (re)start in the same
    process, so the value cannot be frozen at import time. Empty = disabled; "*"
    anywhere = disabled. An entry without ":port" matches that name on any port.
    """
    raw = os.environ.get("NETGEO_ALLOWED_HOSTS")
    if raw is None:
        raw = settings.NETGEO_ALLOWED_HOSTS
    return frozenset(h.strip().lower() for h in raw.split(",") if h.strip())


def _host_allowed(host_header: str, allowed: frozenset[str]) -> bool:
    host = host_header.strip().lower()
    if not host:
        return False
    if host in allowed:
        return True
    # Strip a trailing :port, taking care not to cut an IPv6 literal in half.
    name, sep, port = host.rpartition(":")
    return bool(sep) and port.isdigit() and not name.endswith(":") and name in allowed


class HostCheckMiddleware:
    """Reject requests whose Host is not on the allow-list (HTTP and WebSocket).

    A page on evil.example that re-resolves to 127.0.0.1 is same-origin to the
    browser, so CORS never applies; the only server-side tell is the Host header.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            allowed = _allowed_hosts()
            if allowed and "*" not in allowed:
                host = ""
                for key, value in scope.get("headers", []):
                    if key == b"host":
                        host = value.decode("latin-1")
                        break
                # A browser WebSocket always sends Origin: it must name an allowed host too (RC18 L1).
                origin = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"origin"), "")
                bad_origin = scope["type"] == "websocket" and bool(origin) and not _host_allowed(urlsplit(origin).netloc, allowed)
                if bad_origin or not _host_allowed(host, allowed):
                    if scope["type"] == "websocket":
                        await receive()  # websocket.connect
                        await send({"type": "websocket.close", "code": 1008})
                    else:
                        await send({
                            "type": "http.response.start",
                            "status": 400,
                            "headers": [[b"content-type", b"application/json"]],
                        })
                        await send({"type": "http.response.body", "body": _HOST_REJECTED})
                    return
        await self.app(scope, receive, send)


class _NativeCORS(CORSMiddleware):
    """CORS whose loopback-regex origins must also match the engine's own host:port when the engine
    is a native one (every allowed host is loopback), so another local web app cannot read responses (RC18 L2)."""

    def is_allowed_origin(self, origin: str) -> bool:
        if not super().is_allowed_origin(origin):
            return False
        allowed = _allowed_hosts()
        if origin in self.allow_origins or not allowed or "*" in allowed:
            return True
        if not all(re.fullmatch(r"(127\.0\.0\.1|localhost|\[::1\])(:\d+)?", h) for h in allowed):
            return True  # remote/server profile: the regex exists for a native shell calling it
        return _host_allowed(urlsplit(origin).netloc, allowed)


# ---------------------------------------------------------------------------
# Security response headers
# ---------------------------------------------------------------------------

# Static headers applied to every response. HSTS is added conditionally below
# because it must only be sent over HTTPS (settings.ENABLE_HSTS).
_SECURITY_HEADERS: list[tuple[bytes, bytes]] = [
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),  # origin only: OSM answers 403 tiles without a Referer
    (b"cross-origin-opener-policy", b"same-origin"),
]


# Content-Security-Policy for the served frontend. Derived from the hosts the
# frontend really contacts (grep of frontend/src): OSM / OpenTopoMap / Esri raster
# tiles (config/mapTiles.ts, config/gisLayers.ts), Nominatim geocoding, Overpass,
# Open-Elevation. CARTO is allowed pre-emptively (basemap fallback listed in the
# project notes). 'unsafe-inline' for styles only: React `style=` attributes and
# MapLibre/xterm inject inline styles; scripts stay 'self' (no inline script).
# blob: = MapLibre workers + GLB/texture object URLs.
_TILE_HOSTS = (
    "https://*.tile.openstreetmap.org https://tile.openstreetmap.org "
    "https://*.tile.opentopomap.org https://server.arcgisonline.com "
    "https://*.basemaps.cartocdn.com"
)
_CONNECT_HOSTS = (
    "https://nominatim.openstreetmap.org https://overpass-api.de "
    "https://api.open-elevation.com"
)
CONTENT_SECURITY_POLICY = "; ".join([
    "default-src 'self'",
    "script-src 'self' 'wasm-unsafe-eval'",
    "style-src 'self' 'unsafe-inline'",
    f"img-src 'self' data: blob: {_TILE_HOSTS}",
    "font-src 'self' data:",
    f"connect-src 'self' ws: wss: blob: data: {_TILE_HOSTS} {_CONNECT_HOSTS}",
    "worker-src 'self' blob:",
    "child-src 'self' blob:",
    "object-src 'none'",
    "frame-src 'none'",
    "frame-ancestors 'none'",
    "base-uri 'self'",
    "form-action 'self'",
]).encode()
# Swagger UI / ReDoc load scripts from a CDN and would break under the policy.
_CSP_EXEMPT_PATHS = ("/docs", "/redoc", "/openapi.json")


class ApiV2AliasMiddleware:
    """NG-NFR-04: serve ``/api/v2/*`` from the same handlers as ``/api/*``.

    Pure path rewrite (HTTP + WebSocket) so v2 clients and v1 clients hit
    identical routes; runs outermost so rate limiting sees the v1 path.
    ponytail: duplicate routers when v2 needs to *diverge* from v1, not before.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        if scope["type"] in ("http", "websocket") and path.startswith("/api/v2/"):
            scope = dict(scope)
            scope["path"] = "/api/" + path[len("/api/v2/"):]
        await self.app(scope, receive, send)


class SecurityHeadersMiddleware:
    """Inject hardening headers on every HTTP response (pure ASGI, no deps).

    Wires up the previously-unused ``ENABLE_HSTS`` setting and adds the baseline
    headers (anti-MIME-sniffing, clickjacking, referrer leakage) recommended by
    OWASP. WebSocket scopes are passed through untouched.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        send_csp = not path.startswith(_CSP_EXEMPT_PATHS)

        async def send_with_headers(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                headers.extend(_SECURITY_HEADERS)
                if send_csp:
                    headers.append((b"content-security-policy", CONTENT_SECURITY_POLICY))
                if settings.ENABLE_HSTS:
                    headers.append(
                        (b"strict-transport-security", b"max-age=31536000; includeSubDomains")
                    )
            await send(message)

        await self.app(scope, receive, send_with_headers)


class SaveStatusMiddleware:
    """RC24 T-08: a write the disk refused (permission, disk full) still answers 2xx (the change is
    held in memory and retried), so flag it on that response for the UI's persistent banner."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return

        async def send_with_status(message: dict) -> None:
            if message["type"] == "http.response.start":
                error = get_repo().save_status().get("error")
                if error:
                    value = error[:300].encode("ascii", "backslashreplace")
                    message.setdefault("headers", []).append((b"x-netgeo-save-error", value))
            await send(message)

        await self.app(scope, receive, send_with_status)


# ---------------------------------------------------------------------------
# Admin user initialisation helper
# ---------------------------------------------------------------------------

def _init_admin_from_settings() -> None:
    """Initialise the admin account.  Called once from the lifespan hook.

    Resolution order:
    1. Load users persisted by the UI (first-run setup / change-password)
       from NETGEO_AUTH_STORE — these always win over env vars, so a password
       changed in the UI survives restarts even when the env var is stale.
    2. Otherwise, if NETGEO_ADMIN_PASSWORD is set: seed the admin from env.
    3. Otherwise: enter first-run setup mode — the login page prompts the
       first visitor to create the admin password (POST /api/auth/setup).
    """
    configure_auth_store(settings.NETGEO_AUTH_STORE or None)

    if not is_setup_required():
        return  # loaded from the auth store

    if settings.NETGEO_ADMIN_PASSWORD:
        init_admin_user(settings.NETGEO_ADMIN_USER, settings.NETGEO_ADMIN_PASSWORD)
        return

    token, generated = init_setup_token(
        os.environ.get("NETGEO_SETUP_TOKEN") or settings.NETGEO_SETUP_TOKEN
    )
    shown = (
        f"Setup token (one-time, valid until the admin is created): {token}\n"
        "Open  <server-url>/api/auth/setup/claim?token=<token>  in your browser, or send\n"
        "it as the X-Setup-Token header, then create the admin password.\n"
        if generated
        else "The setup token is the configured NETGEO_SETUP_TOKEN value.\n"
    )
    logger.warning(
        "\n\n[FIRST-RUN SETUP] No admin account is configured.\n%s"
        "Or set NETGEO_ADMIN_PASSWORD in your .env file before startup.\n",
        shown,
    )


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    _init_admin_from_settings()
    from app.services.emul_lab import EmulationLeaseUnavailable, get_emul_lab_manager
    from app.services.telnet_console import get_telnet_console_manager
    manager = get_emul_lab_manager()
    telnet = get_telnet_console_manager()
    telnet.attach_loop(asyncio.get_running_loop())
    try:
        await manager.reconcile_stale()
    except EmulationLeaseUnavailable as exc:
        logger.warning("%s", exc)
    except Exception:
        manager.release_lease()
        raise
    logger.info("NetGeo backend started (environment=%s)", settings.ENVIRONMENT)
    try:
        yield
    finally:
        await telnet.close_all()
        await manager.shutdown_all()
        get_repo().flush()
        logger.info("NetGeo backend shutting down.")


def create_app() -> FastAPI:
    install_secret_redaction()
    # The interactive docs and the schema are an unauthenticated map of the whole
    # API; they stay on for development and are removed in production.
    production = settings.ENVIRONMENT == "production"
    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        description="NetGeo — open-source large-scale network simulation platform.",
        lifespan=lifespan,
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )

    # RB-14: in-process rate limiter (outermost middleware so it runs before auth)
    app.add_middleware(RateLimitMiddleware)

    # Reject oversized request bodies before any handler parses them.
    app.add_middleware(MaxBodySizeMiddleware)

    # RB-09: baseline security response headers (+ HSTS when ENABLE_HSTS=1)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(SaveStatusMiddleware)

    # RB-09: tightened CORS — explicit methods and headers instead of wildcards
    app.add_middleware(
        _NativeCORS,
        allow_origins=settings.cors_origins_list,
        allow_origin_regex=settings.NATIVE_CORS_ORIGIN_REGEX or None,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],  # PUT: annotations, ui-prefs, update settings (remote shell is cross-origin)
        allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Request-ID"],
        expose_headers=["X-NetGeo-Save-Error"],
    )

    # NG-NFR-04: /api/v2 alias — rewrites the path before rate limiting and
    # routing see it.
    app.add_middleware(ApiV2AliasMiddleware)

    # DNS-rebinding guard: added last so it is the outermost layer and a bad
    # Host never reaches anything else (incl. WebSocket upgrades).
    app.add_middleware(HostCheckMiddleware)

    register_exception_handlers(app)
    app.include_router(api_router)   # /api/*
    app.include_router(ws_router)    # /ws/*

    @app.get("/api/health", tags=["meta"])
    async def health() -> dict:
        """Public health check — no authentication required."""
        return {
            "status": "ok",
            "app": settings.APP_NAME,
            "version": settings.APP_VERSION,
            "channel": APP_CHANNEL,
            "store": get_repo().save_status(),
        }

    return app


app = create_app()
