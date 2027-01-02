"""NetGeo desktop launcher — native local or remote entry point.

Local mode runs the existing FastAPI backend (already Postgres/Redis-free —
see packaging/README.md) and frontend on one loopback port. Remote mode
health-checks one external engine, serves only the bundled frontend locally,
and opens it in the same native pywebview shell (WebKitGTK on Linux).

ponytail: reuses app.main.app as-is (no edits to the normal dev/Docker
entrypoint) and mounts the frontend in-process instead of adding a second
static file server — one process, one port, nothing new to run.

Run:    python packaging/launcher.py
Smoke:  curl http://127.0.0.1:<port>/api/health
"""
from __future__ import annotations

import contextlib
import ctypes
import ctypes.util
import functools
import json
import mimetypes
import os
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import build_opener

FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    # PyInstaller bundle: app package + frontend_dist + icons were collected
    # as datas into sys._MEIPASS (see netgeo.spec) — no repo layout to walk.
    BUNDLE_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    FRONTEND_DIST = BUNDLE_DIR / "frontend_dist"
    ICONS_DIR = BUNDLE_DIR / "icons"
else:
    REPO_ROOT = Path(__file__).resolve().parent.parent
    sys.path.insert(0, str(REPO_ROOT / "backend"))
    FRONTEND_DIST = Path(os.environ.get("NETGEO_FRONTEND_DIST") or REPO_ROOT / "frontend" / "dist")
    ICONS_DIR = REPO_ROOT / "packaging" / "icons"
    sys.path.insert(0, str(Path(__file__).resolve().parent))  # shell_contract sits beside this file

import shell_contract
from shell_contract import (
    allow_insecure_lan as _allow_insecure_lan,
)
from shell_contract import (
    free_port as _free_port,
)
from shell_contract import (
    local_bind as _local_bind,
)
from shell_contract import (
    normalize_engine_origin as _normalize_engine_origin,
)
from shell_contract import (
    option_value as _option_value,
)
from shell_contract import (
    origin as _origin,
)
from shell_contract import (
    remote_profile as _remote_profile,
)
from shell_contract import (
    runtime_config_path as _runtime_config_path,
)
from shell_contract import (
    validated_switch_command as _validated_switch_command,
)
from shell_contract import (
    wait_until_ready as _wait_until_ready,
)


def _check_remote_health(origin: str, timeout: float = 5.0) -> str:
    return shell_contract.check_remote_health(origin, timeout, build_opener)  # build_opener looked up here so tests can stub it

# Distro-specific WebKitGTK prerequisites (see docs/qa/2026-08-30-shell-dan-
# desktop.md §6 / 2026-08-30-format-installer-linux.md §D — package names
# verified there, not guessed here).
_WEBKIT_INSTALL_HINT = (
    "    Fedora:         sudo dnf install webkit2gtk4.1 python3-gobject gtk3\n"
    "    Ubuntu/Debian:  sudo apt install libwebkit2gtk-4.1-0 python3-gi "
    "gir1.2-webkit2-4.1 libgtk-3-0\n"
    "    (packaged builds bundle Qt/QtWebEngine already, so this GTK path is "
    "only relevant when running from source without packaging/requirements.txt "
    "installed, or on a machine missing base X11/OpenGL libs)"
)


# ---- persistent diagnostics -------------------------------------------------
# QA 2026-11-06: the installed app often showed the desktop's "not responding"
# dialog and nothing was logged (stderr of a .desktop launch goes nowhere), so
# the cause could not be diagnosed afterwards. The launcher (one writer, so the
# rotation is safe) now keeps a rotating log in $XDG_STATE_HOME/netgeo (Windows:
# %LOCALAPPDATA%/netgeo) with its own stderr, the native-window child's
# stderr (Python + Qt/Chromium messages) and any GUI stall the child detects.
_LOG_MAX_BYTES = 1_000_000
_LOG_BACKUPS = 3
_LOG_SKIP = re.compile(r'^INFO:\s+(\d+\.\d+\.\d+\.\d+:\d+ - "|connection (open|closed))')  # uvicorn per-request noise
_STALL_WARN_SECONDS = 2.0  # GUI event loop silent this long = compositor "not responding" territory
_fault_file = None  # keeps the faulthandler target open for the process lifetime


def _state_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    else:
        base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "netgeo"


class _StderrTee:
    """File-like that mirrors everything written to stderr into the log."""

    def __init__(self, original, log) -> None:
        self._original, self._log, self._partial = original, log, ""
        self._lock = threading.Lock()  # the main thread and the child-stderr pump both write

    def write(self, text: str) -> int:
        n = self._original.write(text)
        with self._lock:
            self._partial += text
            *lines, self._partial = self._partial.split("\n")
        for line in lines:
            if line.strip() and not _LOG_SKIP.match(line):
                self._log.info(line.rstrip())
        return n

    def __getattr__(self, name):  # flush/fileno/isatty/encoding...
        return getattr(self._original, name)


def _setup_diagnostics(role: str):
    """Rotating log + faulthandler. Best effort: a read-only home must not
    stop the app. `role` is only a tag in the log line. Returns the logger."""
    import faulthandler
    import logging
    from logging.handlers import RotatingFileHandler

    class LogFile(RotatingFileHandler):
        """Windows cannot rename a file another NetGeo has open: keep appending then. A failed write stays silent, since
        the default report goes to stderr, which is mirrored here: endless recursion."""

        def doRollover(self) -> None:
            try:
                super().doRollover()
            except OSError:
                self.maxBytes += _LOG_MAX_BYTES  # try again later: each try shifts the older backups

        def handleError(self, record) -> None:
            pass

    global _fault_file
    log = logging.getLogger("netgeo.launcher")
    if log.handlers:
        return log
    try:
        directory = _state_dir()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        directory.chmod(0o700)  # an older install left 0775: tighten on upgrade (RC19 R19-17)
        handler = LogFile(
            directory / "netgeo.log", maxBytes=_LOG_MAX_BYTES, backupCount=_LOG_BACKUPS, encoding="utf-8"
        )
        _fault_file = open(directory / "netgeo-fault.log", "a", buffering=1, encoding="utf-8")  # noqa: SIM115
        for f in (directory / "netgeo.log", directory / "netgeo-fault.log"):  # request lines + local paths: owner only (RC18 L4)
            f.chmod(0o600)
    except OSError:
        return log
    handler.setFormatter(logging.Formatter(f"%(asctime)s %(levelname)s {role}[{os.getpid()}] %(message)s"))
    log.setLevel(logging.INFO)
    log.addHandler(handler)
    log.propagate = False
    faulthandler.enable(file=_fault_file, all_threads=True)  # SIGSEGV/SIGABRT/SIGBUS/SIGFPE/SIGILL stacks
    if sys.stderr is not None:
        sys.stderr = _StderrTee(sys.stderr, log)
    log.info("start argv=%s frozen=%s python=%s", sys.argv[1:], FROZEN, sys.version.split()[0])
    return log


def _log(level: str, message: str, *args: object) -> None:
    import logging

    logging.getLogger("netgeo.launcher").log(getattr(logging, level), message, *args)


_MIN_SECRET_KEY_LENGTH = 32


def _secret_key_path() -> Path:
    # Next to runtime.json: the launcher's one per-user data dir.
    return _runtime_config_path().with_name("secret_key")


def _load_or_create_secret_key() -> str:
    """Per-install random JWT signing key, persisted 0600 and never logged.

    The packaged app used to fall back to the public default "change-me", so any
    other local user could forge an admin token. A missing/short/corrupt file is
    replaced (existing sessions just re-login).
    """
    path = _secret_key_path()
    try:
        existing = path.read_text(encoding="utf-8").strip()
        if len(existing) >= _MIN_SECRET_KEY_LENGTH:
            return existing
    except OSError:
        pass
    key = secrets.token_urlsafe(48)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # 0600 from birth
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(key)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    try:
        path.chmod(0o600)  # no-op on Windows, repairs a pre-existing file elsewhere
    except OSError:
        pass
    return key


def _ensure_secret_key() -> None:
    """Must run before app.core.config is first imported (settings are cached)."""
    os.environ.setdefault("ENVIRONMENT", "production")  # no /docs or /openapi.json in the packaged app (RC18 L3)
    current = os.environ.get("SECRET_KEY", "")
    weak = current.lower().startswith(("change-me", "ganti-dengan"))
    if len(current) < _MIN_SECRET_KEY_LENGTH or weak:
        os.environ["SECRET_KEY"] = _load_or_create_secret_key()


def _loopback_hosts(port: int) -> list[str]:
    return [f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"]


def _allow_hosts(entries: list[str]) -> None:
    """Add this engine's loopback Host values to NETGEO_ALLOWED_HOSTS (DNS-rebinding
    guard in app.main.HostCheckMiddleware). Additive so overlapping engines during
    a runtime switch do not revoke each other."""
    current = [h for h in os.environ.get("NETGEO_ALLOWED_HOSTS", "").split(",") if h.strip()]
    os.environ["NETGEO_ALLOWED_HOSTS"] = ",".join(dict.fromkeys(current + entries))


def _revoke_hosts(entries: list[str]) -> None:
    keep = [
        h for h in os.environ.get("NETGEO_ALLOWED_HOSTS", "").split(",")
        if h.strip() and h not in entries
    ]
    if keep:
        os.environ["NETGEO_ALLOWED_HOSTS"] = ",".join(keep)
    else:
        os.environ.pop("NETGEO_ALLOWED_HOSTS", None)


def _bundled_backend():
    """Import the bundled engine only for local modes, never remote clients."""
    _ensure_secret_key()
    import uvicorn
    from app.main import app

    return uvicorn, app


_SPA_RESERVED = ("api", "ws", "docs", "redoc", "assets")


def _spa_fallback_ok(raw_path: str, accept: str | None) -> bool:
    """True when an unmatched GET should get index.html (client-side route).

    Deep links / refreshes such as ``/map`` have no file on disk. Never for the
    API, WebSocket, docs or asset namespaces, for anything that looks like a
    file (has an extension), for traversal attempts, or when the client
    explicitly asks for something other than HTML.
    """
    path = unquote(raw_path)
    if "\x00" in path or "\\" in path:
        return False
    segments = [seg for seg in path.split("/") if seg]
    if any(seg in ("..", ".") for seg in segments):
        return False
    if segments and (segments[0] in _SPA_RESERVED or "." in segments[-1]):
        return False
    return accept is None or "text/html" in accept or "*/*" in accept


def _make_spa_static_files():
    from fastapi.staticfiles import StaticFiles
    from starlette.exceptions import HTTPException

    class SPAStaticFiles(StaticFiles):
        async def get_response(self, path, scope):
            try:
                return await super().get_response(path, scope)
            except HTTPException as exc:
                if exc.status_code != 404 or scope.get("method") not in ("GET", "HEAD"):
                    raise
                accept = dict(scope.get("headers", [])).get(b"accept")
                if not _spa_fallback_ok(scope.get("path", ""), accept.decode("latin-1") if accept else None):
                    raise
                return await super().get_response("index.html", scope)

    return SPAStaticFiles


class _ReservedWebSocketGuard:
    """Reject stray sockets under API/WS namespaces before the SPA mount sees them."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "websocket":
            segments = [seg for seg in scope.get("path", "").split("/") if seg]
            if segments and segments[0] in _SPA_RESERVED:
                await receive()
                await send({"type": "websocket.close", "code": 1008})  # handshake rejected -> HTTP 403, never a 500
                return
        await self.app(scope, receive, send)


# Windows takes types from the registry: .mjs came out as text/plain there, the browser refused MapLibre's worker, and
# no vector layer (sites, links, labels' lines) ever drew on the map.
for _ext, _type in ((".js", "text/javascript"), (".mjs", "text/javascript"), (".css", "text/css"), (".svg", "image/svg+xml"),
                    (".webp", "image/webp"), (".wasm", "application/wasm"), (".glb", "model/gltf-binary")):
    mimetypes.add_type(_type, _ext)

_FRONTEND_MOUNTED = False


def _mount_frontend(app) -> None:
    global _FRONTEND_MOUNTED
    if _FRONTEND_MOUNTED:
        return
    if FRONTEND_DIST.is_dir():
        static_files = _make_spa_static_files()
        mounted = _ReservedWebSocketGuard(
            static_files(directory=str(FRONTEND_DIST), html=True)
        )
        app.mount("/", mounted, name="frontend")
        _FRONTEND_MOUNTED = True
    else:
        print(
            f"[netgeo-launcher] WARNING: {FRONTEND_DIST} not found — "
            "build it first (cd frontend && npm run build). Running API-only.",
            file=sys.stderr,
        )


_TILE_HOSTS = (
    "https://*.tile.openstreetmap.org https://tile.openstreetmap.org "
    "https://*.tile.opentopomap.org https://server.arcgisonline.com "
    "https://*.basemaps.cartocdn.com"
)
_CONNECT_HOSTS = (
    "https://nominatim.openstreetmap.org https://overpass-api.de "
    "https://api.open-elevation.com"
)


def _remote_csp(engine_origin: str) -> str:
    """CSP for the static UI in native-remote mode. Same policy the engine sends
    with its own bundle (app.main.CONTENT_SECURITY_POLICY) except that the page
    must also reach the remote engine: REST/glTF/tile fetches (connect-src, plus
    img-src for tile images) and its WebSocket (ws/wss of the same host:port)."""
    parts = urlsplit(engine_origin)
    ws_origin = f"{'wss' if parts.scheme == 'https' else 'ws'}://{parts.netloc}"
    engine = f"{engine_origin} {ws_origin}"
    return "; ".join([
        "default-src 'self'",
        "script-src 'self' 'wasm-unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        f"img-src 'self' data: blob: {engine_origin} {_TILE_HOSTS}",
        "font-src 'self' data:",
        f"connect-src 'self' blob: data: {engine} {_TILE_HOSTS} {_CONNECT_HOSTS}",
        "worker-src 'self' blob:",
        "child-src 'self' blob:",
        "object-src 'none'",
        "frame-src 'none'",
        "frame-ancestors 'none'",
        "base-uri 'self'",
        "form-action 'self'",
    ])


class _FrontendOnlyHandler(SimpleHTTPRequestHandler):
    """Serve the bundled SPA without importing it into the FastAPI engine."""

    csp = ""  # set per remote engine by _start_remote_frontend

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        if self.csp:
            self.send_header("Content-Security-Policy", self.csp)
        super().end_headers()

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/api" or path.startswith(("/api/", "/ws")):
            self.send_error(404)
            return
        decoded = unquote(path)
        if any(seg == ".." for seg in decoded.split("/")) or "\x00" in decoded or "\\" in decoded:
            self.send_error(404)
            return
        if path != "/" and not (Path(self.directory) / decoded.lstrip("/")).is_file():
            if not _spa_fallback_ok(path, self.headers.get("Accept")):
                self.send_error(404)
                return
            self.path = "/"
        super().do_GET()

    def log_message(self, _format: str, *_args: object) -> None:
        return


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        json.dump(payload, handle)
        handle.flush()
        os.fsync(handle.fileno())
        temporary = Path(handle.name)
    os.replace(temporary, path)


def _load_runtime_profile(args: list[str]) -> dict:
    remote_value = _option_value(args, "--engine-origin", "NETGEO_ENGINE_ORIGIN")
    local_override = (
        any(option in args for option in ("--engine-host", "--engine-port"))
        or any(os.environ.get(name) for name in ("NETGEO_ENGINE_HOST", "NETGEO_ENGINE_PORT"))
        or _no_window_reason(args) is not None
        or os.environ.get("NETGEO_NO_BROWSER") == "1"
    )
    if remote_value:
        allow = _allow_insecure_lan(args)
        return _remote_profile(_normalize_engine_origin(remote_value, allow), allow)
    if local_override:
        return {"mode": "native-offline", "engineOrigin": ""}
    try:
        stored = json.loads(_runtime_config_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"mode": "native-offline", "engineOrigin": ""}
    if isinstance(stored, dict) and stored.get("mode") == "native-remote":
        allow = stored.get("allowInsecureLan") is True
        try:
            return _remote_profile(_normalize_engine_origin(str(stored.get("engineOrigin", "")), allow), allow)
        except SystemExit:
            pass
    if isinstance(stored, dict) and stored.get("mode") == "native-wsl" and sys.platform == "win32":
        try:
            return _validated_switch_command(stored)
        except RuntimeError:
            pass
    return {"mode": "native-offline", "engineOrigin": ""}


def _save_runtime_profile(profile: dict) -> None:
    _write_json_atomic(_runtime_config_path(), profile)


def _start_remote_frontend(
    engine_origin: str,
    allow_insecure_lan: bool = False,
) -> tuple[str, ThreadingHTTPServer, threading.Thread]:
    """Start only the static UI for remote mode; never start bundled FastAPI."""
    if not FRONTEND_DIST.is_dir():
        raise SystemExit(
            f"[netgeo-launcher] {FRONTEND_DIST} not found; remote native mode needs a built frontend"
        )
    port = _free_port()
    handler_class = type("RemoteFrontendHandler", (_FrontendOnlyHandler,), {"csp": _remote_csp(engine_origin)})
    handler = functools.partial(handler_class, directory=str(FRONTEND_DIST))
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    if not _wait_until_ready(port, server_thread):
        server.shutdown()
        server.server_close()
        server_thread.join(timeout=2)
        raise RuntimeError("Remote frontend server failed readiness check.")
    params = {"netgeoRuntime": "native-remote", "netgeoEngine": engine_origin}
    if allow_insecure_lan:
        params["netgeoInsecureLan"] = "1"
    return f"http://127.0.0.1:{port}/?{urlencode(params)}", server, server_thread


def _stop_static_server(server: ThreadingHTTPServer, thread: threading.Thread) -> None:
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    if thread.is_alive():
        raise RuntimeError("Remote frontend server did not stop cleanly.")


_state_lock = None  # open handle on <state file>.lock; the OS lets go of it when this process ends


def _own_state_file(mode: str) -> None:
    """One engine per state file. Each engine holds the whole state in memory and rewrites the file, so a second
    NetGeo dropped every project the first one saved. The second start shows the open window and ends."""
    global _state_lock
    from app.core.config import get_settings

    raw = get_settings().NETGEO_STATE_STORE
    if _state_lock or not raw:
        return
    path = Path(raw).expanduser()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    handle = open(path.with_name(path.name + ".lock"), "a+b")  # noqa: SIM115 - held open on purpose
    handle.seek(0)
    for left in range(20, -1, -1):  # 5 s: after an update the old engine may still be closing
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _state_lock = handle
            return
        except OSError:
            if left:
                time.sleep(0.25)
    handle.close()
    if sys.platform == "win32" and mode == "native-offline":
        user32 = ctypes.windll.user32
        if window := user32.FindWindowW("Window Class", "NetGeo"):  # the class tao gives the shell's window
            if user32.IsIconic(window):
                user32.ShowWindow(window, 9)  # SW_RESTORE
            user32.SetForegroundWindow(window)
            sys.exit(0)
        user32.MessageBoxW(None, "NetGeo is already running with this data.", "NetGeo", 0x40)
    sys.exit(f"[netgeo-launcher] NetGeo is already running with {path}; use its window, or stop it first.")


_WSL_SHARED = {  # setting -> file in NetGeo's folder on Windows: both engines work on the same projects and account
    "NETGEO_STATE_STORE": "state.json", "NETGEO_AUTH_STORE": "auth.json", "NETGEO_PREFS_STORE": "preferences.json",
    "NETGEO_IMAGES_STORE": "emulation-images.json", "NETGEO_OFFLINE_MAP_PATH": "offline-map.mbtiles",
    "NETGEO_USER_PACKS_DIR": "device-packs",
}


def _start_wsl_backend(distro: str) -> tuple[str, object, threading.Thread]:
    """The engine in the user's Linux (WSL 2); this process keeps the lock on the state file for it."""
    _ensure_secret_key()
    _own_state_file("native-offline")
    from app.services import wsl_host
    from engine.emulation import vbox_adaptor

    port, setup_token, native_secret = _free_port(), secrets.token_urlsafe(24), secrets.token_urlsafe(32)
    folder = Path("~/.config/netgeo").expanduser()
    paths = {name: os.environ.get(name) or str(folder / file) for name, file in _WSL_SHARED.items()}
    hello = {"setup": setup_token, "native": native_secret,
             "env": {"NETGEO_WSL": distro, "SECRET_KEY": os.environ["SECRET_KEY"], "ENVIRONMENT": os.environ["ENVIRONMENT"]},
             "paths": {**paths, "NETGEO_FRONTEND_DIST": str(FRONTEND_DIST)}}
    if vboxmanage := vbox_adaptor.program():
        hello["paths"]["NETGEO_VBOXMANAGE"] = vboxmanage
        hello["helper"] = [*_relaunch_argv(), "vbox-wire"]
    engine_origin = _origin("127.0.0.1", port)
    try:
        proc = wsl_host.start(distro, port, hello, lambda line: _log("INFO", "wsl: %s", line))
        try:
            for left in range(20, -1, -1):  # WSL opens the port on the Windows side a moment later
                try:
                    _check_remote_health(engine_origin, 2)
                    break
                except SystemExit:
                    if not left:
                        raise wsl_host.WslError("the engine runs, but Windows cannot reach it: allow localhostForwarding "
                                                "in .wslconfig") from None
                    time.sleep(0.25)
        except BaseException:
            wsl_host.stop(proc)
            raise
    except wsl_host.WslError as exc:
        raise RuntimeError(str(exc)) from exc
    thread = threading.Thread(target=proc.wait, daemon=True)
    thread.start()
    return shell_contract.claim_url(engine_origin, setup_token, "native-offline", native_secret), proc, thread


def _wsl_hello() -> dict:
    """In WSL: the first stdin line, from `_start_wsl_backend` on Windows. Sets this engine's settings and folders."""
    global FRONTEND_DIST
    hello = json.loads(sys.stdin.readline())
    os.environ.update(hello["env"])
    from app.services.wsl_host import linux_path

    for name, value in hello["paths"].items():
        os.environ[name] = linux_path(value)
    if helper := hello.get("helper"):  # a Windows program, started from here through WSL's interop
        os.environ["NETGEO_WINDOWS_HELPER"] = json.dumps([linux_path(helper[0]), *helper[1:]])
    FRONTEND_DIST = Path(os.environ["NETGEO_FRONTEND_DIST"])
    return hello


def _start_local_backend(host: str, port: int, mode: str, hello: dict | None = None) -> tuple[str, object, threading.Thread]:
    _ensure_secret_key()  # before anything reads the settings
    if hello is None:  # in WSL the launcher on Windows holds the lock
        _own_state_file(mode)
    uvicorn, app = _bundled_backend()
    _mount_frontend(app)
    # Security context for this engine instance: only loopback Host values on the
    # bound port are served, and first-run setup needs a token that only this
    # launcher (via the claim URL below) and the console know.
    hosts = _loopback_hosts(port)
    setup_token = hello["setup"] if hello else secrets.token_urlsafe(24)
    _allow_hosts(hosts)
    os.environ["NETGEO_SETUP_TOKEN"] = setup_token
    # Password-less desktop session: only the native window (never the headless /
    # system-browser path) gets it, with a per-start secret held in this process
    # only (not env, not disk, never logged) and distinct from the setup token.
    native_secret = None
    if mode == "native-offline":
        from app.core.native_session import enable_native_session

        native_secret = hello["native"] if hello else secrets.token_urlsafe(32)
        enable_native_session(native_secret)
    # proxy_headers off: request.client must be the real TCP peer, never a value
    # taken from X-Forwarded-For.
    config = uvicorn.Config(app, host=host, port=port, log_level="info", proxy_headers=False)
    server = uvicorn.Server(config)
    server._netgeo_hosts = hosts
    server._netgeo_setup_token = setup_token
    server._netgeo_native_secret = native_secret
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    if not _wait_until_ready(port, thread, host=host):
        _stop_uvicorn(server, thread)
        raise RuntimeError(f"Local engine failed readiness check on {_origin(host, port)}")
    engine_origin = _origin(host, port)
    # The claim URL hands the one-time setup token to the webview as an HttpOnly
    # cookie, so the first-run form works unchanged. After setup (or with a wrong
    # token) it is just a redirect to "/".
    return shell_contract.claim_url(engine_origin, setup_token, mode, native_secret), server, thread


def _stop_uvicorn(server, thread: threading.Thread) -> None:
    _revoke_hosts(getattr(server, "_netgeo_hosts", []))
    native_secret = getattr(server, "_netgeo_native_secret", None)
    if native_secret:
        from app.core.native_session import disable_native_session

        disable_native_session(native_secret)
    if os.environ.get("NETGEO_SETUP_TOKEN") == getattr(server, "_netgeo_setup_token", None):
        os.environ.pop("NETGEO_SETUP_TOKEN", None)
    server.should_exit = True
    thread.join(timeout=10)
    if thread.is_alive():
        server.force_exit = True
        thread.join(timeout=2)
    if thread.is_alive():
        raise RuntimeError("Local engine did not stop cleanly.")


def _dri_driver_path() -> str | None:
    """Best-effort real 64-bit Mesa DRI driver directory on this host, or
    None if it can't find one (never guess — see call site).

    Root cause this fixes (reproduced live against the installed
    netgeo-1.2.125.1 package on this exact machine, Fedora 44):
    ``MESA-LOADER: failed to open iris: /usr/lib/dri/iris_dri.so: wrong ELF
    class: ELFCLASS32 (search paths /usr/lib/x86_64-linux-gnu/dri:
    $ORIGIN/dri:/usr/lib/dri, ...)`` followed by ``EGL: Failed to
    initialize GBM device.`` The bundled ``_internal/libgbm.so.1`` was
    compiled on the release job's Ubuntu-22.04 runner, so Mesa's compiled-
    in default dri-search-path is Debian's layout — it never contains
    Fedora/RHEL's real 64-bit path (``/usr/lib64/dri``), so the loader
    falls through to ``/usr/lib/dri``. On Debian that IS the 64-bit dir;
    on this Fedora box it's the *32-bit* i686-multilib one (`rpm -q
    mesa-dri-drivers` here lists both .x86_64 and .i686) — same libgbm
    default search path, opposite meaning per distro, hence ELFCLASS32.

    Not fixed by hardcoding "/usr/lib64/dri" — that would just move the
    same blind-guess bug to whichever distro doesn't use that path (Arch,
    Debian). Verified instead by actually reading the ELF class byte
    (offset 4 of the file, 2 == 64-bit) of a real ``*_dri.so`` in each
    candidate dir, so this only ever points at a driver that will actually
    load in this (64-bit CPython/Qt) process.
    """
    import glob

    for candidate in (
        "/usr/lib64/dri",  # Fedora / RHEL / openSUSE 64-bit
        "/usr/lib/x86_64-linux-gnu/dri",  # Debian / Ubuntu 64-bit
        "/usr/lib/aarch64-linux-gnu/dri",  # Debian / Ubuntu arm64
        "/usr/lib/dri",  # Arch (and Debian/Ubuntu's own default guess)
    ):
        for so_path in glob.glob(f"{candidate}/*_dri.so"):
            try:
                with open(so_path, "rb") as f:
                    header = f.read(5)
            except OSError:
                continue
            if header[:4] == b"\x7fELF" and header[4] == 2:  # ELFCLASS64
                return candidate
    return None


_EGL_PLATFORM_GBM_KHR = 0x31D7
_GL_PROBE_WHY = ""  # why _hardware_gl_available() last returned False; logged by _decide_gl_mode()


def _loaded_lib(stem: str) -> str:
    """Path of the shared object whose basename starts with `stem` that this
    process actually mapped (shows a bundled copy shadowing the host's)."""
    try:
        with open("/proc/self/maps", encoding="utf-8") as maps:
            for line in maps:
                path = line.rsplit(None, 1)[-1]
                if os.path.basename(path).startswith(stem):
                    return path
    except OSError:
        pass
    return "unknown"


def _dri_render_node() -> str | None:
    """First DRM render node (/dev/dri/renderD*), or None — no render node
    at all (headless box, no /dev/dri, or this user isn't in the `render`
    group so the open below would fail anyway) means no GBM device is
    possible either way. Split out from _hardware_gl_available() as its
    own function purely so tests can stub it directly instead of faking
    pathlib.Path.
    """
    dri_dir = Path("/dev/dri")
    if not dri_dir.is_dir():
        return None
    nodes = sorted(dri_dir.glob("renderD*"))
    return str(nodes[0]) if nodes else None


def _hardware_gl_available() -> bool:
    """Cheap, dependency-free probe: can Chromium's GPU process actually
    build a hardware EGL surface on this host?

    MUST go through the GBM platform specifically, not plain
    eglGetDisplay(EGL_DEFAULT_DISPLAY) — measured by hand while building
    this probe (2026-09-20): eglGetDisplay(EGL_DEFAULT_DISPLAY) +
    eglInitialize() returns True unconditionally on this machine, because
    libEGL's default-platform auto-detect picks X11/Wayland (DISPLAY /
    WAYLAND_DISPLAY are set) and that path never touches libgbm at all. It
    does NOT reproduce the actual bug (confirmed: same call sequence still
    returns True even with LD_LIBRARY_PATH forced at the installed rpm's
    bundled _internal/, which is where the broken libgbm.so.1 lives).
    Chromium's own GPU process, for the headless/off-screen surface this
    launcher needs, initializes EGL through the GBM platform — its
    documented failure is literally "EGL: Failed to initialize GBM
    device" (see _dri_driver_path()) — so the probe has to open a DRM
    render node and drive libgbm the same way: gbm_create_device() then
    eglGetPlatformDisplayEXT(EGL_PLATFORM_GBM_KHR, ...) then
    eglInitialize(). Verified by hand against the exact bundled
    _internal/libgbm.so.1 from the installed netgeo-1.2.125.1 rpm (LD_
    LIBRARY_PATH pointed at it): gbm_create_device() fails outright with
    the same "MESA-LOADER: failed to open iris: ... wrong ELF class"/
    "did not find extension DRI_Mesa version 1" lines this file already
    documents — even with LIBGL_DRIVERS_PATH correctly set first (that
    fix only rescues the 2D/X11-EGL compositing path in _dri_driver_path,
    not the bundled libgbm's own GBM init) — while the real system
    libgbm.so.1 succeeds. That is the actual hw/sw fork this launcher
    needs to detect.

    Runs in-process, no subprocess/--window-child wrapper of its own
    needed: this function only ever executes inside _try_webview(), which
    itself only ever runs inside the `--window-child` re-exec (see
    main()) — already isolated by _run_webview_in_subprocess()'s existing
    SIGABRT handling, so a hard crash here degrades exactly like a Qt/EGL
    abort already does today (this process dies, the parent launcher
    falls back to the system browser).

    Must run AFTER LIBGL_DRIVERS_PATH is set in _try_webview() below, so
    this probe sees the exact driver search path the real Chromium/Qt
    process will use.

    Measured cost (this machine, Fedora 44, real system + bundled
    libgbm/libEGL, single call — the real call site runs it exactly once):
    8-23ms, dominated by the two dlopen calls and the DRM ioctl inside
    gbm_create_device. Never raises: any OSError (no render node, no
    libgbm/libEGL at all, no permission on the node) means no usable
    hardware surface either way.
    """
    global _GL_PROBE_WHY
    render_node = _dri_render_node()
    if render_node is None:
        _GL_PROBE_WHY = "no /dev/dri/renderD* node (headless, or no access)"
        return False
    fd = None
    try:
        lib_gbm = ctypes.CDLL(ctypes.util.find_library("gbm") or "libgbm.so.1")
        egl = ctypes.CDLL(ctypes.util.find_library("EGL") or "libEGL.so.1")
        fd = os.open(render_node, os.O_RDWR)

        lib_gbm.gbm_create_device.restype = ctypes.c_void_p
        lib_gbm.gbm_create_device.argtypes = [ctypes.c_int]
        gbm_device = lib_gbm.gbm_create_device(fd)
        if not gbm_device:
            _GL_PROBE_WHY = (
                f"gbm_create_device({render_node}) returned NULL; libgbm={_loaded_lib('libgbm')}, "
                f"LIBGL_DRIVERS_PATH={os.environ.get('LIBGL_DRIVERS_PATH')}, "
                f"dri dir={_dri_driver_path()} (a bundled libgbm older than the host Mesa "
                "fails here with 'failed to bind extensions')"
            )
            return False

        egl.eglGetProcAddress.restype = ctypes.c_void_p
        egl.eglGetProcAddress.argtypes = [ctypes.c_char_p]
        get_platform_display_addr = egl.eglGetProcAddress(b"eglGetPlatformDisplayEXT")
        if not get_platform_display_addr:
            _GL_PROBE_WHY = f"eglGetPlatformDisplayEXT missing; libEGL={_loaded_lib('libEGL')}"
            return False
        get_platform_display = ctypes.CFUNCTYPE(
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p
        )(get_platform_display_addr)
        display = get_platform_display(_EGL_PLATFORM_GBM_KHR, ctypes.c_void_p(gbm_device), None)
        if not display:
            _GL_PROBE_WHY = f"eglGetPlatformDisplayEXT(GBM) returned EGL_NO_DISPLAY; libEGL={_loaded_lib('libEGL')}"
            return False

        egl.eglInitialize.restype = ctypes.c_int
        egl.eglInitialize.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        if egl.eglInitialize(display, None, None):
            return True
        _GL_PROBE_WHY = f"eglInitialize failed; libEGL={_loaded_lib('libEGL')}"
        return False
    except OSError as exc:
        _GL_PROBE_WHY = f"{type(exc).__name__}: {exc} (errno={exc.errno}, node={render_node})"
        return False
    finally:
        if fd is not None:
            os.close(fd)


def _decide_gl_mode() -> tuple[str, str]:
    """Returns (mode, reason) — mode is "hw" (let Chromium use real GPU
    WebGL) or "sw" (force the SwiftShader flags block below).

    NETGEO_GL env var forces the choice (hw|sw); default "auto" runs
    _hardware_gl_available(). Documented in --help.
    """
    override = os.environ.get("NETGEO_GL", "auto")
    if override in ("hw", "sw"):
        return override, f"NETGEO_GL={override}"
    if not sys.platform.startswith("linux"):
        # DRM/GBM probes only describe Linux. Let Qt/Chromium choose the
        # native graphics backend elsewhere, including D3D on Windows.
        return "hw", "native graphics auto-selection (no Linux EGL probe)"
    if _hardware_gl_available():
        return "hw", "EGL probe succeeded"
    return "sw", f"EGL probe failed (no hardware GL surface): {_GL_PROBE_WHY}"


def _webview_unavailable(exc: Exception | None) -> str:
    if exc is not None and not isinstance(exc, ImportError):
        # a crash or failed start is not a missing package: the WebKitGTK hint would mislead
        return (
            f"[netgeo-launcher] The NetGeo window crashed ({exc}) - see {_state_dir() / 'netgeo.log'} - "
            "opening the system browser instead."
        )
    detail = f" ({exc})" if exc else ""
    return (
        f"[netgeo-launcher] Jendela aplikasi asli tidak tersedia{detail} — "
        "membuka browser sistem sebagai gantinya.\n"
        "  Untuk jendela aplikasi asli, pasang WebKitGTK dulu:\n" + _WEBKIT_INSTALL_HINT
    )


class _WindowBridge:
    """js_api bridge for the frameless window's own title bar (frontend
    NativeTitleBar.tsx, called as window.pywebview.api.*).

    Frameless removes 100% of OS-drawn chrome, so drag/resize/minimize/
    maximize/close all have to be reimplemented here — and pywebview 6.2.1
    itself has real gaps doing that on Wayland (verified against the
    installed library, not assumed):
      - No edge-resize for a frameless window on either backend at all
        (grep platforms/gtk.py and platforms/qt.py: only `easy_drag`'s
        whole-window move exists; no begin_resize_drag/startSystemResize
        call anywhere in the library) — reimplemented below via GDK/Qt
        native calls.
      - Window.move()/gtk_window_move() is a documented Wayland no-op
        (absolute positioning isn't part of xdg-shell) — confirmed live
        2026-09-14: window.move() after a frameless open left the window
        at its original position. So dragging is reimplemented the same
        way, via begin_move_drag/startSystemMove, instead of the CSS
        `pywebview-drag-region` class the pywebview docs suggest (that
        mechanism is built on the broken move()).

    Every method here is invoked by pywebview on a throwaway Thread, not
    the GTK/Qt GUI thread (see webview/util.py js_bridge_call). Confirmed
    live that touching GTK off-thread silently no-ops/races (is_maximized()
    read stale after an off-thread maximize()); wrapping in GLib.idle_add
    fixed it.

    The Qt half used to marshal via `QMetaObject.invokeMethod(receiver, fn,
    QueuedConnection)` — WRONG (Surya QA, 2026-09-14 on 1.2.125.1: pressing
    maximize killed the whole native window and fell back to the browser).
    Verified against the bundled PySide6 6.11.2 binary (`strings` on the
    packaged QtCore.abi3.so, no Qt/PySide6 install exists on this dev
    machine to import and check directly): the ONLY `QMetaObject::
    invokeMethod` symbol compiled in is the classic overload taking a
    `const char*` method NAME, no functor overload exists at all. Passing a
    Python callable as the 2nd arg therefore matches no overload, raises,
    and used to be swallowed by a bare `except Exception: pass` that then
    ran `fn()` synchronously right there on the js_api thread — calling a
    Qt GUI method (showMaximized(), minimize(), destroy()) off the GUI
    thread is undefined behavior in Qt, which is what aborted the child
    process. Fixed with `QTimer.singleShot(0, context, fn)` instead: its
    C++ impl (`QTimer::singleShotImpl(..., QSlotObjectBase*)`, confirmed
    present in the same binary) runs `fn` on `context`'s thread via a
    queued connection — no method-name string, no functor overload needed.
    The direct `fn()` fallback is gone entirely: if scheduling itself fails,
    the operation is skipped, never run off-thread. minimize()/close() now
    route through this too (they used to call pywebview's Window.minimize()/
    destroy() directly, unmarshaled — verified in webview/platforms/qt.py:
    its module-level minimize(uid)/destroy_window(uid) call the Qt widget
    method with zero thread dispatch of their own, so those two were
    exactly as off-thread-unsafe as the broken toggle_maximize, just not
    yet the one Surya happened to click first). Still NOT verified against
    a real running Qt/PySide6 process at the time this was written — that
    gap is now closed (2026-09-14, same day): a scratch venv with the exact
    PySide6 6.11.2 + pywebview 6.2.1 pinned by packaging/requirements.txt
    (verified identical to what's PyInstaller-bundled at
    /opt/netgeo/_internal/PySide6, itself confirmed via `rpm -ql netgeo`)
    ran this exact `_try_webview()` unmodified, on this machine's real
    GNOME Wayland session, driving the real built frontend end-to-end.
    maximize/minimize/close/begin_move/begin_resize all confirmed working
    (QTimer.singleShot marshal fires, no SIGABRT, no off-thread Qt calls).

    Surya separately reported a persistent dark decoration bar (app icon +
    "NetGeo" text + a single unlabeled close button, no minimize/maximize,
    unresponsive to drag) on top of the INSTALLED v1.2.125.1 package — and
    proved with `QT_WAYLAND_DECORATION=bradient` that changing its
    appearance is possible, meaning *some* QtWaylandClient client-side-
    decoration plugin is genuinely being invoked on that build, not just a
    look-alike in our own page. That could not be reproduced here: polling
    `native.frameGeometry()` vs `native.geometry()` every 1-2s for 8s
    straight, through this exact unmodified `_try_webview()` (this fix
    included) against the real backend, the two stayed pixel-identical the
    entire time — Qt's own accounting of zero extra decoration pixels —
    and `native.grab()` shows NativeTitleBar rendering correctly (real
    `_button_layout()` result too: left side, close/minimize/maximize,
    matching Surya's actual `close,minimize,maximize:appmenu` gsetting).
    Same result driving raw PySide6 directly (no pywebview wrapper) and
    with a real QWebEngineView loaded with the real heavy app, ruling out
    "WebEngine itself breaks frameless" as well. So the Python-level
    flag-setting in this file (`frameless=True` -> `Qt.FramelessWindowHint`
    in webview/platforms/qt.py, unmodified pywebview code) is proven
    sufficient and correct in a clean environment with identical library
    versions — the open question is something specific to the PyInstaller-
    frozen runtime at /opt/netgeo (plugin resolution, a stale prior
    install's cached Wayland state, or something not yet identified) that
    a venv reproduction of the same source + same library versions does
    not exhibit. Not guess-fixed here for that reason: re-test against a
    freshly built package with this fix before assuming anything else is
    wrong at the Python level.
    """

    def __init__(self, control_path: Path | None = None, origin: str = "", native_secret: str = "") -> None:
        self._window = None  # bound to the webview.Window via bind() once created
        self._control_path = control_path
        self._origin = origin  # engine origin, so pop-outs only ever load our own UI
        self._native_secret = native_secret  # per-start launcher claim, re-presented by each pop-out
        self._popouts: list = []
        self._pdf_pages: list = []  # off-screen pages kept alive until their PDF is written

    def save_pdf(self, html: str, name: str = "netgeo-report.pdf") -> bool:
        """Report "PDF" (RC23 T-12): window.print() is a no-op in QtWebEngine, so render the report HTML in an
        off-screen page and printToPdf it to a path the user picks. False = not available here (the UI then tells why)."""
        if not self._is_qt() or not isinstance(html, str) or not html or len(html) > 1_900_000:  # setHtml caps at 2 MB
            return False
        name = os.path.basename(str(name or "netgeo-report.pdf")) or "netgeo-report.pdf"

        def run() -> None:
            from PySide6.QtCore import QUrl
            from PySide6.QtWebEngineCore import QWebEnginePage
            from PySide6.QtWidgets import QApplication, QFileDialog

            path = QFileDialog.getSaveFileName(self._native(), "Save PDF", os.path.join(os.path.expanduser("~"), name), "PDF (*.pdf)")[0]
            if not path:
                return
            if not path.lower().endswith(".pdf"):
                path += ".pdf"
            page = QWebEnginePage(QApplication.instance())
            self._pdf_pages.append(page)

            def done(*_args) -> None:
                if page in self._pdf_pages:
                    self._pdf_pages.remove(page)
                page.deleteLater()

            page.pdfPrintingFinished.connect(done)
            page.loadFinished.connect(lambda ok: page.printToPdf(path) if ok else done())
            page.setHtml(html, QUrl("about:blank"))

        self._run_on_gui_thread(run)
        return True

    def open_console(self, path: str) -> bool:
        """Pop a device console (`/console/<id>?...`) into a real second OS window.

        window.open() is not honoured by the webview, so the frontend calls this
        (consolePopout.ts). Framed, not frameless: the frameless title bar chrome
        lives in the main shell only. Same process => same cookies/localStorage.
        """
        if not self._origin or not path.startswith("/console/") or "//" in path or "\\" in path:
            return False
        import webview

        target = f"{self._origin}{path}"
        if self._native_secret:
            # Same claim the main window used: sets the HttpOnly native cookie in THIS window's own cookie
            # jar (a second QtWebEngine window does not reliably share it), then 303s to the console route.
            target = f"{self._origin}{shell_contract.CLAIM_PATH}?{urlencode({'native': self._native_secret, 'next': path})}"
        window = webview.create_window(
            "NetGeo console",
            target,
            width=900,
            height=560,
            min_size=(480, 240),
            background_color="#0F0F0E",
        )
        self._popouts.append(window)
        return True

    def close_popouts(self) -> None:
        """Main window closed: take every pop-out with it, or the orphan keeps the whole app (and its port) alive."""
        popouts, self._popouts = self._popouts, []
        for w in popouts:
            self._run_on_gui_thread(w.destroy)

    def bind(self, window: object) -> None:
        self._window = window

    def _native(self):
        return self._window.native

    def _is_qt(self) -> bool:
        """Which pywebview platform backend is actually driving this window.

        NOT `type(native).__module__` (the previous check): `BrowserView`,
        the native widget class, is defined *inside pywebview's own*
        webview/platforms/qt.py (`class BrowserView(QMainWindow)`), so its
        `__module__` is always "webview.platforms.qt" — never "PySide6" —
        no matter which backend is active. That made the old check always
        False, so every window op fell through to the GTK branch, which
        needs `gi`, which is never bundled (confirmed live: Surya's drag
        attempt on the installed 1.2.125.1 package raised exactly
        `ModuleNotFoundError: No module named 'gi'` from inside begin_move).

        pywebview itself already tracks which backend won: `Window._initialize`
        (webview/window.py) stores the winning platform module on
        `self.gui`, and every built-in Window method dispatches through it
        (`self.gui.destroy_window(...)` etc) — that's the one place
        pywebview keeps this fact, so read it from there instead of
        re-deriving it from a widget class that happens to live in
        pywebview's own package regardless of backend. This can't go stale
        the way the old check did: as long as pywebview keeps using `.gui`
        to dispatch (its own core mechanism), this reads the true answer.
        """
        return self._gui_name() == "qt"

    def _gui_name(self) -> str:
        gui = getattr(self._window, "gui", None)
        return gui.__name__.rsplit(".", 1)[-1] if gui else ""

    def _run_on_gui_thread(self, fn) -> None:
        try:
            if self._is_qt():
                from PySide6.QtCore import QTimer
                from PySide6.QtWidgets import QApplication

                QTimer.singleShot(0, QApplication.instance(), fn)
            elif self._gui_name() == "cocoa":
                from PyObjCTools import AppHelper

                AppHelper.callAfter(fn)  # same main-thread hop pywebview's own cocoa backend uses
            else:
                from gi.repository import GLib

                GLib.idle_add(fn)
        except Exception:  # noqa: BLE001, S110
            pass  # ponytail: marshal failed to schedule (e.g. `gi` missing —
            # never bundled, so the GTK branch is only ever reachable on a
            # source run with system GTK installed) — skip the op, never run
            # it off-thread or let it raise into the js_api caller (see class
            # docstring: an off-thread Qt call is what used to abort the
            # process; an uncaught raise here is what used to print the
            # `gi` traceback to stderr and silently kill the window op).

    def button_layout(self) -> dict:
        """Called once by NativeTitleBar.tsx on mount — see _button_layout()."""
        return _button_layout()

    def minimize(self) -> None:
        self._run_on_gui_thread(lambda: self._window.minimize())

    def close(self) -> None:
        self._run_on_gui_thread(lambda: self._window.destroy())

    def switch_runtime_profile(self, mode: str, engine_origin: str = "", allow_insecure_lan: bool = False) -> dict:
        """Validate a native runtime transition, then hand it to the parent launcher."""
        if self._control_path is None:
            raise RuntimeError("Runtime switching is unavailable outside the managed native launcher.")
        if mode == "native-remote":
            try:
                allow = allow_insecure_lan is True
                origin = _normalize_engine_origin(engine_origin, allow)
                version = _check_remote_health(origin)
            except SystemExit as exc:
                raise RuntimeError(str(exc)) from exc
            command = _remote_profile(origin, allow)
        elif mode == "native-offline":
            version = "local"
            command = {"mode": "native-offline", "engineOrigin": ""}
        else:
            raise RuntimeError(f"Unsupported native runtime mode: {mode}")
        _write_json_atomic(self._control_path, command)
        self._run_on_gui_thread(lambda: self._window.destroy())
        return {"restarting": True, "version": version}

    def toggle_maximize(self) -> None:
        def _do() -> None:
            native = self._native()
            if self._is_qt():
                native.showNormal() if native.isMaximized() else native.showMaximized()
            elif self._gui_name() == "cocoa":
                getattr(native, "window", native).zoom_(None)  # NSWindow zoom toggles maximize
            else:
                native.unmaximize() if native.is_maximized() else native.maximize()

        self._run_on_gui_thread(_do)

    def begin_move(self) -> None:
        def _do() -> None:
            native = self._native()
            if self._is_qt():
                handle = native.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
            elif self._gui_name() == "cocoa":
                from AppKit import NSApp

                getattr(native, "window", native).performWindowDragWithEvent_(NSApp.currentEvent())
            else:
                from gi.repository import Gdk

                seat = Gdk.Display.get_default().get_default_seat()
                _, x, y = seat.get_pointer().get_position()
                native.get_window().begin_move_drag(1, x, y, Gdk.CURRENT_TIME)

        self._run_on_gui_thread(_do)

    def begin_resize(self, edge: str) -> None:
        """`edge` is one of n/s/e/w/ne/nw/se/sw — from the title bar's
        invisible edge/corner hit-zones (NativeTitleBar.tsx)."""

        def _do() -> None:
            native = self._native()
            if self._is_qt():
                from PySide6.QtCore import Qt as QtNS

                edges = {
                    "n": QtNS.Edge.TopEdge,
                    "s": QtNS.Edge.BottomEdge,
                    "e": QtNS.Edge.RightEdge,
                    "w": QtNS.Edge.LeftEdge,
                    "ne": QtNS.Edge.TopEdge | QtNS.Edge.RightEdge,
                    "nw": QtNS.Edge.TopEdge | QtNS.Edge.LeftEdge,
                    "se": QtNS.Edge.BottomEdge | QtNS.Edge.RightEdge,
                    "sw": QtNS.Edge.BottomEdge | QtNS.Edge.LeftEdge,
                }
                handle = native.windowHandle()
                if handle is not None and edge in edges:
                    handle.startSystemResize(edges[edge])
            elif self._gui_name() == "cocoa":
                return  # shortcut: no edge-drag resize on macOS yet, window keeps its native resize edges
            else:
                from gi.repository import Gdk

                edges = {
                    "n": Gdk.WindowEdge.NORTH,
                    "s": Gdk.WindowEdge.SOUTH,
                    "e": Gdk.WindowEdge.EAST,
                    "w": Gdk.WindowEdge.WEST,
                    "ne": Gdk.WindowEdge.NORTH_EAST,
                    "nw": Gdk.WindowEdge.NORTH_WEST,
                    "se": Gdk.WindowEdge.SOUTH_EAST,
                    "sw": Gdk.WindowEdge.SOUTH_WEST,
                }
                if edge not in edges:
                    return
                seat = Gdk.Display.get_default().get_default_seat()
                _, x, y = seat.get_pointer().get_position()
                native.get_window().begin_resize_drag(edges[edge], 1, x, y, Gdk.CURRENT_TIME)

        self._run_on_gui_thread(_do)


_BUNDLE_LOADER_VARS = (
    "GIO_MODULE_DIR",
    "GSETTINGS_SCHEMA_DIR",
    "GI_TYPELIB_PATH",
    "GDK_PIXBUF_MODULE_FILE",
    "FONTCONFIG_FILE",
    "FONTCONFIG_PATH",
    "PYTHONHOME",
    "QT_PLUGIN_PATH",
)


def _system_subprocess_env() -> dict | None:
    """Env for spawning a *system* binary (gsettings, not another copy of
    ourselves) from inside the frozen bundle.

    BUG (2026-09-18, reported by Surya): installed rpm build — minimize/
    maximize buttons missing from the native title bar, only close showed.
    Root cause: PyInstaller's bootloader points LD_LIBRARY_PATH at the
    bundle's _internal/ dir (which ships its own libglib-2.0/libgio-2.0) so
    that our own re-exec'd `netgeo --window-child` finds its bundled Qt libs.
    `gsettings`, a system binary, inherits that same LD_LIBRARY_PATH and
    loads the bundled glib instead of the system one, which can't reach the
    real dconf backend — it silently returns a bogus default ('appmenu:close')
    instead of raising. `_button_layout()`'s parser then sees only "close" as
    a known token and renders just the close button.
    Confirmed by hand: `LD_LIBRARY_PATH=<bundle>/_internal gsettings get
    org.gnome.desktop.wm.preferences button-layout` -> 'appmenu:close' vs the
    real 'close,minimize,maximize:appmenu' with a clean env.

    STILL BROKEN (2026-09-20, this round): the first fix relied on
    LD_LIBRARY_PATH_ORIG, which PyInstaller's bootloader only sets when the
    *parent* process already had LD_LIBRARY_PATH — a normal GNOME desktop
    launch (app grid / dock icon) doesn't, so ORIG was absent and this
    function returned None, i.e. "no change", leaving the bundle path in
    place. Confirmed on the installed netgeo-1.2.125.1 rpm: launching
    `/opt/netgeo/netgeo` from a clean env (no LD_LIBRARY_PATH, matching a
    real desktop launch) and reading /proc/<pid>/environ shows
    LD_LIBRARY_PATH=/opt/netgeo/_internal with **no** LD_LIBRARY_PATH_ORIG
    key at all.
    Fix: don't depend on `*_ORIG` existing. Strip the bundle's own dir out
    of LD_LIBRARY_PATH directly (sys._MEIPASS — the exact path the
    bootloader injects), keeping any unrelated entries the user had. Still
    prefer LD_LIBRARY_PATH_ORIG when it *is* present (covers the case where
    the user already had a custom LD_LIBRARY_PATH). Also drops other
    bundle-injected loader vars (_BUNDLE_LOADER_VARS) that break system
    binaries the same way if set.
    """
    if not FROZEN:
        return None
    env = dict(os.environ)
    orig = env.pop("LD_LIBRARY_PATH_ORIG", None)
    if orig is not None:
        if orig:
            env["LD_LIBRARY_PATH"] = orig
        else:
            env.pop("LD_LIBRARY_PATH", None)
    else:
        bundle_dir = str(getattr(sys, "_MEIPASS", ""))
        kept = [p for p in env.get("LD_LIBRARY_PATH", "").split(":") if p and p != bundle_dir]
        if kept:
            env["LD_LIBRARY_PATH"] = ":".join(kept)
        else:
            env.pop("LD_LIBRARY_PATH", None)
    for var in _BUNDLE_LOADER_VARS:
        env.pop(var, None)
    return env


def _button_layout() -> dict:
    """Read GNOME's `button-layout` gsetting (org.gnome.desktop.wm.
    preferences) so NativeTitleBar.tsx places its own minimize/maximize/
    close buttons on the side/order the user's actual desktop theme uses
    (Surya 2026-09-14: "harus bisa menyesuaikan posisinya dengan tema yang
    ada" — his MacTahoe-Dark theme puts them on the LEFT).

    Format is "LEFT:RIGHT", each side a comma list, e.g.
    'close,minimize,maximize:appmenu' -> left side, order close/minimize/
    maximize; ':minimize,maximize,close' -> right side, same order as our
    hardcoded default. Unknown tokens (appmenu, spacer, icon, ...) are
    dropped; we only care about the three real buttons.

    Falls back to the universal default (right side, minimize/maximize/
    close — same as NativeTitleBar's old hardcoded layout, so nothing
    regresses) when gsettings is missing (non-GNOME desktop, container) or
    the key is unset/malformed. Never raises — a cosmetic read must not
    block window creation.
    """
    default = {"side": "right", "order": ["minimize", "maximize", "close"]}
    if sys.platform == "darwin":
        return {"side": "left", "order": ["close", "minimize", "maximize"]}  # macOS traffic lights
    try:
        result = subprocess.run(
            ["gsettings", "get", "org.gnome.desktop.wm.preferences", "button-layout"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
            env=_system_subprocess_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return default
    if result.returncode != 0:
        return default
    value = result.stdout.strip().strip("'\"")
    if ":" not in value:
        return default
    known = {"close", "minimize", "maximize"}
    left_raw, right_raw = value.split(":", 1)
    left = [t for t in left_raw.split(",") if t in known]
    right = [t for t in right_raw.split(",") if t in known]
    if left and not right:
        return {"side": "left", "order": left}
    if right and not left:
        return {"side": "right", "order": right}
    if left and right:
        # Rare (both sides configured) — take whichever side has more
        # buttons; a tie keeps the right (matches the universal default).
        return {"side": "left", "order": left} if len(left) > len(right) else {"side": "right", "order": right}
    return default


_PYWEBVIEW_EVAL_RE = re.compile(r"new Function\(\s*sanitize_params\(params\),\s*funcBody\s*\)")
# Closure twin of pywebview 6.2.1 js/api.js's `new Function(params, body)` stub
# (same body; `arguments` makes the param names irrelevant). No '%' here: api.js
# is %-formatted by pywebview afterwards.
_PYWEBVIEW_NO_EVAL = (
    "(function (fn) { return function () {"
    ' var __id = (Math.random() + "").substring(2);'
    " var promise = new Promise(function (resolve, reject) {"
    " window.pywebview._checkValue(fn, resolve, reject, __id); });"
    " window.pywebview._jsApiCallback(fn, Array.prototype.slice.call(arguments), __id);"
    " return promise; }; })(funcName)"
)


def _strip_pywebview_eval(js_code: str) -> str:
    """pywebview builds every js_api stub with `new Function`, which our CSP
    (no 'unsafe-eval', deliberately) refuses, killing window.pywebview.api.*
    (title-bar min/max/close). Swap it for a closure; warn if api.js changed."""
    out, n = _PYWEBVIEW_EVAL_RE.subn(lambda _m: _PYWEBVIEW_NO_EVAL, js_code)
    if not n:
        print("[netgeo-launcher] pywebview api.js has no new Function stub to rewrite "
              "(pywebview upgraded?) - js_api may be CSP-blocked", file=sys.stderr)
    return out


class _RunJsWindow:
    """pywebview returns every js_api result via window.evaluate_js, which wraps
    the code in eval() - refused by our CSP, so each api call would hang its
    promise. Same window, but evaluate_js is run_js (plain runJavaScript)."""

    def __init__(self, window):
        self._w = window

    def __getattr__(self, name):
        return getattr(self._w, name)

    def evaluate_js(self, script, callback=None):
        return self._w.run_js(script)


def _patch_pywebview_no_eval() -> None:
    try:
        import webview.util as wu
    except ImportError:  # stubbed/partial webview (tests) - nothing to patch
        return

    orig_load, orig_call = wu.load_js_files, wu.js_bridge_call

    def load_js_files(window, platform):
        js_code, finish = orig_load(window, platform)
        return _strip_pywebview_eval(js_code), finish

    def js_bridge_call(window, func_name, param, value_id):
        return orig_call(_RunJsWindow(window), func_name, param, value_id)

    wu.load_js_files, wu.js_bridge_call = load_js_files, js_bridge_call
    qt = sys.modules.get("webview.platforms.qt")  # imported lazily; patch if already in
    if qt is not None:
        qt.js_bridge_call = js_bridge_call


def _cpu_jiffies() -> dict[str, int]:
    """{"pid:comm[:tid]": utime+stime jiffies} for this process's threads and
    all its descendants (QtWebEngineProcess renderer/gpu/utility). Linux only,
    empty elsewhere; used to show WHO burned the CPU while the GUI stalled."""
    out: dict[str, int] = {}
    proc = Path("/proc")
    if not proc.is_dir():
        return out
    parent: dict[int, int] = {}
    for entry in proc.iterdir():
        if entry.name.isdigit():
            try:
                parent[int(entry.name)] = int((entry / "stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                continue
    mine = {os.getpid()}
    grew = True
    while grew:
        grew = False
        for pid, ppid in parent.items():
            if ppid in mine and pid not in mine:
                mine.add(pid)
                grew = True
    for pid in mine:
        try:
            for task in (proc / str(pid) / "task").iterdir():
                stat = (task / "stat").read_text()
                comm = stat[stat.index("(") + 1 : stat.rindex(")")]
                fields = stat.rsplit(")", 1)[1].split()
                out[f"{pid}:{comm}:{task.name}"] = int(fields[11]) + int(fields[12])
        except (OSError, ValueError, IndexError):
            continue
    return out


def _busiest(before: dict[str, int], after: dict[str, int], seconds: float, top: int = 6) -> str:
    hz = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
    delta = sorted(((after[k] - before.get(k, 0), k) for k in after), reverse=True)[:top]
    return ", ".join(f"{k} {100 * d / hz / max(seconds, 0.001):.0f}%" for d, k in delta if d > 0) or "n/a"


def _mem_available_mb() -> str:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return f"{int(line.split()[1]) // 1024} MB"
    except OSError:
        pass
    return "n/a"


def _start_gui_watchdog(interval: float = 0.25) -> None:
    """Always on in the native-window child. GNOME/KDE show "not responding"
    when the Qt GUI thread has not answered the compositor's ping for ~5 s, and
    the user can only tell us *that* it happened. This posts a queued call to the
    GUI thread every `interval` s and times the answer: one WARNING (with every
    Python thread's stack, load, free memory) as soon as the answer is more than
    _STALL_WARN_SECONDS late, one line when it recovers (how long, and which
    threads/processes burned the CPU meanwhile), and a 60 s summary of the worst
    gap whenever it exceeded 0.5 s. Everything goes to stderr -> parent -> log."""
    import traceback

    from PySide6.QtCore import QObject, Signal, Slot

    class _Pong(QObject):  # created on the GUI thread, so emit() from the worker is queued to it
        ping = Signal()

        def __init__(self) -> None:
            super().__init__()
            self.done = threading.Event()
            self.ping.connect(self._on_ping)

        @Slot()
        def _on_ping(self) -> None:
            self.done.set()

    pong = _Pong()

    def say(message: str) -> None:
        try:
            print(f"[netgeo-gui] {message}", file=sys.stderr, flush=True)
        except (OSError, ValueError):  # parent gone / stream closed: never kill the watchdog
            pass

    def loop() -> None:
        armed = stalled = False  # armed after the first answer: window creation itself is not a stall
        worst = 0.0
        window_start = time.monotonic()
        cpu_before: dict[str, int] = {}
        stall_started = 0.0
        while True:
            pong.done.clear()
            started = time.monotonic()
            try:
                pong.ping.emit()
            except RuntimeError:  # Qt deleted the signal source at shutdown ("Signal source has been deleted"): done
                return
            while not pong.done.wait(0.25):
                waited = time.monotonic() - started
                if armed and waited > _STALL_WARN_SECONDS and not stalled:
                    stalled, stall_started, cpu_before = True, started, _cpu_jiffies()
                    names = {t.ident: t.name for t in threading.enumerate()}
                    stacks = "\n".join(
                        f"--- thread {names.get(ident, ident)}\n" + "".join(traceback.format_stack(frame))
                        for ident, frame in sys._current_frames().items()
                    )
                    load = f"{os.getloadavg()[0]:.1f}" if hasattr(os, "getloadavg") else "n/a"
                    say(
                        f"WARNING GUI thread unresponsive for >{_STALL_WARN_SECONDS:.0f}s "
                        f"(load={load} MemAvailable={_mem_available_mb()})\n{stacks}"
                    )
            took = time.monotonic() - started
            if armed:
                worst = max(worst, took)
                if stalled:
                    say(
                        f"GUI thread recovered after {took:.1f}s; busiest during the stall: "
                        f"{_busiest(cpu_before, _cpu_jiffies(), time.monotonic() - stall_started)}"
                    )
                    stalled = False
                elif took > 0.5:
                    say(f"GUI gap {took:.2f}s")
            armed = True
            if time.monotonic() - window_start >= 60:
                if worst > 0.5:
                    say(f"worst GUI gap in the last 60s: {worst:.2f}s")
                worst, window_start = 0.0, time.monotonic()
            time.sleep(interval)

    threading.Thread(target=loop, daemon=True, name="gui-watchdog").start()


_qt_permission_warning_logged = False


def _warn_qt_permission_once(message: str, log=_log) -> None:
    global _qt_permission_warning_logged
    if _qt_permission_warning_logged:
        return
    _qt_permission_warning_logged = True
    with contextlib.suppress(Exception):  # diagnostics must never break startup
        log("WARNING", message)


_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _is_local_url(url) -> bool:
    """The shell only ever serves its UI from loopback (local and remote modes)."""
    parts = urlsplit(url.toString() if hasattr(url, "toString") else str(url))
    if parts.scheme in ("data", "blob", "about"):
        return True
    return parts.scheme in ("http", "https") and parts.hostname in _LOOPBACK_HOSTS


def _accept_qt_navigation(url, is_main_frame, open_external=webbrowser.open) -> bool:
    """Keep the shell on loopback: an off-host top-level link opens in the system browser."""
    if _is_local_url(url):
        return True
    if is_main_frame:
        open_external(url.toString() if hasattr(url, "toString") else str(url))
    return False


def _apply_qt_feature_permission(
    page, url, feature, permission_policy, feature_enum, log=_log
) -> bool:
    """Answer QtWebEngine's feature request with its enum policy type.

    pywebview 6.2.1 passes integer ``1``/``2`` here. PySide6 6.11's
    ``setFeaturePermission`` requires ``QWebEnginePage.PermissionPolicy``,
    which raises TypeError before the clipboard promise can resolve.
    """
    try:
        names = ("MediaAudioCapture", "MediaVideoCapture", "MediaAudioVideoCapture",
                 "ClipboardSanitizedWrite", "ClipboardReadWrite")
        # an enum member missing in this Qt build must not leave the request unanswered
        granted = {getattr(feature_enum, n) for n in names if hasattr(feature_enum, n)}
        decision = (
            permission_policy.PermissionGrantedByUser
            if feature in granted and _is_local_url(url)
            else permission_policy.PermissionDeniedByUser
        )
        page.setFeaturePermission(url, feature, decision)
    except (AttributeError, TypeError) as exc:
        _warn_qt_permission_once(f"Qt feature-permission patch unavailable: {exc}", log)
        return False
    return True


def _handle_qt_download(download, ask_save_path, log=_log) -> bool:
    """Qt6 QWebEngineDownloadRequest API (pywebview still calls the removed setPath)."""
    try:
        name = os.path.basename(download.downloadFileName() or "") or "download"
        chosen = ask_save_path(os.path.join(download.downloadDirectory() or "", name))
        if not chosen:
            download.cancel()
            return False
        download.setDownloadDirectory(os.path.dirname(chosen))
        download.setDownloadFileName(os.path.basename(chosen))
        download.accept()
    except Exception as exc:  # noqa: BLE001 - a failed save must not crash the UI thread
        _warn_qt_permission_once(f"Qt download failed: {exc}", log)
        return False
    return True


def _install_qt_permission_policy(log=_log, platform_name: str | None = None) -> bool:
    """Replace pywebview's broken Qt permission handler before the window starts."""
    target = sys.platform if platform_name is None else platform_name
    if not (target.startswith("linux") or target == "win32"):
        return False
    if os.environ.get("PYWEBVIEW_GUI", "qt").lower() != "qt":
        return False
    try:
        from webview.platforms import qt as qt_backend

        page_type = qt_backend.QWebPage

        def on_feature_permission_requested(self, url, feature):
            return _apply_qt_feature_permission(
                self,
                url,
                feature,
                page_type.PermissionPolicy,
                page_type.Feature,
                log,
            )

        def on_download_requested(self, download):
            def ask(default):
                from qtpy.QtWidgets import QFileDialog

                return QFileDialog.getSaveFileName(self, "Save", default)[0]

            _handle_qt_download(download, ask, log)

        qt_backend.BrowserView.on_download_requested = on_download_requested
        qt_backend.BrowserView.WebPage.onFeaturePermissionRequested = on_feature_permission_requested
        qt_backend.BrowserView.WebPage.acceptNavigationRequest = (
            lambda self, url, nav_type, is_main_frame: _accept_qt_navigation(url, is_main_frame)
        )
    except Exception as exc:  # noqa: BLE001 - an unavailable patch must not stop startup
        _warn_qt_permission_once(f"Qt feature-permission patch unavailable: {exc}", log)
        return False
    return True


def _enable_webview_downloads(webview, log=_log) -> bool:
    """Let the native webview handle blob/anchor downloads via its save dialog."""
    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
    except (AttributeError, KeyError, TypeError) as exc:
        _warn_qt_permission_once(f"webview downloads unavailable: {exc}", log)
        return False
    return True


def _try_webview(url: str, control_path: Path | None = None) -> bool:
    """Open `url` in a native window (pywebview/WebKitGTK). Blocks on this
    (main) thread until the window closes; returns True if it ran that way.
    Returns False, without blocking, if pywebview or its native backend
    (WebKitGTK/Qt) isn't importable here — caller falls back to the system
    browser instead of crashing.
    """
    # ponytail: prefer the bundled Qt/PySide6 backend over GTK — WebKitGTK's
    # typelibs are a system prerequisite PyInstaller cannot cleanly bundle
    # (no hook collects .typelib/girepository data at all), while Qt/
    # QtWebEngine ships as a self-contained pip wheel that PyInstaller's own
    # bundled hooks (hook-PySide6.QtWebEngineCore.py et al.) already know how
    # to collect in full (helper binary, resources, translations). setdefault
    # so a source-run dev with only system GTK installed can still force it
    # back with PYWEBVIEW_GUI=gtk.
    # macOS ships WKWebView (Cocoa); no Qt bundled there, see netgeo.spec.
    os.environ.setdefault("PYWEBVIEW_GUI", "cocoa" if sys.platform == "darwin" else "qt")
    # setdefault: never override a user who already set LIBGL_DRIVERS_PATH
    # themselves. See _dri_driver_path() for why this can't be a hardcoded
    # path (would just swap which distro it's wrong on).
    if sys.platform.startswith("linux") and "LIBGL_DRIVERS_PATH" not in os.environ:
        driver_path = _dri_driver_path()
        if driver_path:
            os.environ["LIBGL_DRIVERS_PATH"] = driver_path
    # WebGL fix (2026-09-20, this round): "renders normally" above is true
    # for 2D compositing only. Verified live against the INSTALLED
    # netgeo-1.2.125.1 rpm (isolated config dir, CDP probe on the real
    # QtWebEngine renderer, not a browser guess): when EGL/GBM init fails
    # (same host defect as above — stderr shows the identical "EGL: Failed
    # to initialize GBM device"), Chromium falls back to
    # --disable-gpu-compositing on its own for 2D, but a bare
    # `canvas.getContext('webgl')` still returns null — modern Chromium
    # (the version QtWebEngine 6.11 bundles) requires an explicit opt-in to
    # use its bundled SwiftShader software renderer for WebGL, it does not
    # fall back to it silently. This is the actual cause of Physical
    # Plant's "3D view unavailable — WebGL" and (confirmed by canvas probe)
    # a MapLibre canvas with zero GL context on the Map view too, on any
    # host where hardware GL can't be reached.
    # Confirmed by A/B on the same rpm: raw WebGL probe is
    # {ok:false,"reason":"no context"} without this var, and
    # {ok:true,"renderer":"ANGLE (...)"} with it — Map tiles go from a
    # blank canvas to actually rendering. `--enable-unsafe-swiftshader`
    # alone (no --use-gl/--use-angle) was tested and is NOT sufficient by
    # itself; the three flags together are what CDP-verified working.
    #
    # Leader review (2026-09-20, same day): the block above was applied
    # UNCONDITIONALLY — forcing every host, including ones with working
    # hardware GL, onto the CPU SwiftShader path for the rack 3D view and
    # the MapLibre map. Gated behind _decide_gl_mode() instead: only forced
    # when the EGL probe (or an explicit NETGEO_GL=sw) says hardware GL
    # isn't reachable. setdefault: never override a user's own
    # QTWEBENGINE_CHROMIUM_FLAGS.
    gl_mode, gl_reason = _decide_gl_mode()
    if gl_mode == "sw":
        # Forces Qt's own compositor (QRhi) to a CPU rasterizer instead of probing
        # EGL/GLX/Vulkan/GBM: with no EGL surface Qt fails RHI init and QtWebEngine
        # never renders (Fedora 44 Wayland, 2026-09-13). ONLY here: it used to be
        # forced on every Linux host, and with a software scene graph QtWebEngine
        # also runs --disable-gpu, so even a host whose GPU works lost WebGL
        # ("WebGL2 is required to display this map" - Map and Physical Plant 3D),
        # measured 2026-11-06 under headless mutter 51 + i915 with the hw probe passing.
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        os.environ.setdefault(
            "QTWEBENGINE_CHROMIUM_FLAGS",
            "--enable-unsafe-swiftshader --use-gl=angle --use-angle=swiftshader-webgl",
        )
        print(f"[netgeo-launcher] WebGL: software (SwiftShader) — {gl_reason}", file=sys.stderr)
    else:
        print(f"[netgeo-launcher] WebGL: hardware — {gl_reason}", file=sys.stderr)
    # The UI runs one full GC after leaving a large topology: without it V8/Oilpan kept the freed canvas
    # (~600 MB of a 200-node lab) resident until some later pressure (RC23 T-15). A user's own --js-flags win.
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    if "--js-flags" not in flags:
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{flags} --js-flags=--expose-gc".strip()
    try:
        try:
            import PySide6.QtCore  # noqa: F401
        except ImportError as exc:
            # qtpy suppresses the binding's original ImportError; keep it in the log.
            print(f"[netgeo-launcher] Qt binding import: {exc}", file=sys.stderr)
        else:
            try:
                _start_gui_watchdog()
            except Exception as exc:  # noqa: BLE001 - diagnostics must never break startup
                print(f"[netgeo-launcher] gui-watchdog unavailable: {exc}", file=sys.stderr)
        import webview

        _patch_pywebview_no_eval()
        _enable_webview_downloads(webview)
        _install_qt_permission_policy()
    except ImportError as exc:
        print(_webview_unavailable(exc), file=sys.stderr)
        return False

    try:
        # Matches packaging/linux/netgeo.desktop's StartupWMClass=netgeo so
        # GNOME groups the window under the NetGeo taskbar/dock icon instead
        # of a generic "python3" one.
        from gi.repository import GLib

        GLib.set_prgname("netgeo")
    except Exception:  # noqa: BLE001, S110
        pass  # ponytail: cosmetic only (taskbar grouping) — never fatal

    icon_path = ICONS_DIR / "netgeo-256.png"
    parts = urlsplit(url)
    native_secret = (parse_qs(parts.query).get("native") or [""])[0]
    bridge = _WindowBridge(control_path, f"{parts.scheme}://{parts.netloc}", native_secret)
    window = webview.create_window(
        "NetGeo",
        url,
        js_api=bridge,
        # Frameless + our own title bar (Surya 2026-09-14: "tetap frameless+
        # title bar sendiri biar bisa full rounded") — see _WindowBridge for
        # why drag/resize/maximize are reimplemented instead of left to
        # pywebview's own (Wayland-broken) defaults.
        frameless=True,
        easy_drag=False,  # would else make the WHOLE window draggable, breaking map/canvas clicks
        # Windows layered/translucent windows can lose WebEngine surfaces
        # after switching from login to the composited workspace. Keep an
        # opaque backing surface there; other platforms retain rounded corners.
        transparent=sys.platform != "win32",
        background_color="#0F0F0E",  # theme/tokens.ts --ng-bg-0 — avoids a white flash before CSS paints
        # Surya QA, 2026-09-14: default pywebview size (800x600) left the
        # topology UI "berantakan". min_size below is re-measured 2026-09-18
        # a SECOND time (supersedes 680x640 from earlier the same day): a
        # leader review of that 680x640 QA screenshot
        # (docs/qa/shots/native-controls-2026-09-18/03) found the floating
        # nav rail actually OVERLAPPING the topology chips row, search field,
        # bottom tool dock and minimap at that size — the 680x640 floor only
        # ever measured the rail's OWN content height (558px, itself
        # inflated — a live remeasure got 526.5px) against the window,
        # never against the OTHER floating chrome sharing its screen space.
        # NavigationRail.tsx no longer trusts "vertically centered means
        # clear of the edges" for that reason: it now confines itself to a
        # fixed band (RAIL_TOP_CLEAR/RAIL_BOTTOM_CLEAR, theme/shell.ts) sized
        # from real measurements across Topology AND Physical Plant (whose
        # own toolbar is taller), degrading its own content (drop decoration,
        # then scroll the icon list) rather than overlap anything if that
        # band is shorter than its content — so the rail itself no longer
        # drives either floor below. What's left, re-measured the same way
        # (Playwright, this same built frontend/dist, real login+device+
        # inspector-open, element-rect comparison, every pairwise
        # combination asserted non-intersecting, not just eyeballed):
        #   - width floor is now the topology top-left panel (chips+search,
        #     374px wide) and the bottom tool dock both needing to coexist
        #     with the 360px inspector panel without touching it OR the
        #     minimap (which shifts left by the inspector's width when one
        #     is open) — overlap-free from 949px content width, whichever of
        #     those three pairs clears last.
        #   - height floor is no longer the rail (it degrades instead of
        #     overlapping); 604px content height already has every pairwise
        #     combination clear with room to spare, so this file just keeps
        #     that same number rather than shaving it further.
        # min_size adds a margin over the measured width floor (949 -> 980)
        # for a sliver of breathing room. Height used to add +36 here for
        # NativeTitleBar.NATIVE_TITLE_BAR_HEIGHT (a standalone strip that sat
        # above AppShell, eating 36px of the frameless window before content
        # got any of it) — that strip is gone as of 2026-09-20 (Surya QA: it
        # read as an orphan bar above the app's real header, so the window
        # buttons now live inline in TopBar's own row instead, see
        # NativeTitleBar.tsx). The Playwright-measured 604px content floor is
        # therefore the *whole* window height floor now too, no title-bar
        # margin to add on top. On a common 1366x768 laptop screen with a
        # GNOME top bar (~700px usable height), 980x604 leaves comfortable
        # slack on both axes — a real fit, not just a floor that happens to
        # survive. Confirmed enforced on the real Qt/Wayland window:
        # pywebview's Qt backend calls `self.setMinimumSize(*min_size)` on
        # the QMainWindow itself (webview/platforms/qt.py) — a native Qt
        # constraint, not something this file has to re-implement or verify
        # by hand.
        width=1100 if sys.platform == "win32" else 1440,
        height=720 if sys.platform == "win32" else 900,
        min_size=(980, 604),
    )
    bridge.bind(window)
    try:
        # Corners must square off when maximized (GNOME/Windows/macOS
        # convention — CSS side, theme/globals.css `.ng-native-frame--
        # maximized`). These two events fire for ANY state change — our own
        # toggle button, a WM keybinding, drag-to-edge snap — not just
        # clicks inside NativeTitleBar, so they're the authoritative signal
        # (verified in webview/platforms/qt.py changeEvent + gtk.py
        # window-state-event: both call events.maximized/restored.set()
        # from the native window's own state-change callback, which is
        # already running on the GUI thread — no _run_on_gui_thread
        # marshaling needed for the run_js() call itself).
        # run_js, not evaluate_js: the latter wraps the code in eval(), which our CSP
        # (no unsafe-eval) refuses (EvalError) so the event would never fire.
        window.events.closed += bridge.close_popouts  # a pop-out must not outlive the main window (QA F03)
        if control_path is not None:  # parent reads this marker to tell a startup crash from a later one
            window.events.loaded += lambda: shell_contract.ready_marker_path(control_path).touch()
        window.events.maximized += lambda: window.run_js("window.dispatchEvent(new Event('netgeo:maximize'))")
        window.events.restored += lambda: window.run_js("window.dispatchEvent(new Event('netgeo:restore'))")
    except Exception:  # noqa: BLE001, S110
        pass  # ponytail: best-effort corner-rounding sync only, never fatal
    try:
        webview.start(icon=str(icon_path) if icon_path.is_file() else None)
    except Exception as exc:  # noqa: BLE001 - webview.errors.WebViewException when GTK/Qt missing; last-resort fallback to browser
        print(_webview_unavailable(ImportError(str(exc))), file=sys.stderr)
        return False
    return True


def _should_retry_software(sig: str, force_sw: bool, ready: bool, elapsed: float) -> bool:
    """Retry in software GL only for a crash at startup: the window never
    reported ready (a crash after ready, e.g. teardown on user close, must not reopen it)."""
    crashed = sig in ("SIGABRT", "SIGSEGV", "SIGBUS", "SIGILL", "SIGFPE")
    return crashed and not force_sw and "NETGEO_GL" not in os.environ and not ready and elapsed < 10


def _relaunch_argv() -> list[str]:
    """Command to re-invoke this same launcher as a child process (frozen
    PyInstaller build: the bundled exe itself; source run: the interpreter
    plus this file)."""
    if FROZEN:
        return [sys.executable]
    return [sys.executable, str(Path(__file__).resolve())]


def _relaunch(args: list[str]) -> None:
    """Start the app again after this process let go of the state file (the new one waits for the lock)."""
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}
    for name in ("NETGEO_ALLOWED_HOSTS", "NETGEO_SETUP_TOKEN", "NETGEO_WSL_ERROR"):
        env.pop(name, None)
    subprocess.Popen([*_relaunch_argv(), *args], env=env, close_fds=True)


def _webview2_shell() -> Path | None:
    """Windows: the Rust WebView2 window (tools/netgeo-shell) that replaced the QtWebEngine child. Qt showed stale
    compositor frames there: whole panels blinked in and out (Surya QA 19 Dec 2026). PYWEBVIEW_GUI=qt still forces Qt
    on a source run that has PySide6."""
    if sys.platform != "win32" or os.environ.get("PYWEBVIEW_GUI"):
        return None
    root = BUNDLE_DIR if FROZEN else REPO_ROOT / "tools" / "netgeo-shell" / "target" / "release"
    exe = root / "netgeo-shell.exe"
    return exe if exe.is_file() else None


def _check_switch(args: list[str]) -> None:
    """Hidden `--check-switch JSON --control-file P`: the Rust window asks us to validate a runtime switch. Prints the
    engine version and writes the control file, or exits 1 with the reason on stderr."""
    request = json.loads(args[args.index("--check-switch") + 1])
    try:
        command = shell_contract.validated_switch_command(request)
        remote = command["mode"] == "native-remote"
        version = _check_remote_health(command["engineOrigin"]) if remote else "local"
        if command["mode"] == "native-wsl":
            from app.services import wsl_host

            facts = wsl_host.status(command["engineOrigin"])
            if facts["problem"]:
                raise RuntimeError(facts["problem"])
            version = facts["os"]
    except (RuntimeError, ValueError) as exc:
        sys.exit(str(exc))
    _write_json_atomic(Path(args[args.index("--control-file") + 1]), command)
    print(version)


def _pump_child_stderr(stream) -> None:
    """Copy the window child's stderr to ours (-> terminal + log) until EOF."""
    if sys.platform.startswith("linux"):
        try:  # F_SETPIPE_SZ: a stalled reader must not block Chromium's logging on a full 64 KB pipe
            import fcntl

            fcntl.fcntl(stream.fileno(), 1031, 1 << 20)
        except (OSError, ImportError):
            pass
    buffered = b""
    while chunk := os.read(stream.fileno(), 65536):
        buffered += chunk
        *lines, buffered = buffered.split(b"\n")
        for line in lines:
            sys.stderr.write(line.decode("utf-8", "replace") + "\n")
    if buffered:
        sys.stderr.write(buffered.decode("utf-8", "replace") + "\n")


def _run_webview_in_subprocess(url: str, control_path: Path | None = None, force_sw: bool = False) -> bool:
    """Try the native window in a child process, not this one.

    Qt can die with SIGABRT when it can't build a usable GL/EGL/GLX/Vulkan
    surface (confirmed on this bug: happens on plain Wayland with no EGL,
    and again — worse — when QT_QPA_PLATFORM=xcb is forced). A SIGABRT
    kills the process before any Python try/except runs, so it cannot be
    caught in-process. Running the window in a child process means only the
    child dies; this (parent) process — and the uvicorn thread it's about
    to start — is untouched and can fall back to the browser normally.
    """
    child_args = ["--window-child", "-"]  # url (carries secrets) goes over stdin, never argv
    if control_path is not None:
        child_args.extend(["--control-file", str(control_path)])
    ready_path = shell_contract.ready_marker_path(control_path) if control_path is not None else None
    shell = _webview2_shell()
    env = {**os.environ, "NETGEO_GL": "sw"} if force_sw else None
    if shell is not None:
        env = {**os.environ, "NETGEO_LAUNCHER_ARGV": json.dumps(_relaunch_argv())}
    try:
        started = time.monotonic()
        child = subprocess.Popen(
            ([str(shell)] if shell is not None else _relaunch_argv()) + child_args,
            stdin=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        child.stdin.write(url.encode() + b"\n")
        child.stdin.close()
    except OSError as exc:
        print(_webview_unavailable(exc), file=sys.stderr)
        return False
    # The child's stderr (its Python prints, GUI-stall reports and Qt/Chromium
    # messages) goes through this process so ONE writer owns the rotating log.
    pump = threading.Thread(target=_pump_child_stderr, args=(child.stderr,), daemon=True, name="window-stderr")
    pump.start()
    returncode = child.wait()
    pump.join(timeout=2)
    _log("INFO", "native window exited with code %s", returncode)
    if returncode == 0:
        return True
    if returncode < 0:
        sig = signal.Signals(-returncode).name
        ready = ready_path is not None and ready_path.exists()
        if _should_retry_software(sig, force_sw, ready, time.monotonic() - started):
            # The window now only takes the software path when the GL probe says so;
            # if a "hardware" window still dies at startup, retry once in software
            # before giving up on the native window.
            msg = f"[netgeo-launcher] native window died at startup ({sig}) - retrying with software GL (NETGEO_GL=sw)"
            print(msg, file=sys.stderr)
            return _run_webview_in_subprocess(url, control_path, force_sw=True)
        reason = f"signal {sig}"
    else:
        reason = f"exit code {returncode}"
    print(_webview_unavailable(RuntimeError(reason)), file=sys.stderr)
    return False


def _sweep_stale_runtime_dirs() -> None:
    """Remove control dirs a killed launcher left behind (kill -9 / SIGTERM skip the cleanup, RC23 T-09).
    POSIX only: os.kill(pid, 0) is a liveness probe there, but terminates the process on Windows."""
    if os.name != "posix":
        return
    import shutil

    for directory in Path(tempfile.gettempdir()).glob("netgeo-runtime-*-*"):
        pid = directory.name.split("-")[2]
        try:
            if not pid.isdigit() or directory.stat().st_uid != os.getuid():
                continue
            os.kill(int(pid), 0)
        except ProcessLookupError:
            shutil.rmtree(directory, ignore_errors=True)
        except OSError:
            continue  # alive under another uid, or not ours to judge


def _run_native_session(url: str) -> tuple[bool, dict | None]:
    """Run one native window and return an optional validated switch request."""
    _sweep_stale_runtime_dirs()
    with tempfile.TemporaryDirectory(prefix=f"netgeo-runtime-{os.getpid()}-") as directory:
        control_path = Path(directory) / shell_contract.CONTROL_FILE_NAME
        opened = _run_webview_in_subprocess(url, control_path)
        return opened, shell_contract.read_switch_command(control_path)


def _no_window_reason(args: list[str]) -> str | None:
    """Return why the native window should be skipped *by request*
    (`--no-window` flag or `NETGEO_NO_WINDOW=1` env var, same on/off
    convention as NETGEO_NO_BROWSER), or None to try the window normally.

    Kept separate from `_try_webview`'s own fallback so the log line can
    say "skipped, you asked" instead of "skipped, it broke" — variant #4
    of the five distribution forms (see docs/design/13-DISTRIBUTION-PLAN.md
    local-only note / vault netgeo-distribusi-lima-bentuk) made a deliberate
    choice, not a WebKitGTK/Qt failure.
    """
    if "--no-window" in args:
        return "--no-window"
    if os.environ.get("NETGEO_NO_WINDOW") == "1":
        return "NETGEO_NO_WINDOW=1"
    return None


def _print_version() -> None:
    from app.core.config import APP_VERSION

    print(f"NetGeo {APP_VERSION}")


def _print_help() -> None:
    print("NetGeo desktop launcher")
    print()
    print("Usage: netgeo [--version] [--help] [--no-window] [runtime options]")
    print()
    print("  --version    print the app version and exit")
    print("  --help       show this message and exit")
    print("  --no-window  run the backend, open the UI in the system browser")
    print("               instead of a native window (distribution variant #4)")
    print("  --engine-origin URL   use a remote NetGeo engine; do not start bundled backend")
    print("  --allow-insecure-lan  accept plain http:// to a private/tailnet engine (default: https only)")
    print("  --engine-host HOST    local engine bind host: localhost, 127.0.0.1, or ::1")
    print("  --engine-port PORT    local engine port (1-65535; default: free loopback port)")
    print()
    print("Env vars:")
    print("  NETGEO_NO_WINDOW=1    same as --no-window (for systemd/containers)")
    print("  NETGEO_NO_BROWSER=1   run the backend headless, no window/browser")
    print("  NETGEO_ENGINE_ORIGIN  same as --engine-origin")
    print("  NETGEO_ALLOW_INSECURE_LAN=1  same as --allow-insecure-lan")
    print("  NETGEO_ENGINE_HOST    same as --engine-host")
    print("  NETGEO_ENGINE_PORT    same as --engine-port")
    print("  PYWEBVIEW_GUI=gtk|qt|cocoa  force the native-window backend")
    print("  NETGEO_GL=hw|sw|auto  force/auto-probe hardware GL for WebGL (default: auto)")
    print("  Log: $XDG_STATE_HOME/netgeo/netgeo.log (default ~/.local/state/netgeo; Windows %LOCALAPPDATA%/netgeo)")
    print("       rotating 1 MB x 3, includes the window process stderr and any GUI stall > 2 s")


def _refuse_busy_port(host: str, port: int) -> None:
    """A second start on a taken --engine-port used to pass the readiness probe against the FIRST
    engine and open a window talking to it (RC23 T-07): say so and stop instead."""
    family = socket.AF_INET6 if host == "::1" else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # same as uvicorn: TIME_WAIT is not "busy"
        try:
            s.bind((host, port))
        except OSError:
            raise SystemExit(
                f"[netgeo-launcher] port {port} on {host} is already in use: NetGeo is probably already "
                f"running there (use its window, or {_origin(host, port)} in a browser), or start with "
                "another --engine-port."
            ) from None


def _start_runtime(profile: dict, args: list[str], headless_ui: bool = False):
    if profile.get("mode") == "native-remote":
        allow = profile.get("allowInsecureLan") is True
        engine_origin = _normalize_engine_origin(str(profile.get("engineOrigin", "")), allow)
        version = _check_remote_health(engine_origin)
        if engine_origin.startswith("http://") and urlsplit(engine_origin).hostname not in {"localhost", "127.0.0.1", "::1"}:
            print(
                f"[netgeo-launcher] WARNING: {engine_origin} is plain http; the password and session "
                "token cross the network unencrypted. Use https:// unless this link is a trusted LAN/tailnet.",
                file=sys.stderr,
            )
        url, server, thread = _start_remote_frontend(engine_origin, allow)
        print(
            f"[netgeo-launcher] remote engine {engine_origin} ({version}); "
            f"frontend-only UI on {urlsplit(url).scheme}://{urlsplit(url).netloc}"
        )
        return url, "static", server, thread
    if profile.get("mode") == "native-wsl":
        url, proc, thread = _start_wsl_backend(profile["engineOrigin"])
        print(f"[netgeo-launcher] engine in WSL ({profile['engineOrigin']}) on {urlsplit(url).netloc}")
        return url, "wsl", proc, thread
    host, port = _local_bind(args)
    _refuse_busy_port(host, port)
    launch_mode = "headless" if headless_ui else "native-offline"
    url, server, thread = _start_local_backend(host, port, launch_mode)
    print(f"[netgeo-launcher] serving on {_origin(host, port)}")
    if headless_ui:
        # No window to auto-claim the setup token: show the claim link instead.
        print(f"[netgeo-launcher] first-run setup link (token inside, local only): {url}")
    return url, "uvicorn", server, thread


def _stop_runtime(runtime) -> None:
    _url, kind, server, thread = runtime
    if kind == "uvicorn":
        _stop_uvicorn(server, thread)
    elif kind == "wsl":
        from app.services import wsl_host

        wsl_host.stop(server)
    else:
        _stop_static_server(server, thread)


def _run_engine(args: list[str]) -> None:
    """Hidden `engine` mode (shell sidecar seam): uvicorn only, no window, loopback only.

    Prints one `NETGEO_ENGINE_READY port=<n>` stdout line once health is OK. The setup
    token and native secret are deliberately NOT emitted. Exits on SIGTERM or stdin EOF."""
    raw = _option_value(args, "--port", "NETGEO_ENGINE_PORT") or "0"
    if not raw.isdigit() or not 0 <= int(raw) <= 65535:
        sys.exit(f"{shell_contract._ERR} invalid --port {raw!r} (0-65535)")
    port = int(raw) or _free_port("127.0.0.1")  # shortcut: free_port has a small bind race, fine on loopback
    _setup_diagnostics("engine")
    ready_out, sys.stdout = sys.stdout, sys.stderr  # stdout carries only the ready line
    if "--native" in args:  # started by the Windows app in WSL
        _, server, thread = _start_local_backend("127.0.0.1", port, "native-offline", _wsl_hello())
    else:
        _, server, thread = _start_local_backend("127.0.0.1", port, "headless")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    def _watch_stdin() -> None:
        try:
            while sys.stdin.read(4096):
                pass
        except (OSError, ValueError):
            pass
        stop.set()

    threading.Thread(target=_watch_stdin, daemon=True).start()
    print(f"NETGEO_ENGINE_READY port={port}", file=ready_out, flush=True)
    try:
        while not stop.wait(0.2) and thread.is_alive():
            pass
    finally:
        _stop_uvicorn(server, thread)


def main() -> None:
    # ponytail: handled before touching the server/frontend at all — a user
    # running `netgeo --version` should get an instant answer, not a bound
    # port and a spawned window.
    args = sys.argv[1:]
    if "--version" in args:
        _print_version()
        return
    if "--help" in args or "-h" in args:
        _print_help()
        return
    if args[:1] == ["engine"]:  # hidden from --help, like --window-child
        _run_engine(args[1:])
        return
    if args[:1] == ["vbox-wire"]:  # hidden: VirtualBox's network tunnels for the engine in WSL
        from engine.emulation.vbox_adaptor import serve_wire

        serve_wire(sys.stdin.buffer, sys.stdout.buffer)
        return
    if "--check-switch" in args:
        _check_switch(args)
        return
    if "--window-child" in args:
        # ponytail: internal-only re-exec target for _run_webview_in_
        # subprocess — undocumented on purpose, never typed by a user.
        # Isolated here (before mounting/serving anything) so this process
        # does nothing but try the window and report success via exit code.
        # No log file of its own: stderr is a pipe to the parent, which logs it.
        import faulthandler

        faulthandler.enable(all_threads=True)
        if sys.platform.startswith("linux"):
            try:  # PR_SET_PDEATHSIG: never outlive the launcher that owns the engine
                ctypes.CDLL(None).prctl(1, int(signal.SIGTERM))
            except (OSError, AttributeError):
                pass
            if os.getppid() == 1:
                sys.exit(1)
        url = args[args.index("--window-child") + 1]
        if url == "-":
            url = sys.stdin.readline().strip()
        control_path = None
        if "--control-file" in args:
            control_path = Path(args[args.index("--control-file") + 1])
        sys.exit(0 if _try_webview(url, control_path) else 1)

    _setup_diagnostics("launcher")
    profile = _load_runtime_profile(args)
    if os.environ.get("NETGEO_NO_BROWSER") == "1" and profile["mode"] == "native-remote":
        version = _check_remote_health(profile["engineOrigin"])
        print(f"[netgeo-launcher] remote engine healthy ({version}) at {profile['engineOrigin']}")
        return
    reason = _no_window_reason(args)
    no_browser = os.environ.get("NETGEO_NO_BROWSER") == "1"
    # No window either way: no native session, and the first-run claim link goes to the log (service installs, #15).
    try:
        runtime = _start_runtime(profile, args, headless_ui=bool(reason) or no_browser)
    except RuntimeError as exc:
        if profile["mode"] != "native-wsl":
            raise
        # The projects are the same on both sides: open with the Windows engine and say why (Settings > Runtime).
        os.environ["NETGEO_WSL_ERROR"] = str(exc)
        print(f"[netgeo-launcher] the engine in WSL did not start, using the Windows engine: {exc}", file=sys.stderr)
        profile = {"mode": "native-offline", "engineOrigin": ""}
        runtime = _start_runtime(profile, args)
    try:
        if no_browser:
            runtime[3].join()
            return
        if reason:
            print(
                f"[netgeo-launcher] headless: native window skipped by request ({reason}) — "
                "opening system browser."
            )
            webbrowser.open(runtime[0])
            runtime[3].join()
            return

        while True:
            opened_native, command = _run_native_session(runtime[0])
            if not opened_native:
                webbrowser.open(runtime[0])
                runtime[3].join()
                return
            if command is None:
                return
            next_runtime = None
            try:
                command = _validated_switch_command(command)
                if "native-wsl" in (command["mode"], profile["mode"]):
                    # Both engines work on one state file, so never two at once: save, stop, start the app afresh.
                    _save_runtime_profile(command)
                    _stop_runtime(runtime)
                    runtime = None
                    _relaunch(args)
                    return
                next_runtime = _start_runtime(command, args)
            except (OSError, RuntimeError, SystemExit) as exc:
                if next_runtime is not None:
                    _stop_runtime(next_runtime)
                print(f"[netgeo-launcher] runtime switch failed; keeping current engine: {exc}", file=sys.stderr)
                continue
            previous_runtime = runtime
            try:
                _stop_runtime(previous_runtime)
            except RuntimeError as exc:
                _stop_runtime(next_runtime)
                print(f"[netgeo-launcher] runtime switch failed; keeping current engine: {exc}", file=sys.stderr)
                continue
            runtime = next_runtime
            try:
                _save_runtime_profile(command)
            except OSError as exc:
                try:
                    restored = _start_runtime(profile, args)
                except (OSError, RuntimeError, SystemExit) as restore_exc:
                    raise RuntimeError(
                        f"Runtime profile was not saved ({exc}); previous engine could not restart "
                        f"({restore_exc}). The candidate runtime will be stopped."
                    ) from restore_exc
                else:
                    _stop_runtime(next_runtime)
                    runtime = restored
                    print(f"[netgeo-launcher] runtime switch rolled back: {exc}", file=sys.stderr)
                    continue
            profile = command
    finally:
        if runtime is not None:
            _stop_runtime(runtime)


if __name__ == "__main__":
    main()
