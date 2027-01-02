"""Launcher <-> engine contract (v1.3 shell seam, slice S1).

Pure functions/constants a shell (pywebview today, Tauri later) relies on to
start, health-check, claim a session on and control a NetGeo engine. Moved
verbatim from launcher.py; no behaviour change. stdlib only.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import threading
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

_ERR = "[netgeo-launcher]"

# --- Contract constants -------------------------------------------------------
HEALTH_PATH = "/api/health"
CLAIM_PATH = "/api/auth/setup/claim"
CONTROL_FILE_NAME = "switch.json"  # native window child writes a runtime switch request here
READY_MARKER_NAME = "ready"  # touched beside the control file once the window has loaded
ENV_ALLOWED_HOSTS = "NETGEO_ALLOWED_HOSTS"
ENV_SETUP_TOKEN = "NETGEO_SETUP_TOKEN"
ENV_RUNTIME_CONFIG = "NETGEO_RUNTIME_CONFIG"
ENV_ENGINE_ORIGIN = "NETGEO_ENGINE_ORIGIN"
ENV_ENGINE_HOST = "NETGEO_ENGINE_HOST"
ENV_ENGINE_PORT = "NETGEO_ENGINE_PORT"
ENV_ALLOW_INSECURE_LAN = "NETGEO_ALLOW_INSECURE_LAN"
ARG_ENGINE_ORIGIN = "--engine-origin"
ARG_ENGINE_HOST = "--engine-host"
ARG_ENGINE_PORT = "--engine-port"
ARG_ALLOW_INSECURE_LAN = "--allow-insecure-lan"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

_LAN_NETS = tuple(
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
)


def free_port(host: str = "127.0.0.1") -> int:
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return s.getsockname()[1]


def wait_until_ready(
    port: int,
    server_thread: threading.Thread,
    timeout: float = 10.0,
    interval: float = 0.05,
    host: str = "127.0.0.1",
) -> bool:
    """Poll for uvicorn to accept TCP connections instead of a blind sleep
    (measured median ready time ~0.24s vs the old fixed 1.0s — see
    docs/qa/native-lag-2026-09-18.md). Returns False on timeout or if the
    server thread died; caller proceeds either way (no new failure mode)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not server_thread.is_alive():
            return False
        try:
            with socket.create_connection((host, port), timeout=interval):
                return True
        except OSError:
            time.sleep(interval)
    return False


def option_value(args: list[str], name: str, env_name: str) -> str | None:
    """Read a single-value launcher option, with an environment fallback."""
    if name in args:
        index = args.index(name)
        if index + 1 >= len(args) or args[index + 1].startswith("--"):
            raise SystemExit(f"{_ERR} {name} requires a value")
        return args[index + 1]
    value = os.environ.get(env_name)
    return value if value else None


def cleartext_ok(host: str, allow_insecure_lan: bool) -> bool:
    """http:// is acceptable for loopback, or (explicitly opted in) a private/tailnet
    address. shortcut: other hostnames need https because DNS could point anywhere;
    only IP literals and *.ts.net (tailnet, WireGuard-encrypted) are recognised."""
    host = host.rstrip(".").lower()
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return allow_insecure_lan and host.endswith(".ts.net")
    return ip.is_loopback or (allow_insecure_lan and any(ip in n for n in _LAN_NETS if n.version == ip.version))


def remote_profile(origin: str, allow_insecure_lan: bool) -> dict:
    # The opt-in key is stored only when set, so a default profile stays minimal.
    profile = {"mode": "native-remote", "engineOrigin": origin}
    return {**profile, "allowInsecureLan": True} if allow_insecure_lan else profile


def allow_insecure_lan(args: list[str]) -> bool:
    return ARG_ALLOW_INSECURE_LAN in args or os.environ.get(ENV_ALLOW_INSECURE_LAN) == "1"


def normalize_engine_origin(value: str, allow_insecure_lan: bool = False) -> str:
    """Return an HTTP(S) origin suitable for both REST and WebSocket use.

    Plain http:// would send the password and JWT in cleartext, so it is refused
    unless the host is loopback or (with ``allow_insecure_lan``) a private/tailnet
    address."""
    try:
        parsed = urlsplit(value.strip())
        # Accessing .port is deliberate: urllib raises for malformed/out-of-range ports.
        port = parsed.port
    except ValueError as exc:
        raise SystemExit(f"{_ERR} invalid engine origin: {exc}") from exc
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise SystemExit(f"{_ERR} engine origin must be an http:// or https:// URL")
    if parsed.username or parsed.password or port == 0:
        raise SystemExit(f"{_ERR} engine origin cannot contain credentials or port 0")
    if parsed.scheme == "http" and not cleartext_ok(parsed.hostname, allow_insecure_lan):
        raise SystemExit(
            f"{_ERR} remote engine must use https:// (plain http would expose the "
            "password and session token). For a trusted LAN/tailnet address only, opt in with "
            "--allow-insecure-lan or NETGEO_ALLOW_INSECURE_LAN=1."
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def local_bind(args: list[str]) -> tuple[str, int]:
    host = option_value(args, ARG_ENGINE_HOST, ENV_ENGINE_HOST) or "127.0.0.1"
    if host not in LOOPBACK_HOSTS:
        raise SystemExit(f"{_ERR} local engine host must be a loopback: localhost, 127.0.0.1, or ::1")
    raw_port = option_value(args, ARG_ENGINE_PORT, ENV_ENGINE_PORT)
    if raw_port is None:
        return host, free_port(host)
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise SystemExit(f"{_ERR} engine port must be an integer from 1 to 65535") from exc
    if not 1 <= port <= 65535:
        raise SystemExit(f"{_ERR} engine port must be an integer from 1 to 65535")
    return host, port


def origin(host: str, port: int) -> str:
    url_host = f"[{host}]" if host == "::1" else host
    return f"http://{url_host}:{port}"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def check_remote_health(engine_origin: str, timeout: float = 5.0, opener_factory=build_opener) -> str:
    """Fail closed when a configured remote is not a healthy NetGeo engine.
    opener_factory is injectable so the launcher's tests can stub the network."""
    health_url = f"{engine_origin}{HEALTH_PATH}"
    request = Request(health_url, headers={"Accept": "application/json"})
    try:
        with opener_factory(_NoRedirect()).open(request, timeout=timeout) as response:
            final_origin = normalize_engine_origin(response.geturl(), allow_insecure_lan=True)  # caller validated origin
            if response.geturl() != health_url or final_origin != engine_origin:
                raise SystemExit(f"{_ERR} remote health check changed URL/origin; redirects are not allowed")
            payload = json.load(response)
    except HTTPError as exc:
        if 300 <= exc.code < 400:
            detail = "health check redirected; redirects are not allowed"
        elif exc.code in {401, 403}:
            detail = "server denied the health check; verify authentication or proxy policy"
        else:
            detail = f"health check returned HTTP {exc.code}"
        raise SystemExit(f"{_ERR} remote engine unavailable: {detail}") from exc
    except (URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"{_ERR} remote engine unavailable: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("status") != "ok" or payload.get("app") != "NetGeo":
        raise SystemExit(f"{_ERR} remote engine did not identify as a healthy NetGeo backend")
    return str(payload.get("version", "unknown"))


def claim_url(engine_origin: str, setup_token: str, mode: str, native_secret: str | None = None) -> str:
    """One-time setup token (+ per-start native secret) handed to the webview as an HttpOnly cookie."""
    query = urlencode({"netgeoRuntime": mode, "netgeoEngine": engine_origin})
    params = {"token": setup_token, "next": f"/?{query}"}
    if native_secret:
        params["native"] = native_secret
    return f"{engine_origin}{CLAIM_PATH}?{urlencode(params)}"


def ready_marker_path(control_path: Path) -> Path:
    return control_path.with_name(READY_MARKER_NAME)


def read_switch_command(control_path: Path) -> dict | None:
    """Parsed control-file payload, or None when absent/not an object (raises RuntimeError if corrupt)."""
    if not control_path.is_file():
        return None
    try:
        command = json.loads(control_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Invalid native runtime control message: {exc}") from exc
    return command if isinstance(command, dict) else None


def validated_switch_command(command: dict) -> dict:
    mode = command.get("mode")
    if mode == "native-offline":
        return {"mode": mode, "engineOrigin": ""}
    if mode == "native-remote":
        allow = command.get("allowInsecureLan") is True
        return remote_profile(normalize_engine_origin(str(command.get("engineOrigin", "")), allow), allow)
    if mode == "native-wsl" and re.fullmatch(r"[\w.-]{1,64}", str(command.get("engineOrigin", ""))):
        return {"mode": mode, "engineOrigin": command["engineOrigin"]}  # the name of a Linux in WSL
    raise RuntimeError(f"Unsupported runtime switch mode: {mode}")


def runtime_config_path() -> Path:
    override = os.environ.get(ENV_RUNTIME_CONFIG)
    if override:
        return Path(override)
    config_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return config_home / "netgeo" / "runtime.json"
