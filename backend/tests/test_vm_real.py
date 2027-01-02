"""Opt-in: boot a real image the developer owns. Set NETGEO_VM_TEST_IMAGE to a disk whose console prints a
login on the serial port (RouterOS does); nothing is downloaded and the image is never written."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import shutil
import socket
import tempfile
import time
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


# --- the founder's own images through the API (opt-in; nothing here is downloaded or written into an image) -----------
CHR = os.environ.get("NETGEO_VM_TEST_CHR", "")  # a RouterOS CHR .img
VJUNOS = os.environ.get("NETGEO_VM_TEST_VJUNOS", "")  # a vJunos-router .qcow2 (5 GB RAM, 4 vCPUs)
IOS = os.environ.get("NETGEO_VM_TEST_IOS", "")  # an unpacked Cisco 7200 image the developer is licensed to use


class Con:
    """Type into a VM's console and wait for its answers, through the same relay the console window uses."""

    def __init__(self, lab, node: str) -> None:
        self.lab, self.node, self.seen = lab, node, 0

    def text(self) -> str:
        return re.sub(r"\x1b\[[0-9;]*m", "", self.lab.relay.console_text(self.node).decode(errors="replace"))

    async def expect(self, *words: str, timeout: float = 120) -> str:
        for _ in range(int(timeout * 4)):
            new = self.text()[self.seen:]
            for w in words:
                if w in new:
                    self.seen += new.index(w) + len(w)
                    return w
            await asyncio.sleep(0.25)
        raise AssertionError(f"none of {words} on {self.node}: {self.text()[-600:]!r}")

    async def prompt(self, *ends: str, timeout: float = 120, quiet: float = 2.0, since: int = 0) -> str:
        """Wait until the console has gone quiet on one of ``ends`` (a prompt waiting for input)."""
        last, still = None, 0.0
        for _ in range(int(timeout * 4)):
            text = self.text()
            tail = text.rstrip(" ")
            still = still + 0.25 if text == last else 0.0
            last = text
            for e in ends:
                if len(text) > since and still >= quiet and tail.endswith(e.rstrip(" ")):
                    self.seen = len(text)
                    return e
            await asyncio.sleep(0.25)
        raise AssertionError(f"no prompt {ends} on {self.node}: {self.text()[-600:]!r}")

    async def ask(self, line: str, *ends: str, timeout: float = 120) -> str:
        since = len(self.text())
        self.lab.relay.send_console(self.node, line.encode() + b"\r")
        return await self.prompt(*ends, timeout=timeout, since=since)

    async def send(self, line: str, wait: str | tuple = (), timeout: float = 60) -> str:
        self.seen = len(self.text())
        self.lab.relay.send_console(self.node, line.encode() + b"\r")
        return await self.expect(*([wait] if isinstance(wait, str) else wait), timeout=timeout) if wait else ""


async def chr_login(con: Con, password: str = "") -> None:
    await con.send("", ("Login:", "login:"), timeout=180)
    await con.send("admin", "assword:")
    word = await con.send(password, ("[Y/n]", "new password>", "] >"))
    if word == "[Y/n]":  # first boot: the licence question, then a new password
        word = await con.send("n", ("new password>", "] >"))
    if word == "new password>":
        await con.send("ngtest-pw1", "new password>")
        await con.send("ngtest-pw1", "] >")


@pytest.fixture
async def real_lab(monkeypatch, tmp_path):
    from app.core.config import get_settings
    from app.services import byoi, emul_lab, vm_lab
    from app.services.byoi import ImageRegistry

    folder = Path(CHR or VJUNOS or IOS).parent
    run = Path(tempfile.mkdtemp(prefix="ngvm"))
    monkeypatch.setattr(emul_lab, "LEASE_PATH", run / "lease.lock")
    monkeypatch.setattr(emul_lab, "socket_reachable", lambda: False)
    monkeypatch.setattr(byoi, "_registry", ImageRegistry(tmp_path / "reg" / "images.json"))
    s = get_settings()
    for key, value in (("NETGEO_VM", "on"), ("NETGEO_VM_IMAGE_DIR", str(folder)), ("NETGEO_VM_STORE", str(tmp_path / "vms")),
                       ("EMUL_VM_RAM_MB", 6144), ("EMUL_VM_VCPUS", 4), ("EMUL_VM_MAX", 3)):
        monkeypatch.setattr(s, key, value)
    lab = vm_lab.VmLab()
    monkeypatch.setattr(vm_lab, "_lab", lab)
    manager = emul_lab.get_emul_lab_manager()
    monkeypatch.setattr(manager, "_lease_fd", None)
    yield lab
    await lab.shutdown_all()
    manager.release_lease()
    shutil.rmtree(run, ignore_errors=True)


async def _image(client, path: str, kind: str) -> str:
    r = await client.post("/api/emulation/images", json={"image_ref": path, "kind": kind})
    assert r.status_code == 201, r.text
    image = r.json()["id"]
    await client.post(f"/api/emulation/images/{image}/ack",
                      json={"accepted": True, "text": "test run by the image owner", "url": "https://example.invalid/eula"})
    return image


async def _node(client, pid, name, image, kind, names, **vm):
    r = await client.post("/api/nodes", json={
        "project_id": pid, "name": name, "kind": "router", "nos": "routeros", "mode": "emul",
        "vm": {"kind": kind, "image": image, "nics": len(names), **vm},
        "interfaces": [{"id": f"{name}-{n}", "node_id": "", "name": n} for n in names]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.mark.skipif(not CHR, reason="NETGEO_VM_TEST_CHR not set")
async def test_real_chr_pair_boots_links_and_keeps_config(client, real_lab):
    lab = real_lab
    pid = (await client.post("/api/projects", json={"name": "real"})).json()["id"]
    image = await _image(client, CHR, "chr")
    a = await _node(client, pid, "a", image, "chr", ["ether1", "ether2"], ram_mb=256)
    b = await _node(client, pid, "b", image, "chr", ["ether1", "ether2"], ram_mb=256)
    await client.post("/api/links", json={"project_id": pid, "a_iface": "a-ether1", "b_iface": "b-ether1"})
    for n in (a, b):
        r = await client.post(f"/api/nodes/{n}/vm/start")
        assert r.json()["state"] == "running", r.text
    ca, cb = Con(lab, a), Con(lab, b)
    for con, ip in ((ca, "10.99.0.1/30"), (cb, "10.99.0.2/30")):
        await chr_login(con)
        await con.send(f"/ip address add address={ip} interface=ether1", "] >")
    assert (await client.get(f"/api/nodes/{a}/vm")).json()["ports"][0]["connected"]
    for _ in range(5):
        if "received=3" in await ca.send("/ping 10.99.0.2 count=3", ("received=3", "received=0", "received=1",
                                                                           "received=2"), timeout=30):
            break
    else:
        raise AssertionError(ca.text()[-800:])
    stats = (await client.get(f"/api/nodes/{a}/vm")).json()
    print("REAL chr a:", {k: stats[k] for k in ("rss_mb", "disk_mb")}, stats["ports"][0])
    await client.post(f"/api/nodes/{a}/vm/stop")
    assert (await client.post(f"/api/nodes/{a}/vm/start")).json()["state"] == "running"
    ca = Con(lab, a)
    await chr_login(ca, "ngtest-pw1")
    await ca.send("/ip address print", "] >")
    assert "10.99.0.1/30" in ca.text()[-600:]


async def ios_enable(con: Con) -> None:
    """From power-on to the privileged prompt, past the setup question of an empty router."""
    con.seen = 0
    if await con.expect("[yes/no]:", "Press RETURN", timeout=400) == "[yes/no]:":
        await con.send("no", "Press RETURN", timeout=120)
    await asyncio.sleep(5)
    for _ in range(20):  # log lines bury the prompt for a while
        await con.send("")
        await asyncio.sleep(3)
        if ">" in con.text()[con.seen:]:
            break
    await con.send("enable", "#")
    await con.ask("terminal length 0", "#")


async def _cpu(lab, node: str, seconds: float = 6) -> float:
    """CPU use (% of one core) of the hypervisor that runs ``node``."""
    group = lab._live()[node].vms[node].proc.pid

    def ticks() -> int:
        total = 0
        for stat in Path("/proc").glob("[0-9]*/stat"):
            try:
                f = stat.read_text().rsplit(")", 1)[1].split()
            except OSError:
                continue
            if int(f[3]) == group or int(f[2]) == group:  # session or process group
                total += int(f[11]) + int(f[12])
        return total

    before = ticks()
    await asyncio.sleep(seconds)
    return (ticks() - before) / os.sysconf("SC_CLK_TCK") / seconds * 100


@pytest.mark.skipif(not IOS or not shutil.which("dynamips"), reason="NETGEO_VM_TEST_IOS or dynamips not set")
async def test_real_ios_pair_boots_links_and_keeps_config(client, real_lab):
    lab, started = real_lab, time.monotonic()
    pid = (await client.post("/api/projects", json={"name": "real-ios"})).json()["id"]
    image = await _image(client, IOS, "c7200")
    a = await _node(client, pid, "a", image, "c7200", ["FastEthernet0/0"], ram_mb=512)
    b = await _node(client, pid, "b", image, "c7200", ["FastEthernet0/0"], ram_mb=512)
    await client.post("/api/links", json={"project_id": pid, "a_iface": "a-FastEthernet0/0",
                                          "b_iface": "b-FastEthernet0/0"})
    for n in (a, b):
        r = await client.post(f"/api/nodes/{n}/vm/start")
        assert r.json()["state"] == "running", r.text
    ca, cb = Con(lab, a), Con(lab, b)
    for con, ip in ((ca, "10.96.0.1"), (cb, "10.96.0.2")):
        await ios_enable(con)
        for line in ("configure terminal", "no logging console", "interface FastEthernet0/0",
                     f"ip address {ip} 255.255.255.252", "no shutdown", "end"):
            await con.ask(line, "#")
    print(f"REAL ios configured after {time.monotonic() - started:.0f} s")
    for _ in range(6):
        if "!!!" in (await ca.ask("ping 10.96.0.2", "#", timeout=60), ca.text()[-400:])[1]:
            break
    else:
        raise AssertionError(ca.text()[-800:])
    busy = await _cpu(lab, a)
    for n in (a, b):
        r = await client.post(f"/api/nodes/{n}/vm/idle-pc")
        assert r.status_code == 200, r.text
    rested = await _cpu(lab, a)
    print(f"REAL ios idle-pc {r.json()['candidates'][:3]}: CPU {busy:.0f} % -> {rested:.0f} %")
    assert rested < busy / 2
    print("REAL ios a:", (await client.get(f"/api/nodes/{a}/vm")).json())
    await ca.ask("write memory", "#")
    await client.post(f"/api/nodes/{a}/vm/stop")
    assert (await client.post(f"/api/nodes/{a}/vm/start")).json()["state"] == "running"
    ca = Con(lab, a)
    await ios_enable(ca)
    await ca.ask("show running-config interface FastEthernet0/0", "#")
    assert "ip address 10.96.0.1 255.255.255.252" in ca.text()[-600:]


async def junos_cli(con: Con) -> None:
    """From the shell into the CLI; right after boot the management daemon may not answer yet. Junos keeps
    printing (auto image upgrade) while it waits, so a prompt is found in the new output, not at its end."""
    for _ in range(30):
        if "root>" in con.text()[-200:] or await con.send("cli", ("root> ", "root@:~ # "), timeout=180) == "root> ":
            return
        await asyncio.sleep(20)
    raise AssertionError(con.text()[-600:])


@pytest.mark.skipif(not CHR or not VJUNOS, reason="NETGEO_VM_TEST_CHR and NETGEO_VM_TEST_VJUNOS not set")
async def test_real_vjunos_and_chr_link(client, real_lab):
    lab = real_lab
    pid = (await client.post("/api/projects", json={"name": "real-j"})).json()["id"]
    chr_image, j_image = await _image(client, CHR, "chr"), await _image(client, VJUNOS, "vjunos-router")
    c = await _node(client, pid, "c", chr_image, "chr", ["ether1"], ram_mb=256)
    j = await _node(client, pid, "j", j_image, "vjunos-router", ["fxp0", "ge-0/0/0"], ram_mb=5120, vcpus=4)
    await client.post("/api/links", json={"project_id": pid, "a_iface": "c-ether1", "b_iface": "j-ge-0/0/0"})
    started = time.monotonic()
    for n in (j, c):
        r = await client.post(f"/api/nodes/{n}/vm/start")
        assert r.json()["state"] == "running", r.text
    cc, cj = Con(lab, c), Con(lab, j)
    await chr_login(cc)
    await cc.send("/ip address add address=10.98.0.1/30 interface=ether1", "] >")
    await cj.prompt("login:", timeout=1500, quiet=5)
    print(f"REAL vjunos login prompt after {time.monotonic() - started:.0f} s")
    await cj.send("root", ("root@:~ # ", "assword:"))
    cj.seen = 0
    await cj.expect("Auto Image Upgrade", timeout=900)  # printed once the chassis is up; a CLI before that dies
    for _ in range(4):
        try:
            await junos_cli(cj)
            await cj.send("configure", "root# ")
            await cj.send("set system root-authentication plain-text-password", "assword:")
            await cj.send("Ngtest-pw1x", "assword:")
            await cj.send("Ngtest-pw1x", "root# ")
            for line in ("delete chassis auto-image-upgrade",
                         "set interfaces ge-0/0/0 unit 0 family inet address 10.98.0.2/30"):
                await cj.send(line, "root# ")
            if await cj.send("commit and-quit", ("commit complete", "error:"), timeout=300) == "commit complete":
                break
        except AssertionError:
            pass
        await asyncio.sleep(30)  # the management daemon restarted under us: start the CLI again
    print(f"REAL vjunos committed after {time.monotonic() - started:.0f} s")
    assert "commit complete" in cj.text()[-3000:], cj.text()[-800:]
    for _ in range(40):  # the forwarding plane comes up minutes after the control plane
        if "received=3" in await cc.send("/ping 10.98.0.2 count=3", ("received=3", "received=0", "received=1",
                                                                          "received=2"), timeout=30):
            break
        await asyncio.sleep(10)
    else:
        raise AssertionError(cc.text()[-800:])
    print(f"REAL vjunos ping after {time.monotonic() - started:.0f} s", (await client.get(f"/api/nodes/{j}/vm")).json()["rss_mb"], "MB")
    await client.post(f"/api/nodes/{j}/vm/stop")
    assert (await client.post(f"/api/nodes/{j}/vm/start")).json()["state"] == "running"
    cj = Con(lab, j)
    await cj.prompt("login:", timeout=1500, quiet=5)
    await cj.send("root", "assword:")
    await cj.send("Ngtest-pw1x", ("root@:~ # ", "root> "))
    await junos_cli(cj)
    await cj.send("show configuration interfaces ge-0/0/0 | display set", "10.98.0.2/30")


@pytest.mark.skipif(not CHR or not os.environ.get("NETGEO_VM_TEST_SRL"), reason="NETGEO_VM_TEST_CHR and NETGEO_VM_TEST_SRL")
async def test_real_chr_links_to_sr_linux_through_a_tap(tmp_path):
    """A CHR VM and the user's SR Linux container: the VM's NIC meets a tap named e1-1 inside SR Linux."""
    from engine.emulation.netns_tap import open_tap
    from engine.emulation.podman_adaptor import PodmanAdaptor
    from tests.srl_live_support import remove_lab, srl_image_id

    node = "vmnos-srl-a"
    srl = PodmanAdaptor(project_id="vmnos-srl", lab_id="a", lease_guard=lambda: True, ram_budget_mb=4096,
                        image_overrides={"srl": srl_image_id()})
    run = Path(tempfile.mkdtemp(prefix="ngvm"))
    relay = Relay()
    qemu = QemuAdaptor(run, tmp_path / "vms", relay, bwrap=bwrap_path())
    try:
        await srl.spawn(Device(name="srl-a", node_id=node, nos="srl", mode="emul"))
        pid = await asyncio.to_thread(srl.netns_pid, node)  # waits until SR Linux is ready
        relay.add_tap(("tap", 0), open_tap(pid, "e1-1"))
        qemu.prepare("c", VmSpec("chr", check_disk(CHR, shutil.which("qemu-img")), 256, nics=1))
        await qemu.spawn(Device(name="c", node_id="c", nos="vm", mode="emul"))
        relay.set_links([(("c", 0), ("tap", 0))], {"c"})
        config = ("set / interface ethernet-1/1 admin-state enable\n"
                  "set / interface ethernet-1/1 subinterface 0 admin-state enable\n"
                  "set / interface ethernet-1/1 subinterface 0 ipv4 admin-state enable\n"
                  "set / interface ethernet-1/1 subinterface 0 ipv4 address 10.97.0.2/30\n"
                  "set / network-instance default interface ethernet-1/1.0\n")
        assert (await srl.push_config(node, config))["applied"]
        con = Con(type("L", (), {"relay": relay})(), "c")
        await chr_login(con)
        await con.send("/ip address add address=10.97.0.1/30 interface=ether1", "] >")
        for _ in range(10):
            if "received=3" in await con.send("/ping 10.97.0.2 count=3", ("received=3", "received=0", "received=1",
                                                                           "received=2"), timeout=30):
                break
        else:
            raise AssertionError(con.text()[-800:])
        print("REAL srl<->chr ping ok;", (await srl.command(node, "show interface ethernet-1/1"))[:300])
    finally:
        await qemu.stop("c")
        remove_lab([node], [])
        shutil.rmtree(run, ignore_errors=True)
