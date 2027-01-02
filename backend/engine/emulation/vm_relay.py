"""One background thread that moves Ethernet frames and console bytes for every running VM.

A VM NIC is a pair of unix datagram sockets in the VM's 0700 runtime directory (``n<i>.v`` is the VM's end,
``n<i>.r`` ours): one datagram = one frame, nothing touches the host network. A link is only an entry in this
thread's table, so links come and go while VMs run. A tap inside a container's network namespace is the other
kind of port. Console output is buffered so a console opened late still shows the boot.
"""
from __future__ import annotations

import contextlib
import errno
import os
import selectors
import socket
import stat
import struct
import threading
import time
from collections import deque

BACKLOG = 128 * 1024  # console bytes replayed to a newly opened console
SESSION_BUFFER = 512 * 1024  # a viewer slower than this is cut off
FRAME_MAX = 65536
BURST = 64  # frames taken from one port before the others get a turn
CAPTURE_FRAMES, CAPTURE_BYTES = 4096, 4 << 20
PCAP_HEADER = struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)

PortKey = tuple[str, int]


class Capture:
    def __init__(self) -> None:
        self.data = bytearray(PCAP_HEADER)
        self.frames = 0

    def add(self, frame: bytes) -> None:
        if self.frames < CAPTURE_FRAMES and len(self.data) < CAPTURE_BYTES:
            now = time.time()
            self.data += struct.pack("<IIII", int(now), int(now % 1 * 1e6), len(frame), len(frame)) + frame
            self.frames += 1


class Port:
    def __init__(self, sock: socket.socket | None = None, remote: str = "", fd: int = -1) -> None:
        self.sock, self.remote, self.fd = sock, remote, fd
        self.connected = False
        self.peer: Port | None = None
        self.capture: Capture | None = None
        self.rx = self.tx = self.drops = 0  # rx = frames the VM sent

    def fileno(self) -> int:
        return self.sock.fileno() if self.sock else self.fd

    def recv(self) -> bytes:
        return self.sock.recv(FRAME_MAX) if self.sock else os.read(self.fd, FRAME_MAX)

    def send(self, frame: bytes) -> None:
        try:
            if self.sock and not self.connected:  # pinned to the VM's own socket: a link planted later is not followed
                if not stat.S_ISSOCK(os.lstat(self.remote).st_mode):
                    raise OSError("not a socket")
                self.sock.connect(self.remote)
                self.connected = True
            self.sock.send(frame) if self.sock else os.write(self.fd, frame)
            self.tx += 1
        except OSError:  # peer not up yet, or its queue is full: Ethernet drops
            self.drops += 1

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.sock.close() if self.sock else os.close(self.fd)


class Console:
    """A VM's serial console: one fd, or a socket where the system has no fds for those (Windows), and any number of viewers."""

    def __init__(self, end: int | socket.socket, strip: bytes = b"", telnet: bool = False) -> None:
        self.end, self.strip, self.telnet = end, strip, telnet  # ``strip``: bytes a user must not send
        self.carry = b""  # an unfinished telnet command
        self.backlog: deque[bytes] = deque()
        self.size = 0
        self.total = 0
        self.viewers: dict[socket.socket, bytearray] = {}
        self.pending = bytearray()  # input waiting for the VM

    def fileno(self) -> int:
        return self.end if isinstance(self.end, int) else self.end.fileno()

    def read(self) -> bytes:
        return os.read(self.end, 65536) if isinstance(self.end, int) else self.end.recv(65536)

    def write(self, data: bytes) -> int:
        return os.write(self.end, data) if isinstance(self.end, int) else self.end.send(data)

    def close(self) -> None:
        if isinstance(self.end, int):
            os.close(self.end)
        else:
            self.end.close()

    def remember(self, data: bytes) -> None:
        self.backlog.append(data)
        self.size += len(data)
        self.total += len(data)
        while self.size > BACKLOG:
            self.size -= len(self.backlog.popleft())

    def text(self) -> bytes:
        return b"".join(self.backlog)

    def untelnet(self, data: bytes) -> bytes:
        """The text of a telnet stream (RFC 854): commands and option negotiation are dropped, IAC IAC is 0xff."""
        data, self.carry, out, i = self.carry + data, b"", bytearray(), 0
        while i < len(data):
            j = data.find(b"\xff", i)
            if j < 0:
                out += data[i:]
                break
            out += data[i:j]
            if j + 1 >= len(data) or (251 <= data[j + 1] <= 254 and j + 2 >= len(data)):
                self.carry = data[j:]
                break
            if data[j + 1] == 255:
                out.append(255)
                i = j + 2
            elif data[j + 1] == 250:  # subnegotiation, up to IAC SE
                end = data.find(b"\xff\xf0", j + 2)
                if end < 0:
                    self.carry = data[j:][-512:]
                    break
                i = end + 2
            else:
                i = j + (3 if 251 <= data[j + 1] <= 254 else 2)
        return bytes(out)


class Relay:
    def __init__(self) -> None:
        self._sel = selectors.DefaultSelector()
        self._lock = threading.RLock()
        self.ports: dict[PortKey, Port] = {}
        self.consoles: dict[str, Console] = {}
        self._wake_r, self._wake_w = socket.socketpair()
        self._wake_r.setblocking(False)
        self._sel.register(self._wake_r, selectors.EVENT_READ, ("wake", None))
        self._thread: threading.Thread | None = None

    def _ensure(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="netgeo-vm-relay", daemon=True)
            self._thread.start()

    def _poke(self) -> None:
        with contextlib.suppress(OSError):
            self._wake_w.send(b"x")

    # --- ports -------------------------------------------------------------------------------
    def add_port(self, key: PortKey, local: str, remote: str) -> None:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(local)
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        sock.bind(local)
        os.chmod(local, 0o600)
        sock.setblocking(False)
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
        self._register(key, Port(sock=sock, remote=remote))

    def add_socket(self, key: PortKey, sock: socket.socket) -> None:
        """A connected, non-blocking socket that carries one frame per message (a VirtualBox tunnel)."""
        port = Port(sock=sock)
        port.connected = True
        self._register(key, port)

    def add_tap(self, key: PortKey, fd: int) -> None:
        os.set_blocking(fd, False)
        self._register(key, Port(fd=fd))

    def _register(self, key: PortKey, port: Port) -> None:
        with self._lock:
            self._ensure()
            self.remove_port(key)
            self.ports[key] = port
            self._sel.register(port, selectors.EVENT_READ, ("port", key))
        self._poke()

    def remove_port(self, key: PortKey) -> None:
        with self._lock:
            port = self.ports.pop(key, None)
            if port is None:
                return
            if port.peer:
                port.peer.peer = None
            with contextlib.suppress(KeyError, ValueError):
                self._sel.unregister(port)
            port.close()

    def set_links(self, pairs: list[tuple[PortKey, PortKey]], owners: set[str]) -> None:
        """Make ``pairs`` the only links between ports of ``owners`` (a project's VMs)."""
        with self._lock:
            for key, port in self.ports.items():
                if key[0] in owners:
                    if port.peer:
                        port.peer.peer = None
                    port.peer = None
            for a, b in pairs:
                pa, pb = self.ports.get(a), self.ports.get(b)
                if pa and pb:
                    pa.peer, pb.peer = pb, pa

    def linked(self, key: PortKey) -> bool:
        port = self.ports.get(key)
        return bool(port and port.peer)

    # --- consoles ----------------------------------------------------------------------------
    def add_console(self, vm: str, end: int | socket.socket, strip: bytes = b"", telnet: bool = False) -> None:
        if isinstance(end, int):
            os.set_blocking(end, False)
        else:
            end.setblocking(False)
        with self._lock:
            self._ensure()
            console = self.consoles[vm] = Console(end, strip, telnet)
            self._sel.register(console, selectors.EVENT_READ, ("console", vm))
        self._poke()

    def remove_console(self, vm: str) -> None:
        with self._lock:
            console = self.consoles.pop(vm, None)
            if console is None:
                return
            with contextlib.suppress(KeyError, ValueError):
                self._sel.unregister(console)
            with contextlib.suppress(OSError):
                console.close()
            for sock in list(console.viewers):
                self._drop_viewer(console, sock)

    def open_viewer(self, vm: str) -> tuple[socket.socket, bytes]:
        """A new viewer of ``vm``'s console: (socket, output so far)."""
        ours, theirs = socket.socketpair()
        ours.setblocking(False)
        with self._lock:
            console = self.consoles.get(vm)
            if console is None:
                ours.close()
                theirs.close()
                raise RuntimeError("the console is not available")
            console.viewers[ours] = bytearray()
            self._sel.register(ours, selectors.EVENT_READ, ("viewer", vm))
            past = console.text()
        self._poke()
        return theirs, past

    def send_console(self, vm: str, data: bytes) -> None:
        """Bytes from NetGeo itself (not filtered)."""
        with self._lock:
            if console := self.consoles.get(vm):
                console.pending += data
                self._interest(console, ("console", vm), bool(console.pending))
        self._poke()

    def console_text(self, vm: str) -> bytes:
        with self._lock:
            console = self.consoles.get(vm)
            return console.text() if console else b""

    def _drop_viewer(self, console: Console, sock: socket.socket) -> None:
        console.viewers.pop(sock, None)
        with contextlib.suppress(KeyError, ValueError):
            self._sel.unregister(sock)
        sock.close()

    def _interest(self, obj, data, write: bool) -> None:
        with contextlib.suppress(KeyError, ValueError):
            self._sel.modify(obj, selectors.EVENT_READ | (selectors.EVENT_WRITE if write else 0), data)

    # --- loop --------------------------------------------------------------------------------
    def _run(self) -> None:
        while True:
            for key, mask in self._sel.select():
                kind, ident = key.data
                if kind == "wake":
                    with contextlib.suppress(OSError):
                        self._wake_r.recv(4096)
                    continue
                with self._lock:
                    try:
                        if kind == "port":
                            if self.ports.get(ident) is key.fileobj:
                                self._frames(ident, key.fileobj)
                        elif kind == "console":
                            if self.consoles.get(ident) is key.fileobj:
                                self._console(ident, key.fileobj, mask)
                        elif (console := self.consoles.get(ident)) and key.fileobj in console.viewers:
                            self._viewer(ident, console, key.fileobj, mask)
                    except OSError as exc:
                        if exc.errno not in (errno.EAGAIN, errno.EINTR):
                            self._broken(kind, ident, key.fileobj)

    def _frames(self, key: PortKey, port: Port) -> None:
        for _ in range(BURST):
            try:
                frame = port.recv()
            except BlockingIOError:
                return
            except (ConnectionResetError, ConnectionRefusedError):  # UDP: nobody listened to an earlier frame of ours
                continue
            if len(frame) < 14:  # shorter than an Ethernet header
                return
            port.rx += 1
            if port.capture:
                port.capture.add(frame)
            peer = port.peer
            if peer is None:
                port.drops += 1
                continue
            if peer.capture:
                peer.capture.add(frame)
            peer.send(frame)

    def _console(self, vm: str, console: Console, mask: int) -> None:
        if mask & selectors.EVENT_WRITE and console.pending:
            sent = console.write(bytes(console.pending[:4096]))
            del console.pending[:sent]
            self._interest(console, ("console", vm), bool(console.pending))
        if not mask & selectors.EVENT_READ:
            return
        data = console.read()
        if not data:
            raise OSError(errno.EIO, "console closed")
        if console.telnet and not (data := console.untelnet(data)):
            return
        console.remember(data)
        for sock, buf in list(console.viewers.items()):
            buf += data
            if len(buf) > SESSION_BUFFER:
                self._drop_viewer(console, sock)
            else:
                self._flush_viewer(vm, console, sock)

    def _flush_viewer(self, vm: str, console: Console, sock: socket.socket) -> None:
        buf = console.viewers[sock]
        try:
            sent = sock.send(buf)
            del buf[:sent]
        except BlockingIOError:
            pass
        except OSError:
            self._drop_viewer(console, sock)
            return
        self._interest(sock, ("viewer", vm), bool(buf))

    def _viewer(self, vm: str, console: Console, sock: socket.socket, mask: int) -> None:
        if mask & selectors.EVENT_WRITE:
            self._flush_viewer(vm, console, sock)
            if sock not in console.viewers:
                return
        if mask & selectors.EVENT_READ:
            data = sock.recv(4096)
            if not data:
                self._drop_viewer(console, sock)
                return
            for byte in console.strip:
                data = data.replace(bytes([byte]), b"")
            if len(console.pending) < 65536:  # a VM that does not read its console gets no unbounded queue
                console.pending += data
            self._interest(console, ("console", vm), bool(console.pending))

    def _broken(self, kind: str, ident, obj) -> None:
        if kind == "console":
            self.remove_console(ident)
        elif kind == "port":
            self.remove_port(ident)
        elif console := self.consoles.get(ident):
            self._drop_viewer(console, obj)
