"""Emulation adaptors that run a user's own NOS image: QEMU/KVM and Dynamips.

Process model: one unprivileged child per node, in its own process group, started from an argv list. When
bubblewrap works it runs with no network, no home directory and only its image (read-only), its disk folder and
its runtime folder visible. QEMU is also confined by its own seccomp sandbox. All sockets are unix sockets in a
0700 runtime directory. The user's image is never opened for writing: QEMU writes a qcow2 overlay, Dynamips its
NVRAM files, both in the node's disk folder, which survives stops and app restarts.
"""
from __future__ import annotations

import asyncio
import base64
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
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from engine.emulation.adaptor import (
    EmulatedNodeHandle,
    EmulationAdaptor,
    EmulationStatus,
)
from engine.emulation.vm_images import CLEAN_ENV, ImageFacts, run_tool, still_same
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
    wired: tuple[int, ...] = ()  # NICs with a cable at the start (VirtualBox takes settings only then)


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
                              capture_output=True, timeout=10, env=CLEAN_ENV, check=False).returncode == 0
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

    # --- lifecycle -------------------------------------------------------------------------------
    def prepare(self, node_id: str, spec: VmSpec) -> None:
        self._specs[node_id] = spec

    def running(self, node_id: str) -> bool:
        vm = self.vms.get(node_id)
        return bool(vm and vm.proc.poll() is None)

    def _checked(self, node_id: str) -> VmSpec:
        spec = self._specs.get(node_id)
        if spec is None:
            raise VmError("the VM has no settings yet", "VM_NO_SETTINGS")
        if self.running(node_id):
            raise VmError("the VM is already running", "VM_RUNNING")
        if not self.program:
            raise VmError(f"{self.binary} is not installed on this computer", "VM_BINARY_MISSING")
        if not still_same(spec.image.path, spec.image.identity):
            raise VmError("the image file was moved or changed after it was added; add it again", "VM_IMAGE_CHANGED")
        return spec

    def live_ids(self) -> set[str]:
        """Runtime-folder names of live processes (what :func:`reap_orphans` must leave alone)."""
        return {vm_id(n) for n in self.vms}

    async def spawn(self, device: Device) -> EmulatedNodeHandle:
        node_id = device.node_id
        spec = self._checked(node_id)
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
        full = self._wrap(argv, spec, run, data)
        prlimit = shutil.which("prlimit")
        if prlimit:
            limit = [f"--fsize={spec.max_file_bytes}"] if spec.max_file_bytes else []
            full = [prlimit, "--core=0", *limit, "--", *full]
        err = os.open(self._record(node_id, "err"), os.O_CREAT | os.O_RDWR | os.O_TRUNC | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            # restore_signals=False keeps SIGXFSZ ignored, so the disk limit is a write error, not a crash.
            proc = subprocess.Popen(full, stdin=subprocess.DEVNULL, stdout=err, stderr=err, cwd=data, env=CLEAN_ENV,
                                    start_new_session=True, close_fds=True, restore_signals=False)
        except OSError as exc:
            raise VmError(f"{self.binary} could not be started", "VM_BINARY_MISSING") from exc
        finally:
            os.close(err)
        vm = self.vms[node_id] = Vm(node_id, spec, proc, run, ports, argv)
        self._write(self._record(node_id, "pid"), {"pid": proc.pid, "start": start_ticks(proc.pid)})
        logger.info("vm started kind=%s vm=%s", spec.kind, vm_id(node_id))
        return vm

    async def _wait_console(self, vm: Vm) -> None:
        raise NotImplementedError

    def failure(self, vm: Vm) -> VmError:
        """Why a VM process ended, in plain words."""
        tail = ""
        with contextlib.suppress(OSError):
            tail = self._err_path(vm.node_id).read_bytes()[-4000:].decode(errors="replace")
        tail += self.relay.console_text(vm.node_id)[-2000:].decode(errors="replace") if self.name == "dynamips" else ""
        low = tail.lower()
        if "/dev/kvm" in low or "kvm" in low and ("permission denied" in low or "no such file" in low):
            return VmError("KVM cannot be used: this user has no permission for /dev/kvm, or virtualisation is off "
                           "in the BIOS", "VM_KVM")
        if "cannot allocate memory" in low or "cannot set up guest memory" in low:
            return VmError("not enough free memory to start this VM", "VM_NO_RAM")
        return VmError(f"the VM stopped right after starting: {_plain(tail) or 'no message'}", "VM_FAILED")

    def _err_path(self, node_id: str) -> Path:
        return self._record(node_id, "err")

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
        if kind.smbios:
            argv += ["-smbios", kind.smbios]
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
                (vm.run_dir / "qmp").lstat()  # opened after the console; without it a cable could not be plugged yet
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
# Hypervisor mode, the GNS3 architecture written from the protocol documentation (dynamips' README.hypervisor; no
# GNS3 or dynamips code is used): `dynamips -H <ip>:<port>` runs many routers, driven by "<module> <command> [args]"
# lines over TCP. Measured on dynamips 0.2.23: "101 <text>" lines carry data, the last line is "<code>-<text>" with
# 100 = OK and 2xx = error; `vm start` with no IOS set ends the whole process.
#
# One hypervisor per (user, image), GNS3's "one hypervisor per IOS" choice: its sandbox is fixed when it starts, so it
# sees exactly one image, and routers of one image can share ghost RAM. It runs with no network of its own; its control
# port and the routers' console ports exist only inside its namespace, where NetGeo connects through ``ns_connect``.
_REPLY = re.compile(r"(\d{3})([ -])(.*)")
_IDLE_PROP = re.compile(r"(0x[0-9a-f]{8,16})\D+(\d+)")
_ARG = re.compile(r'[^"\s\x00-\x1f]+|"[^"\x00-\x1f]*"')
HV_WAIT_S = 5.0
HV_REPLY_MAX = 4 << 20  # longest reply line (a base64 NVRAM is far smaller)


def hv_arg(value: object) -> str:
    """One argument of a hypervisor command; a path with spaces is quoted, anything that could end it is refused."""
    text = str(value)
    if not text or '"' in text or any(ord(c) < 32 for c in text):
        raise VmError("a Dynamips setting holds a character it cannot take", "VM_FAILED")
    return f'"{text}"' if " " in text else text


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@dataclass(slots=True)
class Hypervisor:
    key: str
    proc: subprocess.Popen
    run: Path
    argv: list[str]
    ns_pid: int | None = None  # a process in its network namespace; None: it shares ours (tests)
    sock: socket.socket | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)
    routers: set[str] = field(default_factory=set)
    next_id: int = 1
    ghosts: set[int] = field(default_factory=set)  # RAM sizes with a ghost file

    def connect(self, port: int) -> socket.socket:
        if self.ns_pid is None:
            return socket.create_connection(("127.0.0.1", port), timeout=3)
        from engine.emulation.netns_tap import ns_connect

        return ns_connect(self.ns_pid, port)

    def send(self, *words: object, timeout: float = 30.0) -> list[str]:
        """One command; returns its data lines. Raises VmError on an error reply or a closed hypervisor."""
        line = " ".join(hv_arg(w) for w in words)
        with self.lock:
            if self.sock is None:
                raise VmError("the Dynamips hypervisor is not running", "VM_STOPPED")
            self.sock.settimeout(timeout)
            self.sock.sendall(line.encode() + b"\n")
            data, out, total = b"", [], 0
            while True:
                while b"\n" not in data:
                    try:
                        chunk = self.sock.recv(65536)
                    except TimeoutError:
                        raise VmError("Dynamips did not answer in time; the computer may be too busy", "VM_FAILED") from None
                    total += len(chunk)
                    if not chunk or total > HV_REPLY_MAX:  # a sandboxed process must not grow our memory
                        raise VmError("the Dynamips hypervisor stopped", "VM_FAILED")
                    data += chunk
                raw, data = data.split(b"\n", 1)
                reply = _REPLY.fullmatch(raw.decode(errors="replace").rstrip("\r"))
                if reply is None:
                    continue
                if reply[2] == " ":
                    out.append(reply[3])
                    continue
                if reply[1].startswith("1"):
                    return [*out, reply[3]]
                raise VmError(f"Dynamips refused '{words[0]} {words[1]}': {_plain(reply[3])}", "VM_FAILED")

    def close(self) -> None:
        with contextlib.suppress(OSError, AttributeError):
            self.sock.close()
        self.sock = None


def _netns_child(pid: int) -> int | None:
    """The first child of the sandbox launcher when it lives in another network namespace."""
    with contextlib.suppress(OSError, ValueError, IndexError):
        child = int(Path(f"/proc/{pid}/task/{pid}/children").read_text().split()[0])
        if os.readlink(f"/proc/{child}/ns/net") != os.readlink("/proc/self/ns/net"):
            return child
    return None


class DynamipsAdaptor(VmAdaptor):
    """Measured with dynamips 0.2.23 and a real c7200 image (IOS 15.3, tests/test_vm_real.py): boot, link, ping, saved
    configuration, idle-PC. The other platforms were only run with a stand-in image."""

    name = "dynamips"
    binary = "dynamips"
    ghost_ram = True

    def __init__(self, *args, **kw) -> None:
        super().__init__(*args, **kw)
        self.hvs: dict[str, Hypervisor] = {}
        self._where: dict[str, str] = {}  # node id -> hypervisor key

    # Routers keep their files (NVRAM, ROM, flash) below one folder the hypervisor may write; NetGeo's own records stay
    # outside it. Runtime folders (NIO sockets) live in the hypervisor's runtime folder.
    def dyn_root(self) -> Path:
        return self.data_root / "dynamips"

    def data_dir(self, node_id: str) -> Path:
        return self.dyn_root() / vm_id(node_id)

    def run_dir(self, node_id: str) -> Path:
        key = self._where.get(node_id)
        return self.run_root / key / vm_id(node_id) if key else self.run_root / vm_id(node_id)

    def _err_path(self, node_id: str) -> Path:
        return self.run_root / f"{self._where.get(node_id, vm_id(node_id))}.err"

    def live_ids(self) -> set[str]:
        return {*super().live_ids(), *self.hvs}

    def port_count(self, spec: VmSpec) -> int:
        return len(dynamips_layout(spec.kind, spec.chassis, spec.slots, spec.wics)[3])

    def prepare_disk(self, node_id: str, spec: VmSpec, data: Path) -> None:
        if not self.bwrap:  # an old emulator with a JIT and no sandbox of its own
            raise VmError("Dynamips needs bubblewrap (bwrap) to isolate the image; install it first", "VM_SANDBOX_MISSING")

    def running(self, node_id: str) -> bool:
        hv = self.hvs.get(self._where.get(node_id, ""))
        return bool(node_id in self.vms and hv and hv.proc.poll() is None and vm_id(node_id) in hv.routers)

    # --- hypervisor ----------------------------------------------------------------------------------
    def _hypervisor(self, spec: VmSpec) -> Hypervisor:
        key = hashlib.sha256(f"{spec.owner}\0{spec.image.identity}".encode()).hexdigest()[:12]
        hv = self.hvs.get(key)
        if hv is not None and hv.proc.poll() is None and hv.sock is not None:
            return hv
        if hv is not None:
            self._stop_hv(hv)
        self._private(self.run_root)
        run = self.run_root / key
        shutil.rmtree(run, ignore_errors=True)
        self._private(run)
        port = free_port()  # inside its own namespace any port would do; the same code runs unsandboxed in tests
        argv = [self.program, "-H", f"127.0.0.1:{port}", "-l", "/dev/null"]
        full = bwrap_argv(self.bwrap, argv, [spec.image.path], [str(run), str(self.dyn_root())], str(self.dyn_root()))
        if prlimit := shutil.which("prlimit"):
            # shortcut: one file-size limit per hypervisor (its first router's), upgrade when routers get own processes
            full = [prlimit, "--core=0", *([f"--fsize={spec.max_file_bytes}"] if spec.max_file_bytes else []), "--", *full]
        err = os.open(self.run_root / f"{key}.err", os.O_CREAT | os.O_RDWR | os.O_TRUNC | os.O_CLOEXEC | os.O_NOFOLLOW,
                      0o600)
        try:
            proc = subprocess.Popen(full, stdin=subprocess.DEVNULL, stdout=err, stderr=err, cwd=self.dyn_root(),
                                    env=CLEAN_ENV, start_new_session=True, close_fds=True, restore_signals=False)
        except OSError as exc:
            raise VmError("dynamips could not be started", "VM_BINARY_MISSING") from exc
        finally:
            os.close(err)
        hv = self.hvs[key] = Hypervisor(key, proc, run, argv)
        self._write(self.run_root / f"{key}.pid", {"pid": proc.pid, "start": start_ticks(proc.pid)})
        deadline = time.monotonic() + HV_WAIT_S
        while hv.sock is None:
            if proc.poll() is not None or time.monotonic() > deadline:
                self._stop_hv(hv)
                raise VmError("the Dynamips hypervisor did not start", "VM_FAILED")
            hv.ns_pid = _netns_child(proc.pid)
            with contextlib.suppress(OSError, RuntimeError):
                hv.sock = hv.connect(port)
                break
            time.sleep(0.1)
        hv.send("hypervisor", "version")
        logger.info("dynamips hypervisor started hv=%s", key)
        return hv

    def _stop_hv(self, hv: Hypervisor) -> None:
        with contextlib.suppress(VmError, OSError):
            hv.send("hypervisor", "stop", timeout=5)
        hv.close()
        for sig, wait in ((signal.SIGTERM, 2.0), (signal.SIGKILL, 5.0)):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(hv.proc.pid, sig)
            with contextlib.suppress(subprocess.TimeoutExpired):
                hv.proc.wait(wait)
                break
        self.hvs.pop(hv.key, None)
        shutil.rmtree(hv.run, ignore_errors=True)
        for what in ("pid", "err"):
            (self.run_root / f"{hv.key}.{what}").unlink(missing_ok=True)

    def _ghost(self, hv: Hypervisor, spec: VmSpec) -> Path | None:
        """Ghost RAM: the IOS image decompressed once and shared read-only by every router of this hypervisor with the
        same RAM size (GNS3's method: a throw-away router started with ghost status 1 writes the file)."""
        path = self.dyn_root() / f"ghost-{hv.key}-{spec.ram_mb}.ram"
        if spec.ram_mb in hv.ghosts:
            return path
        if hv.routers or not self.ghost_ram:  # never risk a running router: only an empty hypervisor makes one
            return None
        name = f"ghost{hv.key[:7]}"
        try:
            hv.send("hypervisor", "working_dir", hv.run)
            hv.send("vm", "create", name, 0, spec.kind)
            for words in (("set_ios", spec.image.path), ("set_ram", spec.ram_mb), ("set_ghost_status", 1),
                          ("set_ghost_file", path)):
                hv.send("vm", words[0], name, *words[1:])
            hv.send("vm", "start", name, timeout=180)
            hv.send("vm", "stop", name, timeout=30)
        except VmError:
            path.unlink(missing_ok=True)
        with contextlib.suppress(VmError):
            hv.send("vm", "clean_delete", name)
        if path.is_file() and not path.is_symlink():
            hv.ghosts.add(spec.ram_mb)
            return path
        return None

    # --- routers -------------------------------------------------------------------------------------
    async def spawn(self, device: Device) -> EmulatedNodeHandle:
        node_id = device.node_id
        spec = self._checked(node_id)
        self._forget(node_id)
        self._private(self.data_root)
        self._private(self.dyn_root())
        data = self._private(self.data_dir(node_id))
        await asyncio.to_thread(self._check_meta_and_disk, node_id, spec, data)
        try:
            await asyncio.to_thread(self._start_router, node_id, spec, data)
        except BaseException:
            await asyncio.to_thread(self._kill, node_id)
            raise
        return EmulatedNodeHandle(node_id=node_id, container_id=vm_id(node_id), status=EmulationStatus.RUNNING,
                                  meta={"kind": spec.kind})

    def _start_router(self, node_id: str, spec: VmSpec, data: Path) -> None:
        from engine.emulation.vm_kinds import PLATFORMS

        hv = self._hypervisor(spec)
        name, plat = vm_id(node_id), PLATFORMS[spec.kind]
        chassis, modules, wics, ports = dynamips_layout(spec.kind, spec.chassis, spec.slots, spec.wics)
        ghost = self._ghost(hv, spec)
        self._where[node_id] = hv.key
        run = self.run_dir(node_id)
        shutil.rmtree(run, ignore_errors=True)
        self._private(run)
        hv.routers.add(name)
        self.vms[node_id] = Vm(node_id, spec, hv.proc, run, len(ports), hv.argv)
        hv.send("hypervisor", "working_dir", data)  # file names are relative: NVRAM/ROM/flash land in the router's folder
        hv.send("vm", "create", name, hv.next_id, spec.kind)
        hv.next_id += 1
        hv.send("vm", "set_ios", name, spec.image.path)
        hv.send("vm", "set_ram", name, spec.ram_mb)
        if len(plat.chassis) > 1:
            hv.send(spec.kind, "set_chassis", name, chassis)
        hv.send(spec.kind, "set_mac_addr", name, node_mac(node_id, 0))
        if spec.idle_pc:
            hv.send("vm", "set_idle_pc", name, spec.idle_pc)
        if ghost:
            hv.send("vm", "set_ghost_status", name, 2)
            hv.send("vm", "set_ghost_file", name, ghost)
        for slot, module in modules:
            # The built-in module is there already, except the c7200's I/O card (measured with dynamips 0.2.23).
            if not (slot == 0 and module == plat.chassis[chassis]) or spec.kind == "c7200":
                hv.send("vm", "slot_add_binding", name, slot, 0, module)
        for i, wic in enumerate(wics):  # WIC sub-slots are 16, 32, 48 (dynamips numbering)
            hv.send("vm", "slot_add_binding", name, 0, 16 * (i + 1), wic)
        for nic, (_, slot, port) in enumerate(ports):
            self.relay.add_port((node_id, nic), str(run / f"n{nic}.r"), str(run / f"n{nic}.v"))
            hv.send("nio", "create_unix", f"{name}n{nic}", run / f"n{nic}.v", run / f"n{nic}.r")
            hv.send("vm", "slot_add_nio_binding", name, slot, port, f"{name}n{nic}")
        con = free_port()
        hv.send("vm", "set_con_tcp_port", name, con)
        hv.send("vm", "start", name, timeout=180)
        deadline = time.monotonic() + CONSOLE_WAIT_S
        while True:
            try:
                sock = hv.connect(con)
                break
            except (OSError, RuntimeError):
                if hv.proc.poll() is not None or time.monotonic() > deadline:
                    raise self.failure(self.vms[node_id]) from None
                time.sleep(0.1)
        self.relay.add_console(node_id, sock.detach(), strip=b"\xff", telnet=True)
        logger.info("dynamips router started kind=%s vm=%s hv=%s", spec.kind, name, hv.key)

    def _kill(self, node_id: str) -> None:
        """Save the configuration as text, stop and delete the router; the last router takes its hypervisor along.
        The NVRAM stays in the router's folder."""
        hv = self.hvs.get(self._where.get(node_id, ""))
        name, data = vm_id(node_id), self.data_dir(node_id)
        if hv is not None and name in hv.routers:
            with contextlib.suppress(VmError, OSError, ValueError):
                saved = hv.send("vm", "extract_config", name)[0]
                text = base64.b64decode(saved.split("'")[1])
                fd = os.open(data / "startup-config.cfg", os.O_CREAT | os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(text)
            for words in (("vm", "stop", name), ("vm", "delete", name)):
                with contextlib.suppress(VmError, OSError):
                    hv.send(*words, timeout=30)
            for nic in range(self.vms[node_id].ports if node_id in self.vms else 0):
                with contextlib.suppress(VmError, OSError):
                    hv.send("nio", "delete", f"{name}n{nic}")
            hv.routers.discard(name)
        for path in (*data.glob("*_lock"), *data.glob("*_ram")):  # the RAM file is rebuilt at every start
            path.unlink(missing_ok=True)
        self._forget(node_id)
        self._where.pop(node_id, None)
        if hv is not None and (not hv.routers or hv.proc.poll() is not None):
            self._stop_hv(hv)

    def erase_disk(self, node_id: str) -> None:
        super().erase_disk(node_id)
        shutil.rmtree(self.data_root / vm_id(node_id), ignore_errors=True)

    async def find_idle_pc(self, node_id: str) -> list[dict]:
        """Ask the hypervisor for idle-PC proposals (it samples the CPU for about 10 s) and use the best one at once,
        the router running. Keep it by saving it in the device's properties."""
        hv = self.hvs.get(self._where.get(node_id, ""))
        if hv is None or not self.running(node_id):
            raise VmError("start the router and wait for its prompt first", "VM_STOPPED")
        name = vm_id(node_id)
        lines = await asyncio.to_thread(hv.send, "vm", "get_idle_pc_prop", name, 0, timeout=60)
        found: dict[str, int] = {}
        for line in lines:
            if m := _IDLE_PROP.search(line):
                found[m[1]] = max(found.get(m[1], 0), int(m[2]))
        if not found:
            raise VmError("no idle-PC value was found; wait until the router is idle and try again", "VM_NO_IDLE_PC")
        best = sorted(found.items(), key=lambda x: -x[1])
        await asyncio.to_thread(hv.send, "vm", "set_idle_pc_online", name, 0, best[0][0])
        return [{"value": v, "count": c, "applied": i == 0} for i, (v, c) in enumerate(best)]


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


__all__ = [
    "PCAP_HEADER",
    "DynamipsAdaptor",
    "Hypervisor",
    "QemuAdaptor",
    "SerialExec",
    "Vm",
    "VmAdaptor",
    "VmError",
    "VmSpec",
    "available_mb",
    "bwrap_argv",
    "bwrap_path",
    "hv_arg",
    "reap_orphans",
    "vm_id",
]
