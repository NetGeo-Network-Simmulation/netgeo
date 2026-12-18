"""Unit tests for packaging/shell_contract.py (launcher <-> engine seam)."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

_PATH = Path(__file__).resolve().parents[2] / "packaging" / "shell_contract.py"
_spec = importlib.util.spec_from_file_location("netgeo_shell_contract", _PATH)
sc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sc)


@pytest.mark.parametrize("value,lan,expected", [
    ("https://engine.example.com/", False, "https://engine.example.com"),
    ("http://127.0.0.1:8090", False, "http://127.0.0.1:8090"),
    ("http://192.168.1.5:8090", True, "http://192.168.1.5:8090"),
    ("http://node.tail.ts.net", True, "http://node.tail.ts.net"),
])
def test_normalize_ok(value, lan, expected):
    assert sc.normalize_engine_origin(value, lan) == expected


@pytest.mark.parametrize("value,lan", [
    ("http://192.168.1.5", False), ("http://example.com", True), ("ftp://x", False),
    ("https://u:p@x.com", False), ("https://x.com:0", False), ("https://x.com:99999", False), ("", False),
])
def test_normalize_rejects(value, lan):
    with pytest.raises(SystemExit):
        sc.normalize_engine_origin(value, lan)


def test_remote_profile_and_switch_validation():
    assert sc.remote_profile("https://e", False) == {"mode": "native-remote", "engineOrigin": "https://e"}
    assert sc.validated_switch_command({"mode": "native-offline", "engineOrigin": "junk"}) == {
        "mode": "native-offline", "engineOrigin": ""}
    assert sc.validated_switch_command(
        {"mode": "native-remote", "engineOrigin": "http://10.0.0.2:1", "allowInsecureLan": True}
    ) == {"mode": "native-remote", "engineOrigin": "http://10.0.0.2:1", "allowInsecureLan": True}
    with pytest.raises(SystemExit):  # cleartext LAN without opt-in
        sc.validated_switch_command({"mode": "native-remote", "engineOrigin": "http://10.0.0.2:1"})
    with pytest.raises(RuntimeError):
        sc.validated_switch_command({"mode": "bogus"})


def test_local_bind(monkeypatch):
    monkeypatch.delenv("NETGEO_ENGINE_HOST", raising=False)
    monkeypatch.delenv("NETGEO_ENGINE_PORT", raising=False)
    host, port = sc.local_bind([])
    assert host == "127.0.0.1" and 1 <= port <= 65535
    assert sc.local_bind(["--engine-port", "8123"]) == ("127.0.0.1", 8123)
    for bad in (["--engine-host", "0.0.0.0"], ["--engine-port", "0"], ["--engine-port", "x"], ["--engine-port"]):
        with pytest.raises(SystemExit):
            sc.local_bind(bad)


def test_origin_and_claim_url():
    assert sc.origin("::1", 5) == "http://[::1]:5"
    url = sc.claim_url("http://127.0.0.1:9", "tok", "native-offline", "sec")
    parts = urlsplit(url)
    assert (parts.path, parts.netloc) == (sc.CLAIM_PATH, "127.0.0.1:9")
    q = parse_qs(parts.query)
    assert q["token"] == ["tok"] and q["native"] == ["sec"]
    assert "netgeoRuntime=native-offline" in q["next"][0]
    assert "native" not in parse_qs(urlsplit(sc.claim_url("http://h:1", "t", "headless")).query)


def test_control_file_and_ready_marker(tmp_path):
    control = tmp_path / sc.CONTROL_FILE_NAME
    assert sc.read_switch_command(control) is None
    assert sc.ready_marker_path(control) == tmp_path / "ready"
    control.write_text(json.dumps({"mode": "native-offline"}))
    assert sc.read_switch_command(control) == {"mode": "native-offline"}
    control.write_text("[1]")
    assert sc.read_switch_command(control) is None
    control.write_text("{bad")
    with pytest.raises(RuntimeError):
        sc.read_switch_command(control)


def test_runtime_config_path(monkeypatch, tmp_path):
    monkeypatch.setenv("NETGEO_RUNTIME_CONFIG", str(tmp_path / "r.json"))
    assert sc.runtime_config_path() == tmp_path / "r.json"
    monkeypatch.delenv("NETGEO_RUNTIME_CONFIG")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert sc.runtime_config_path() == tmp_path / "netgeo" / "runtime.json"


def test_wait_until_ready_dead_thread_false():
    t = threading.Thread(target=lambda: None)
    t.start(); t.join()
    assert sc.wait_until_ready(sc.free_port(), t, timeout=1) is False


def test_check_remote_health():
    class Resp:
        def __init__(self, url, payload): self._u, self._p = url, payload
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def geturl(self): return self._u
        def read(self, *a): return json.dumps(self._p).encode()

    def factory(payload, url="https://e.example.com/api/health"):
        class O:
            def open(self, req, timeout): return Resp(url, payload)
        return lambda *_a: O()

    ok = {"status": "ok", "app": "NetGeo", "version": "1.3"}
    assert sc.check_remote_health("https://e.example.com", opener_factory=factory(ok)) == "1.3"
    with pytest.raises(SystemExit):
        sc.check_remote_health("https://e.example.com", opener_factory=factory({"status": "ok", "app": "x"}))
    with pytest.raises(SystemExit):  # redirect to another origin
        sc.check_remote_health("https://e.example.com", opener_factory=factory(ok, "https://evil.com/api/health"))


# --- S2: hidden `engine` mode -------------------------------------------------
import os
import re
import signal
import subprocess
import sys

_LAUNCHER = Path(__file__).resolve().parents[2] / "packaging" / "launcher.py"


def _spawn_engine(*extra):
    return subprocess.Popen(
        [sys.executable, str(_LAUNCHER), "engine", *extra],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
    )


def test_engine_hidden_from_help():
    out = subprocess.run([sys.executable, str(_LAUNCHER), "--help"], capture_output=True, text=True, check=False).stdout
    assert not re.search(r"^\s*engine\b|\[engine\]", out, re.MULTILINE)


def test_engine_rejects_bad_port():
    r = subprocess.run([sys.executable, str(_LAUNCHER), "engine", "--port", "99999"], capture_output=True, text=True, check=False)
    assert r.returncode != 0 and "invalid --port" in (r.stderr + r.stdout)


@pytest.mark.parametrize("how", ["sigterm", "stdin"])
def test_engine_ready_line_port0_and_shutdown(how):
    p = _spawn_engine("--port", "0")
    try:
        line = p.stdout.readline().strip()
        m = re.fullmatch(r"NETGEO_ENGINE_READY port=(\d+)", line)
        assert m and int(m.group(1)) > 0 and "token" not in line
        if how == "sigterm":
            p.send_signal(signal.SIGTERM)
        else:
            p.stdin.close()
        assert p.wait(timeout=20) == 0
    finally:
        if p.poll() is None:
            p.kill()


def test_engine_e2e_health_then_sigterm(tmp_path):
    """Sidecar contract end to end: ready line -> /api/health 200 -> SIGTERM -> exit 0."""
    pytest.importorskip("uvicorn")
    pytest.importorskip("app.main")
    from urllib.request import urlopen
    env = {**os.environ, "XDG_STATE_HOME": str(tmp_path / "state"), "XDG_CONFIG_HOME": str(tmp_path / "cfg"),
           "NETGEO_STATE_STORE": str(tmp_path / "state.json")}
    p = subprocess.Popen([sys.executable, str(_LAUNCHER), "engine", "--port", "0"], env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        m = re.fullmatch(r"NETGEO_ENGINE_READY port=(\d+)", p.stdout.readline().strip())
        assert m
        with urlopen(f"http://127.0.0.1:{m.group(1)}{sc.HEALTH_PATH}", timeout=10) as r:
            assert r.status == 200
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == 0
    finally:
        if p.poll() is None:
            p.kill()


_EDIT_THEN_SERVE = """
import asyncio, importlib.util, sys
spec = importlib.util.spec_from_file_location("launcher", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
orig = m._start_local_backend
def patched(*a):
    r = orig(*a)
    from app.store import get_repo
    for name in ("first", "second"):  # 2nd lands inside the debounce window: only a shutdown flush saves it
        asyncio.run(get_repo().update_node("n1", {"name": name}))
    return r
m._start_local_backend = patched
m._run_engine(["--port", "0"])
"""


def test_engine_sigterm_flushes_debounced_node_edit(tmp_path):
    """Console CLI writeback goes through update_node (debounced): SIGTERM must not lose it."""
    pytest.importorskip("uvicorn")
    pytest.importorskip("app.main")
    from app.models import Node
    from app.store.memory import MemoryRepository
    state = tmp_path / "state.json"
    seed = MemoryRepository(state_path=state)
    asyncio.run(seed.add_node(Node(id="n1", project_id="p", name="orig")))
    env = {**os.environ, "XDG_STATE_HOME": str(tmp_path / "s"), "XDG_CONFIG_HOME": str(tmp_path / "c"),
           "NETGEO_STATE_STORE": str(state)}
    p = subprocess.Popen([sys.executable, "-c", _EDIT_THEN_SERVE, str(_LAUNCHER)], env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        assert re.fullmatch(r"NETGEO_ENGINE_READY port=\d+", p.stdout.readline().strip())
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=20) == 0
    finally:
        if p.poll() is None:
            p.kill()
    assert MemoryRepository(state_path=state)._nodes["n1"].name == "second"
