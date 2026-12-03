"""Opt-in: boot a real image the developer owns. Set NETGEO_VM_TEST_IMAGE to a disk whose console prints a
login on the serial port (RouterOS does); nothing is downloaded and the image is never written."""
from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import pytest

from engine.emulation.vm_adaptor import QemuAdaptor, VmSpec, bwrap_path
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
