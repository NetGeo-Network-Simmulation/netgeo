"""Test packaging/launcher.py's WebKitGTK fallback (C1-b slice).

The one thing that matters here: when pywebview or its native backend
(WebKitGTK/Qt) isn't available, the launcher must not crash — it falls back
to the system browser and says why. Uses a stubbed/absent ``webview`` module
so this never needs real WebKitGTK installed in CI.
"""
from __future__ import annotations

import importlib.util
import inspect
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

import pytest

LAUNCHER_PATH = Path(__file__).resolve().parents[2] / "packaging" / "launcher.py"
_spec = importlib.util.spec_from_file_location("netgeo_launcher", LAUNCHER_PATH)
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


# ---- _wait_until_ready() ---------------------------------------------------
# 2026-09-18: replaces a blind `time.sleep(1.0)` before opening the native
# window (docs/qa/native-lag-2026-09-18.md — /api/health measured ready at a
# median ~0.24s, so the fixed sleep wasted ~0.76s of first-paint every launch).


def test_wait_until_ready_true_once_port_accepts_connections():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    alive_thread = type("T", (), {"is_alive": lambda self: True})()
    try:
        assert launcher._wait_until_ready(port, alive_thread, timeout=2.0, interval=0.02) is True
    finally:
        srv.close()


def test_wait_until_ready_false_on_timeout_when_nothing_listens():
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # port freed, nothing accepts on it
    alive_thread = type("T", (), {"is_alive": lambda self: True})()
    assert launcher._wait_until_ready(port, alive_thread, timeout=0.15, interval=0.05) is False


def test_wait_until_ready_false_fast_when_server_thread_dead():
    dead_thread = type("T", (), {"is_alive": lambda self: False})()
    started = time.monotonic()
    assert launcher._wait_until_ready(1, dead_thread, timeout=5.0) is False
    assert time.monotonic() - started < 1.0  # must not wait out the full cap


def test_webview_unavailable_message_names_distro_packages():
    msg = launcher._webview_unavailable(ImportError("no module named webview"))
    assert "webkit2gtk4.1" in msg  # Fedora
    assert "gir1.2-webkit2-4.1" in msg  # Ubuntu/Debian — the one most forgotten
    assert "libwebkit2gtk-4.1-0" in msg


def test_webview_unavailable_crash_message_has_no_webkit_hint():
    msg = launcher._webview_unavailable(RuntimeError("signal SIGSEGV"))
    assert "window crashed" in msg and "netgeo.log" in msg
    assert "webkit" not in msg.lower()


@pytest.mark.parametrize(
    ("sig", "ready", "elapsed", "expected"),
    [("SIGSEGV", False, 2, True), ("SIGSEGV", True, 2, False), ("SIGSEGV", False, 30, False), ("SIGTERM", False, 2, False)],
)
def test_should_retry_software(monkeypatch, sig, ready, elapsed, expected):
    monkeypatch.delenv("NETGEO_GL", raising=False)
    assert launcher._should_retry_software(sig, False, ready, elapsed) is expected
    assert launcher._should_retry_software(sig, True, ready, elapsed) is False


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_crash_after_ready_is_not_retried(monkeypatch, tmp_path, capsys):
    ctl = tmp_path / "switch.json"
    script = f"import os, signal, pathlib; pathlib.Path({str(tmp_path / 'ready')!r}).touch(); os.kill(os.getpid(), signal.SIGSEGV)"
    monkeypatch.delenv("NETGEO_GL", raising=False)
    monkeypatch.setattr(launcher, "_relaunch_argv", lambda: [sys.executable, "-c", script])
    assert launcher._run_webview_in_subprocess("http://127.0.0.1:1", ctl) is False
    err = capsys.readouterr().err
    assert "retrying" not in err and "window crashed" in err


def test_try_webview_falls_back_when_module_missing(monkeypatch, capsys):
    """`import webview` raising ImportError must not propagate — fall back."""
    monkeypatch.setitem(sys.modules, "webview", None)  # forces ImportError on import
    ok = launcher._try_webview("http://127.0.0.1:1")
    assert ok is False
    assert "webkit2gtk4.1" in capsys.readouterr().err


def test_try_webview_falls_back_when_backend_start_fails(monkeypatch, capsys):
    """webview imports fine but start() fails (no WebKitGTK/Qt) — still no crash."""
    fake_webview = type(sys)("webview")
    fake_webview.create_window = lambda *a, **k: None

    def _start(*a, **k):
        raise RuntimeError("You must have either QT or GTK with Python extensions installed")

    fake_webview.start = _start
    monkeypatch.setitem(sys.modules, "webview", fake_webview)

    ok = launcher._try_webview("http://127.0.0.1:1")
    assert ok is False
    assert "webkit2gtk4.1" in capsys.readouterr().err


def test_qt_feature_permission_uses_policy_enums_for_clipboard_and_media():
    class Policy:
        PermissionGrantedByUser = object()
        PermissionDeniedByUser = object()

    class Feature:
        MediaAudioCapture = object()
        MediaVideoCapture = object()
        MediaAudioVideoCapture = object()
        ClipboardSanitizedWrite = object()
        ClipboardReadWrite = object()
        Notifications = object()

    class Page:
        def __init__(self):
            self.calls = []

        def setFeaturePermission(self, url, feature, decision):
            self.calls.append((url, feature, decision))

    page = Page()
    for feature in (
        Feature.ClipboardSanitizedWrite,
        Feature.ClipboardReadWrite,
        Feature.MediaAudioCapture,
        Feature.MediaVideoCapture,
        Feature.MediaAudioVideoCapture,
    ):
        assert launcher._apply_qt_feature_permission(
            page, "http://127.0.0.1", feature, Policy, Feature, lambda *_: None
        )
    assert launcher._apply_qt_feature_permission(
        page, "http://127.0.0.1", Feature.Notifications, Policy, Feature, lambda *_: None
    )
    assert [call[2] for call in page.calls] == [Policy.PermissionGrantedByUser] * 5 + [
        Policy.PermissionDeniedByUser
    ]

    class MissingFeature:
        pass

    # members missing from this Qt build: the request is still answered (denied), never left hanging
    assert launcher._apply_qt_feature_permission(
        page, "http://127.0.0.1", Feature.Notifications, Policy, MissingFeature, lambda *_: None
    )
    assert page.calls[-1][2] is Policy.PermissionDeniedByUser


def test_qt_shell_stays_on_loopback():
    opened = []
    for url in ("http://127.0.0.1:5183/topology", "http://localhost/x", "http://[::1]:9/", "blob:http://127.0.0.1/1", "data:text/html,x"):
        assert launcher._accept_qt_navigation(url, True, opened.append)
    assert not launcher._accept_qt_navigation("https://evil.example/", True, opened.append)
    assert not launcher._accept_qt_navigation("http://127.0.0.1.evil.example/", False, opened.append)
    assert opened == ["https://evil.example/"]  # only top-level off-host links go to the system browser

    class Policy:
        PermissionGrantedByUser = object()
        PermissionDeniedByUser = object()

    class Feature:
        ClipboardReadWrite = object()

    class Page:
        decision = None

        def setFeaturePermission(self, url, feature, decision):
            self.decision = decision

    page = Page()
    launcher._apply_qt_feature_permission(page, "https://evil.example", Feature.ClipboardReadWrite, Policy, Feature, lambda *_: None)
    assert page.decision is Policy.PermissionDeniedByUser


class _Download:
    def __init__(self):
        self.calls = []

    def downloadFileName(self):
        return "R1-routeros.rsc"

    def downloadDirectory(self):
        return "/home/u/Downloads"

    def setDownloadDirectory(self, d):
        self.calls.append(("dir", d))

    def setDownloadFileName(self, n):
        self.calls.append(("name", n))

    def accept(self):
        self.calls.append("accept")

    def cancel(self):
        self.calls.append("cancel")


def test_qt_download_uses_qt6_api_and_keeps_vendor_filename():
    d = _Download()
    seen = []
    assert launcher._handle_qt_download(d, lambda p: seen.append(p) or "/tmp/x/R1-routeros.rsc", lambda *_: None)
    assert seen == ["/home/u/Downloads/R1-routeros.rsc"]
    assert d.calls == [("dir", "/tmp/x"), ("name", "R1-routeros.rsc"), "accept"]


def test_qt_download_cancelled_dialog_cancels_request():
    d = _Download()
    assert not launcher._handle_qt_download(d, lambda p: "", lambda *_: None)
    assert d.calls == ["cancel"]


def test_webview_downloads_are_enabled_for_native_window():
    class Webview:
        settings: ClassVar[dict] = {"ALLOW_DOWNLOADS": False}

    fake = Webview()
    assert launcher._enable_webview_downloads(fake, lambda *_: None)
    assert fake.settings["ALLOW_DOWNLOADS"] is True


def test_main_version_flag_prints_and_exits_without_serving(monkeypatch, capsys):
    """`netgeo --version` must not bind a port or start uvicorn."""
    monkeypatch.setattr(sys, "argv", ["netgeo", "--version"])
    monkeypatch.setattr(launcher, "_mount_frontend", lambda: (_ for _ in ()).throw(
        AssertionError("--version must exit before mounting/serving anything")
    ))
    launcher.main()
    out = capsys.readouterr().out
    assert "NetGeo" in out
    assert "serving on" not in out


def test_main_help_flag_prints_and_exits_without_serving(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["netgeo", "--help"])
    monkeypatch.setattr(launcher, "_mount_frontend", lambda: (_ for _ in ()).throw(
        AssertionError("--help must exit before mounting/serving anything")
    ))
    launcher.main()
    out = capsys.readouterr().out
    assert "Usage: netgeo" in out
    assert "serving on" not in out


def test_no_window_reason_flag_and_env(monkeypatch):
    """--no-window and NETGEO_NO_WINDOW=1 both trigger the headless-by-request
    path (distribution variant #4); neither present -> None (try the window)."""
    monkeypatch.delenv("NETGEO_NO_WINDOW", raising=False)
    assert launcher._no_window_reason(["--no-window"]) == "--no-window"
    assert launcher._no_window_reason([]) is None

    monkeypatch.setenv("NETGEO_NO_WINDOW", "1")
    assert launcher._no_window_reason([]) == "NETGEO_NO_WINDOW=1"


def test_help_flag_documents_no_window(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["netgeo", "--help"])
    launcher.main()
    out = capsys.readouterr().out
    assert "--no-window" in out
    assert "NETGEO_NO_WINDOW" in out


def test_help_documents_remote_and_local_engine_lifecycle(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["netgeo", "--help"])
    launcher.main()
    out = capsys.readouterr().out
    assert "--engine-origin" in out
    assert "--engine-host" in out
    assert "--engine-port" in out
    assert "NETGEO_ENGINE_ORIGIN" in out


def test_local_bind_validates_one_loopback_host_and_port(monkeypatch):
    for name in ("NETGEO_ENGINE_HOST", "NETGEO_ENGINE_PORT"):
        monkeypatch.delenv(name, raising=False)
    assert launcher._local_bind(["--engine-host", "::1", "--engine-port", "8123"]) == ("::1", 8123)
    with pytest.raises(SystemExit, match="loopback"):
        launcher._local_bind(["--engine-host", "0.0.0.0"])
    with pytest.raises(SystemExit, match="1 to 65535"):
        launcher._local_bind(["--engine-port", "0"])


def test_remote_mode_never_mounts_or_runs_bundled_backend(monkeypatch):
    class FakeServer:
        def __init__(self):
            self.shutdown_called = False
            self.close_called = False

        def shutdown(self):
            self.shutdown_called = True

        def server_close(self):
            self.close_called = True

    fake_server = FakeServer()
    fake_thread = type(
        "T", (), {"join": lambda self, timeout=None: None, "is_alive": lambda self: False}
    )()
    opened = []
    monkeypatch.setattr(sys, "argv", ["netgeo", "--engine-origin", "https://engine.test:9443/path"])
    monkeypatch.delenv("NETGEO_NO_BROWSER", raising=False)
    monkeypatch.setattr(launcher, "_check_remote_health", lambda origin: "1.3.0" if origin == "https://engine.test:9443" else "bad")
    monkeypatch.setattr(
        launcher,
        "_start_remote_frontend",
        lambda origin, *_a: (
            "http://127.0.0.1:8124/?netgeoRuntime=native-remote&netgeoEngine=https%3A%2F%2Fengine.test%3A9443",
            fake_server,
            fake_thread,
        ),
    )
    monkeypatch.setattr(launcher, "_bundled_backend", lambda: pytest.fail("remote mode imported bundled backend"))
    monkeypatch.setattr(launcher, "_mount_frontend", lambda _app: pytest.fail("remote mode mounted FastAPI frontend"))
    monkeypatch.setattr(launcher, "_run_native_session", lambda url: (opened.append(url) or True, None))

    launcher.main()

    query = parse_qs(urlsplit(opened[0]).query)
    assert query == {"netgeoRuntime": ["native-remote"], "netgeoEngine": ["https://engine.test:9443"]}
    assert fake_server.shutdown_called is True
    assert fake_server.close_called is True


def test_remote_health_failure_is_honest_and_does_not_start_ui(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["netgeo", "--engine-origin", "https://down.test"])
    monkeypatch.setattr(
        launcher,
        "_check_remote_health",
        lambda _origin: (_ for _ in ()).throw(SystemExit("remote engine unavailable: timed out")),
    )
    monkeypatch.setattr(launcher, "_start_remote_frontend", lambda _origin, *_a: pytest.fail("unhealthy remote started UI"))
    with pytest.raises(SystemExit, match="remote engine unavailable"):
        launcher.main()


def test_headless_local_runs_backend_on_the_same_validated_origin(monkeypatch):
    calls = []
    fake_thread = type(
        "T", (), {"join": lambda self, timeout=None: None, "is_alive": lambda self: False}
    )()
    runtime = ("http://127.0.0.1:8125", "uvicorn", object(), fake_thread)
    monkeypatch.setattr(
        sys,
        "argv",
        ["netgeo", "--engine-host", "127.0.0.1", "--engine-port", "8125"],
    )
    monkeypatch.delenv("NETGEO_ENGINE_ORIGIN", raising=False)
    monkeypatch.setenv("NETGEO_NO_BROWSER", "1")
    monkeypatch.setattr(
        launcher,
        "_start_runtime",
        lambda profile, args, headless_ui=False: calls.append((profile, args, headless_ui)) or runtime,
    )
    monkeypatch.setattr(launcher, "_stop_runtime", lambda stopped: calls.append(("stopped", stopped)))

    launcher.main()

    assert calls[0][0] == {"mode": "native-offline", "engineOrigin": ""}
    assert calls[0][2] is True  # no window: claim link printed, no native session
    assert calls[1] == ("stopped", runtime)


def test_remote_frontend_server_is_static_only_and_bootstraps_one_engine(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<title>NetGeo remote</title>", encoding="utf-8")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    url, server, thread = launcher._start_remote_frontend("http://127.0.0.1:9001")
    try:
        assert thread.is_alive()
        with urlopen(url, timeout=2) as response:
            assert b"NetGeo remote" in response.read()
        query = parse_qs(urlsplit(url).query)
        assert query == {"netgeoRuntime": ["native-remote"], "netgeoEngine": ["http://127.0.0.1:9001"]}
        for path in ("/api/health", "/api/projects", "/ws/topology"):
            with pytest.raises(Exception) as exc:
                urlopen(f"http://127.0.0.1:{server.server_port}{path}", timeout=2)
            assert getattr(exc.value, "code", None) == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    ("initial", "requested"),
    [
        (
            {"mode": "native-offline", "engineOrigin": ""},
            {"mode": "native-remote", "engineOrigin": "https://engine.test:9443"},
        ),
        (
            {"mode": "native-remote", "engineOrigin": "https://engine.test:9443"},
            {"mode": "native-offline", "engineOrigin": ""},
        ),
    ],
)
def test_native_ui_switch_starts_new_runtime_before_stopping_old(monkeypatch, initial, requested):
    events = []
    runtimes = iter(
        [
            ("http://old", "uvicorn", object(), object()),
            ("http://new", "static", object(), object()),
        ]
    )
    windows = iter([(True, requested), (True, None)])
    monkeypatch.setattr(sys, "argv", ["netgeo"])
    for name in ("NETGEO_NO_BROWSER", "NETGEO_NO_WINDOW"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(launcher, "_load_runtime_profile", lambda _args: initial)
    monkeypatch.setattr(
        launcher,
        "_start_runtime",
        lambda profile, _args, headless_ui=False: events.append(("start", profile.copy())) or next(runtimes),
    )
    monkeypatch.setattr(
        launcher,
        "_run_native_session",
        lambda url: events.append(("window", url)) or next(windows),
    )
    monkeypatch.setattr(launcher, "_save_runtime_profile", lambda profile: events.append(("save", profile.copy())))
    monkeypatch.setattr(launcher, "_stop_runtime", lambda runtime: events.append(("stop", runtime[0])))

    launcher.main()

    assert events[:5] == [
        ("start", initial),
        ("window", "http://old"),
        ("start", requested),
        ("stop", "http://old"),
        ("save", requested),
    ]
    assert events[-2:] == [("window", "http://new"), ("stop", "http://new")]


def test_failed_native_switch_stops_candidate_and_keeps_current_runtime(monkeypatch):
    events = []
    old_runtime = ("http://old", "uvicorn", object(), object())
    candidate = ("http://candidate", "static", object(), object())
    restored = ("http://restored", "uvicorn", object(), object())
    runtimes = iter([old_runtime, candidate, restored])
    windows = iter(
        [
            (True, {"mode": "native-remote", "engineOrigin": "https://engine.test"}),
            (True, None),
        ]
    )
    monkeypatch.setattr(sys, "argv", ["netgeo"])
    for name in ("NETGEO_NO_BROWSER", "NETGEO_NO_WINDOW"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        launcher, "_load_runtime_profile", lambda _args: {"mode": "native-offline", "engineOrigin": ""}
    )
    monkeypatch.setattr(launcher, "_start_runtime", lambda *_args, **_kwargs: next(runtimes))
    monkeypatch.setattr(
        launcher,
        "_run_native_session",
        lambda url: events.append(("window", url)) or next(windows),
    )
    monkeypatch.setattr(
        launcher,
        "_save_runtime_profile",
        lambda _profile: (_ for _ in ()).throw(OSError("config read-only")),
    )
    monkeypatch.setattr(launcher, "_stop_runtime", lambda runtime: events.append(("stop", runtime[0])))

    launcher.main()

    assert events == [
        ("window", "http://old"),
        ("stop", "http://old"),
        ("stop", "http://candidate"),
        ("window", "http://restored"),
        ("stop", "http://restored"),
    ]


def test_failed_save_and_restore_stops_candidate_and_exits(monkeypatch):
    old = ("http://old", "uvicorn", object(), object())
    candidate = ("http://candidate", "static", object(), object())
    events = []
    runtimes = iter([old, candidate])
    monkeypatch.setattr(sys, "argv", ["netgeo"])
    monkeypatch.delenv("NETGEO_NO_BROWSER", raising=False)
    monkeypatch.delenv("NETGEO_NO_WINDOW", raising=False)
    monkeypatch.setattr(launcher, "_load_runtime_profile", lambda _args: {"mode": "native-offline", "engineOrigin": ""})

    def start(*_args, **_kwargs):
        try:
            return next(runtimes)
        except StopIteration:
            raise RuntimeError("old engine cannot restart") from None

    monkeypatch.setattr(launcher, "_start_runtime", start)
    monkeypatch.setattr(launcher, "_run_native_session", lambda _url: (True, {"mode": "native-remote", "engineOrigin": "https://engine.test"}))
    monkeypatch.setattr(launcher, "_save_runtime_profile", lambda _profile: (_ for _ in ()).throw(OSError("config read-only")))
    monkeypatch.setattr(launcher, "_stop_runtime", lambda runtime: events.append(runtime[0]))

    with pytest.raises(RuntimeError, match="candidate runtime will be stopped"):
        launcher.main()
    assert events == ["http://old", "http://candidate"]


def test_failed_old_shutdown_rolls_back_candidate_without_saving(monkeypatch):
    events = []
    old = ("http://old", "uvicorn", object(), object())
    candidate = ("http://candidate", "static", object(), object())
    runtimes = iter([old, candidate])
    windows = iter([(True, {"mode": "native-remote", "engineOrigin": "https://engine.test"}), (True, None)])
    monkeypatch.setattr(sys, "argv", ["netgeo"])
    monkeypatch.delenv("NETGEO_NO_BROWSER", raising=False)
    monkeypatch.delenv("NETGEO_NO_WINDOW", raising=False)
    monkeypatch.setattr(launcher, "_load_runtime_profile", lambda _args: {"mode": "native-offline", "engineOrigin": ""})
    monkeypatch.setattr(launcher, "_start_runtime", lambda *_args, **_kwargs: next(runtimes))
    monkeypatch.setattr(launcher, "_run_native_session", lambda url: events.append(("window", url)) or next(windows))
    monkeypatch.setattr(launcher, "_save_runtime_profile", lambda _profile: pytest.fail("failed switch was saved"))

    failed_once = False
    def stop(runtime):
        nonlocal failed_once
        events.append(("stop", runtime[0]))
        if runtime is old and not failed_once:
            failed_once = True
            raise RuntimeError("old server still running")

    monkeypatch.setattr(launcher, "_stop_runtime", stop)
    launcher.main()
    assert events == [
        ("window", "http://old"), ("stop", "http://old"),
        ("stop", "http://candidate"), ("window", "http://old"), ("stop", "http://old"),
    ]


def test_real_local_remote_local_runtime_lifecycle(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("NetGeo UI", encoding="utf-8")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    local = launcher._start_runtime({"mode": "native-offline", "engineOrigin": ""}, [])
    try:
        with urlopen(f"{urlsplit(local[0]).scheme}://{urlsplit(local[0]).netloc}/api/health", timeout=2) as response:
            assert json.load(response)["app"] == "NetGeo"
        monkeypatch.setattr(launcher, "_check_remote_health", lambda _origin: "test")
        remote = launcher._start_runtime({"mode": "native-remote", "engineOrigin": "http://127.0.0.1:9001"}, [])
        try:
            with urlopen(remote[0], timeout=2) as response:
                assert b"NetGeo UI" in response.read()
            launcher._stop_runtime(local)
            local = None
            replacement = launcher._start_runtime({"mode": "native-offline", "engineOrigin": ""}, [])
            try:
                with urlopen(f"{urlsplit(replacement[0]).scheme}://{urlsplit(replacement[0]).netloc}/api/health", timeout=2) as response:
                    assert json.load(response)["app"] == "NetGeo"
                launcher._stop_runtime(remote)
                remote = None
            finally:
                launcher._stop_runtime(replacement)
        finally:
            if remote is not None:
                launcher._stop_runtime(remote)
    finally:
        if local is not None:
            launcher._stop_runtime(local)


def test_local_readiness_failure_requests_graceful_exit(monkeypatch):
    class FakeConfig:
        def __init__(self, app, **kwargs):
            self.app = app
            self.kwargs = kwargs

    class FakeServer:
        latest = None

        def __init__(self, config):
            self.config = config
            self.should_exit = False
            FakeServer.latest = self

        def run(self):
            return None

    fake_uvicorn = type("Uvicorn", (), {"Config": FakeConfig, "Server": FakeServer})
    monkeypatch.setattr(launcher, "_bundled_backend", lambda: (fake_uvicorn, object()))
    monkeypatch.setattr(launcher, "_mount_frontend", lambda _app: None)
    monkeypatch.setattr(launcher, "_wait_until_ready", lambda *args, **kwargs: False)

    with pytest.raises(RuntimeError, match="failed readiness"):
        launcher._start_local_backend("127.0.0.1", 8126, "native-offline")
    assert FakeServer.latest.should_exit is True


def test_static_readiness_failure_closes_and_joins_server(monkeypatch, tmp_path):
    events = []

    class FakeServer:
        def __init__(self, *_args):
            pass

        def serve_forever(self):
            return None

        def shutdown(self):
            events.append("shutdown")

        def server_close(self):
            events.append("close")

    class FakeThread:
        def __init__(self, **_kwargs):
            pass

        def start(self):
            events.append("start")

        def join(self, timeout=None):
            events.append(("join", timeout))

        def is_alive(self):
            return False

    (tmp_path / "index.html").write_text("ok", encoding="utf-8")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    monkeypatch.setattr(launcher, "ThreadingHTTPServer", FakeServer)
    monkeypatch.setattr(launcher.threading, "Thread", FakeThread)
    monkeypatch.setattr(launcher, "_wait_until_ready", lambda *args, **kwargs: False)
    with pytest.raises(RuntimeError, match="failed readiness"):
        launcher._start_remote_frontend("https://engine.test")
    assert events == ["start", "shutdown", "close", ("join", 2)]


def test_uvicorn_shutdown_sets_should_exit_and_joins():
    server = type("Server", (), {"should_exit": False, "force_exit": False})()

    class Thread:
        def __init__(self):
            self.joins = []
            self.alive = True

        def join(self, timeout=None):
            self.joins.append(timeout)
            self.alive = False

        def is_alive(self):
            return self.alive

    thread = Thread()
    launcher._stop_uvicorn(server, thread)
    assert server.should_exit is True
    assert thread.joins == [10]


def test_remote_health_rejects_redirects():
    class RedirectHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", "http://example.test/api/health")
            self.end_headers()

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(SystemExit, match="redirect"):
            launcher._check_remote_health(f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_remote_health_rejects_changed_final_origin(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def geturl(self):
            return "https://other.test/api/health"

    opener = type("Opener", (), {"open": lambda self, *_args, **_kwargs: Response()})()
    monkeypatch.setattr(launcher, "build_opener", lambda *_args: opener)
    with pytest.raises(SystemExit, match="changed URL/origin"):
        launcher._check_remote_health("https://engine.test")


def test_window_bridge_writes_switch_request_then_closes(monkeypatch, tmp_path):
    control = tmp_path / "switch.json"
    window = type("Window", (), {"destroy": lambda self: setattr(self, "destroyed", True)})()
    window.destroyed = False
    bridge = launcher._WindowBridge(control)
    bridge.bind(window)
    monkeypatch.setattr(bridge, "_run_on_gui_thread", lambda callback: callback())
    monkeypatch.setattr(launcher, "_check_remote_health", lambda _origin: "1.3.0")

    result = bridge.switch_runtime_profile("native-remote", "https://engine.test:9443/path")

    assert result == {"restarting": True, "version": "1.3.0"}
    assert json.loads(control.read_text(encoding="utf-8")) == {
        "mode": "native-remote",
        "engineOrigin": "https://engine.test:9443",
    }
    assert window.destroyed is True


@pytest.mark.parametrize("mode", ["headless", "full-online", "native-google"])
def test_native_bridge_rejects_modes_it_cannot_apply(tmp_path, mode):
    bridge = launcher._WindowBridge(tmp_path / "switch.json")
    with pytest.raises(RuntimeError, match="Unsupported native runtime mode"):
        bridge.switch_runtime_profile(mode, "https://engine.test")
    assert not (tmp_path / "switch.json").exists()


def test_run_webview_in_subprocess_true_on_clean_exit(monkeypatch):
    """Child process exits 0 (window opened and closed normally) -> True."""
    monkeypatch.setattr(launcher, "_relaunch_argv", lambda: [sys.executable, "-c", "pass"])
    assert launcher._run_webview_in_subprocess("http://127.0.0.1:1") is True


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signal return code")
def test_run_webview_in_subprocess_false_and_no_raise_on_sigabrt(monkeypatch, capsys):
    """A child that dies from a signal (the real bug: Qt SIGABRT when no
    GL/EGL/GLX/Vulkan surface is available) must not crash the parent — it
    reports False and names the signal, same as any other native failure."""
    abort_script = "import os, signal; os.kill(os.getpid(), signal.SIGABRT)"
    monkeypatch.setattr(launcher, "_relaunch_argv", lambda: [sys.executable, "-c", abort_script])
    ok = launcher._run_webview_in_subprocess("http://127.0.0.1:1")
    assert ok is False
    assert "SIGABRT" in capsys.readouterr().err


def test_window_child_url_travels_on_stdin_not_argv(monkeypatch):
    import io

    got = {}
    monkeypatch.setattr(sys, "argv", ["netgeo", "--window-child", "-"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("http://secret?token=t&native=n\n"))
    monkeypatch.setattr(launcher, "_try_webview", lambda url, control_path=None: got.setdefault("u", url) and True)
    with pytest.raises(SystemExit):
        launcher.main()
    assert got["u"] == "http://secret?token=t&native=n"
    popen_src = inspect.getsource(launcher._run_webview_in_subprocess)
    assert '"--window-child", url' not in popen_src


def test_window_child_flag_runs_try_webview_and_exits(monkeypatch):
    """`--window-child <url>` must call _try_webview(url) and exit via its
    result, without mounting the frontend or starting uvicorn."""
    monkeypatch.setattr(sys, "argv", ["netgeo", "--window-child", "http://x"])
    monkeypatch.setattr(launcher, "_try_webview", lambda url, control_path=None: url == "http://x")
    monkeypatch.setattr(launcher, "_mount_frontend", lambda: (_ for _ in ()).throw(
        AssertionError("--window-child must not mount/serve anything")
    ))
    try:
        launcher.main()
    except SystemExit as exc:
        assert exc.code == 0
    else:
        raise AssertionError("--window-child must call sys.exit()")


class _FakeEvent:
    """Stands in for pywebview's `webview.window.Event` — only the `+=`
    subscribe contract matters here (`window.events.maximized += handler`).
    Recording every subscribed handler (not just the count) lets a test
    fire them and assert on the resulting effect, exactly like the real
    window.events.maximized.set() would."""

    def __init__(self) -> None:
        self.handlers: list = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class _FakeWindow:
    def __init__(self) -> None:
        self.events = type("Events", (), {"maximized": _FakeEvent(), "restored": _FakeEvent(), "closed": _FakeEvent()})()
        self.run_js_calls: list[str] = []

    def run_js(self, script: str) -> None:
        self.run_js_calls.append(script)


def test_try_webview_succeeds_when_backend_available(monkeypatch):
    """Sanity check the happy path too: start() returning normally -> True."""
    fake_webview = type(sys)("webview")
    calls = {}
    fake_window = _FakeWindow()

    def _create_window(title, url, **kwargs):
        calls.update(title=title, url=url, **kwargs)
        return fake_window

    fake_webview.create_window = _create_window
    fake_webview.start = lambda **k: None
    monkeypatch.setitem(sys.modules, "webview", fake_webview)

    ok = launcher._try_webview("http://127.0.0.1:1")
    assert ok is True
    assert calls["title"] == "NetGeo"
    assert calls["url"] == "http://127.0.0.1:1"
    # frameless + transparent are the 2026-09-14 decision (custom rounded
    # title bar) — keep this sharp, not just "didn't throw".
    assert calls["frameless"] is True
    assert calls["transparent"] is (sys.platform != "win32")
    # BUG 4 (Surya QA, 2026-09-14): pywebview's 800x600 default left the
    # topology UI broken. Re-measured 2026-09-18 a SECOND time (supersedes
    # 680x640 from earlier the same day): a leader review of that 680x640
    # screenshot found the floating nav rail overlapping the topology chips
    # row/search field/bottom dock/minimap — the 680x640 floor only measured
    # the rail's own content height against the window, never against the
    # OTHER floating chrome sharing its space. NavigationRail.tsx now
    # confines itself to a fixed band instead (RAIL_TOP_CLEAR/
    # RAIL_BOTTOM_CLEAR, theme/shell.ts) and degrades its own content rather
    # than overlap anything, so the rail no longer drives either floor.
    # Re-measured what's left the same way (Playwright, every pairwise
    # combination of rail/chips/search/dock/minimap/inspector asserted
    # non-intersecting, across Topology AND Physical Plant): width floor is
    # 949px (topology top-left panel / bottom dock / minimap all needing to
    # coexist with the 360px inspector without touching), height floor is
    # unchanged at 604px (already clear with room to spare). Plus
    # NATIVE_TITLE_BAR_HEIGHT (36px) on top of the height floor, since
    # min_size is the *whole* frameless window and the browser-based
    # Playwright measurement never renders a native title bar at all.
    assert calls["min_size"][0] >= 980
    assert calls["min_size"][1] >= 604
    # initial size stays a comfortable margin above the floor, not just
    # equal to it
    assert calls["width"] >= calls["min_size"][0]
    assert calls["height"] >= calls["min_size"][1]


def test_try_webview_subscribes_maximize_restore_for_corner_rounding(monkeypatch):
    """The window must wire up events.maximized/restored so the frontend's
    `.ng-native-frame--maximized` (square corners while maximized, matching
    GNOME/Windows/macOS convention) can react to ANY state change, not just
    clicks inside NativeTitleBar — a WM keybinding or drag-to-edge snap
    included. Firing the subscribed handler must dispatch the matching JS
    event via run_js()."""
    fake_webview = type(sys)("webview")
    fake_window = _FakeWindow()
    fake_webview.create_window = lambda title, url, **kwargs: fake_window
    fake_webview.start = lambda **k: None
    monkeypatch.setitem(sys.modules, "webview", fake_webview)

    ok = launcher._try_webview("http://127.0.0.1:1")
    assert ok is True
    assert len(fake_window.events.maximized.handlers) == 1
    assert len(fake_window.events.restored.handlers) == 1
    assert len(fake_window.events.closed.handlers) == 1  # pop-outs close with the main window

    fake_window.events.maximized.handlers[0]()
    fake_window.events.restored.handlers[0]()
    assert "netgeo:maximize" in fake_window.run_js_calls[0]
    assert "netgeo:restore" in fake_window.run_js_calls[1]


# ---- _button_layout() -------------------------------------------------------
# Surya 2026-09-14: NativeTitleBar's window buttons must sit on the side/
# order the user's actual desktop uses (his MacTahoe-Dark theme puts them on
# the LEFT), read from GNOME's button-layout gsetting.


class _FakeCompletedProcess:
    def __init__(self, returncode: int, stdout: str) -> None:
        self.returncode = returncode
        self.stdout = stdout


def test_button_layout_left_side_from_real_example(monkeypatch):
    """Surya's own `gsettings get` output, verbatim from the task."""
    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        lambda *a, **k: _FakeCompletedProcess(0, "'close,minimize,maximize:appmenu'\n"),
    )
    assert launcher._button_layout() == {"side": "left", "order": ["close", "minimize", "maximize"]}


def test_button_layout_right_side(monkeypatch):
    monkeypatch.setattr(
        launcher.subprocess, "run", lambda *a, **k: _FakeCompletedProcess(0, "':minimize,maximize,close'\n")
    )
    assert launcher._button_layout() == {"side": "right", "order": ["minimize", "maximize", "close"]}


def test_button_layout_falls_back_when_gsettings_missing(monkeypatch):
    """Non-GNOME desktop / container: gsettings isn't even installed."""

    def _raise(*a, **k):
        raise FileNotFoundError("gsettings not found")

    monkeypatch.setattr(launcher.subprocess, "run", _raise)
    assert launcher._button_layout() == {"side": "right", "order": ["minimize", "maximize", "close"]}


def test_button_layout_falls_back_on_nonzero_exit_and_malformed_value(monkeypatch):
    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: _FakeCompletedProcess(1, ""))
    assert launcher._button_layout() == {"side": "right", "order": ["minimize", "maximize", "close"]}

    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: _FakeCompletedProcess(0, "'garbage'\n"))
    assert launcher._button_layout() == {"side": "right", "order": ["minimize", "maximize", "close"]}


# ---- _system_subprocess_env() -----------------------------------------------
# BUG (2026-09-18, Surya QA on the installed rpm): minimize/maximize buttons
# missing from the native title bar. Root cause confirmed by hand — pointing
# LD_LIBRARY_PATH at the frozen bundle's _internal/ dir (what PyInstaller's
# bootloader does for the whole process) makes the *system* `gsettings`
# binary load the bundle's own libglib-2.0/libgio-2.0 instead of the host's,
# so it can't reach the real dconf backend and silently returns a bogus
# default ('appmenu:close') instead of erroring — _button_layout()'s parser
# then sees only "close" as a known token. These tests operate on real
# os.environ dict semantics (no stand-in object pretending to be something
# it isn't), and one proves the fix is actually wired into the gsettings
# call site, not just present as an unused helper.
#
# ROUND 2 (2026-09-20): the first fix (restore from LD_LIBRARY_PATH_ORIG)
# still shipped broken — confirmed live on the installed netgeo-1.2.125.1
# rpm: launching `/opt/netgeo/netgeo` from a clean parent env (no
# LD_LIBRARY_PATH — a real desktop launch) and reading /proc/<pid>/environ
# shows LD_LIBRARY_PATH=/opt/netgeo/_internal with **no**
# LD_LIBRARY_PATH_ORIG key at all, so the old code's early-return left the
# bundle path in place. The new code strips sys._MEIPASS out of
# LD_LIBRARY_PATH directly instead of depending on `*_ORIG` existing.


def test_system_subprocess_env_is_noop_outside_frozen_bundle(monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", False)
    assert launcher._system_subprocess_env() is None


def test_system_subprocess_env_restores_ld_library_path_from_orig(monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/netgeo/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib64:/lib64")
    env = launcher._system_subprocess_env()
    assert env["LD_LIBRARY_PATH"] == "/usr/lib64:/lib64"


def test_system_subprocess_env_drops_ld_library_path_when_orig_was_empty(monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/netgeo/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "")
    env = launcher._system_subprocess_env()
    assert "LD_LIBRARY_PATH" not in env


def test_system_subprocess_env_strips_bundle_path_when_orig_absent(monkeypatch):
    """The real-world case (2026-09-20 fix): a normal desktop launch has no
    LD_LIBRARY_PATH at all before the bootloader sets one, so ORIG is never
    written. Must still clean the bundle dir out, not no-op."""
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setattr(launcher.sys, "_MEIPASS", "/opt/netgeo/_internal", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/netgeo/_internal")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    env = launcher._system_subprocess_env()
    assert "LD_LIBRARY_PATH" not in env


def test_system_subprocess_env_keeps_unrelated_paths_when_orig_absent(monkeypatch):
    """Only the bundle's own dir is stripped — an unrelated entry the user
    already had ahead of it in LD_LIBRARY_PATH must survive."""
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setattr(launcher.sys, "_MEIPASS", "/opt/netgeo/_internal", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/home/user/mylibs:/opt/netgeo/_internal")
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    env = launcher._system_subprocess_env()
    assert env["LD_LIBRARY_PATH"] == "/home/user/mylibs"


def test_system_subprocess_env_drops_bundle_loader_vars(monkeypatch):
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setattr(launcher.sys, "_MEIPASS", "/opt/netgeo/_internal", raising=False)
    monkeypatch.delenv("LD_LIBRARY_PATH", raising=False)
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG", raising=False)
    monkeypatch.setenv("GIO_MODULE_DIR", "/opt/netgeo/_internal/gio/modules")
    monkeypatch.setenv("GI_TYPELIB_PATH", "/opt/netgeo/_internal/girepository-1.0")
    monkeypatch.setenv("PYTHONHOME", "/opt/netgeo/_internal")
    env = launcher._system_subprocess_env()
    for var in ("GIO_MODULE_DIR", "GI_TYPELIB_PATH", "PYTHONHOME"):
        assert var not in env


def test_button_layout_passes_sanitized_env_to_gsettings(monkeypatch):
    """The fix must be wired into the actual subprocess.run() call, not just
    exist as an unused helper — this is the part a careless fix forgets."""
    monkeypatch.setattr(launcher, "FROZEN", True)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/opt/netgeo/_internal")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/lib64")
    seen = {}

    def _capture(*a, **k):
        seen.update(k)
        return _FakeCompletedProcess(0, "'close,minimize,maximize:appmenu'\n")

    monkeypatch.setattr(launcher.subprocess, "run", _capture)
    launcher._button_layout()
    assert seen["env"]["LD_LIBRARY_PATH"] == "/usr/lib64"


# ---- _WindowBridge thread marshaling ----------------------------------------
# Surya QA, 2026-09-14 on 1.2.125.1: pressing maximize killed the native
# window entirely (fell back to the browser). Root cause: QMetaObject.
# invokeMethod(receiver, python_callable, ...) matches no overload in the
# bundled PySide6 (verified via `strings` on QtCore.abi3.so — only the
# classic method-NAME-string overload is compiled in), so the marshal always
# failed and a since-removed `except: fn()` fallback ran the Qt call
# directly on the js_api thread — undefined behavior in Qt, which aborted
# the process. These tests can't exercise real PySide6 (not installed on
# this dev machine) — they lock the *marshal call shape* and the *no direct-
# call-on-failure* contract via a stubbed PySide6.


def _make_qt_bridge():
    bridge = launcher._WindowBridge()
    # Realistic shape: pywebview's own `BrowserView(QMainWindow)` is defined
    # *inside* webview/platforms/qt.py, so its __module__ is always
    # "webview.platforms.qt" — never "PySide6.*" — no matter which backend
    # is active (a prior fake here used "PySide6.QtWidgets", which is not
    # what pywebview 6.x actually produces and masked the BUG 1 regression
    # below). `.gui` is the platform module pywebview's own
    # Window._initialize() records (webview/window.py) — what _is_qt() reads.
    fake_native = type("FakeNative", (), {"__module__": "webview.platforms.qt"})()
    fake_gui = type(sys)("webview.platforms.qt")
    fake_window = type("FakeWindow", (), {"native": fake_native, "gui": fake_gui})()
    bridge.bind(fake_window)
    return bridge


def test_is_qt_reads_window_gui_not_native_class_module():
    """BUG 1 regression (Surya QA, 2026-09-14 on the installed 1.2.125.1
    package): dragging raised `ModuleNotFoundError: No module named 'gi'`
    from inside begin_move. Root cause was `_is_qt()` checking
    `type(native).__module__`, which for pywebview's real BrowserView is
    "webview.platforms.qt" (pywebview's own package) — never "PySide6" — so
    the check was always False and every op fell through to the GTK branch.
    This fake reproduces that exact real shape; it fails against the old
    `type(native).__module__.split(".")[0] in ("PySide6", ...)` check and
    passes against the fixed `.gui`-based one."""
    bridge = _make_qt_bridge()
    assert bridge._is_qt() is True

    gtk_bridge = launcher._WindowBridge()
    fake_gui = type(sys)("webview.platforms.gtk")
    gtk_bridge.bind(type("FakeWindow", (), {"gui": fake_gui})())
    assert gtk_bridge._is_qt() is False


def test_run_on_gui_thread_uses_qtimer_singleshot_not_invokemethod(monkeypatch):
    singleshot_calls = []
    fake_qtcore = type(sys)("PySide6.QtCore")
    fake_qtcore.QTimer = type("QTimer", (), {"singleShot": staticmethod(lambda *a: singleshot_calls.append(a))})
    fake_app = object()
    fake_qtwidgets = type(sys)("PySide6.QtWidgets")
    fake_qtwidgets.QApplication = type("QApplication", (), {"instance": staticmethod(lambda: fake_app)})
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", fake_qtcore)
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", fake_qtwidgets)

    bridge = _make_qt_bridge()
    ran = []
    bridge._run_on_gui_thread(lambda: ran.append(True))

    assert len(singleshot_calls) == 1
    msec, context, fn = singleshot_calls[0]
    assert msec == 0
    assert context is fake_app
    assert ran == []  # scheduled, not executed synchronously on this thread
    fn()
    assert ran == [True]  # the scheduled callable is the real op


def test_button_layout_macos_traffic_lights_without_gsettings(monkeypatch):
    monkeypatch.setattr(launcher.sys, "platform", "darwin")
    monkeypatch.setattr(launcher.subprocess, "run", lambda *a, **k: pytest.fail("gsettings is Linux-only"))
    assert launcher._button_layout() == {"side": "left", "order": ["close", "minimize", "maximize"]}


def test_run_on_gui_thread_cocoa_marshals_via_apphelper(monkeypatch):
    calls = []
    helper = type(sys)("PyObjCTools.AppHelper")
    helper.callAfter = lambda fn: calls.append(fn)
    pkg = type(sys)("PyObjCTools")
    pkg.AppHelper = helper
    monkeypatch.setitem(sys.modules, "PyObjCTools", pkg)
    monkeypatch.setitem(sys.modules, "PyObjCTools.AppHelper", helper)
    bridge = launcher._WindowBridge()
    bridge.bind(type("FakeWindow", (), {"gui": type(sys)("webview.platforms.cocoa")})())
    fn = lambda: None
    bridge._run_on_gui_thread(fn)
    assert calls == [fn]


def test_run_on_gui_thread_skips_op_when_marshal_fails(monkeypatch):
    """If scheduling onto the GUI thread itself fails (e.g. PySide6 not
    importable), the window operation must be skipped — never run directly
    on the calling thread. That direct-call fallback is exactly what
    aborted the process on a real maximize click."""
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", None)  # forces ImportError
    bridge = _make_qt_bridge()
    ran = []
    bridge._run_on_gui_thread(lambda: ran.append(True))
    assert ran == []


# ---- _decide_gl_mode() / _hardware_gl_available() ---------------------------
# Leader review (2026-09-20, same day as cbb2ac4): the SwiftShader
# QTWEBENGINE_CHROMIUM_FLAGS were being forced UNCONDITIONALLY, so a host with
# working hardware GL was silently downgraded to CPU rendering for the rack 3D
# view and the MapLibre map. _decide_gl_mode() gates that behind a real EGL
# probe (or an explicit NETGEO_GL override).


def test_decide_gl_mode_hw_when_probe_succeeds(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("NETGEO_GL", raising=False)
    monkeypatch.setattr(launcher, "_hardware_gl_available", lambda: True)
    mode, reason = launcher._decide_gl_mode()
    assert mode == "hw"
    assert "probe" in reason


def test_decide_gl_mode_sw_when_probe_fails(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("NETGEO_GL", raising=False)
    monkeypatch.setattr(launcher, "_hardware_gl_available", lambda: False)
    mode, reason = launcher._decide_gl_mode()
    assert mode == "sw"
    assert "probe" in reason


def test_decide_gl_mode_env_override_sw_skips_probe(monkeypatch):
    """NETGEO_GL=sw must win even when the probe would say hardware GL is
    fine — and must not even call the probe (an explicit override is a
    promise, not a hint)."""
    monkeypatch.setenv("NETGEO_GL", "sw")
    monkeypatch.setattr(launcher, "_hardware_gl_available", lambda: (_ for _ in ()).throw(
        AssertionError("probe must not run when NETGEO_GL overrides")
    ))
    mode, reason = launcher._decide_gl_mode()
    assert mode == "sw"
    assert reason == "NETGEO_GL=sw"


def test_decide_gl_mode_env_override_hw_skips_probe(monkeypatch):
    monkeypatch.setenv("NETGEO_GL", "hw")
    monkeypatch.setattr(launcher, "_hardware_gl_available", lambda: (_ for _ in ()).throw(
        AssertionError("probe must not run when NETGEO_GL overrides")
    ))
    mode, reason = launcher._decide_gl_mode()
    assert mode == "hw"
    assert reason == "NETGEO_GL=hw"


def test_decide_gl_mode_ignores_unknown_env_value_and_probes(monkeypatch):
    """A typo'd NETGEO_GL value falls through to auto-probe rather than
    silently picking a side — same "unknown token dropped" spirit as
    _button_layout()."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("NETGEO_GL", "bogus")
    monkeypatch.setattr(launcher, "_hardware_gl_available", lambda: True)
    mode, reason = launcher._decide_gl_mode()
    assert mode == "hw"
    assert "probe" in reason


class _FakeGbmLib:
    """Stands in for `ctypes.CDLL(libgbm)`. Only gbm_create_device is used
    by _hardware_gl_available(). Real ctypes function pointers accept
    arbitrary attribute assignment (`.restype`/`.argtypes`), which a bound
    *method* does NOT support (`AttributeError: 'method' object has no
    __dict__` — caught while writing this test, the exact "fake-looking
    stub hides a real bug" trap). Plain function objects assigned directly
    into the instance `__dict__` DO support it, same as the real thing."""

    def __init__(self, device_handle):
        def gbm_create_device(_fd):
            return device_handle

        self.gbm_create_device = gbm_create_device


class _FakeEglLib:
    """Stands in for `ctypes.CDLL(libEGL)`. eglGetProcAddress's return
    value here is a plain sentinel int, never dereferenced as a real
    function pointer in tests — the real code always wraps it through
    `ctypes.CFUNCTYPE(...)(addr)`, which `_stub_gbm_probe` fakes out
    separately (calling a real CFUNCTYPE on a fake address would
    segfault, the same trap _FakeGbmLib's docstring names)."""

    def __init__(self, proc_addr=1, init_result=1):
        def eglGetProcAddress(_name):
            return proc_addr

        def eglInitialize(_display, _major, _minor):
            return init_result

        self.eglGetProcAddress = eglGetProcAddress
        self.eglInitialize = eglInitialize


def _stub_gbm_probe(
    monkeypatch,
    *,
    render_node=os.devnull,
    gbm_device=0x5,
    proc_addr=1,
    display_handle=0x1234,
    init_result=1,
):
    """Wires every seam `_hardware_gl_available()` touches (the two CDLL
    loads, the EGL extension-function bind) to fakes, so an individual
    test only has to override the one value it's exercising.

    `render_node` defaults to /dev/null rather than a fake path: os.open/
    os.close are left as the REAL functions (not monkeypatched) — os.open
    is used internally by unrelated stdlib code that also runs during
    these tests (ctypes.util.find_library shells out via tempfile, which
    calls os.open itself), so globally replacing it broke tempfile with a
    wrong-arity TypeError the first time this was written. /dev/null is
    always present and O_RDWR-openable by any user, so the real os.open
    call in _hardware_gl_available() just works."""
    monkeypatch.setattr(launcher, "_dri_render_node", lambda: render_node)

    def fake_cdll(name):
        return _FakeGbmLib(gbm_device) if "gbm" in name else _FakeEglLib(proc_addr, init_result)

    monkeypatch.setattr(launcher.ctypes, "CDLL", fake_cdll)

    def fake_cfunctype(*_types, **_kw):
        def _bind(_address):
            return lambda _platform, _device, _attribs: display_handle

        return _bind

    monkeypatch.setattr(launcher.ctypes, "CFUNCTYPE", fake_cfunctype)


def test_hardware_gl_available_true_when_gbm_initializes(monkeypatch):
    """The full happy path: render node found, gbm device created, EGL
    platform display bound and initialized."""
    _stub_gbm_probe(monkeypatch)
    assert launcher._hardware_gl_available() is True


def test_hardware_gl_available_false_when_no_render_node(monkeypatch):
    """No /dev/dri render node at all (headless box, container, or this
    user isn't in the `render` group) — must short-circuit before ever
    touching ctypes."""
    monkeypatch.setattr(launcher, "_dri_render_node", lambda: None)

    def _boom(*_a, **_k):
        raise AssertionError("must not dlopen without a render node")

    monkeypatch.setattr(launcher.ctypes, "CDLL", _boom)
    assert launcher._hardware_gl_available() is False


def test_hardware_gl_available_false_when_gbm_create_device_fails(monkeypatch):
    """gbm_create_device() returns NULL — the exact failure confirmed by
    hand against the real bundled _internal/libgbm.so.1 from the installed
    netgeo-1.2.125.1 rpm (see _hardware_gl_available()'s docstring):
    "MESA-LOADER: failed to open iris: ... wrong ELF class" /
    "did not find extension DRI_Mesa version 1", gbm_create_device fails."""
    _stub_gbm_probe(monkeypatch, gbm_device=0)
    assert launcher._hardware_gl_available() is False
    assert "gbm_create_device" in launcher._GL_PROBE_WHY  # the log says WHY, not just "failed"


def test_strip_system_libs_removes_bundled_libgbm(tmp_path):
    """A bundled ubuntu-22.04 libgbm cannot bind the host's newer Mesa DRI
    drivers (gbm_create_device NULL -> SwiftShader -> frozen UI), so it must
    never ship; libstdc++ etc. keep the same treatment, other libs stay."""
    import subprocess

    lib = tmp_path / "_internal"
    lib.mkdir()
    for name in ("libgbm.so.1", "libstdc++.so.6", "libz.so.1"):
        (lib / name).write_bytes(b"x")
    script = Path(__file__).resolve().parents[2] / "packaging" / "linux" / "strip-system-libs.sh"
    subprocess.run(["bash", str(script), str(tmp_path)], check=True, capture_output=True)
    assert sorted(p.name for p in lib.iterdir()) == ["libz.so.1"]


def test_strip_system_libs_removes_bundled_libxkbcommon(tmp_path):
    lib = tmp_path / "_internal"
    lib.mkdir()
    for name in ("libxkbcommon.so.0", "libxkbcommon-x11.so.0", "libz.so.1"):
        (lib / name).write_bytes(b"x")
    script = Path(__file__).resolve().parents[2] / "packaging" / "linux" / "strip-system-libs.sh"
    import subprocess

    subprocess.run(["bash", str(script), str(tmp_path)], check=True, capture_output=True)
    assert sorted(p.name for p in lib.iterdir()) == ["libz.so.1"]


def test_packages_declare_libxkbcommon_x11():
    root = Path(__file__).resolve().parents[2] / "packaging" / "linux"
    assert "libxkbcommon-x11-0" in (root / "build-deb.sh").read_text()
    assert "libxkbcommon-x11" in (root / "rpm" / "netgeo.spec").read_text()


def test_hardware_gl_available_false_when_no_platform_display_ext(monkeypatch):
    """eglGetProcAddress("eglGetPlatformDisplayEXT") itself returns NULL —
    no attempt to bind/call it should follow."""
    _stub_gbm_probe(monkeypatch, proc_addr=0)
    assert launcher._hardware_gl_available() is False


def test_hardware_gl_available_false_when_platform_display_is_null(monkeypatch):
    _stub_gbm_probe(monkeypatch, display_handle=0)
    assert launcher._hardware_gl_available() is False


def test_hardware_gl_available_false_when_eglinitialize_fails(monkeypatch):
    _stub_gbm_probe(monkeypatch, init_result=0)
    assert launcher._hardware_gl_available() is False


def test_hardware_gl_available_false_when_libgbm_missing(monkeypatch):
    """No libgbm/libEGL on the system at all (e.g. a bare container image)
    — ctypes.CDLL raising OSError must not propagate."""
    monkeypatch.setattr(launcher, "_dri_render_node", lambda: "/dev/dri/renderD128")

    def _raise(name):
        raise OSError(f"cannot open shared object file: {name}")

    monkeypatch.setattr(launcher.ctypes, "CDLL", _raise)
    assert launcher._hardware_gl_available() is False


def test_hardware_gl_available_closes_fd_even_on_failure(monkeypatch):
    """fd leak guard: os.close() must run through the `finally` even when
    gbm_create_device fails partway through. Wraps the REAL os.close (not
    a replacement — see _stub_gbm_probe's docstring on why globally
    replacing os.open/close breaks unrelated stdlib code) so the fd is
    still actually released."""
    closed = []
    real_close = launcher.os.close
    monkeypatch.setattr(launcher, "_dri_render_node", lambda: os.devnull)
    monkeypatch.setattr(launcher.os, "close", lambda fd: (closed.append(fd), real_close(fd)))
    monkeypatch.setattr(launcher.ctypes, "CDLL", lambda name: _FakeGbmLib(0) if "gbm" in name else _FakeEglLib())
    assert launcher._hardware_gl_available() is False
    # ctypes.util.find_library (unmocked, runs for real above) also opens/
    # closes its own fds internally — assert ours is in there, not that
    # it's the only one.
    assert closed


def test_try_webview_sets_swiftshader_flags_when_gl_mode_sw(monkeypatch):
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    monkeypatch.setattr(launcher, "_decide_gl_mode", lambda: ("sw", "test forced sw"))
    fake_webview = type(sys)("webview")
    fake_window = _FakeWindow()
    fake_webview.create_window = lambda title, url, **kwargs: fake_window
    fake_webview.start = lambda **k: None
    monkeypatch.setitem(sys.modules, "webview", fake_webview)

    launcher._try_webview("http://127.0.0.1:1")
    assert "--enable-unsafe-swiftshader" in os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]


def test_try_webview_leaves_flags_unset_when_gl_mode_hw(monkeypatch):
    """The regression this whole slice fixes: a host with working hardware
    GL must NOT get the SwiftShader flags forced on it."""
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    monkeypatch.setattr(launcher, "_decide_gl_mode", lambda: ("hw", "test forced hw"))
    fake_webview = type(sys)("webview")
    fake_window = _FakeWindow()
    fake_webview.create_window = lambda title, url, **kwargs: fake_window
    fake_webview.start = lambda **k: None
    monkeypatch.setitem(sys.modules, "webview", fake_webview)

    launcher._try_webview("http://127.0.0.1:1")
    assert "swiftshader" not in os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]  # only the gc() hook (RC23 T-15)


def test_windows_webview_keeps_native_graphics_defaults(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    for name in ("NETGEO_GL", "QT_QUICK_BACKEND", "QTWEBENGINE_CHROMIUM_FLAGS",
                 "LIBGL_DRIVERS_PATH"):
        monkeypatch.delenv(name, raising=False)
    fake_webview = type(sys)("webview")
    window_options = {}

    def create_window(*args, **kwargs):
        window_options.update(kwargs)
        return _FakeWindow()

    fake_webview.create_window = create_window
    fake_webview.start = lambda **kwargs: None
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    assert launcher._try_webview("http://127.0.0.1:1") is True
    assert "QT_QUICK_BACKEND" not in os.environ
    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--js-flags=--expose-gc"  # no graphics flag, only the gc() hook (RC23 T-15)
    assert "LIBGL_DRIVERS_PATH" not in os.environ
    assert window_options["transparent"] is False
    assert window_options["width"] == 1100
    assert window_options["height"] == 720


def test_help_flag_documents_netgeo_gl(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["netgeo", "--help"])
    launcher.main()
    out = capsys.readouterr().out
    assert "NETGEO_GL" in out


def test_minimize_and_close_are_marshaled_not_called_directly():
    """minimize()/close() must go through _run_on_gui_thread, same as
    toggle_maximize/begin_move/begin_resize — pywebview's own Window.
    minimize()/destroy() do zero thread marshaling internally (verified in
    webview/platforms/qt.py: the module-level minimize(uid)/destroy_window(
    uid) call the Qt widget method directly), so calling them off the GUI
    thread was exactly as unsafe as the unmarshaled toggle_maximize used to
    be — just not the button Surya happened to click first."""
    bridge = launcher._WindowBridge()
    marshaled = []
    bridge._run_on_gui_thread = lambda fn: marshaled.append(fn)

    def _boom():
        raise AssertionError("must not call the window method directly")

    fake_window = type("FakeWindow", (), {"minimize": _boom, "destroy": _boom})()
    bridge.bind(fake_window)

    bridge.minimize()
    bridge.close()
    assert len(marshaled) == 2


# ---- SPA deep-link fallback (fix/spa-deeplink-126) -------------------------
# Codex QA: GET /map (browser refresh / deep link) returned 404 while / worked.

import http.client

_INDEX = "<!doctype html><title>NetGeo SPA</title>"
_HTML = {"Accept": "text/html,application/xhtml+xml"}


@pytest.fixture
def spa_client(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.main import create_app

    (tmp_path / "index.html").write_text(_INDEX, encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    monkeypatch.setattr(launcher, "_FRONTEND_MOUNTED", False)
    monkeypatch.setenv("NETGEO_ALLOWED_HOSTS", "testserver")
    app = create_app()
    launcher._mount_frontend(app)
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("path", ["/", "/map", "/map/xyz", "/topology?x=1", "/map/"])
def test_spa_deep_links_serve_index_with_csp(spa_client, path):
    r = spa_client.get(path, headers=_HTML)
    assert r.status_code == 200
    assert "NetGeo SPA" in r.text
    assert r.headers["content-type"].startswith("text/html")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_spa_real_asset_still_served(spa_client):
    r = spa_client.get("/assets/app.js")
    assert r.status_code == 200 and "console.log" in r.text


@pytest.mark.parametrize(
    "path",
    ["/api/does-not-exist", "/api", "/ws/nope", "/assets/missing.js", "/assets/nofile", "/missing.png", "/openapi.json.bak", "/docs/x"],
)
def test_spa_fallback_does_not_swallow_api_ws_or_assets(spa_client, path):
    r = spa_client.get(path, headers=_HTML)
    assert r.status_code == 404
    assert "NetGeo SPA" not in r.text


def test_spa_api_404_is_json(spa_client):
    r = spa_client.get("/api/does-not-exist", headers={"Accept": "application/json"})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_spa_non_html_accept_and_non_get_are_not_rewritten(spa_client):
    assert spa_client.get("/map", headers={"Accept": "application/json"}).status_code == 404
    assert spa_client.post("/map").status_code in (404, 405)


def test_spa_openapi_and_docs_still_served(spa_client):
    assert spa_client.get("/openapi.json").status_code in (200, 401, 403)
    assert "NetGeo SPA" not in spa_client.get("/docs").text


@pytest.mark.parametrize(
    "path",
    ["/%2e%2e/%2e%2e/etc/passwd", "/..%2f..%2fetc/passwd", "/%2e%2e%2fetc%2fpasswd", "/assets/..%2f..%2f..%2fetc/passwd", "/..%5c..%5cetc/passwd", "/map%00"],
)
def test_spa_traversal_variants_not_served(spa_client, path):
    r = spa_client.get(path, headers=_HTML)
    assert r.status_code == 404
    assert "root:" not in r.text and "NetGeo SPA" not in r.text


def test_spa_host_check_still_enforced(spa_client):
    r = spa_client.get("/map", headers={**_HTML, "Host": "evil.example"})
    assert r.status_code == 400


def test_remote_frontend_server_spa_fallback(monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text(_INDEX, encoding="utf-8")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("x", encoding="utf-8")
    monkeypatch.setattr(launcher, "FRONTEND_DIST", tmp_path)
    _url, server, thread = launcher._start_remote_frontend("http://127.0.0.1:9001")

    def get(path, accept="text/html"):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        conn.request("GET", path, headers={"Accept": accept})
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", "replace")
        conn.close()
        return resp.status, body

    try:
        for path in ("/map", "/map/xyz", "/topology?x=1"):
            status, body = get(path)
            assert status == 200 and "NetGeo SPA" in body
        assert get("/assets/app.js")[0] == 200
        for path in ("/assets/missing.js", "/assets/nofile", "/api/x", "/ws/x", "/../etc/passwd",
                     "/%2e%2e/etc/passwd", "/..%2fetc/passwd", "/missing.png"):
            status, body = get(path)
            assert status == 404, path
            assert "NetGeo SPA" not in body and "root:" not in body
        assert get("/map", accept="application/json")[0] == 404
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


# ---- pywebview js_api stubs must not need 'unsafe-eval' ---------------------


def test_strip_pywebview_eval_removes_new_function():
    api_js = (
        "nestedObject[functionName] = new Function(\n"
        "        sanitize_params(params),\n        funcBody\n      );"
    )
    out = launcher._strip_pywebview_eval(api_js)
    assert "new Function" not in out
    assert "%" not in launcher._PYWEBVIEW_NO_EVAL  # api.js is %-formatted afterwards


def test_run_js_window_routes_evaluate_js_to_run_js():
    class W:
        _functions: ClassVar[dict] = {"f": 1}

        def run_js(self, script):
            return "ran:" + script

    w = launcher._RunJsWindow(W())
    assert w.evaluate_js("x()") == "ran:x()"
    assert w._functions == {"f": 1}  # everything else delegates


# ---- persistent diagnostics (QA 2026-11-06: native window "not responding", no logs) -----------


@pytest.fixture
def diag_log(tmp_path, monkeypatch):
    import logging

    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))  # Windows: never the developer's own NetGeo log
    monkeypatch.setattr(sys, "stderr", sys.__stderr__)
    logger = logging.getLogger("netgeo.launcher")
    for h in list(logger.handlers):
        logger.removeHandler(h)
    yield tmp_path / "netgeo" / "netgeo.log"
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    launcher._fault_file.close()


@pytest.mark.skipif(sys.platform == "win32", reason="XDG_STATE_HOME is the POSIX location")
def test_state_dir_honours_xdg_state_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert launcher._state_dir() == tmp_path / "netgeo"


@pytest.mark.skipif(sys.platform == "win32", reason="XDG_STATE_HOME is the POSIX location")
def test_setup_diagnostics_logs_stderr_and_child_pipe(diag_log, capfd):
    launcher._setup_diagnostics("launcher")
    print("hello from the launcher", file=sys.stderr)
    r, w = os.pipe()
    os.write(w, b"qt: child line\npartial")
    os.close(w)
    with os.fdopen(r, "rb") as stream:
        launcher._pump_child_stderr(stream)
    text = diag_log.read_text(encoding="utf-8")
    assert "hello from the launcher" in text and "qt: child line" in text and "partial" in text
    assert (diag_log.parent / "netgeo-fault.log").is_file()  # faulthandler target


@pytest.mark.skipif(sys.platform == "win32", reason="XDG_STATE_HOME is the POSIX location")
def test_setup_diagnostics_never_raises_on_unwritable_state_dir(monkeypatch, tmp_path):
    import logging

    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))  # mkdir under a regular file -> OSError
    logger = logging.getLogger("netgeo.launcher")
    assert launcher._setup_diagnostics("launcher") is logger and not logger.handlers


def test_log_rotates(diag_log, monkeypatch):
    monkeypatch.setattr(launcher, "_LOG_MAX_BYTES", 2000)
    log = launcher._setup_diagnostics("launcher")
    for i in range(200):
        log.info("line %d %s", i, "x" * 50)
    assert (diag_log.parent / "netgeo.log.1").is_file()


def test_log_survives_a_rotation_it_cannot_do(diag_log, monkeypatch, capsys):
    """A second NetGeo holds the file open on Windows: the rename fails, yet every line must still land, without recursion."""
    import logging.handlers

    def locked(*_a):
        raise PermissionError("in use by another process")

    monkeypatch.setattr(launcher, "_LOG_MAX_BYTES", 500)
    monkeypatch.setattr(logging.handlers.RotatingFileHandler, "rotate", locked)
    log = launcher._setup_diagnostics("launcher")
    for i in range(50):
        log.info("line %d", i)
    text = diag_log.read_text(encoding="utf-8")
    assert "line 0" in text and "line 49" in text


def test_busiest_ranks_cpu_deltas():
    out = launcher._busiest({"1:a:1": 0, "1:b:2": 10}, {"1:a:1": 300, "1:b:2": 20, "1:c:3": 0}, seconds=1.0)
    assert out.startswith("1:a:1") and "1:c:3" not in out


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG is Linux-only")
def test_window_child_dies_with_parent(tmp_path):
    """No orphan: the window child must exit when the launcher is SIGKILLed
    (otherwise it would sit on a dead engine for the rest of the session)."""
    import signal
    import subprocess

    child_py = (
        "import importlib.util, sys, time;"
        f"s=importlib.util.spec_from_file_location('l', {str(LAUNCHER_PATH)!r});m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
        "m._try_webview=lambda *a, **k: (time.sleep(60), True)[1];"
        "sys.argv=['netgeo','--window-child','http://x'];m.main()"
    )
    parent_py = (
        "import subprocess, sys, time;"
        f"c=subprocess.Popen([sys.executable,'-c',{child_py!r}]);"
        f"open({str(tmp_path / 'pid')!r},'w').write(str(c.pid));time.sleep(60)"
    )
    parent = subprocess.Popen([sys.executable, "-c", parent_py])
    try:
        deadline = time.monotonic() + 15
        while not (tmp_path / "pid").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        child_pid = int((tmp_path / "pid").read_text())
        time.sleep(1)  # let the child reach prctl()
        assert os.path.exists(f"/proc/{child_pid}")
        parent.send_signal(signal.SIGKILL)
        parent.wait()
        def dead() -> bool:
            try:  # a zombie is dead too: its parent was SIGKILLed, so init reaps it later
                return Path(f"/proc/{child_pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
            except OSError:
                return True

        deadline = time.monotonic() + 10
        while not dead() and time.monotonic() < deadline:
            time.sleep(0.1)
        assert dead(), "window child survived its parent"
    finally:
        parent.kill()


# ---- GL mode drives the Qt Quick backend; startup crash retries once in software ----------------


def _run_try_webview(monkeypatch, mode, reason="stub", flags=None):
    for name in ("NETGEO_GL", "QT_QUICK_BACKEND", "QTWEBENGINE_CHROMIUM_FLAGS", "LIBGL_DRIVERS_PATH"):
        monkeypatch.delenv(name, raising=False)
    if flags is not None:
        monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", flags)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(launcher, "_decide_gl_mode", lambda: (mode, reason))
    monkeypatch.setattr(launcher, "_dri_driver_path", lambda: None)
    fake_webview = type(sys)("webview")
    fake_webview.create_window = lambda *a, **k: _FakeWindow()
    fake_webview.start = lambda **k: None
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(launcher, "_start_gui_watchdog", lambda: None)
    assert launcher._try_webview("http://127.0.0.1:1") is True


def test_software_scene_graph_only_forced_in_software_gl_mode(monkeypatch):
    """A forced software Qt Quick backend makes QtWebEngine run --disable-gpu, i.e. no WebGL
    even when the GPU works (measured: "WebGL2 is required to display this map")."""
    _run_try_webview(monkeypatch, "sw")
    assert os.environ["QT_QUICK_BACKEND"] == "software"
    assert "swiftshader" in os.environ["QTWEBENGINE_CHROMIUM_FLAGS"]
    monkeypatch.delenv("QT_QUICK_BACKEND")
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS")
    _run_try_webview(monkeypatch, "hw")
    assert "QT_QUICK_BACKEND" not in os.environ
    # Hardware GL gets no SwiftShader/ANGLE forcing; only the gc() hook the canvas uses after a big lab (RC23 T-15).
    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--js-flags=--expose-gc"


def test_users_own_js_flags_are_kept(monkeypatch):
    _run_try_webview(monkeypatch, "hw", flags="--js-flags=--max-old-space-size=512")
    assert os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] == "--js-flags=--max-old-space-size=512"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_window_that_crashes_at_startup_is_retried_once_in_software_gl(monkeypatch):
    seen = []
    script = "import os, signal; os.kill(os.getpid(), signal.SIGABRT) if os.environ.get('NETGEO_GL') != 'sw' else None"
    real_popen = launcher.subprocess.Popen
    monkeypatch.delenv("NETGEO_GL", raising=False)
    monkeypatch.setattr(launcher, "_relaunch_argv", lambda: [sys.executable, "-c", script])
    monkeypatch.setattr(
        launcher.subprocess, "Popen", lambda *a, **k: (seen.append((k.get("env") or {}).get("NETGEO_GL")), real_popen(*a, **k))[1]
    )
    assert launcher._run_webview_in_subprocess("http://127.0.0.1:1") is True
    assert seen == [None, "sw"]


def test_console_popout_reclaims_native_session_and_dies_with_main(monkeypatch):
    import types
    created = []
    fake = types.SimpleNamespace(create_window=lambda *a, **k: created.append((a, k)) or types.SimpleNamespace(destroy=lambda: created.append("destroyed")))
    monkeypatch.setitem(sys.modules, "webview", fake)
    bridge = launcher._WindowBridge(None, "http://127.0.0.1:9", "s3cret")
    monkeypatch.setattr(bridge, "_run_on_gui_thread", lambda callback: callback())

    assert bridge.open_console("/console/n1?name=R1") is True
    url = created[0][0][1]
    assert url.startswith("http://127.0.0.1:9/api/auth/setup/claim?") and "native=s3cret" in url and "next=%2Fconsole%2Fn1%3Fname%3DR1" in url
    assert bridge.open_console("//evil") is False
    bridge.close_popouts()
    assert created[-1] == "destroyed"


def test_report_pdf_renders_html_offscreen_and_prints_to_the_chosen_path(monkeypatch, tmp_path):
    """RC23 T-12: window.print() is a no-op in QtWebEngine; the bridge prints the report HTML to a PDF file."""
    import types

    events = []

    class Signal:
        def __init__(self):
            self.slots = []

        def connect(self, fn):
            self.slots.append(fn)

        def emit(self, *a):
            for fn in self.slots:
                fn(*a)

    class Page:
        def __init__(self, parent):
            self.loadFinished, self.pdfPrintingFinished = Signal(), Signal()

        def setHtml(self, html, base):
            events.append(("html", html))
            self.loadFinished.emit(True)

        def printToPdf(self, path):
            events.append(("pdf", path))
            self.pdfPrintingFinished.emit(path, True)

        def deleteLater(self):
            events.append(("freed",))

    chosen = str(tmp_path / "bom")
    dialog = types.SimpleNamespace(getSaveFileName=lambda *a: (chosen, "PDF (*.pdf)"))
    monkeypatch.setitem(sys.modules, "PySide6", types.ModuleType("PySide6"))
    monkeypatch.setitem(sys.modules, "PySide6.QtCore", types.SimpleNamespace(QUrl=lambda u: u))
    monkeypatch.setitem(sys.modules, "PySide6.QtWebEngineCore", types.SimpleNamespace(QWebEnginePage=Page))
    monkeypatch.setitem(sys.modules, "PySide6.QtWidgets", types.SimpleNamespace(QFileDialog=dialog, QApplication=types.SimpleNamespace(instance=lambda: None)))
    bridge = launcher._WindowBridge(None)
    monkeypatch.setattr(bridge, "_is_qt", lambda: True)
    monkeypatch.setattr(bridge, "_native", lambda: None)
    monkeypatch.setattr(bridge, "_run_on_gui_thread", lambda callback: callback())

    assert bridge.save_pdf("<h1>BOM</h1>", "../netgeo-bom.pdf") is True
    assert events == [("html", "<h1>BOM</h1>"), ("pdf", chosen + ".pdf"), ("freed",)]
    assert bridge._pdf_pages == []
    assert bridge.save_pdf("", "x.pdf") is False
    monkeypatch.setattr(bridge, "_is_qt", lambda: False)
    assert bridge.save_pdf("<p>x</p>") is False  # not Qt: the UI falls back / explains


def test_second_start_on_a_taken_engine_port_refuses_with_a_clear_message():
    """RC23 T-07: the second instance must not open a window against the first engine."""
    import socket as _socket

    with _socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        port = held.getsockname()[1]
        with pytest.raises(SystemExit, match="already in use: NetGeo is probably already running"):
            launcher._refuse_busy_port("127.0.0.1", port)
    launcher._refuse_busy_port("127.0.0.1", port)  # released: free again


@pytest.mark.skipif(os.name != "posix", reason="liveness probe is POSIX-only")
def test_stale_runtime_dirs_of_dead_launchers_are_swept(tmp_path, monkeypatch):
    """RC23 T-09: kill -9 left /tmp/netgeo-runtime-* behind; a live launcher's dir stays."""
    monkeypatch.setattr(launcher.tempfile, "gettempdir", lambda: str(tmp_path))
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    stale = tmp_path / f"netgeo-runtime-{dead.pid}-abc"
    live = tmp_path / f"netgeo-runtime-{os.getpid()}-def"
    legacy = tmp_path / "netgeo-runtime-xyz"
    for d in (stale, live, legacy):
        d.mkdir()
    launcher._sweep_stale_runtime_dirs()
    assert not stale.exists() and live.exists() and legacy.exists()


def test_module_scripts_have_a_script_type_on_every_os():
    """Windows' registry gave `.mjs` as text/plain: browsers then refuse MapLibre's worker and the map draws no lines."""
    import mimetypes

    assert launcher is not None
    for name in ("maplibre-gl-worker.mjs", "index.js"):
        assert mimetypes.guess_type(name)[0] == "text/javascript"


def test_windows_uses_the_webview2_shell_unless_qt_is_forced(monkeypatch, tmp_path):
    exe = tmp_path / "tools" / "netgeo-shell" / "target" / "release" / "netgeo-shell.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(launcher, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("PYWEBVIEW_GUI", raising=False)
    monkeypatch.setattr(launcher.sys, "platform", "win32")
    assert launcher._webview2_shell() == exe
    monkeypatch.setenv("PYWEBVIEW_GUI", "qt")
    assert launcher._webview2_shell() is None
    monkeypatch.delenv("PYWEBVIEW_GUI")
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    assert launcher._webview2_shell() is None


def test_check_switch_validates_before_writing_the_control_file(monkeypatch, tmp_path, capsys):
    import json

    control = tmp_path / "switch.json"

    def ask(**request):
        launcher._check_switch(["--check-switch", json.dumps(request), "--control-file", str(control)])

    with pytest.raises(SystemExit):
        ask(mode="native-remote", engineOrigin="http://example.com")  # plain http to a public host
    with pytest.raises(SystemExit):
        ask(mode="other")
    assert not control.exists()
    monkeypatch.setattr(launcher, "_check_remote_health", lambda origin: "1.3.0")
    ask(mode="native-remote", engineOrigin="https://netgeo.example")
    assert json.loads(control.read_text())["engineOrigin"] == "https://netgeo.example"
    assert capsys.readouterr().out.strip() == "1.3.0"


def test_powershell_scripts_parse_on_stock_windows():
    """Windows PowerShell 5.1 reads a script without a BOM as ANSI: a UTF-8 dash then closes the string (37 syntax errors, 21 Dec 2026)."""
    root = Path(__file__).resolve().parents[2]
    for script in (root / "install.ps1", *(root / "packaging").rglob("*.ps1"), *(root / "scripts").rglob("*.ps1")):
        raw = script.read_bytes()
        assert raw.isascii() or raw.startswith(b"\xef\xbb\xbf"), script.name
