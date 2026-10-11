"""Interactive PTY exec over the rootless Podman REST socket (stdlib only).

podman-py 5.8.0 cannot do this: ``Container.exec_run(socket=...)`` is accepted
but ignored, and its ``requests`` transport never hijacks the connection, so
there is no way to write stdin to a running exec. This module speaks the three
libpod calls directly::

    POST /libpod/containers/{id}/exec     -> {"Id": ...}
    POST /libpod/exec/{id}/start          Connection: Upgrade -> 101, then raw bytes
    POST /libpod/exec/{id}/resize?h=&w=
    GET  /libpod/exec/{id}/json           -> {"Running": bool, "ExitCode": int}

With ``Tty: true`` the hijacked stream is the PTY master verbatim (no stdcopy
framing), so bytes go straight to/from the WebSocket.

STATUS: UNTESTED AGAINST REAL PODMAN AT COMMIT TIME. The spike
(spike-frr-podman-2 section 3b) proved the exec+Tty REST calls and output, but
never the bidirectional Upgrade handshake, and this was written on Windows,
which has no Podman. The unit tests drive a fake socket that implements the
documented handshake; the ``@pytest.mark.podman`` test in
``tests/test_emul_pty.py`` (run by ``podman-emulation.yml`` on Linux) is the
first real proof (the Linux CI job ``pytest -m podman`` proves this client).
If it fails, suspect the start-response status line (we
accept ``101`` or a ``200`` with a ``raw-stream`` content type) before anything
else.

Unix socket only: with no socket (Windows, podman not running) callers get
``PtyUnavailable`` or ``PodmanSocketUnreachable`` and fall back to
command-per-request.
"""
from __future__ import annotations

import asyncio
import codecs
import contextlib
import http.client
import json
import socket
import time
from collections.abc import Callable
from urllib.parse import urlencode

API = "/v4.0.0/libpod"
HANDSHAKE_TIMEOUT = 10.0
_MAX_HEAD = 16 * 1024


class PtyUnavailable(RuntimeError):
    """The PTY exec could not be established (callers fall back to commands)."""


def unix_connector(path: str, timeout: float = HANDSHAKE_TIMEOUT) -> Callable[[], socket.socket]:
    def connect() -> socket.socket:
        if not hasattr(socket, "AF_UNIX"):
            raise PtyUnavailable("unix sockets are not available on this platform")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect(path)
        return sock

    return connect


class _Conn(http.client.HTTPConnection):
    def __init__(self, connect: Callable[[], socket.socket]) -> None:
        super().__init__("d")
        self._connect = connect

    def connect(self) -> None:
        self.sock = self._connect()


def _http(connect, method: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
    conn = _Conn(connect)
    try:
        conn.request(method, path, json.dumps(body) if body is not None else None,
                     {"Content-Type": "application/json"} if body is not None else {})
        response = conn.getresponse()
        return response.status, response.read()
    finally:
        conn.close()


def _read_head(sock: socket.socket) -> tuple[bytes, bytes]:
    """Read to the blank line; return (head, bytes already read past it)."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk or len(buf) > _MAX_HEAD:
            raise PtyUnavailable("podman closed the connection during exec start")
        buf += chunk
    head, _, rest = buf.partition(b"\r\n\r\n")
    return head, rest


class PtyExec:
    """One running ``Tty: true`` exec. ``sock`` is the hijacked stream."""

    def __init__(self, sock: socket.socket, exec_id: str, connect, pending: bytes = b"") -> None:
        self.sock = sock
        self.exec_id = exec_id
        self.pending = pending  # output that arrived in the same packet as the 101
        self._connect = connect

    @classmethod
    def open(cls, container: str, argv: list[str], cols: int, rows: int, connect) -> PtyExec:
        status, body = _http(connect, "POST", f"{API}/containers/{container}/exec", {
            "AttachStdin": True, "AttachStdout": True, "AttachStderr": True, "Tty": True,
            "Cmd": argv, "Env": ["TERM=xterm-256color"],
        })
        if status not in (200, 201):
            raise PtyUnavailable(f"exec create refused (HTTP {status})")
        exec_id = json.loads(body)["Id"]

        sock = connect()
        try:
            payload = json.dumps({"Detach": False, "Tty": True}).encode()
            sock.sendall(
                f"POST {API}/exec/{exec_id}/start HTTP/1.1\r\nHost: d\r\n"
                "Content-Type: application/json\r\nConnection: Upgrade\r\nUpgrade: tcp\r\n"
                f"Content-Length: {len(payload)}\r\n\r\n".encode() + payload
            )
            head, rest = _read_head(sock)
            lines = head.decode("latin-1").split("\r\n")
            code = lines[0].split(" ", 2)[1] if len(lines[0].split(" ", 2)) > 1 else ""
            headers = " ".join(lines[1:]).lower()
            if not (code == "101" or (code == "200" and "raw-stream" in headers)):
                raise PtyUnavailable(f"exec start was not upgraded: {lines[0]!r}")
        except BaseException:
            sock.close()
            raise
        exe = cls(sock, exec_id, connect, rest)
        with contextlib.suppress(Exception):  # a wrong initial size is cosmetic
            exe.resize(cols, rows)
        return exe

    def resize(self, cols: int, rows: int) -> None:
        _http(self._connect, "POST", f"{API}/exec/{self.exec_id}/resize?" + urlencode({"h": rows, "w": cols}))

    def exit_code(self) -> int | None:
        """None while the process still runs."""
        status, body = _http(self._connect, "GET", f"{API}/exec/{self.exec_id}/json")
        info = json.loads(body) if status == 200 else {}
        return None if info.get("Running", True) else info.get("ExitCode")


class PtySession:
    """Async wrapper: non-blocking pumps, idle/duration limits, bounded buffers.

    ``output()`` yields decoded text until EOF, a limit, or ``close()``; the
    reason is left in ``reason``. Closing the hijacked socket makes Podman end
    the exec (vtysh gets SIGHUP), so ``close()`` is the only cleanup needed.
    """

    def __init__(self, exe, idle_timeout: float, max_seconds: float, max_buffer: int,
                 on_close: Callable[[PtySession], None] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._exe = exe
        self._sock = exe.sock
        self._sock.setblocking(False)
        self._pending = exe.pending
        self.idle_timeout, self.max_seconds, self.max_buffer = idle_timeout, max_seconds, max_buffer
        self._on_close = on_close
        self._clock = clock  # injectable so tests drive the limits without sleeping
        self._start = self._last = clock()
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._reading = False
        self.closed = False
        self.reason: str | None = None

    async def output(self):
        loop = asyncio.get_running_loop()
        self._reading = True
        try:
            while not self.closed:
                if self._pending:
                    data, self._pending = self._pending[: self.max_buffer], self._pending[self.max_buffer:]
                else:
                    now = self._clock()
                    wait = min(self._last + self.idle_timeout - now, self._start + self.max_seconds - now)
                    if wait <= 0:
                        self.reason = ("max session duration reached" if now >= self._start + self.max_seconds
                                       else "idle timeout")
                        return
                    try:
                        data = await asyncio.wait_for(loop.sock_recv(self._sock, self.max_buffer), wait)
                    except TimeoutError:
                        continue
                    except OSError:
                        self.reason = self.reason or "connection error"
                        return
                    if not data:
                        self.reason = self.reason or await self._exit_reason()
                        return
                self._last = self._clock()
                if text := self._decoder.decode(data):
                    yield text
        finally:
            self._reading = False
            self.close()

    async def _exit_reason(self) -> str:
        try:
            code = await asyncio.wait_for(asyncio.to_thread(self._exe.exit_code), 3)
        except Exception:  # noqa: BLE001 - inspect is best-effort decoration
            code = None
        return "session ended" if code is None else f"session ended (exit {code})"

    async def write(self, text: str) -> None:
        data = text.encode()
        if self.closed:
            raise ConnectionError("PTY session closed")
        if len(data) > self.max_buffer:
            raise ValueError("input chunk too large")
        self._last = self._clock()
        await asyncio.wait_for(asyncio.get_running_loop().sock_sendall(self._sock, data), 5)

    async def resize(self, cols: int, rows: int) -> None:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(asyncio.to_thread(self._exe.resize, cols, rows), 3)

    def close(self) -> None:
        """Idempotent. Shutdown wakes a pending recv; the fd is closed once no recv is pending."""
        if not self.closed:
            self.closed = True
            self.reason = self.reason or "closed"
            with contextlib.suppress(OSError):
                self._sock.shutdown(socket.SHUT_RDWR)
            if self._on_close:
                self._on_close(self)
        if not self._reading:
            self._sock.close()
