"""QEMU and Dynamips adaptors against stand-in programs: argv, console, frames, lifecycle, crash cleanup."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from engine.emulation.adaptor import EmulationStatus
from engine.emulation.vm_adaptor import (
    DynamipsAdaptor,
    QemuAdaptor,
    VmError,
    VmSpec,
    bwrap_argv,
    reap_orphans,
    start_ticks,
    vm_id,
)
from engine.emulation.vm_images import check_disk, check_ios
from engine.emulation.vm_kinds import PLATFORMS, VM_KINDS, dynamips_layout, port_names
from engine.emulation.vm_relay import PCAP_HEADER, Relay
from engine.netstack.device import Device
from tests.vm_fakes import (
    FAKE_BWRAP,
    FAKE_DYNAMIPS,
    FAKE_IMG,
    FAKE_QEMU,
    ios_image,
    logged,
    program,
    raw_image,
)

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="VMs are Linux only")


class Rig:
    def __init__(self, tmp_path: Path) -> None:
        self.tmp = tmp_path
        self.run = Path(tempfile.mkdtemp(prefix="ngvm"))  # unix socket paths are short
        self.img = program(tmp_path, "qemu-img", FAKE_IMG)
        self.relay = Relay()
        (tmp_path / "kvm").touch()
        self.qemu = QemuAdaptor(self.run, tmp_path / "vms", self.relay, qemu_img=self.img, kvm=str(tmp_path / "kvm"),
                                binary=program(tmp_path, "qemu-system-x86_64", FAKE_QEMU))
        self.dyn = DynamipsAdaptor(self.run, tmp_path / "vms", self.relay, bwrap=program(tmp_path, "bwrap", FAKE_BWRAP),
                                   binary=program(tmp_path, "dynamips", FAKE_DYNAMIPS))
        self.disk = check_disk(str(raw_image(tmp_path / "disk, odd=name.img")), self.img)

    def spec(self, **kw) -> VmSpec:
        return VmSpec(**{"kind": "chr", "image": self.disk, "ram_mb": 256, "nics": 2, **kw})

    async def start(self, node="n1", adaptor=None, **kw):
        adaptor = adaptor or self.qemu
        adaptor.prepare(node, self.spec(**kw))
        return await adaptor.spawn(Device(name=node, node_id=node, nos="vm", mode="emul"))

    async def wait(self, node, text: bytes):
        for _ in range(100):
            if text in self.relay.console_text(node):
                return
            await asyncio.sleep(0.05)
        raise AssertionError(f"{text!r} not in {self.relay.console_text(node)!r}")


@pytest.fixture
async def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    for adaptor in (r.qemu, r.dyn):
        for node in list(adaptor.vms):
            adaptor._kill(node)
    shutil.rmtree(r.run, ignore_errors=True)


# --- QEMU -----------------------------------------------------------------------------------------
async def test_qemu_argv_is_locked_down(rig):
    await rig.start(vcpus=2, disk_bus="virtio")
    argv = json.loads((rig.qemu.data_dir("n1") / "argv.json").read_text())
    joined = " ".join(argv)
    for flag in ("-nodefaults", "-no-user-config"):
        assert flag in argv
    assert argv[argv.index("-sandbox") + 1] == "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny"
    assert argv[argv.index("-display") + 1] == "none"
    for never in ("-virtfs", "-fsdev", "type=user", "bridge", "tap,", "hostfwd", "tcp:", "0.0.0.0", "-vnc", "-daemonize"):
        assert never not in joined, never
    assert argv[argv.index("-m") + 1] == "256M" and argv[argv.index("-smp") + 1] == "2"
    assert argv[argv.index("-cpu") + 1] == "host,vmx=off,svm=off"
    block = json.loads(argv[argv.index("-blockdev") + 1])  # JSON: a comma in the file name cannot add options
    assert block["driver"] == "qcow2" and block["backing"] == {
        "driver": "raw", "read-only": True, "file": {"driver": "file", "filename": rig.disk.path, "read-only": True}}
    assert joined.count("-netdev") == 2 and "romfile=" in joined
    assert logged(rig.tmp / "img.log")[-1][:8] == ["create", "-q", "-f", "qcow2", "-b", rig.disk.path, "-F", "raw"]
    assert (rig.qemu.data_dir("n1") / "disk.qcow2").stat().st_mode & 0o777 == 0o600
    assert rig.qemu.run_dir("n1").stat().st_mode & 0o777 == 0o700
    assert Path(rig.disk.path).read_bytes() == raw_image(rig.tmp / "ref").read_bytes()  # the image is untouched


async def test_qemu_nested_kinds_keep_virtualisation(rig):
    await rig.start(kind="vjunos-switch")
    argv = json.loads((rig.qemu.data_dir("n1") / "argv.json").read_text())
    assert argv[argv.index("-cpu") + 1] == "host"


@pytest.mark.parametrize("bus,device", [("ide", "ide-hd,drive=disk0,bus=ide.0"), ("sata", "ide-hd,drive=disk0,bus=ahci0.0"),
                                        ("virtio", "virtio-blk-pci,drive=disk0")])
def test_disk_bus(rig, bus, device):
    argv = rig.qemu.build_argv("n1", rig.spec(disk_bus=bus, nic_model="e1000"), rig.run, rig.tmp)
    assert any(a.startswith(device) for a in argv) and any(a.startswith("e1000,netdev=n0") for a in argv)


def test_sandbox_wrapper_hides_the_machine():
    argv = bwrap_argv("/usr/bin/bwrap", ["/usr/bin/qemu-img", "info", "/home/u/d"], ["/home/u/d"], ["/run/x"], "/run/x", kvm=True)
    joined = " ".join(argv)
    assert "--unshare-all" in argv and "--die-with-parent" in argv and "--clearenv" in argv and "--share-net" not in argv
    assert "--ro-bind /home/u/d /home/u/d" in joined and "--bind /run/x /run/x" in joined
    assert "--bind / /" not in joined and "--ro-bind / /" not in joined
    assert argv[argv.index("--") + 1:] == ["/usr/bin/qemu-img", "info", "/home/u/d"]


async def test_console_bytes_both_ways_and_late_viewer(rig):
    await rig.start()
    await rig.wait("n1", b"login: ")
    exe = rig.qemu.open_serial("n1")
    assert exe.pending == b"FAKE BOOT\r\nlogin: "  # boot output from before the console was opened
    exe.sock.sendall(b"\x1b[A\xffhi")  # raw bytes, escape codes included
    await rig.wait("n1", b"echo:\x1b[A\xffhi")
    exe.sock.settimeout(2)
    assert b"echo:" in exe.sock.recv(100)
    exe.sock.sendall(b"die")
    exe.sock.settimeout(5)
    while exe.sock.recv(100):
        pass  # EOF when the VM is gone
    assert exe.exit_code() == 3
    assert await rig.qemu.status("n1") == EmulationStatus.STOPPED
    exe.sock.close()


async def test_frames_links_carrier_and_capture(rig):
    await rig.start("a")
    await rig.start("b")
    await rig.wait("b", b"login")
    rig.relay.set_links([(("a", 0), ("b", 1))], {"a", "b"})
    assert rig.relay.linked(("a", 0)) and not rig.relay.linked(("a", 1))
    task = asyncio.create_task(asyncio.to_thread(rig.qemu.capture_pcap, "b", "1", "", 3))
    await asyncio.sleep(0.3)
    rig.relay.send_console("a", b"send")
    await rig.wait("b", b"frame:64")
    rig.qemu.stop_capture("b", "")
    pcap = await task
    assert pcap.startswith(PCAP_HEADER) and len(pcap) == len(PCAP_HEADER) + 16 + 64
    rig.relay.set_links([], {"a", "b"})  # cable out: frames stop, VMs keep running
    rig.relay.send_console("a", b"send")
    await asyncio.sleep(0.3)
    assert rig.relay.console_text("b").count(b"frame:") == 1
    assert rig.relay.ports[("a", 0)].drops == 1
    rig.qemu.carrier("b", 1, False)
    assert any('"nic1"' in line and "false" in line for line in
               (rig.qemu.data_dir("b") / "qmp.log").read_text().splitlines())
    await rig.qemu.stop("a")
    rig.relay.send_console("b", b"send")  # the other end is gone: dropped, no error
    assert rig.qemu.running("b")


async def test_lifecycle_and_saved_disk(rig):
    await rig.start()
    with pytest.raises(VmError, match="already running"):
        await rig.start()
    pid = rig.qemu.vms["n1"].proc.pid
    assert os.getpgid(pid) == pid  # its own process group
    await rig.qemu.reload("n1")
    with pytest.raises(VmError, match="stop the VM"):
        rig.qemu.erase_disk("n1")
    await rig.qemu.stop("n1")
    await rig.qemu.stop("n1")  # idempotent
    assert start_ticks(pid) is None and not rig.qemu.run_dir("n1").exists()
    assert "system_powerdown" in (rig.qemu.data_dir("n1") / "qmp.log").read_text()
    disk = rig.qemu.data_dir("n1") / "disk.qcow2"
    disk.write_bytes(b"QFI\xfb saved config")
    await rig.start()  # e.g. after an app restart: the overlay is kept
    assert disk.read_bytes() == b"QFI\xfb saved config"
    await rig.qemu.destroy("n1")
    assert disk.exists()  # deleting a device can be undone
    rig.qemu.erase_disk("n1")
    assert not disk.exists()
    assert await rig.qemu.status("n1") == EmulationStatus.ABSENT


async def test_a_guest_that_ignores_shutdown_is_killed(rig, monkeypatch):
    await rig.start()
    (rig.qemu.data_dir("n1") / "stubborn").touch()
    vm = rig.qemu.vms["n1"]
    await rig.qemu._graceful(vm, grace=0.3)
    assert vm.proc.poll() is None
    rig.qemu._kill("n1")
    assert vm.proc.poll() is not None


@pytest.mark.parametrize("stderr,code", [
    ("Could not access KVM kernel module: Permission denied", "VM_KVM"),
    ("qemu-system-x86_64: cannot set up guest memory 'pc.ram': Cannot allocate memory", "VM_NO_RAM"),
    ("qemu: /home/u/secret dir/x: broken\x1b[31m", "VM_FAILED"),
])
async def test_start_failures_are_plain(rig, stderr, code):
    data = rig.qemu.data_dir("n1")
    data.parent.mkdir(mode=0o700)
    data.mkdir(mode=0o700)
    (data / "fail").write_text(stderr)
    with pytest.raises(VmError) as err:
        await rig.start()
    assert err.value.code == code
    assert "/home/u" not in str(err.value) and "\x1b" not in str(err.value)
    assert not rig.qemu.vms and not rig.relay.ports


async def test_refusals_before_anything_starts(rig, monkeypatch):
    rig.qemu.kvm = str(rig.tmp / "nokvm")
    with pytest.raises(VmError, match="KVM is not available"):
        await rig.start()
    rig.qemu.kvm = str(rig.tmp / "kvm")
    real_access = os.access
    monkeypatch.setattr(os, "access", lambda p, m, **k: False if str(p).endswith("kvm") else real_access(p, m, **k))
    with pytest.raises(VmError, match="'kvm' group"):
        await rig.start()
    monkeypatch.undo()
    rig.qemu.program = None
    with pytest.raises(VmError, match="not installed") as err:
        await rig.start()
    assert err.value.code == "VM_BINARY_MISSING"
    with pytest.raises(VmError, match="no settings"):
        await rig.dyn.spawn(Device(name="x", node_id="x", nos="vm", mode="emul"))


async def test_changed_image_and_mismatched_disk(rig):
    await rig.start()
    await rig.qemu.stop("n1")
    other = check_disk(str(raw_image(rig.tmp / "other")), rig.img)
    with pytest.raises(VmError, match="another image") as err:
        await rig.start(image=other)
    assert err.value.code == "VM_DISK_MISMATCH"
    Path(other.path).write_bytes(b"changed")
    with pytest.raises(VmError, match="add it again"):
        await rig.start("n2", image=other)


async def test_private_folders_are_required(rig):
    rig.qemu.data_dir("n1").mkdir(parents=True)
    rig.qemu.data_dir("n1").chmod(0o755)
    with pytest.raises(VmError, match="not private"):
        await rig.start()


async def test_disk_limit_reaches_the_process(rig):
    await rig.start(max_file_bytes=123 << 20)
    limits = Path(f"/proc/{rig.qemu.vms['n1'].proc.pid}/limits").read_text()
    assert str(123 << 20) in next(line for line in limits.splitlines() if line.startswith("Max file size"))


# --- crash cleanup ----------------------------------------------------------------------------------
async def test_orphans_are_killed_and_strangers_are_not(rig):
    await rig.start()
    orphan = rig.qemu.vms["n1"].proc
    stranger = subprocess.Popen(["sleep", "60"], start_new_session=True)  # noqa: ASYNC220 - a bystander process, started once
    try:
        for name, record in (
            ("0123456789ab", json.dumps({"pid": stranger.pid, "start": start_ticks(stranger.pid)})),  # not our command
            ("ba9876543210", json.dumps({"pid": stranger.pid, "start": "1"})),  # pid reused by someone else
            ("000000000001", "{"), ("000000000002", json.dumps({"pid": 1, "start": "x"})), ("000000000003", "[]"),
        ):
            (rig.run / f"{name}.pid").write_text(record)
        assert reap_orphans(rig.run, frozenset({vm_id("n1")})) == 0  # live ones of this process are kept
        assert orphan.poll() is None
        assert reap_orphans(rig.run) == 1
        assert orphan.wait(5) == -signal.SIGKILL and stranger.poll() is None
        assert not list(rig.run.iterdir())
    finally:
        stranger.kill()
        stranger.wait()


async def test_links_planted_by_a_vm_are_not_followed(rig):
    """A compromised VM process can write its own folders: nothing NetGeo writes or connects to may follow that."""
    await rig.start()
    port = rig.relay.ports[("n1", 0)]
    while not os.path.exists(port.remote):  # the stand-in VM opens its sockets just after it starts, this one last
        await asyncio.sleep(0.02)
    victim = rig.tmp / "victim"
    victim.write_text("mine")
    for folder in (rig.qemu.run_dir("n1"), rig.qemu.data_dir("n1")):
        for name in ("pid", "err", "vm.json", "x.json"):
            (folder / name).symlink_to(victim)
    (rig.qemu.run_dir("n1") / "qmp").unlink()
    (rig.qemu.run_dir("n1") / "qmp").symlink_to(rig.qemu.run_dir("n1") / "con")
    with pytest.raises(OSError, match="not a socket"):
        rig.qemu.qmp(rig.qemu.vms["n1"], "quit")
    os.unlink(port.remote)
    os.symlink("/run/systemd/notify", port.remote)
    port.send(b"x" * 64)
    assert (port.tx, port.drops) == (0, 1)
    await rig.qemu.stop("n1")
    await rig.start()
    assert victim.read_text() == "mine"


def test_reap_without_a_runtime_folder(tmp_path):
    assert reap_orphans(tmp_path / "none") == 0


# --- Dynamips -----------------------------------------------------------------------------------------
def hv_log(rig) -> list[str]:
    return (rig.dyn.dyn_root() / "hv.log").read_text().splitlines()


async def test_dynamips_hypervisor_router_lifecycle(rig):
    ios = check_ios(str(ios_image(rig.tmp / "router.bin")))
    await rig.start("r1", rig.dyn, kind="c3725", image=ios, ram_mb=128, slots=[None, "NM-1FE-TX"], wics=["WIC-1T"],
                    idle_pc="0x60a1b2c3")
    hv = next(iter(rig.dyn.hvs.values()))
    name, run, data = vm_id("r1"), rig.dyn.run_dir("r1"), rig.dyn.data_dir("r1")
    assert hv.argv[1:4] == ["-H", hv.argv[2], "-l"] and hv.argv[2].startswith("127.0.0.1:")
    sandbox = logged(rig.tmp / "bwrap.log")[-1]
    assert "--unshare-all" in sandbox and sandbox[sandbox.index(ios.path) - 1] == "--ro-bind"
    binds = [sandbox[i + 1] for i, a in enumerate(sandbox) if a == "--bind"]
    assert binds == [str(hv.run), str(rig.dyn.dyn_root())]  # NetGeo's own records stay outside what it may write
    log = hv_log(rig)
    ghost = next(line for line in log if "set_ghost_file ghost" in line)
    for line in (f"hypervisor working_dir {data}", f"vm create {name} 1 c3725", f"vm set_ios {name} {ios.path}",
                 f"vm set_ram {name} 128", f"vm set_idle_pc {name} 0x60a1b2c3", f"vm set_ghost_status {name} 2",
                 f"vm slot_add_binding {name} 1 0 NM-1FE-TX", f"vm slot_add_binding {name} 0 16 WIC-1T",
                 f"nio create_unix {name}n0 {run}/n0.v {run}/n0.r", f"vm slot_add_nio_binding {name} 1 0 {name}n2",
                 f"vm start {name}"):
        assert line in log, line
    assert "slot_add_binding " + name + " 0 0" not in " ".join(log)  # the built-in GT96100-FE is there already
    assert ghost.split()[-1] in " ".join(log[log.index(f"vm create {name} 1 c3725"):])  # routers share the ghost file
    await rig.wait("r1", b"Router>")
    assert b"\xff" not in rig.relay.console_text("r1").replace(b"VM \xff\r", b"")  # telnet negotiation is not shown
    exe = rig.dyn.open_serial("r1")
    exe.sock.sendall(b"show\xff version")  # a user cannot send telnet commands
    await rig.wait("r1", b"echo:show version")
    exe.sock.sendall(b"send")
    for _ in range(50):
        if rig.relay.ports[("r1", 0)].rx:
            break
        await asyncio.sleep(0.05)
    assert rig.relay.ports[("r1", 0)].rx == 1
    assert await rig.dyn.find_idle_pc("r1") == [{"value": "0x60c08728", "count": 75, "applied": True},
                                               {"value": "0x60a1b2c3", "count": 20, "applied": False}]
    assert f"vm set_idle_pc_online {name} 0 0x60c08728" in hv_log(rig)
    exe.sock.close()
    await rig.dyn.stop("r1")
    assert (data / "c3725_" f"{name}_nvram").read_bytes() == b"x"
    assert (data / "startup-config.cfg").read_text() == "hostname R1\n"
    assert not rig.dyn.hvs and hv.proc.poll() is not None and not run.exists()
    await rig.start("r1", rig.dyn, kind="c3725", image=ios)  # NVRAM is still there after a restart
    assert (data / f"c3725_{name}_nvram").read_bytes() == b"xx"
    await rig.dyn.reload("r1")
    assert rig.dyn.running("r1")


async def test_dynamips_routers_share_one_hypervisor_per_image(rig):
    ios = check_ios(str(ios_image(rig.tmp / "a.bin")))
    other = check_ios(str(ios_image(rig.tmp / "b.bin")))
    await rig.start("r1", rig.dyn, kind="c3725", image=ios, ram_mb=128)
    await rig.start("r2", rig.dyn, kind="c3725", image=ios, ram_mb=128)
    await rig.start("r3", rig.dyn, kind="c3725", image=other, ram_mb=128)
    assert len(rig.dyn.hvs) == 2 and rig.dyn._where["r1"] == rig.dyn._where["r2"] != rig.dyn._where["r3"]
    assert rig.dyn.live_ids() >= set(rig.dyn.hvs)
    hv = rig.dyn.hvs[rig.dyn._where["r1"]]
    await rig.dyn.stop("r1")
    assert hv.proc.poll() is None and rig.dyn.running("r2")  # the other router keeps its hypervisor
    await rig.dyn.stop("r2")
    assert hv.proc.poll() is not None


async def test_dynamips_bad_module_and_crashed_hypervisor(rig):
    ios = check_ios(str(ios_image(rig.tmp / "a.bin")))
    with pytest.raises(VmError, match="Dynamips refused"):
        await rig.start("r1", rig.dyn, kind="c7200", image=ios, slots=[None, "PA-8E"])
    assert not rig.dyn.hvs and not rig.dyn.vms
    await rig.start("r1", rig.dyn, kind="c7200", image=ios, slots=[None, "PA-4E"])
    assert f"vm slot_add_binding {vm_id('r1')} 0 0 C7200-IO-FE" in hv_log(rig)
    hv = next(iter(rig.dyn.hvs.values()))
    os.killpg(hv.proc.pid, signal.SIGKILL)
    hv.proc.wait(5)
    assert not rig.dyn.running("r1") and "stopped" in str(rig.dyn.failure(rig.dyn.vms["r1"]))
    await rig.dyn.stop("r1")
    await rig.start("r1", rig.dyn, kind="c7200", image=ios, slots=[None, "PA-4E"])  # a new hypervisor
    assert rig.dyn.running("r1")


def test_hypervisor_arguments_cannot_add_words():
    from engine.emulation.vm_adaptor import hv_arg

    assert hv_arg("/a b/c") == '"/a b/c"' and hv_arg(12) == "12"
    for bad in ('x"; vm delete y', "a\nvm stop b", ""):
        with pytest.raises(VmError):
            hv_arg(bad)


async def test_dynamips_without_a_sandbox_is_refused(rig):
    rig.dyn.bwrap = None
    with pytest.raises(VmError, match="bubblewrap"):
        await rig.start("r1", rig.dyn, kind="c1700", image=check_ios(str(ios_image(rig.tmp / "i"))))


def test_dynamips_layouts():
    assert set(PLATFORMS) == {"c1700", "c2600", "c2691", "c3600", "c3725", "c3745", "c7200"}
    assert port_names("c7200", 0, None, [None, "PA-4E"], []) == ["FastEthernet0/0", *(f"Ethernet1/{i}" for i in range(4))]
    assert port_names("c3600", 0, "3640", ["NM-1E"], []) == ["Ethernet0/0"]
    assert port_names("c1700", 0, None, [], []) == ["FastEthernet0"]
    assert port_names("c2600", 0, "2621", [], []) == ["FastEthernet0/0", "FastEthernet0/1"]
    for kind, chassis, slots, wics in (("c3725", "9999", [], []), ("c3725", None, ["NM-1FE-TX"], []),
                                       ("c3725", None, [None, "PA-4E"], []), ("c3725", None, [None] * 4, []),
                                       ("c3725", None, [], ["NM-4T"]), ("c7200", None, [], ["WIC-1T"]),
                                       ("c3725", None, [None, "x -H 7200"], [])):
        with pytest.raises(ValueError):
            dynamips_layout(kind, chassis, slots, wics)


def test_port_names_of_the_presets():
    assert VM_KINDS["chr"].port_names(3) == ["ether1", "ether2", "ether3"]
    assert VM_KINDS["vjunos-switch"].port_names(3) == ["fxp0", "ge-0/0/0", "ge-0/0/1"]
    assert VM_KINDS["veos"].port_names(2) == ["Management1", "Ethernet1"]
    assert VM_KINDS["qemu"].port_names(0) == []


def test_hypervisor_reply_is_bounded():
    import socket as _s
    import threading

    from engine.emulation.vm_adaptor import HV_REPLY_MAX, Hypervisor

    ours, theirs = _s.socketpair()
    hv = Hypervisor("k", None, Path("/nonexistent"), [], sock=ours)
    flood = threading.Thread(target=lambda: _suppress_send(theirs, b"101 x\r\n" + b"y" * (HV_REPLY_MAX + 70000)))
    flood.start()
    with pytest.raises(VmError, match="stopped"):
        hv.send("vm", "list")
    ours.close()
    flood.join(5)
    theirs.close()


def _suppress_send(sock, data: bytes) -> None:
    import contextlib

    with contextlib.suppress(OSError):
        sock.sendall(data)
