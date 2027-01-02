"""Machines of the user's own VirtualBox as nodes, the way GNS3 uses them: VirtualBox runs the machine and shows its
screen, NetGeo only plugs its network adapters into the topology.

An adapter with a cable in NetGeo is attached to VirtualBox's own "UDPTunnel" driver: one UDP datagram on the loopback
is one Ethernet frame (measured on VirtualBox 7.2.20). Adapters without a cable keep what the user configured, and
what NetGeo changed is written down first and put back when the machine is off. NetGeo never erases, resets to an
older state or powers off a machine by force: one that does not shut down when asked is saved by VirtualBox instead.

VirtualBox's side of the tunnel is always on the computer that runs VirtualBox. When the engine runs in WSL, the
frames travel over the standard streams of a small helper process there (``serve_wire``), so no port has to be opened
between Windows and WSL.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import selectors
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from engine.emulation.adaptor import EmulatedNodeHandle, EmulationStatus
from engine.emulation.vm_adaptor import Vm, VmAdaptor, VmError, VmSpec, vm_id
from engine.netstack.device import Device

logger = logging.getLogger(__name__)

MAX_ADAPTERS = 8
STOP_WAIT_S = 30.0
SERIAL_WAIT_S = 200.0  # a little longer than a start may take
_UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
# showvminfo's name for what an attachment is connected to -> the modifyvm option that sets it again
_TARGETS = {"bridged": ("bridgeadapter", "--bridgeadapter"), "hostonly": ("hostonlyadapter", "--hostonlyadapter"),
            "hostonlynetwork": ("hostonly-network", "--host-only-net"), "intnet": ("intnet", "--intnet"),
            "natnetwork": ("nat-network", "--nat-network")}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def program() -> str | None:
    """VBoxManage on this computer; in WSL the one of Windows, whose path the launcher gives."""
    if given := os.environ.get("NETGEO_VBOXMANAGE"):
        return given if os.path.isfile(given) else None
    if sys.platform == "win32":
        for root in (os.environ.get("VBOX_MSI_INSTALL_PATH"), os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                                                                            "Oracle", "VirtualBox")):
            if root and os.path.isfile(path := os.path.join(root, "VBoxManage.exe")):
                return path
    return shutil.which("VBoxManage")


def manage(*args: str, timeout: float = 90) -> str:  # 0.2 s as a rule; 30 s was too short on a busy computer
    """One VBoxManage command (an argv list, never a shell); its own words when it refuses."""
    exe = program()
    if not exe:
        raise VmError("VirtualBox is not installed on this computer", "VM_BINARY_MISSING")
    try:
        done = subprocess.run([exe, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False,
                              creationflags=_NO_WINDOW, cwd=os.path.dirname(exe))
    except subprocess.TimeoutExpired:
        raise VmError("VirtualBox did not answer in time", "VM_FAILED") from None
    except OSError as exc:
        raise VmError("VirtualBox's VBoxManage could not be started", "VM_BINARY_MISSING") from exc
    if done.returncode:
        text = done.stderr.decode("utf-8", "replace")
        why = re.search(r"error: (.+)", text)
        raise VmError(f"VirtualBox refused: {(why[1].strip() if why else 'no reason given')[:200]}", "VM_FAILED")
    return done.stdout.decode("utf-8", "replace")


def parse_list(text: str) -> dict[str, str]:
    """``list vms`` / ``list runningvms``: uuid -> name."""
    return {m[2]: m[1] for m in re.finditer(r'^"(.*)" \{([0-9a-f-]{36})\}\s*$', text, re.MULTILINE)}


def parse_info(text: str) -> dict[str, str]:
    """``showvminfo --machinereadable``."""
    return {m[1].lower(): m[2].strip('"') for m in re.finditer(r'^"?([^"=\r\n]+)"?=(.*?)\r?$', text, re.MULTILINE)}


def info(uuid: str) -> dict[str, str]:
    if not _UUID.fullmatch(uuid or ""):
        raise VmError("choose a VirtualBox machine first", "VM_NO_SETTINGS")
    return parse_info(manage("showvminfo", uuid, "--machinereadable"))


def adapters(facts: dict[str, str]) -> list[int]:
    """Numbers (1-8) of the adapters that are switched on in the machine's settings."""
    return [n for n in range(1, MAX_ADAPTERS + 1) if facts.get(f"nic{n}", "none").lower() != "none"]


def machines() -> list[dict]:
    out = []
    for uuid, name in parse_list(manage("list", "vms")).items():
        try:
            facts = info(uuid)
        except VmError:  # an entry whose files are gone
            continue
        out.append({"uuid": uuid, "name": name, "ram_mb": int(facts.get("memory") or 0), "cpus": int(facts.get("cpus") or 1),
                    "adapters": max(adapters(facts), default=0), "state": facts.get("vmstate", ""),
                    "os": facts.get("ostype", "")})
    return sorted(out, key=lambda m: m["name"].lower())


def original(facts: dict[str, str], n: int) -> list[str]:
    """The modifyvm arguments that put adapter ``n`` back as it is now."""
    kind = facts.get(f"nic{n}", "none").lower()
    back = [f"--nic{n}", kind]
    if kind in _TARGETS and (target := facts.get(f"{_TARGETS[kind][0]}{n}")):
        back += [f"{_TARGETS[kind][1]}{n}", target]
    return [*back, f"--cableconnected{n}", facts.get(f"cableconnected{n}", "on")]


# --- the tunnel -----------------------------------------------------------------------------------------------------------
def udp_pair() -> tuple[socket.socket, int, int]:
    """Our end of a tunnel on this computer: (socket, its port, the port VirtualBox will use)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        theirs = probe.getsockname()[1]
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(("127.0.0.1", 0))
    sock.connect(("127.0.0.1", theirs))  # frames from any other port are not taken
    sock.setblocking(False)
    with contextlib.suppress(OSError):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1 << 20)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    return sock, sock.getsockname()[1], theirs


def listener() -> socket.socket:
    """Where a machine's serial port connects to: one caller, from this computer only."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock


_HEAD = struct.Struct(">HI")  # channel, length; channel 0xffff carries JSON control messages
_CONTROL = 0xFFFF


def _read_exactly(stream, size: int) -> bytes:
    data = b""
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            raise EOFError
        data += chunk
    return data


def _read_message(stream) -> tuple[int, bytes]:
    channel, size = _HEAD.unpack(_read_exactly(stream, _HEAD.size))
    if size > 1 << 17:
        raise EOFError
    return channel, _read_exactly(stream, size)


def serve_wire(stdin, stdout) -> None:
    """The helper on the computer that runs VirtualBox: its UDP tunnels <-> frames on our standard streams. Ends with
    stdin. Hidden launcher mode ``vbox-wire``."""
    sel, lock = selectors.DefaultSelector(), threading.Lock()
    socks: dict[int, socket.socket] = {}
    lines: set[int] = set()  # channels that are a serial line (a stream), not frames
    wake_r, wake_w = socket.socketpair()
    sel.register(wake_r, selectors.EVENT_READ, None)

    def write(channel: int, data: bytes) -> None:
        with lock:
            stdout.write(_HEAD.pack(channel, len(data)) + data)
            stdout.flush()

    def pump() -> None:
        while True:
            for key, _ in sel.select():
                if key.data is None:
                    wake_r.recv(4096)
                    continue
                if isinstance(key.data, tuple):  # VirtualBox connects its serial port
                    sel.unregister(key.fileobj)
                    line, _ = key.fileobj.accept()
                    key.fileobj.close()
                    socks[key.data[0]] = line
                    sel.register(line, selectors.EVENT_READ, key.data[0])
                    continue
                try:
                    frame = key.fileobj.recv(65536)
                except OSError:  # nobody listens on VirtualBox's side yet
                    frame = None
                if key.data in lines and not frame:  # the machine is off
                    sel.unregister(key.fileobj)
                    key.fileobj.close()
                if frame is None or key.data in lines and not frame:
                    continue
                try:
                    write(key.data, frame)
                except (OSError, ValueError):
                    return

    threading.Thread(target=pump, daemon=True).start()
    try:
        while True:
            channel, data = _read_message(stdin)
            if channel == _CONTROL:
                request = json.loads(data)
                if "line" in request:
                    number, sock = int(request["line"]), listener()
                    lines.add(number)
                    sel.register(sock, selectors.EVENT_READ, (number,))
                    wake_w.send(b"x")
                    write(_CONTROL, json.dumps({"open": number, "port": sock.getsockname()[1]}).encode())
                    continue
                number = int(request["open"])
                sock, ours, theirs = udp_pair()
                socks[number] = sock
                sel.register(sock, selectors.EVENT_READ, number)
                wake_w.send(b"x")
                write(_CONTROL, json.dumps({"open": number, "ours": ours, "theirs": theirs}).encode())
            elif sock := socks.get(channel):
                with contextlib.suppress(OSError):
                    sock.sendall(data) if channel in lines else sock.send(data)
    except (EOFError, ValueError, KeyError):
        return


class RemoteWire:
    """Our end of ``serve_wire``, for an engine in WSL."""

    def __init__(self, argv: list[str]) -> None:
        self._proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      cwd=os.path.dirname(argv[0]))
        self._lock = threading.Lock()
        self._next = 0
        self._inner: dict[int, socket.socket] = {}
        self._answers: dict[int, dict] = {}
        self._answered = threading.Condition()
        threading.Thread(target=self._from_helper, daemon=True, name="vbox-wire").start()

    def alive(self) -> bool:
        return self._proc.poll() is None

    def _send(self, channel: int, data: bytes) -> None:
        with self._lock:
            self._proc.stdin.write(_HEAD.pack(channel, len(data)) + data)
            self._proc.stdin.flush()

    def _from_helper(self) -> None:
        try:
            while True:
                channel, data = _read_message(self._proc.stdout)
                if channel == _CONTROL:
                    answer = json.loads(data)
                    with self._answered:
                        self._answers[answer["open"]] = answer
                        self._answered.notify_all()
                elif sock := self._inner.get(channel):
                    with contextlib.suppress(OSError):  # the port is gone, or its queue is full: Ethernet drops
                        sock.sendall(data) if sock.type == socket.SOCK_STREAM else sock.send(data)
        except (EOFError, ValueError, KeyError, OSError):
            self.close()

    def _to_helper(self, channel: int, sock: socket.socket) -> None:
        with contextlib.suppress(OSError, ValueError):
            while frame := sock.recv(65536):
                self._send(channel, frame)

    def open(self) -> tuple[socket.socket, int, int]:
        ours, answer = self._ask("open", socket.SOCK_SEQPACKET)
        return ours, answer["ours"], answer["theirs"]

    def line(self) -> tuple[socket.socket, int]:
        """A serial line: (our end of it, the port on Windows a machine connects to)."""
        ours, answer = self._ask("line", socket.SOCK_STREAM)
        return ours, answer["port"]

    def _ask(self, what: str, kind: int) -> tuple[socket.socket, dict]:
        with self._lock:
            channel = self._next
            self._next += 1
        ours, inner = socket.socketpair(socket.AF_UNIX, kind)
        self._inner[channel] = inner
        try:
            self._send(_CONTROL, json.dumps({what: channel}).encode())
        except OSError:
            raise VmError("the connection to VirtualBox on Windows ended", "VM_FAILED") from None
        with self._answered:
            if not self._answered.wait_for(lambda: channel in self._answers, 20):
                raise VmError("the connection to VirtualBox on Windows could not be made", "VM_FAILED")
            answer = self._answers.pop(channel)
        ours.setblocking(False)
        threading.Thread(target=self._to_helper, args=(channel, inner), daemon=True).start()
        return ours, answer

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._proc.stdin.close()
        self._proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._proc.wait(5)


class _Machine:
    """Stands where other engines keep their process: VirtualBox's process is not ours."""

    def __init__(self, uuid: str) -> None:
        self.uuid, self.pid = uuid, int(time.time())  # ``pid`` only tells one run of the machine from the next
        self._checked, self._on = 0.0, True

    def poll(self) -> int | None:
        if self._on and time.monotonic() - self._checked > 2:
            with contextlib.suppress(VmError):  # no answer is not "off"
                self._on = self.uuid in parse_list(manage("list", "runningvms"))
            self._checked = time.monotonic()
        return None if self._on else 0


class VirtualBoxAdaptor(VmAdaptor):
    name = "virtualbox"
    binary = "VBoxManage"

    def __init__(self, *args, **kw) -> None:
        super().__init__(*args, **kw)
        self._wire: RemoteWire | None = None
        self._ports: dict[tuple[str, int], tuple[int, int]] = {}  # (node, nic) -> (our UDP port, VirtualBox's)
        self._plugged: dict[tuple[str, int], bool] = {}  # adapters in our tunnel -> cable in
        self.refused: dict[tuple[str, int], str] = {}  # adapters that could not be plugged, and why
        self.saved: set[str] = set()  # devices whose machine did not shut down and was saved instead
        self._starting: set[str] = set()
        self._lock = threading.RLock()

    # --- what we changed, and putting it back ------------------------------------------------------------------------
    def _record_path(self, uuid: str) -> Path:
        return self.data_root / "virtualbox" / f"{uuid}.json"

    def _remember(self, uuid: str, facts: dict[str, str], nics: list[int], more: dict[str, list[str]] | None = None) -> None:
        path = self._record_path(uuid)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        saved = json.loads(path.read_text()) if path.is_file() else {}
        now = {str(n): original(facts, n) for n in nics} | (more or {})
        fresh = {k: v for k, v in now.items() if k not in saved}  # the first record is the user's own
        if fresh:
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({**saved, **fresh}))
            tmp.replace(path)

    def restore(self, uuid: str) -> bool:
        """Give the adapters back. Only a machine that is off takes it; otherwise the record waits."""
        path = self._record_path(uuid)
        try:
            saved = json.loads(path.read_text())
            if info(uuid).get("vmstate") not in ("poweroff", "aborted"):
                return False
            for args in saved.values():
                manage("modifyvm", uuid, *args)
        except FileNotFoundError:
            return True
        except (VmError, OSError, ValueError) as exc:
            logger.warning("virtualbox adapters not restored: %s", exc)
            return False
        path.unlink(missing_ok=True)
        return True

    def restore_all(self) -> None:
        """After a crash, or for a machine that was saved instead of shut down."""
        busy = {vm.spec.image.path for vm in self.vms.values()}
        for path in (self.data_root / "virtualbox").glob("*.json"):
            if _UUID.fullmatch(path.stem) and path.stem not in busy:
                self.restore(path.stem)

    # --- lifecycle -----------------------------------------------------------------------------------------------------
    def port_count(self, spec: VmSpec) -> int:
        return min(spec.nics, MAX_ADAPTERS)

    def _remote(self) -> RemoteWire | None:
        helper = os.environ.get("NETGEO_WINDOWS_HELPER")
        if helper and (self._wire is None or not self._wire.alive()):
            self._wire = RemoteWire(json.loads(helper))
        return self._wire if helper else None

    def _open(self) -> tuple[socket.socket, int, int]:
        wire = self._remote()
        return wire.open() if wire else udp_pair()

    def _connect_serial(self, node_id: str, uuid: str) -> None:
        """Lend the machine's first serial port, when the user has none there, to NetGeo's console. VirtualBox calls us, so no port is open to others."""
        if wire := self._remote():
            end, port = wire.line()
            self.relay.add_console(node_id, end)
        else:
            waiting = listener()
            port = waiting.getsockname()[1]
            waiting.settimeout(SERIAL_WAIT_S)

            def accept() -> None:
                with waiting, contextlib.suppress(OSError):
                    line, _ = waiting.accept()
                    self.relay.add_console(node_id, line) if node_id in self.vms or node_id in self._starting else line.close()
            threading.Thread(target=accept, daemon=True, name="vbox-serial").start()
        manage("modifyvm", uuid, "--uart1", "0x3F8", "4")
        manage("modifyvm", uuid, "--uart-mode1", "tcpclient", f"127.0.0.1:{port}")

    async def spawn(self, device: Device) -> EmulatedNodeHandle:
        spec = self._specs[device.node_id]
        await asyncio.to_thread(self._start, device.node_id, spec)
        return EmulatedNodeHandle(node_id=device.node_id, container_id=vm_id(device.node_id), status=EmulationStatus.RUNNING,
                                  meta={"kind": spec.kind})

    def _tunnel(self, nic: int, key: tuple[str, int]) -> list[str]:
        ours, theirs = self._ports[key]
        n = nic + 1
        return [f"--nic{n}", "generic", f"--nicgenericdrv{n}", "UDPTunnel", f"--nicproperty{n}", "dest=127.0.0.1",
                f"--nicproperty{n}", f"sport={theirs}", f"--nicproperty{n}", f"dport={ours}", f"--cableconnected{n}", "on"]

    def _start(self, node_id: str, spec: VmSpec) -> None:
        uuid = spec.image.path
        if any(vm.spec.image.path == uuid for vm in self.vms.values()):
            raise VmError("this VirtualBox machine is already another device of an open project", "VM_RUNNING")
        facts = info(uuid)
        state = facts.get("vmstate", "")
        if state in ("poweroff", "aborted") and not self.restore(uuid):
            raise VmError("the adapters of this machine could not be read; open it in VirtualBox once", "VM_FAILED")
        self._forget(node_id)
        for nic in range(self.port_count(spec)):
            sock, ours, theirs = self._open()
            self.relay.add_socket((node_id, nic), sock)
            self._ports[node_id, nic] = (ours, theirs)
        self._starting.add(node_id)
        try:
            if state in ("poweroff", "aborted"):  # settings can change only now; later cables are plugged by ``carrier``
                wired = [n for n in spec.wired if n < self.port_count(spec)]
                facts = info(uuid)
                lend = facts.get("uart1", "off") == "off"
                self._remember(uuid, facts, [n + 1 for n in wired], {"uart1": ["--uart1", "off"]} if lend else None)
                if lend:
                    self._connect_serial(node_id, uuid)
                for nic in wired:
                    manage("modifyvm", uuid, *self._tunnel(nic, (node_id, nic)))
                    self._plugged[node_id, nic] = True
            if state == "paused":
                manage("controlvm", uuid, "resume")
            elif state != "running":
                manage("startvm", uuid, "--type", "gui", timeout=180)
        except BaseException:
            self._starting.discard(node_id)
            self._forget(node_id)
            self.restore(uuid)
            raise
        self.vms[node_id] = Vm(node_id, spec, _Machine(uuid), self.run_dir(node_id), self.port_count(spec), [])
        self._starting.discard(node_id)
        logger.info("virtualbox machine started vm=%s", vm_id(node_id))

    def _forget(self, node_id: str) -> None:
        self.vms.pop(node_id, None)
        self.relay.remove_console(node_id)
        for key in [k for k in self.relay.ports if k[0] == node_id]:
            self.relay.remove_port(key)
        for table in (self._ports, self._plugged, self.refused):
            for key in [k for k in table if k[0] == node_id]:
                del table[key]

    async def stop(self, node_id: str) -> None:
        if node_id in self.vms:
            await asyncio.to_thread(self._kill, node_id)

    def _kill(self, node_id: str) -> None:
        """Press the machine's power button and wait; one that stays on is saved, never cut off."""
        vm = self.vms.get(node_id)
        if vm is None:
            return
        uuid = vm.spec.image.path

        def on() -> bool:
            return uuid in parse_list(manage("list", "runningvms"))

        with contextlib.suppress(VmError):
            if on():
                manage("controlvm", uuid, "acpipowerbutton")
                deadline = time.monotonic() + STOP_WAIT_S
                while time.monotonic() < deadline and on():
                    time.sleep(1)
                if on():
                    manage("controlvm", uuid, "savestate", timeout=180)
                    self.saved.add(node_id)
        self._forget(node_id)
        for _ in range(10):  # VirtualBox lets go of the settings a moment after the machine is off
            if self.restore(uuid):
                break
            if _state(uuid) == "saved":
                break
            time.sleep(0.5)
        if not self.vms and self._wire:
            self._wire.close()
            self._wire = None

    def detach(self, node_id: str) -> None:
        """Let go of a machine without stopping it."""
        uuid = self.vms[node_id].spec.image.path if node_id in self.vms else None
        self._forget(node_id)
        if uuid:
            self.restore(uuid)  # does nothing while it runs
        if self._wire:
            self._wire.close()
            self._wire = None

    def ended(self, node_id: str) -> bool:
        """The user shut the machine down in its own window: tidy up like a stop."""
        if node_id not in self.vms or self.running(node_id):
            return False
        self._kill(node_id)
        return True

    async def reload(self, node_id: str) -> None:
        if not self.running(node_id):
            raise VmError("the VM is not running", "VM_STOPPED")
        await asyncio.to_thread(manage, "controlvm", self.vms[node_id].spec.image.path, "reset")

    def carrier(self, node_id: str, nic: int, up: bool) -> None:
        """Plug a cable drawn while the machine runs; adapters without one stay as the user set them."""
        with self._lock:
            key, vm = (node_id, nic), self.vms.get(node_id)
            if vm is None or self._plugged.get(key, None if up else False) == up:
                return
            uuid, n = vm.spec.image.path, nic + 1
            try:
                if key not in self._plugged:
                    facts = info(uuid)
                    if n not in adapters(facts):
                        raise VmError(f"adapter {n} is switched off in VirtualBox; stop the machine and start it again", "VM_FAILED")
                    self._remember(uuid, facts, [n])
                    ours, theirs = self._ports[key]
                    manage("controlvm", uuid, f"nic{n}", "null")
                    for prop in ("dest=127.0.0.1", f"sport={theirs}", f"dport={ours}"):
                        manage("controlvm", uuid, f"nicproperty{n}", prop)
                    manage("controlvm", uuid, f"nic{n}", "generic", "UDPTunnel")
                manage("controlvm", uuid, f"setlinkstate{n}", "on" if up else "off")
                self._plugged[key] = up
                self.refused.pop(key, None)
            except VmError as exc:
                self.refused[key] = str(exc)

    def failure(self, vm: Vm) -> VmError:
        return VmError("the machine was shut down in VirtualBox", "VM_STOPPED")

    def erase_disk(self, node_id: str) -> None:
        raise VmError("NetGeo does not touch the disks of VirtualBox machines", "VM_UNSUPPORTED")

    def open_serial(self, node_id: str):
        if self.running(node_id) and node_id not in self.relay.consoles:
            raise VmError("This machine has no serial line to NetGeo: its first serial port is in use, or it was already on when NetGeo "
                          "took it over. Use its VirtualBox window, or shut it down and start it here.", "VM_UNSUPPORTED")
        return super().open_serial(node_id)


def _state(uuid: str) -> str:
    with contextlib.suppress(VmError):
        return info(uuid).get("vmstate", "")
    return ""


__all__ = ["RemoteWire", "VirtualBoxAdaptor", "adapters", "info", "machines", "manage", "program", "serve_wire"]
