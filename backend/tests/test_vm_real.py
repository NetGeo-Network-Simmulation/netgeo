"""Opt-in: boot a real image the developer owns. Set NETGEO_VM_TEST_IMAGE to a disk whose console prints a
login on the serial port (RouterOS does); nothing is downloaded and the image is never written."""
from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import socket
import tempfile
from pathlib import Path

import pytest

from engine.emulation.vm_adaptor import QemuAdaptor, VmSpec, bwrap_path, vm_id
from engine.emulation.vm_images import check_disk
from engine.emulation.vm_relay import Relay
from engine.netstack.device import Device

IMAGE = os.environ.get("NETGEO_VM_TEST_IMAGE", "")


@pytest.mark.skipif(not IMAGE or not shutil.which("qemu-system-x86_64"), reason="NETGEO_VM_TEST_IMAGE or QEMU absent")
async def test_real_image_boots_to_a_serial_login(tmp_path):
    before = hashlib.sha256(Path(IMAGE).read_bytes()).hexdigest()
    run = Path(tempfile.mkdtemp(prefix="ngvm"))
    relay = Relay()
    qemu = QemuAdaptor(run, tmp_path / "vms", relay, bwrap=bwrap_path())
    qemu.prepare("real", VmSpec("routeros-x86", check_disk(IMAGE, shutil.which("qemu-img")), 512, nics=2,
                                nic_model="e1000", disk_bus="ide"))
    try:
        await qemu.spawn(Device(name="real", node_id="real", nos="vm", mode="emul"))
        for _ in range(240):
            if b"ogin:" in relay.console_text("real"):
                break
            await asyncio.sleep(0.5)
        assert b"ogin:" in relay.console_text("real")
    finally:
        await qemu.stop("real")
        shutil.rmtree(run, ignore_errors=True)
    assert hashlib.sha256(Path(IMAGE).read_bytes()).hexdigest() == before


@pytest.mark.skipif(not os.environ.get("NETGEO_VM_TEST_PODMAN") or not shutil.which("podman"),
                    reason="NETGEO_VM_TEST_PODMAN (a rootless podman with debian:12 pulled) not set")
def test_vm_tap_cannot_use_the_containers_nat():
    """Traffic entering a container through a VM's tap is refused the default route and podman's subnet."""
    import subprocess

    from engine.emulation.netns_tap import open_tap

    cid = subprocess.run(["podman", "run", "-d", "--rm", "--network", "bridge", "docker.io/library/debian:12", "sleep",
                          "120"], capture_output=True, text=True, check=True).stdout.strip()
    try:
        pid = int(subprocess.run(["podman", "inspect", "-f", "{{.State.Pid}}", cid], capture_output=True, text=True,
                                 check=True).stdout)
        os.close(open_tap(pid, "vm0"))
        fd = open_tap(pid, "vm0")  # again: the rules are replaced, not stacked
        ns = ["nsenter", "--preserve-credentials", "-U", "-n", "-t", str(pid), "--", "ip"]
        def ip(*a):
            r = subprocess.run([*ns, *a], capture_output=True, text=True, check=False)
            return r.stdout + r.stderr
        ip("addr", "add", "10.77.0.1/24", "dev", "vm0")
        gw = ip("-j", "route", "show", "default").split('"gateway":"')[1].split('"')[0]
        assert ip("-4", "rule").count("iif vm0") == 3
        assert "denied" in ip("route", "get", "1.1.1.1", "from", "10.77.0.2", "iif", "vm0")
        assert "denied" in ip("route", "get", gw, "from", "10.77.0.2", "iif", "vm0")
        assert "dev vm0" in ip("route", "get", "10.77.0.5", "from", "10.77.0.2", "iif", "vm0")
        assert "dev eth0" in ip("route", "get", "1.1.1.1")  # the container itself is unchanged
        os.close(fd)
    finally:
        subprocess.run(["podman", "rm", "-f", "-t", "0", cid], capture_output=True, check=False)


@pytest.mark.skipif(not shutil.which("dynamips") or not bwrap_path() or not shutil.which("nsenter"),
                    reason="dynamips, bubblewrap or nsenter absent")
async def test_real_dynamips_hypervisor_in_its_sandbox(tmp_path):
    """The real dynamips in hypervisor mode, sandboxed with no network of its own: control and console are reached
    only through its namespace. The "IOS" is a stand-in ELF header (no router image is ever used here)."""
    from engine.emulation.vm_adaptor import DynamipsAdaptor
    from engine.emulation.vm_images import check_ios
    from tests.vm_fakes import ios_image

    run = Path(tempfile.mkdtemp(prefix="ngvm"))
    relay = Relay()
    dyn = DynamipsAdaptor(run, tmp_path / "vms", relay, bwrap=bwrap_path())
    dyn.prepare("r1", VmSpec("c3725", check_ios(str(ios_image(tmp_path / "stub.bin"))), 128, slots=[None, "NM-1FE-TX"]))
    try:
        await dyn.spawn(Device(name="r1", node_id="r1", nos="vm", mode="emul"))
        hv = next(iter(dyn.hvs.values()))
        assert hv.ns_pid and os.readlink(f"/proc/{hv.ns_pid}/ns/net") != os.readlink("/proc/self/ns/net")
        assert dyn.running("r1")
        assert hv.send("vm", "get_status", vm_id("r1")) == ["2"]  # 2 = running
        assert sorted(p.name for p in dyn.run_dir("r1").iterdir()) == [f"n{i}.{e}" for i in range(3) for e in "rv"]
        assert "r1" in relay.consoles
        with pytest.raises(OSError):  # the control port is not on this computer's loopback
            socket.create_connection(("127.0.0.1", int(hv.argv[2].rsplit(":", 1)[1])), timeout=1)
    finally:
        await dyn.stop("r1")
        shutil.rmtree(run, ignore_errors=True)
    assert not dyn.hvs and hv.proc.poll() is not None
    assert any(p.name.endswith("_rom") for p in dyn.data_dir("r1").iterdir())
