"""Emulation adaptors that run a user's own NOS image: QEMU/KVM and Dynamips.

Process model: one unprivileged child per node, in its own process group, started from an argv list. When
bubblewrap works it runs with no network, no home directory and only its image (read-only), its disk folder and
its runtime folder visible. QEMU is also confined by its own seccomp sandbox. All sockets are unix sockets in a
0700 runtime directory. The user's image is never opened for writing: QEMU writes a qcow2 overlay, Dynamips its
NVRAM files, both in the node's disk folder, which survives stops and app restarts.
"""
from __future__ import annotations

import asyncio
import contextlib
import functools
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from engine.emulation.adaptor import (
    EmulatedNodeHandle,
    EmulationAdaptor,
    EmulationStatus,
)
from engine.emulation.vm_images import ImageFacts, run_tool, still_same
from engine.emulation.vm_kinds import VM_KINDS, dynamips_layout
from engine.emulation.vm_relay import PCAP_HEADER, Capture, PortKey, Relay
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device

logger = logging.getLogger(__name__)

DISK_NAME = "disk.qcow2"
CONSOLE_WAIT_S = 5.0
SANDBOX = "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny"


class VmError(RuntimeError):
    """A VM operation failed; ``code`` names the reason and the text is safe to show (no paths)."""

    def __init__(self, message: str, code: str = "VM_FAILED") -> None:
        super().__init__(message)
        self.code = code


@dataclass(slots=True)
class VmSpec:
    """What an adaptor needs to run one node."""

    kind: str
    image: ImageFacts
    ram_mb: int
    vcpus: int = 1
    nic_model: str = "virtio-net-pci"
    nics: int = 4
    disk_bus: str = "virtio"
    chassis: str | None = None
    slots: list[str | None] = field(default_factory=list)
    wics: list[str] = field(default_factory=list)
    idle_pc: str | None = None
    owner: str = ""
    max_file_bytes: int = 0  # largest file the VM may write (0 = no limit)


@dataclass(slots=True)
class Vm:
    node_id: str
    spec: VmSpec
    proc: subprocess.Popen
    run_dir: Path
    ports: int
    argv: list[str]
    started: float = field(default_factory=time.monotonic)


def vm_id(node_id: str) -> str:
    """Short, filesystem-safe id (unix socket paths are limited to 108 bytes)."""
    return hashlib.sha256(node_id.encode()).hexdigest()[:12]


def node_mac(node_id: str, nic: int) -> str:
    d = hashlib.sha256(f"{node_id}/{nic}".encode()).digest()
    return ":".join(f"{b:02x}" for b in (0x52, 0x54, 0x00, *d[:3]))


def start_ticks(pid: int) -> str | None:
    """Kernel start time of ``pid``; with the pid it names one process for good (pids are reused)."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def connect_socket(path: Path) -> socket.socket:
    """Connect to a VM's own socket; never through a link it may have planted."""
    if not stat.S_ISSOCK(path.lstat().st_mode):
        raise OSError("not a socket")
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(3)
        sock.connect(str(path))
    except OSError:
        sock.close()
        raise
    return sock


def _bwrap_works(path: str) -> bool:
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        return subprocess.run([path, "--unshare-all", "--die-with-parent", "--ro-bind", "/", "/", "true"],
                              capture_output=True, timeout=10, check=False).returncode == 0
    return False


@functools.lru_cache(maxsize=4)
def bwrap_path(path: str | None = None) -> str | None:
    path = path or shutil.which("bwrap")
    return path if path and _bwrap_works(path) else None


def bwrap_argv(bwrap: str, argv: list[str], ro: list[str], rw: list[str], chdir: str, kvm: bool = False) -> list[str]:
    """``argv`` in a sandbox: no network, no home, system folders and ``ro`` read-only, only ``rw`` writable."""
    out = [bwrap, "--unshare-all", "--die-with-parent", "--cap-drop", "ALL", "--clearenv", "--setenv", "PATH",
           "/usr/bin:/bin:/usr/sbin:/sbin", "--setenv", "TERM", "xterm",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    if kvm:
        out += ["--dev-bind", "/dev/kvm", "/dev/kvm"]
    for path in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/etc/ld.so.cache", "/etc/alternatives", "/etc/qemu"):
        out += ["--ro-bind-try", path, path]
    program = os.path.realpath(argv[0])
    if not program.startswith("/usr/"):
        ro = [program, *([argv[0]] if argv[0] != program else []), *ro]
    for path in ro:
        out += ["--ro-bind", path, path]
    for path in rw:
        out += ["--bind", path, path]
    return [*out, "--chdir", chdir, "--", *argv]


def available_mb() -> int | None:
    with contextlib.suppress(OSError, ValueError, StopIteration), open("/proc/meminfo") as fh:
            return int(next(line for line in fh if line.startswith("MemAvailable:")).split()[1]) // 1024
    return None


def _plain(text: str) -> str:
    """Process output made safe to show: no directories, no control characters, bounded."""
    text = re.sub(r"(?:/[^\s/'\":,]+)+/", "", text)
    return re.sub(r"[^\x20-\x7e]+", " ", text).strip()[-300:]


class VmAdaptor(EmulationAdaptor):
    """Shared lifecycle; a subclass says which binary runs and how the console is reached."""

    binary = ""

    def __init__(self, run_root: Path, data_root: Path, relay: Relay, binary: str | None = None,
                 bwrap: str | None = None) -> None:
        self.run_root, self.data_root, self.relay = run_root, data_root, relay
        self.program = binary or shutil.which(self.binary)
        self.bwrap = bwrap
        self.vms: dict[str, Vm] = {}
        self._specs: dict[str, VmSpec] = {}

    # --- paths ---------------------------------------------------------------------------------
    def data_dir(self, node_id: str) -> Path:
        return self.data_root / vm_id(node_id)

    def run_dir(self, node_id: str) -> Path:
        return self.run_root / vm_id(node_id)

    # What NetGeo itself reads later lives beside those folders, where the VM process cannot write or plant a link.
    def _meta(self, node_id: str) -> Path:
        return self.data_root / f"{vm_id(node_id)}.json"

    def _record(self, node_id: str, what: str) -> Path:
        return self.run_root / f"{vm_id(node_id)}.{what}"

    @staticmethod
    def _private(path: Path) -> Path:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = path.lstat()
        if path.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o077:
            raise VmError("the folder for VM files is not private to this user", "VM_INSECURE_DIR")
        return path

    # --- subclass hooks --------------------------------------------------------------------------
    def port_count(self, spec: VmSpec) -> int:
        raise NotImplementedError

    def build_argv(self, node_id: str, spec: VmSpec, run: Path, data: Path) -> list[str]:
        raise NotImplementedError

    def prepare_disk(self, node_id: str, spec: VmSpec, data: Path) -> None:
        """Create whatever the node keeps between runs."""

    def _open_console(self, vm: Vm, extra) -> int:
        raise NotImplementedError

    def _stdio(self) -> tuple[int | None, object]:
        return None, None

    # --- lifecycle -------------------------------------------------------------------------------
    def prepare(self, node_id: str, spec: VmSpec) -> None:
        self._specs[node_id] = spec

    def running(self, node_id: str) -> bool:
        vm = self.vms.get(node_id)
        return bool(vm and vm.proc.poll() is None)

    async def spawn(self, device: Device) -> EmulatedNodeHandle:
        node_id = device.node_id
        spec = self._specs.get(node_id)
        if spec is None:
            raise VmError("the VM has no settings yet", "VM_NO_SETTINGS")
        if self.running(node_id):
            raise VmError("the VM is already running", "VM_RUNNING")
        if not self.program:
            raise VmError(f"{self.binary} is not installed on this computer", "VM_BINARY_MISSING")
        if not still_same(spec.image.path, spec.image.identity):
            raise VmError("the image file was moved or changed after it was added; add it again", "VM_IMAGE_CHANGED")
        self._forget(node_id)
        self._private(self.data_root)
        data = self._private(self.data_dir(node_id))
        await asyncio.to_thread(self._check_meta_and_disk, node_id, spec, data)
        self._private(self.run_root)
        run = self.run_dir(node_id)
        shutil.rmtree(run, ignore_errors=True)
        self._private(run)
        argv = self.build_argv(node_id, spec, run, data)
        ports = self.port_count(spec)
        for nic in range(ports):
            self.relay.add_port((node_id, nic), str(run / f"n{nic}.r"), str(run / f"n{nic}.v"))
        try:
            vm = self._launch(node_id, spec, run, data, argv, ports)
            await self._wait_console(vm)
        except BaseException:
            self._kill(node_id)
            raise
        return EmulatedNodeHandle(node_id=node_id, container_id=vm_id(node_id), status=EmulationStatus.RUNNING,
                                  meta={"kind": spec.kind})

    def _check_meta_and_disk(self, node_id: str, spec: VmSpec, data: Path) -> None:
        meta = self._meta(node_id)
        if self.name == "qemu" and meta.exists():  # an overlay is worthless on another base; NVRAM is not
            with contextlib.suppress(ValueError, OSError):
                old = json.loads(meta.read_text()).get("image")
                if old and old != spec.image.identity:
                    raise VmError("this device has a saved disk made from another image (or the image file changed); "
                                  "erase the saved disk first", "VM_DISK_MISMATCH")
        self.prepare_disk(node_id, spec, data)
        self._write(meta, {"image": spec.image.identity, "node": node_id, "owner": spec.owner})

    @staticmethod
    def _write(path: Path, data: dict) -> None:
        fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh)

    def _wrap(self, argv: list[str], spec: VmSpec, run: Path, data: Path) -> list[str]:
        if not self.bwrap:
            return argv
        return bwrap_argv(self.bwrap, argv, [spec.image.path], [str(run), str(data)], str(data),
                          kvm=self.binary.startswith("qemu"))

    def _launch(self, node_id: str, spec: VmSpec, run: Path, data: Path, argv: list[str], ports: int) -> Vm:
        stdio, extra = self._stdio()
        full = self._wrap(argv, spec, run, data)
        prlimit = shutil.which("prlimit")
        if prlimit:
            limit = [f"--fsize={spec.max_file_bytes}"] if spec.max_file_bytes else []
            full = [prlimit, "--core=0", *limit, "--", *full]
        err = os.open(self._record(node_id, "err"), os.O_CREAT | os.O_RDWR | os.O_TRUNC | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            # restore_signals=False keeps SIGXFSZ ignored, so the disk limit is a write error, not a crash.
            proc = subprocess.Popen(full, stdin=stdio if stdio is not None else subprocess.DEVNULL,
                                    stdout=stdio if stdio is not None else err, stderr=err if stdio is None else stdio,
                                    cwd=data, env={"PATH": "/usr/bin:/bin", "TERM": "xterm", "LANG": "C"},
                                    start_new_session=True, close_fds=True, restore_signals=False)
        except OSError as exc:
            raise VmError(f"{self.binary} could not be started", "VM_BINARY_MISSING") from exc
        finally:
            os.close(err)
            if stdio is not None:
                os.close(stdio)
        vm = self.vms[node_id] = Vm(node_id, spec, proc, run, ports, argv)
        self._write(self._record(node_id, "pid"), {"pid": proc.pid, "start": start_ticks(proc.pid)})
        if extra is not None:
            self.relay.add_console(node_id, extra, strip=b"\x1d")
        logger.info("vm started kind=%s vm=%s", spec.kind, vm_id(node_id))
        return vm

    async def _wait_console(self, vm: Vm) -> None:
        raise NotImplementedError

    def failure(self, vm: Vm) -> VmError:
        """Why a VM process ended, in plain words."""
        tail = ""
        with contextlib.suppress(OSError):
            tail = self._record(vm.node_id, "err").read_bytes()[-4000:].decode(errors="replace")
        tail += self.relay.console_text(vm.node_id)[-2000:].decode(errors="replace") if self.name == "dynamips" else ""
        low = tail.lower()
        if "/dev/kvm" in low or "kvm" in low and ("permission denied" in low or "no such file" in low):
            return VmError("KVM cannot be used: this user has no permission for /dev/kvm, or virtualisation is off "
                           "in the BIOS", "VM_KVM")
        if "cannot allocate memory" in low or "cannot set up guest memory" in low:
            return VmError("not enough free memory to start this VM", "VM_NO_RAM")
        return VmError(f"the VM stopped right after starting: {_plain(tail) or 'no message'}", "VM_FAILED")

    async def stop(self, node_id: str) -> None:
        """Ask the guest to shut down, then make sure the process is gone."""
        vm = self.vms.get(node_id)
        if vm is None:
            return
        await self._graceful(vm)
        await asyncio.to_thread(self._kill, node_id)

    async def _graceful(self, vm: Vm) -> None:
        """Nothing by default: killing is safe for this engine."""

    def _kill(self, node_id: str) -> None:
        vm = self.vms.pop(node_id, None)
        if vm is not None:
            for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 5.0)):
                with contextlib.suppress(ProcessLookupError, PermissionError):
                    os.killpg(vm.proc.pid, sig)
                with contextlib.suppress(subprocess.TimeoutExpired):
                    vm.proc.wait(wait)
                    break
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(vm.proc.pid, signal.SIGKILL)  # children that outlived the leader
        self._forget(node_id)

    def _forget(self, node_id: str) -> None:
        self.vms.pop(node_id, None)
        self.relay.remove_console(node_id)
        for key in [k for k in self.relay.ports if k[0] == node_id]:
            self.relay.remove_port(key)
        shutil.rmtree(self.run_dir(node_id), ignore_errors=True)
        for what in ("pid", "err"):
            self._record(node_id, what).unlink(missing_ok=True)

    async def destroy(self, node_id: str) -> None:
        """Stop the VM. Its saved disk stays (deleting a device can be undone); see :meth:`erase_disk`."""
        await self.stop(node_id)

    def erase_disk(self, node_id: str) -> None:
        if self.running(node_id):
            raise VmError("stop the VM before erasing its disk", "VM_RUNNING")
        shutil.rmtree(self.data_dir(node_id), ignore_errors=True)
        self._meta(node_id).unlink(missing_ok=True)

    async def reload(self, node_id: str) -> None:
        if not self.running(node_id):
            raise VmError("the VM is not running", "VM_STOPPED")
        await self.stop(node_id)
        await self.spawn(Device(name=node_id, node_id=node_id, nos="vm", mode="emul"))

    async def status(self, node_id: str) -> EmulationStatus:
        vm = self.vms.get(node_id)
        if vm is None:
            return EmulationStatus.ABSENT
        return EmulationStatus.RUNNING if vm.proc.poll() is None else EmulationStatus.STOPPED

    # --- links -----------------------------------------------------------------------------------
    async def wire_link(self, link: LinkModel, a: InterfaceModel, b: InterfaceModel) -> None:
        raise NotImplementedError("VM links are set as one table: see Relay.set_links")

    async def destroy_link(self, link_id: str) -> None:
        return None

    def carrier(self, node_id: str, nic: int, up: bool) -> None:
        """Tell the guest its cable is in or out, where the engine can."""

    # --- capture (same calls as PodmanAdaptor) -----------------------------------------------------
    def capture_pcap(self, node_id: str, interface: str, path: str, duration: int) -> bytes:
        key: PortKey = (node_id, int(interface))
        port = self.relay.ports.get(key)
        if port is None:
            raise RuntimeError("the VM is not running")
        port.capture = cap = Capture()
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline and port.capture is cap and self.running(node_id):
            time.sleep(0.1)
        if port.capture is cap:
            port.capture = None
        return bytes(cap.data)

    def stop_capture(self, node_id: str, path: str) -> None:
        for key, port in list(self.relay.ports.items()):
            if key[0] == node_id:
                port.capture = None

    # --- console ---------------------------------------------------------------------------------
    async def attach_console(self, node_id: str):
        sock, past = self.relay.open_viewer(node_id)
        sock.setblocking(False)

        async def chunks():
            loop = asyncio.get_running_loop()
            try:
                yield past
                while data := await loop.sock_recv(sock, 65536):
                    yield data
            finally:
                sock.close()
        return chunks()

    def open_serial(self, node_id: str) -> SerialExec:
        if not self.running(node_id):
            raise VmError("the VM is stopped; start it first", "VM_STOPPED")
        sock, past = self.relay.open_viewer(node_id)
        return SerialExec(sock, past, self.vms[node_id].proc)

    async def push_config(self, node_id: str, config: str, fmt: str = "cli") -> None:
        raise VmError("configuration is not pushed into VMs; use the console", "VM_UNSUPPORTED")

    async def ping(self, node_id: str, dest_ip: str, count: int = 4) -> dict:
        raise VmError("ping from a VM with its own console", "VM_UNSUPPORTED")


class SerialExec:
    """What PtySession needs (see pty_exec.PtyExec), for a serial line: there is no window size to set."""

    def __init__(self, sock: socket.socket, pending: bytes, proc: subprocess.Popen) -> None:
        self.sock, self.pending, self._proc = sock, pending, proc

    def resize(self, cols: int, rows: int) -> None:
        return None

    def exit_code(self) -> int | None:
        with contextlib.suppress(subprocess.TimeoutExpired):
            return self._proc.wait(1)  # the console closes a moment before the process ends
        return None


# --- QEMU -----------------------------------------------------------------------------------------
class QemuAdaptor(VmAdaptor):
    name = "qemu"
    binary = "qemu-system-x86_64"

    def __init__(self, *args, qemu_img: str | None = None, kvm: str = "/dev/kvm", **kw) -> None:
        super().__init__(*args, **kw)
        self.qemu_img = qemu_img or shutil.which("qemu-img")
        self.kvm = kvm

    def port_count(self, spec: VmSpec) -> int:
        return spec.nics

    def prepare_disk(self, node_id: str, spec: VmSpec, data: Path) -> None:
        if self.kvm and not os.path.exists(self.kvm):
            raise VmError("KVM is not available: virtualisation is off in the BIOS, or this computer has none", "VM_KVM")
        if self.kvm and not os.access(self.kvm, os.R_OK | os.W_OK):
            raise VmError("this user may not use KVM; add the user to the 'kvm' group and log in again", "VM_KVM")
        disk = data / DISK_NAME
        if disk.exists():
            return
        if not self.qemu_img:
            raise VmError("qemu-img is not installed on this computer", "VM_BINARY_MISSING")
        # Our own file, created from a checked image with both formats stated: nothing is probed later.
        argv = [self.qemu_img, "create", "-q", "-f", "qcow2", "-b", spec.image.path, "-F", spec.image.fmt, str(disk)]
        if self.bwrap:
            argv = bwrap_argv(self.bwrap, argv, [spec.image.path], [str(data)], str(data))
        try:
            run_tool(argv)
        except RuntimeError as exc:
            disk.unlink(missing_ok=True)
            raise VmError("the disk for this VM could not be created", "VM_DISK") from exc
        disk.chmod(0o600)

    def build_argv(self, node_id: str, spec: VmSpec, run: Path, data: Path) -> list[str]:
        kind = VM_KINDS[spec.kind]
        blockdev = {
            "driver": "qcow2", "node-name": "disk0", "discard": "unmap",
            "file": {"driver": "file", "filename": str(data / DISK_NAME)},
            "backing": {"driver": spec.image.fmt, "read-only": True,
                        "file": {"driver": "file", "filename": spec.image.path, "read-only": True}},
        }
        argv = [
            self.program, "-name", f"netgeo-{vm_id(node_id)}", "-nodefaults", "-no-user-config",
            "-machine", "pc,accel=kvm" if self.kvm else "pc,accel=tcg", "-cpu", "host" if self.kvm else "max",
            "-m", f"{spec.ram_mb}M", "-smp", str(spec.vcpus),
            "-sandbox", SANDBOX, "-display", "none", "-vga", "std", "-msg", "timestamp=off",
            "-rtc", "base=utc", "-boot", "order=c",
            "-chardev", f"socket,id=con0,path={run}/con,server=on,wait=off", "-serial", "chardev:con0",
            "-chardev", f"socket,id=qmp0,path={run}/qmp,server=on,wait=off", "-mon", "chardev=qmp0,mode=control",
            "-blockdev", json.dumps(blockdev),
        ]
        if kind.nested is False and self.kvm:  # hide hardware virtualisation from guests that do not need it
            argv[argv.index("host")] = "host,vmx=off,svm=off"
        bus = {"virtio": ["-device", "virtio-blk-pci,drive=disk0,bootindex=1"],
               "ide": ["-device", "ide-hd,drive=disk0,bus=ide.0,bootindex=1"],
               "sata": ["-device", "ich9-ahci,id=ahci0", "-device", "ide-hd,drive=disk0,bus=ahci0.0,bootindex=1"]}
        argv += bus[spec.disk_bus]
        for nic in range(spec.nics):
            ends = f"local.type=unix,local.path={run}/n{nic}.v,remote.type=unix,remote.path={run}/n{nic}.r"
            argv += ["-netdev", f"dgram,id=n{nic},{ends}", "-device", f"{spec.nic_model},netdev=n{nic},id=nic{nic},mac={node_mac(node_id, nic)},romfile="]
        return argv

    async def _wait_console(self, vm: Vm) -> None:
        deadline = time.monotonic() + CONSOLE_WAIT_S
        while time.monotonic() < deadline:
            if vm.proc.poll() is not None:
                raise self.failure(vm)
            try:
                sock = connect_socket(vm.run_dir / "con")
            except OSError:
                await asyncio.sleep(0.05)
                continue
            self.relay.add_console(vm.node_id, sock.detach())
            return
        raise VmError("the VM did not open its console", "VM_FAILED")

    def qmp(self, vm: Vm, command: str, **arguments) -> dict:
        """One QMP command. Never user text: ``command`` and arguments come from this module."""
        with contextlib.closing(connect_socket(vm.run_dir / "qmp")) as sock:
            sock.settimeout(3)
            with sock.makefile("rw", encoding="utf-8") as fh:
                fh.readline()  # greeting
                for body in ({"execute": "qmp_capabilities"}, {"execute": command, "arguments": arguments}):
                    fh.write(json.dumps(body) + "\n")
                    fh.flush()
                    while True:
                        line = fh.readline()
                        if not line:
                            raise OSError("QMP closed")
                        answer = json.loads(line)
                        if "return" in answer or "error" in answer:
                            break
                return answer

    async def _graceful(self, vm: Vm, grace: float = 10.0) -> None:
        with contextlib.suppress(OSError, ValueError):
            await asyncio.to_thread(self.qmp, vm, "system_powerdown")
            deadline = time.monotonic() + grace
            while time.monotonic() < deadline:
                if vm.proc.poll() is not None:
                    return
                await asyncio.sleep(0.2)
        with contextlib.suppress(OSError, ValueError):  # a guest without ACPI: quit flushes the disk
            await asyncio.to_thread(self.qmp, vm, "quit")
            with contextlib.suppress(subprocess.TimeoutExpired):
                await asyncio.to_thread(vm.proc.wait, 5)

    async def reload(self, node_id: str) -> None:
        vm = self.vms.get(node_id)
        if vm is None or vm.proc.poll() is not None:
            raise VmError("the VM is not running", "VM_STOPPED")
        await asyncio.to_thread(self.qmp, vm, "system_reset")

    def carrier(self, node_id: str, nic: int, up: bool) -> None:
        vm = self.vms.get(node_id)
        if vm is not None and vm.proc.poll() is None:
            with contextlib.suppress(OSError, ValueError):
                self.qmp(vm, "set_link", name=f"nic{nic}", up=up)


# --- Dynamips -------------------------------------------------------------------------------------
_IDLE_LINE = re.compile(rb"(0x[0-9a-f]{8,16})\s*\(count=(\d+)\)")


class DynamipsAdaptor(VmAdaptor):
    """UNTESTED with a real router image (none may be used in development): only with a stand-in program."""

    name = "dynamips"
    binary = "dynamips"

    def port_count(self, spec: VmSpec) -> int:
        return len(dynamips_layout(spec.kind, spec.chassis, spec.slots, spec.wics)[3])

    def prepare_disk(self, node_id: str, spec: VmSpec, data: Path) -> None:
        if not self.bwrap:  # an old emulator with a JIT and no sandbox of its own
            raise VmError("Dynamips needs bubblewrap (bwrap) to isolate the image; install it first", "VM_SANDBOX_MISSING")

    def build_argv(self, node_id: str, spec: VmSpec, run: Path, data: Path) -> list[str]:
        from engine.emulation.vm_kinds import PLATFORMS

        plat = PLATFORMS[spec.kind]
        chassis, modules, wics, ports = dynamips_layout(spec.kind, spec.chassis, spec.slots, spec.wics)
        argv = [self.program, "-P", plat.arg, "-i", "0", "-r", str(spec.ram_mb), "-X", "-l", "/dev/null",
                "-m", node_mac(node_id, 0)]
        if len(plat.chassis) > 1:
            argv += ["-t", chassis]
        if spec.idle_pc:
            argv += ["--idle-pc", spec.idle_pc]
        for slot, module in modules:
            # The built-in module is there already, except the c7200's I/O card (measured with dynamips 0.2.23).
            if not (slot == 0 and module == plat.chassis[chassis]) or spec.kind == "c7200":
                argv += ["-p", f"{slot}:0:{module}"]
        for i, wic in enumerate(wics):  # WIC sub-slots are 16, 32, 48 (dynamips numbering)
            argv += ["-p", f"0:{16 * (i + 1)}:{wic}"]
        for nic, (_, slot, port) in enumerate(ports):
            argv += ["-s", f"{slot}:{port}:unix:{run}/n{nic}.v:{run}/n{nic}.r"]
        return [*argv, spec.image.path]

    def _stdio(self):
        import pty  # POSIX only: this module must import everywhere
        import tty

        master, slave = pty.openpty()
        tty.setraw(slave)
        return slave, master

    async def _wait_console(self, vm: Vm) -> None:
        await asyncio.sleep(0.3)
        if vm.proc.poll() is not None:
            raise self.failure(vm)

    async def find_idle_pc(self, node_id: str, timeout: float = 30.0) -> list[dict]:
        """Ask Dynamips' own monitor (Ctrl-], i) for idle-PC candidates, best first."""
        if not self.running(node_id):
            raise VmError("start the router and wait for its prompt first", "VM_STOPPED")
        before = self.relay.consoles[node_id].total
        self.relay.send_console(node_id, b"\x1di")
        deadline = time.monotonic() + timeout
        found: dict[str, int] = {}
        settled = 0
        while time.monotonic() < deadline and settled < 4:
            await asyncio.sleep(0.25)
            console = self.relay.consoles.get(node_id)
            if console is None:
                break
            fresh = console.text()[-(console.total - before):] if console.total > before else b""
            now = {m[1].decode(): int(m[2]) for m in _IDLE_LINE.finditer(fresh)}
            settled = settled + 1 if now and now == found else 0
            found = now
        if not found:
            raise VmError("no idle-PC value was found; wait until the router is idle and try again", "VM_NO_IDLE_PC")
        return [{"value": v, "count": c} for v, c in sorted(found.items(), key=lambda x: -x[1])]


# --- crash recovery -------------------------------------------------------------------------------
def reap_orphans(run_root: Path, keep: frozenset[str] = frozenset()) -> int:
    """Kill VMs a crashed NetGeo left behind (``keep``: our own live ones). A process is only touched when its pid *and* start time match
    what we recorded and it still names the runtime folder in its command line."""
    count = 0
    if not run_root.is_dir() or run_root.is_symlink() or run_root.stat().st_uid != os.getuid():
        return 0
    for record_path in run_root.glob("*.pid"):
        name = record_path.stem
        if not re.fullmatch(r"[0-9a-f]{12}", name) or record_path.is_symlink() or name in keep:
            continue
        run = run_root / name
        with contextlib.suppress(OSError, ValueError, KeyError, TypeError):
            record = json.loads(record_path.read_text())
            pid = int(record["pid"])
            if pid > 1 and record["start"] and start_ticks(pid) == record["start"] and (
                    str(run).encode() in Path(f"/proc/{pid}/cmdline").read_bytes()):
                os.killpg(pid, signal.SIGKILL)
                count += 1
        shutil.rmtree(run, ignore_errors=True)
        for what in ("pid", "err"):
            (run_root / f"{name}.{what}").unlink(missing_ok=True)
    return count


__all__ = ["PCAP_HEADER", "DynamipsAdaptor", "QemuAdaptor", "SerialExec", "Vm", "VmAdaptor", "VmError", "VmSpec",
           "available_mb", "bwrap_argv", "bwrap_path", "reap_orphans", "vm_id"]
