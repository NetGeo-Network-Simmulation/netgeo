"""Interactive FRR console (PTY): fake-socket unit tests plus one real-Podman test.

The fake implements the libpod exec/Upgrade handshake over socketpairs, so the
raw client in ``engine.emulation.pty_exec`` is exercised for real; only podman
itself is faked. The ``podman`` test is skipped without a rootless socket
(always on Windows) and is the first real proof of the handshake.
"""
from __future__ import annotations

import asyncio
import json
import socket
import threading
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app.exceptions.base import Conflict
from app.main import app
from app.models import Node, Project, Topology
from app.services.emul_lab import EmulLabManager, get_emul_lab_manager
from engine.emulation.podman_adaptor import (
    PodmanAdaptor,
    PodmanSocketUnreachable,
    socket_reachable,
)
from engine.emulation.pty_exec import PtyExec, PtySession, PtyUnavailable
from engine.netstack.device import Device
from tests.conftest import make_auth_headers, make_test_token


class FakePodman:
    """Just enough libpod exec API over socketpairs; the PTY echoes with a prefix."""

    def __init__(self, start_status: bytes = b"HTTP/1.1 101 UPGRADED", greeting: bytes = b"r1# "):
        self.requests: list[tuple[str, str, bytes, str]] = []
        self.start_status, self.greeting = start_status, greeting
        self.received = b""
        self.pty_closed = threading.Event()

    def connect(self) -> socket.socket:
        client, server = socket.socketpair()
        threading.Thread(target=self._serve, args=(server,), daemon=True).start()
        return client

    def _serve(self, s: socket.socket) -> None:
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                return
            buf += chunk
        head, _, body = buf.partition(b"\r\n\r\n")
        lines = head.decode().split("\r\n")
        method, path, _ = lines[0].split(" ")
        headers = "\n".join(lines[1:]).lower()
        length = int(next((ln.split(":")[1] for ln in headers.split("\n") if ln.startswith("content-length")), "0"))
        while len(body) < length:
            body += s.recv(4096)
        self.requests.append((method, path, body, headers))

        def reply(status: str, payload: dict) -> None:
            data = json.dumps(payload).encode()
            s.sendall(f"HTTP/1.1 {status}\r\nContent-Length: {len(data)}\r\nConnection: close\r\n\r\n".encode() + data)
            s.close()

        if path.endswith("/exec"):
            reply("201 Created", {"Id": "exec1"})
        elif path.endswith("/start"):
            if not self.start_status.startswith(b"HTTP/1.1 101") and b"200" not in self.start_status:
                s.sendall(self.start_status + b"\r\nContent-Length: 0\r\n\r\n")
                s.close()
                return
            extra = b"\r\nContent-Type: application/vnd.docker.raw-stream" if b"200" in self.start_status else b""
            # greeting rides in the same packet as the head: must not be lost
            s.sendall(self.start_status + extra + b"\r\n\r\n" + self.greeting)
            try:
                while data := s.recv(4096):
                    self.received += data
                    s.sendall(b"echo:" + data)
            except OSError:  # peer shutdown surfaces as a reset on Windows: still a close
                pass
            self.pty_closed.set()
            s.close()
        elif "/resize" in path:
            reply("201 Created", {})
        else:  # inspect
            reply("200 OK", {"Running": False, "ExitCode": 0})

    def exec_open(self, cols: int = 80, rows: int = 24) -> PtyExec:
        return PtyExec.open("cid", ["vtysh"], cols, rows, self.connect)

    def session(self, **limits) -> PtySession:
        return PtySession(self.exec_open(), **{"idle_timeout": 30, "max_seconds": 60, "max_buffer": 4096, **limits})


class Reader:
    """Keeps ONE output() generator: abandoning a generator closes the session."""

    def __init__(self, session: PtySession) -> None:
        self.it, self.seen = session.output(), ""

    async def until(self, needle: str, timeout: float = 5.0) -> str:
        async def go() -> None:
            while needle not in self.seen:
                self.seen += await self.it.__anext__()

        await asyncio.wait_for(go(), timeout)
        return self.seen


@pytest.mark.asyncio
async def test_bytes_flow_both_ways_and_handshake_shape():
    fake = FakePodman()
    session = fake.session()
    reader = Reader(session)
    try:
        assert "r1# " in await reader.until("r1# ")  # greeting that shared the 101 packet
        await session.write("show version\r")
        await reader.until("echo:show version\r")
        await session.resize(120, 40)
    finally:
        session.close()
    create, start = fake.requests[0], fake.requests[1]
    body = json.loads(create[2])
    assert body["Tty"] is True and body["AttachStdin"] is True and body["Cmd"] == ["vtysh"]
    assert start[1].endswith("/exec/exec1/start") and "connection: upgrade" in start[3] and "upgrade: tcp" in start[3]
    assert json.loads(start[2]) == {"Detach": False, "Tty": True}
    assert any("/resize?" in r[1] and "h=24" in r[1] and "w=80" in r[1] for r in fake.requests)
    assert any("/resize?" in r[1] and "h=40" in r[1] and "w=120" in r[1] for r in fake.requests)
    assert fake.pty_closed.wait(5)
    assert fake.received == b"show version\r"


@pytest.mark.asyncio
async def test_start_accepts_raw_stream_200_and_rejects_other_status():
    session = FakePodman(start_status=b"HTTP/1.1 200 OK").session()
    try:
        await Reader(session).until("r1# ")
    finally:
        session.close()
    with pytest.raises(PtyUnavailable, match="not upgraded"):
        FakePodman(start_status=b"HTTP/1.1 404 Not Found").exec_open()


@pytest.mark.asyncio
async def test_eof_reports_exit_code():
    fake = FakePodman()
    session = fake.session()
    reader = Reader(session)
    await reader.until("r1# ")
    session._sock.shutdown(socket.SHUT_WR)
    async for _ in reader.it:
        pass
    assert session.reason == "session ended (exit 0)"


@pytest.mark.asyncio
async def test_idle_timeout_closes_exec():
    fake = FakePodman()
    session = fake.session(idle_timeout=0.3)
    async for _ in session.output():
        pass
    assert session.reason == "idle timeout" and session.closed
    assert fake.pty_closed.wait(5)


@pytest.mark.asyncio
async def test_max_duration_closes_even_when_active():
    """Driven by an injected clock: no wall-clock sleeps, so load cannot flake it."""
    fake, now = FakePodman(), [0.0]
    session = PtySession(fake.exec_open(), idle_timeout=1000, max_seconds=10, max_buffer=4096, clock=lambda: now[0])
    reader = Reader(session)
    await reader.until("r1# ")
    await session.write("x")  # active: traffic keeps flowing...
    await reader.until("echo:x")
    now[0] = 10.0  # ...but the duration cap is reached
    await session.write("y")  # wakes the pending recv so the loop re-reads the clock
    async def drain() -> None:
        async for _ in reader.it:
            pass
    await asyncio.wait_for(drain(), 5)
    assert session.reason == "max session duration reached"
    assert fake.pty_closed.wait(5)


@pytest.mark.asyncio
async def test_buffers_are_capped():
    fake = FakePodman(greeting=b"A" * 10000)
    session = fake.session(max_buffer=1024)
    reader, chunks = Reader(session), []
    while sum(map(len, chunks)) < 10000:
        chunks.append(await asyncio.wait_for(reader.it.__anext__(), 5))
    assert max(map(len, chunks)) <= 1024
    with pytest.raises(ValueError, match="too large"):
        await session.write("y" * 2000)
    session.close()


# --- manager: one session per node, lab teardown ------------------------------


def topology(project="pty-proj") -> Topology:
    return Topology(
        project=Project(id=project, name="pty", mode="pure-emul"),
        nodes=[Node(id="a", project_id=project, name="a", kind="router", nos="frr", mode="emul"),
               Node(id="s", project_id=project, name="s", kind="router", nos="ios", mode="emul")],
        links=[],
    )


def manager_with(fake: FakePodman) -> EmulLabManager:
    manager = EmulLabManager()
    async def open_pty(node_id, cols, rows):
        return await asyncio.to_thread(fake.exec_open, cols, rows)

    adaptor = Mock(open_pty=open_pty)
    manager._get = AsyncMock(return_value=adaptor)
    return manager


@pytest.mark.asyncio
async def test_second_session_refused_then_allowed_after_close():
    manager = manager_with(FakePodman())
    topo = topology()
    first = await manager.open_pty(topo, "a")
    with pytest.raises(Conflict, match="already open"):
        await manager.open_pty(topo, "a")
    first.close()
    second = await manager.open_pty(topo, "a")
    second.close()
    assert not manager._ptys


@pytest.mark.asyncio
async def test_non_frr_node_refused_and_lab_teardown_closes_sessions():
    manager = manager_with(FakePodman())
    topo = topology()
    with pytest.raises(Exception, match="routing node"):
        await manager.open_pty(topo, "s")
    session = await manager.open_pty(topo, "a")
    await manager._destroy("pty-proj")
    assert session.closed and session.reason == "closed" and not manager._ptys


@pytest.mark.asyncio
async def test_adaptor_open_pty_checks_lease_before_touching_podman():
    adaptor = PodmanAdaptor(project_id="p", lab_id="l")
    adaptor._client = Mock()
    with pytest.raises(PermissionError, match="lease"):
        await adaptor.open_pty("n")
    adaptor._client.containers.get.assert_not_called()


# --- websocket ------------------------------------------------------------------


@pytest.fixture
def emul_node(monkeypatch):
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "pty"}, headers=make_auth_headers()).json()
    node = client.post("/api/nodes", json={"project_id": project["id"], "name": "r1", "nos": "frr", "mode": "emul"},
                       headers=make_auth_headers()).json()
    manager = get_emul_lab_manager()
    monkeypatch.setattr(manager, "pty_supported", lambda topo, node_id: True)
    monkeypatch.setattr(manager, "command", AsyncMock(return_value="FRR command-mode output\n"))
    return client, node, manager


def drain_until(ws, kind: str, limit: int = 50) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == kind:
            return msg
    raise AssertionError(f"no {kind} frame")


def collect_text(ws, needle: str, limit: int = 50) -> str:
    seen = ""
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == "output":
            seen += msg["text"]
            if needle in seen:
                return seen
    raise AssertionError(f"{needle!r} not in {seen!r}")


def test_ws_pty_streams_input_output_and_disconnect_closes_exec(emul_node, monkeypatch):
    client, node, manager = emul_node
    fake = FakePodman()
    opened = []

    async def open_pty(topo, node_id, cols, rows):
        session = PtySession(await asyncio.to_thread(fake.exec_open, cols, rows), 30, 60, 4096)
        opened.append((cols, rows))
        return session

    monkeypatch.setattr(manager, "open_pty", open_pty)
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        assert ws.receive_json()["pty"] is True
        ws.send_json({"type": "pty_open", "cols": 100, "rows": 30})
        assert ws.receive_json() == {"type": "pty_open", "ok": True}
        assert "r1# " in collect_text(ws, "r1# ")
        ws.send_json({"type": "input", "data": "conf t\t?"})
        assert "echo:conf t\t?" in collect_text(ws, "echo:conf t\t?")
        ws.send_json({"type": "resize", "cols": 132, "rows": 43})
        ws.send_json({"type": "input", "data": "z"})  # frames are handled in order: resize is done by now
        collect_text(ws, "echo:z")
        ws.send_text("ping")
        assert ws.receive_text() == "pong"
    assert opened == [(100, 30)]
    assert fake.pty_closed.wait(5), "WS disconnect must close the exec"
    assert fake.received == b"conf t\t?z"
    assert any("h=43" in r[1] and "w=132" in r[1] for r in fake.requests if "/resize?" in r[1])


def test_ws_second_pty_is_refused_clearly_and_console_keeps_working(emul_node, monkeypatch):
    client, node, manager = emul_node
    monkeypatch.setattr(manager, "open_pty", AsyncMock(side_effect=Conflict("an interactive console is already open for this node")))
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        ws.receive_json()
        ws.send_json({"type": "pty_open"})
        refusal = ws.receive_json()
        assert refusal["type"] == "pty_error" and "already open" in refusal["reason"]
        ws.send_json({"type": "input", "data": "show version"})
        assert ws.receive_json()["data"] == "FRR command-mode output\n"


def test_ws_pty_limit_ends_session_then_command_mode_resumes(emul_node, monkeypatch):
    client, node, manager = emul_node
    fake = FakePodman()

    async def open_pty(topo, node_id, cols, rows):
        return PtySession(await asyncio.to_thread(fake.exec_open, cols, rows), 0.3, 60, 4096)

    monkeypatch.setattr(manager, "open_pty", open_pty)
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        ws.receive_json()
        ws.send_json({"type": "pty_open"})
        assert drain_until(ws, "pty_closed")["reason"] == "idle timeout"
        ws.send_json({"type": "input", "data": "show version"})
        assert ws.receive_json()["data"] == "FRR command-mode output\n"
    assert fake.pty_closed.wait(5)


@pytest.mark.parametrize("failure", [PodmanSocketUnreachable(), PtyUnavailable("no upgrade"), OSError("boom"), NotImplementedError()])
def test_ws_falls_back_to_command_mode_when_pty_unavailable(emul_node, monkeypatch, failure):
    client, node, manager = emul_node
    monkeypatch.setattr(manager, "open_pty", AsyncMock(side_effect=failure))
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        ws.receive_json()
        ws.send_json({"type": "pty_open"})
        assert ws.receive_json()["type"] == "pty_error"
        ws.send_json({"type": "input", "data": "show version"})
        answer = ws.receive_json()
        assert answer["type"] == "output" and answer["data"] == "FRR command-mode output\n"


def test_ws_banner_does_not_advertise_pty_when_unsupported_and_pty_open_is_refused(emul_node, monkeypatch):
    client, node, manager = emul_node
    monkeypatch.setattr(manager, "pty_supported", lambda topo, node_id: False)
    opener = AsyncMock()
    monkeypatch.setattr(manager, "open_pty", opener)
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        assert ws.receive_json()["pty"] is False
        ws.send_json({"type": "pty_open"})
        assert ws.receive_json()["type"] == "pty_error"
    opener.assert_not_awaited()


def test_pty_supported_is_false_without_a_socket_and_for_non_frr(monkeypatch):
    manager = EmulLabManager()
    monkeypatch.setattr("app.services.emul_lab.socket_reachable", lambda: False)
    assert manager.pty_supported(topology(), "a") is False
    monkeypatch.setattr("app.services.emul_lab.socket_reachable", lambda: True)
    assert manager.pty_supported(topology(), "a") is True
    assert manager.pty_supported(topology(), "s") is False


# --- real podman ----------------------------------------------------------------


@pytest.mark.podman
@pytest.mark.skipif(not socket_reachable(), reason="rootless Podman socket unavailable")
@pytest.mark.asyncio
async def test_real_frr_interactive_pty_show_version():
    manager = get_emul_lab_manager()
    manager.acquire_lease()
    adaptor = PodmanAdaptor(project_id="pty-test", lab_id="live", lease_guard=manager._holds_lease)
    node_id = "pty-test-r1"
    try:
        await adaptor.spawn(Device(name="r1", node_id=node_id, nos="frr", mode="emul"))
        exe = None
        for _ in range(20):  # vtysh can race daemon start
            try:
                exe = await adaptor.open_pty(node_id, 100, 30)
                break
            except PtyUnavailable:
                await asyncio.sleep(0.5)
        assert exe is not None
        session = PtySession(exe, 30, 120, 65536)
        try:
            reader = Reader(session)
            await reader.until("#", 20)
            await session.write("show version\r")
            await reader.until("FRRouting", 20)
            await session.write("configure terminal\r")
            await reader.until("(config)#", 20)
        finally:
            session.close()
    finally:
        await adaptor.destroy(node_id)
        manager.release_lease()
