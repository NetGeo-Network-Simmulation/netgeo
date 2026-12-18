"""VM nodes through the API: image registration, quotas, ownership, links, console, off by default."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from app.core import native_session
from app.core.config import get_settings
from app.core.security import create_access_token
from app.services import byoi, emul_lab, vm_lab
from app.services.byoi import ImageRegistry
from app.services.vm_lab import VmLab, get_vm_lab, nic_map
from engine.emulation import vm_adaptor
from tests.vm_fakes import (
    FAKE_BWRAP,
    FAKE_DYNAMIPS,
    FAKE_IMG,
    FAKE_QEMU,
    ios_image,
    program,
    qcow2_image,
    raw_image,
)

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="VMs are Linux only")
URL = "https://vendor.example/legal"


@pytest.fixture
async def vms(monkeypatch, tmp_path):
    """The VM service on stand-in programs, in its own folders, switched on as a server would."""
    run = Path(tempfile.mkdtemp(prefix="ngvm"))
    programs, images = tmp_path / "bin", tmp_path / "images"
    programs.mkdir()
    images.mkdir()
    for name, body in (("qemu-system-x86_64", FAKE_QEMU), ("qemu-img", FAKE_IMG), ("dynamips", FAKE_DYNAMIPS)):
        program(programs, name, body)
    bwrap = program(tmp_path, "bwrap", FAKE_BWRAP)
    monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")
    monkeypatch.setattr(vm_lab, "bwrap_path", lambda: bwrap)
    (tmp_path / "kvm").touch()
    monkeypatch.setattr(vm_adaptor.QemuAdaptor, "__init__", _qemu_init(str(tmp_path / "kvm")))
    monkeypatch.setattr(emul_lab, "LEASE_PATH", run / "lease.lock")
    monkeypatch.setattr(emul_lab, "socket_reachable", lambda: False)
    monkeypatch.setattr(byoi, "_registry", ImageRegistry(tmp_path / "reg" / "images.json"))
    s = get_settings()
    for key, value in (("NETGEO_VM", "on"), ("NETGEO_VM_IMAGE_DIR", str(images)), ("NETGEO_VM_STORE", str(tmp_path / "vms")),
                       ("EMUL_VM_RAM_MB", 4096), ("EMUL_VM_VCPUS", 4), ("EMUL_VM_RAM_RESERVE_MB", 0), ("EMUL_VM_MAX", 3)):
        monkeypatch.setattr(s, key, value)
    monkeypatch.setattr(vm_lab, "available_mb", lambda: 8000)
    lab = VmLab()
    monkeypatch.setattr(vm_lab, "_lab", lab)
    lab.images = images
    manager = emul_lab.get_emul_lab_manager()
    monkeypatch.setattr(manager, "_lease_fd", None)
    yield lab
    await lab.shutdown_all()
    manager.release_lease()
    shutil.rmtree(run, ignore_errors=True)


def _qemu_init(kvm):
    real = vm_adaptor.QemuAdaptor.__init__

    def init(self, *a, **kw):
        real(self, *a, **{**kw, "kvm": kvm})
    return init


def user(name):
    return {"Authorization": "Bearer " + create_access_token(
        sub=name, role="admin", secret=get_settings().SECRET_KEY, expires_in=60)}


async def add_image(client, path, kind="chr", ack=True, **kw):
    r = await client.post("/api/emulation/images", json={"image_ref": str(path), "kind": kind}, **kw)
    if r.status_code == 201 and ack:
        await client.post(f"/api/emulation/images/{r.json()['id']}/ack",
                          json={"accepted": True, "text": "I accept", "url": URL}, **kw)
    return r


async def project(client):
    return (await client.post("/api/projects", json={"name": "p"})).json()["id"]


async def vm_node(client, pid, name, image, kind="chr", **vm):
    r = await client.post("/api/nodes", json={
        "project_id": pid, "name": name, "kind": "router", "nos": "routeros", "mode": "emul",
        "vm": {"kind": kind, "image": image, "ram_mb": 256, "nics": 2, **vm},
        "interfaces": [{"id": f"{name}-i{n}", "node_id": "", "name": f"ether{n + 1}"} for n in range(2)]})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def call(client, node, action, **kw):
    return await client.post(f"/api/nodes/{node}/vm/{action}", **kw)


# --- off unless allowed ------------------------------------------------------------------------------
async def test_off_by_default_on_a_server(client, vms, monkeypatch):
    s = get_settings()
    for mode, folder, reason in (("auto", "", "desktop app"), ("off", "/x", "switched off"), ("on", "", "NETGEO_VM_IMAGE_DIR")):
        monkeypatch.setattr(s, "NETGEO_VM", mode)
        monkeypatch.setattr(s, "NETGEO_VM_IMAGE_DIR", folder)
        host = (await client.get("/api/emulation/vms")).json()
        assert host["enabled"] is False and reason in host["reason"] and "limits" not in host
        r = await add_image(client, raw_image(vms.images / "d"))
        assert (r.status_code, r.json()["error"]["code"]) == (422, "VM_OFF")
        node = await vm_node(client, await project(client), "r", None)
        assert (await call(client, node, "start")).json()["error"]["code"] == "VM_OFF"


async def test_native_window_is_on_without_a_folder(client, vms, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_VM", "auto")
    monkeypatch.setattr(get_settings(), "NETGEO_VM_IMAGE_DIR", "")
    monkeypatch.setattr(native_session, "_secret", "x" * 32)
    assert (await client.get("/api/emulation/vms")).json()["enabled"] is True


@pytest.mark.parametrize("platform", ["win32", "darwin"])
async def test_other_systems_explain(client, vms, monkeypatch, platform):
    monkeypatch.setattr(vm_lab.sys, "platform", platform)
    host = (await client.get("/api/emulation/vms")).json()
    assert host["enabled"] is False and "Linux" in host["reason"]
    assert get_vm_lab().reap() == 0


async def test_endpoints_need_a_login(anon_client):
    for method, path in (("get", "/api/emulation/vms"), ("post", "/api/nodes/x/vm/start"), ("get", "/api/nodes/x/vm"),
                         ("delete", "/api/emulation/vms/x/disk"), ("delete", "/api/emulation/images/x")):
        assert (await getattr(anon_client, method)(path)).status_code == 401


# --- images ------------------------------------------------------------------------------------------
async def test_image_row_never_shows_or_logs_the_path(client, vms, caplog):
    caplog.set_level(logging.DEBUG)
    path = raw_image(vms.images / "chr.img")
    r = await add_image(client, path)
    assert r.status_code == 201 and r.json()["image_ref"] == "chr.img"
    listed = await client.get("/api/emulation/images")
    for text in (r.text, listed.text, caplog.text):
        assert str(vms.images) not in text
    assert (await client.delete(f"/api/emulation/images/{r.json()['id']}", headers=user("other"))).status_code == 404
    assert (await client.delete(f"/api/emulation/images/{r.json()['id']}")).status_code == 204
    assert path.exists() and (await client.get("/api/emulation/images")).json() == []


async def test_rejected_images_say_why(client, vms, tmp_path):
    outside = raw_image(tmp_path / "outside.img")
    (vms.images / "link").symlink_to(outside)
    for path, text in ((outside, "outside the image folder"), (vms.images / "link", "symbolic link"),
                       (qcow2_image(vms.images / "b.qcow2", backing=1), "depends on another file"),
                       (vms.images / "none", "no such file")):
        r = await add_image(client, path)
        assert (r.status_code, r.json()["error"]["code"]) == (422, "VM_IMAGE_REJECTED")
        assert text in r.json()["error"]["message"] and str(tmp_path) not in r.json()["error"]["message"]
    assert (await add_image(client, outside, kind="nope")).json()["error"]["code"] == "BYOI_BAD_KIND"


async def test_start_needs_an_own_acknowledged_unchanged_image(client, vms):
    pid = await project(client)
    path = raw_image(vms.images / "a.img")
    row = (await add_image(client, path, ack=False)).json()["id"]
    theirs = (await add_image(client, path, headers=user("other"))).json()["id"]
    node = await vm_node(client, pid, "r", row)
    assert (await call(client, node, "start")).json()["error"]["code"] == "BYOI_ACK_REQUIRED"
    await client.post(f"/api/emulation/images/{row}/ack", json={"accepted": True, "text": "t", "url": URL})
    for image in (None, theirs, "missing"):
        await client.patch(f"/api/nodes/{node}", json={"vm": {"kind": "chr", "image": image, "ram_mb": 256}})
        assert (await call(client, node, "start")).json()["error"]["code"] == "BYOI_IMAGE_REQUIRED"
    await client.patch(f"/api/nodes/{node}", json={"vm": {"kind": "veos", "image": row, "ram_mb": 256}})  # added as another kind
    assert (await call(client, node, "start")).json()["error"]["code"] == "BYOI_IMAGE_REQUIRED"
    await client.patch(f"/api/nodes/{node}", json={"vm": {"kind": "chr", "image": row, "ram_mb": 256}})
    path.write_bytes(b"changed")
    r = await call(client, node, "start")
    assert r.json()["error"]["code"] == "VM_IMAGE_CHANGED" and "add it again" in r.json()["error"]["message"]


async def test_bad_vm_settings_are_refused(client, vms):
    pid = await project(client)
    for vm in ({"kind": "nope", "ram_mb": 256}, {"kind": "chr", "ram_mb": 1}, {"kind": "chr", "ram_mb": 256, "nics": 99},
               {"kind": "chr", "ram_mb": 256, "nic_model": "e1000,netdev=x"}, {"kind": "chr", "ram_mb": 256, "extra": 1},
               {"kind": "c3725", "ram_mb": 128, "slots": [None, "NM-1FE-TX -H 1"]},
               {"kind": "c3725", "ram_mb": 128, "idle_pc": "0x1 -X"}, {"kind": "c3725", "ram_mb": 128, "chassis": "-x"}):
        r = await client.post("/api/nodes", json={"project_id": pid, "name": "r", "mode": "emul", "vm": vm})
        assert r.status_code == 422, vm


# --- quotas -------------------------------------------------------------------------------------------
async def test_quotas(client, vms, monkeypatch):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]

    async def code(**vm):
        node = await vm_node(client, pid, f"n{os.urandom(3).hex()}", img, **vm)
        r = await call(client, node, "start")
        error = r.json().get("error")
        return (error["code"], error["message"]) if isinstance(error, dict) else ("ok", "")

    assert (await code(ram_mb=5000))[0] == "VM_QUOTA"
    assert (await code(vcpus=5))[0] == "VM_QUOTA"
    monkeypatch.setattr(vm_lab, "available_mb", lambda: 300)
    got, text = await code()
    assert got == "VM_NO_RAM" and "300 MB are free" in text
    monkeypatch.setattr(vm_lab, "available_mb", lambda: 8000)
    with monkeypatch.context() as m:
        m.setattr(vms, "disks", lambda: [("x", "testadmin", 21 << 30)])
        assert "Erase a disk" in (await code())[1]
    assert (await code(ram_mb=1500, vcpus=4))[0] == (await code(ram_mb=1500, vcpus=4))[0] == "ok"
    assert (await code(ram_mb=1500))[0] == "VM_QUOTA"  # RAM total
    assert (await code(vcpus=1))[0] == "VM_QUOTA"  # CPU total (2 per core)
    monkeypatch.setattr(get_settings(), "EMUL_VM_VCPUS", 16)
    assert (await code())[0] == "ok"
    got, text = await code()
    assert got == "VM_QUOTA" and "limit is 3" in text  # VM count
    host = (await client.get("/api/emulation/vms")).json()
    assert host["usage"]["vms"] == 3 and host["usage"]["ram_mb"] == 3256 and host["limits"]["ram_mb"] == 4096


# --- lifecycle, ownership, links ------------------------------------------------------------------------
async def test_two_vms_link_edit_and_delete_without_restart(client, vms, monkeypatch):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a, b = await vm_node(client, pid, "a", img), await vm_node(client, pid, "b", img)
    r = await call(client, a, "start")
    assert r.status_code == 200 and r.json()["state"] == "running" and r.json()["rss_mb"] >= 1
    await call(client, b, "start")
    pids = {n: vms._live()[n].vms[n].proc.pid for n in (a, b)}
    link = (await client.post("/api/links", json={"project_id": pid, "a_iface": "a-i0", "b_iface": "b-i1"})).json()
    port = (await client.get(f"/api/nodes/{a}/vm")).json()["ports"][0]
    assert port["connected"] and port["name"] == "ether1" and port["peer"] == "b"
    assert vms.relay.ports[(a, 0)].peer is vms.relay.ports[(b, 1)]
    vms.relay.send_console(a, b"send")
    for _ in range(60):
        if b"frame:64" in vms.relay.console_text(b):
            break
        await asyncio.sleep(0.05)
    assert b"frame:64" in vms.relay.console_text(b)
    await client.patch(f"/api/links/{link['id']}", json={"status": "down"})
    assert not vms.relay.linked((a, 0))
    await client.patch(f"/api/links/{link['id']}", json={"status": "up"})
    assert vms.relay.linked((a, 0))
    await client.patch(f"/api/nodes/{a}", json={"x": 5})
    assert {n: vms._live()[n].vms[n].proc.pid for n in (a, b)} == pids  # topology edits never restart a VM
    await client.post(f"/api/lab/{pid}/rebuild")
    assert vms.is_live(a)
    r = await call(client, a, "stop")
    assert r.json()["state"] == "stopped" and not vms.relay.linked((b, 1))
    assert "stopped" in (await client.get(f"/api/nodes/{b}/vm")).json()["ports"][1]["why"]
    await client.post(f"/api/nodes/{b}/power", json={"state": "off"})
    assert not vms.is_live(b)
    assert (await call(client, b, "start")).json()["error"]["code"] == "VM_POWERED_OFF"
    await client.post(f"/api/nodes/{b}/power", json={"state": "on"})
    await call(client, b, "start")
    await client.delete(f"/api/nodes/{b}")
    assert not vms.is_live(b)
    assert [d["node_id"] for d in (await client.get("/api/emulation/vms")).json()["disks"] if d["node_id"] == b]
    assert (await client.delete(f"/api/emulation/vms/{b}/disk", headers=user("other"))).status_code == 403
    assert (await client.delete(f"/api/emulation/vms/{b}/disk")).status_code == 204
    assert (await client.delete(f"/api/emulation/vms/{b}/disk")).status_code == 404
    await call(client, a, "start")
    assert (await client.delete(f"/api/emulation/vms/{a}/disk")).json()["error"]["code"] == "VM_RUNNING"
    await client.delete(f"/api/projects/{pid}")
    assert not vms.is_live(a)


async def test_links_to_other_worlds_are_explained(client, vms):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    sim = (await client.post("/api/nodes", json={"project_id": pid, "name": "pc", "kind": "host"})).json()["id"]
    await client.post("/api/links", json={"project_id": pid, "a_iface": "a-i0", "b_iface": sim})
    await call(client, a, "start")
    assert "pc is simulated" in (await client.get(f"/api/nodes/{a}/vm")).json()["ports"][0]["why"]


async def test_another_user_cannot_touch_my_vm(client, vms):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    await call(client, a, "start")
    for action in ("start", "stop", "reload", "idle-pc"):
        r = await call(client, a, action, headers=user("other"))
        assert (r.status_code, r.json()["error"]["code"]) == (403, "VM_NOT_YOURS"), action
    r = await client.post(f"/api/lab/{pid}/emul-captures", json={"node_id": a, "interface_id": "a-i0"}, headers=user("other"))
    assert r.status_code == 403
    assert (await client.get(f"/api/nodes/{a}/vm", headers=user("other"))).json()["mine"] is False
    assert vms.is_live(a)


async def test_capture_through_the_existing_endpoints(client, vms):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    body = {"node_id": a, "interface_id": "a-i0", "duration": 1}
    assert (await client.post(f"/api/lab/{pid}/emul-captures", json=body)).json()["error"]["code"] == "VM_STOPPED"
    await call(client, a, "start")
    cap = (await client.post(f"/api/lab/{pid}/emul-captures", json=body)).json()["id"]
    await asyncio.sleep(0.2)
    vms.relay.send_console(a, b"send")
    for _ in range(40):
        status = (await client.get(f"/api/lab/{pid}/emul-captures/{cap}")).json()
        if status["state"] == "complete":
            break
        await asyncio.sleep(0.1)
    data = (await client.get(f"/api/lab/{pid}/emul-captures/{cap}/pcap")).content
    assert data[:4] == b"\xd4\xc3\xb2\xa1" and b"hellohello" in data
    assert (await client.delete(f"/api/lab/{pid}/emul-captures/{cap}")).status_code == 204


async def test_console_session_survives_lab_edits_and_ends_with_the_vm(client, vms):
    from app.store import get_repo

    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    manager = emul_lab.get_emul_lab_manager()
    byoi.acting_user.set("testadmin")
    topo = await get_repo().topology(pid)
    assert manager.pty_supported(topo, a)
    with pytest.raises(vm_lab.VmRefused, match="stopped"):
        await manager.open_pty(topo, a)
    with pytest.raises(emul_lab.SimulationError, match="interactive console"):
        await manager.command(topo, a, "show version")
    await call(client, a, "start")
    session = await manager.open_pty(topo, a)
    out = session.output()
    assert "FAKE BOOT" in await anext(out)
    await manager.destroy(pid)  # what every topology edit does to container labs
    await session.write("hi\r")
    assert "echo:hi" in await asyncio.wait_for(anext(out), 5)
    await call(client, a, "stop")
    async for _ in out:
        pass
    assert session.closed and "ended" in session.reason


async def test_export_carries_no_path(client, vms):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "secretname.img"))).json()["id"]
    await vm_node(client, pid, "a", img)
    from app.store import get_repo

    topo = (await get_repo().topology(pid)).model_dump_json()
    assert "secretname" not in topo and str(vms.images) not in topo
    for path in (f"/api/projects/{pid}/export", f"/api/projects/{pid}/archive"):
        r = await client.get(path)
        if r.status_code == 200:
            assert "secretname" not in r.text and str(vms.images) not in r.text


async def test_failed_vm_reports_why(client, vms):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    await call(client, a, "start")
    vms.relay.send_console(a, b"die")
    for _ in range(40):
        status = (await client.get(f"/api/nodes/{a}/vm")).json()
        if status["state"] == "failed":
            break
        await asyncio.sleep(0.05)
    assert status["state"] == "failed" and status["error"]
    assert (await call(client, a, "start")).json()["state"] == "running"  # starting again just works


async def test_missing_programs_are_named(client, vms, monkeypatch):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    monkeypatch.setenv("PATH", "/nonexistent")
    vms._adaptors.clear()
    host = (await client.get("/api/emulation/vms")).json()
    assert host["qemu"] is False and host["dynamips"] is False
    r = await call(client, a, "start")
    assert r.json()["error"]["code"] == "VM_BINARY_MISSING" and "not installed" in r.json()["error"]["message"]


async def test_crash_recovery_runs_before_the_first_start(client, vms):
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    await call(client, a, "start")
    proc = vms._live()[a].vms[a].proc
    vms._adaptors.clear()  # as after a crash: nothing in memory, the process still runs
    emul_lab.get_emul_lab_manager().release_lease()
    assert (await call(client, a, "start")).json()["state"] == "running"
    assert proc.poll() is not None


async def test_dynamips_through_the_api(client, vms):
    pid = await project(client)
    img = (await add_image(client, ios_image(vms.images / "i"), kind="c3725")).json()["id"]
    r1 = await vm_node(client, pid, "r1", img, kind="c3725", ram_mb=128, slots=[None, "NM-1FE-TX"])
    assert [p["name"] for p in (await call(client, r1, "start")).json()["ports"]] == [
        "FastEthernet0/0", "FastEthernet0/1", "FastEthernet1/0"]
    assert (await call(client, r1, "idle-pc")).json()["candidates"][0]["value"] == "0x60c08728"
    q = await vm_node(client, pid, "q", None)
    assert (await call(client, q, "idle-pc")).json()["error"]["code"] == "VM_UNSUPPORTED"
    # A Dynamips router and a QEMU VM share the relay: a frame from the router reaches the VM.
    disk = (await add_image(client, raw_image(vms.images / "d"))).json()["id"]
    v = await vm_node(client, pid, "v", disk)
    await call(client, v, "start")
    await client.post("/api/links", json={"project_id": pid, "a_iface": "r1-i0", "b_iface": "v-i0"})
    assert vms.relay.ports[(r1, 0)].peer is vms.relay.ports[(v, 0)]
    vms.relay.send_console(r1, b"send")
    for _ in range(60):
        if b"frame:64" in vms.relay.console_text(v):
            break
        await asyncio.sleep(0.05)
    assert b"frame:64" in vms.relay.console_text(v)


async def test_nic_map_prefers_native_names_and_leaves_management_last(client, vms):
    from app.store import get_repo

    pid = await project(client)
    nid = (await client.post("/api/nodes", json={
        "project_id": pid, "name": "j", "nos": "junos", "mode": "emul",
        "vm": {"kind": "vjunos-switch", "ram_mb": 5120, "nics": 4},
        "interfaces": [{"id": n, "node_id": "", "name": n} for n in ("eth9", "ge-0/0/1", "fxp0", "eth8", "eth7")]})).json()["id"]
    node = await get_repo().get_node(nid)
    assert nic_map(node) == {"ge-0/0/1": 2, "fxp0": 0, "eth9": 1, "eth8": 3}  # eth7 has no port left


async def test_sim_nodes_are_unchanged_by_the_field(client):
    pid = await project(client)
    node = (await client.post("/api/nodes", json={"project_id": pid, "name": "r"})).json()
    assert node["vm"] is None
    assert (await client.get(f"/api/nodes/{node['id']}/vm")).json()["error"]["code"] == "VM_NO_SETTINGS"
    patched = await client.patch(f"/api/nodes/{node['id']}", json={"vm": {"kind": "chr", "ram_mb": 256}})
    assert patched.json()["vm"]["kind"] == "chr"
    assert (await client.patch(f"/api/nodes/{node['id']}", json={"vm": None})).json()["vm"] is None
    assert json.dumps(node)


async def test_vm_to_container_link_is_a_tap_that_follows_the_container(client, vms, monkeypatch):
    import socket

    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)
    frr = (await client.post("/api/nodes", json={
        "project_id": pid, "name": "frr", "nos": "frr", "mode": "emul",
        "interfaces": [{"id": "f0", "node_id": "", "name": "eth1"}]})).json()["id"]
    link = (await client.post("/api/links", json={"project_id": pid, "a_iface": "a-i0", "b_iface": "f0"})).json()["id"]

    async def port():
        return (await client.get(f"/api/nodes/{a}/vm")).json()["ports"][0]

    class Adaptor:
        pid = 100

        def netns_pid(self, node_id):
            if self.pid is None:
                raise PermissionError("ownership")
            return self.pid

    adaptor, ends, opened = Adaptor(), [], []

    def tap(container_pid, name):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        opened.append((container_pid, name))
        ends.append(theirs)
        return ours.detach()

    monkeypatch.setattr(vm_lab, "open_tap", tap)
    manager = emul_lab.get_emul_lab_manager()
    await call(client, a, "start")
    assert "not running" in (await port())["why"]
    monkeypatch.setattr(manager, "container_lab", lambda p: (adaptor, [frr]))
    from app.store import get_repo

    await vms.sync(await get_repo().topology(pid))
    await vms.sync(await get_repo().topology(pid))  # the same container keeps its tap
    assert opened == [(100, "vm0")]
    assert (await port())["connected"] and "interface vm0" in (await port())["why"]
    vms.relay.send_console(a, b"send")
    ends[0].settimeout(3)
    assert len(await asyncio.to_thread(ends[0].recv, 2000)) == 64
    ends[0].send(b"\xff" * 12 + b"\x08\x00" + b"x" * 50)
    for _ in range(60):
        if b"frame:64" in vms.relay.console_text(a):
            break
        await asyncio.sleep(0.05)
    assert b"frame:64" in vms.relay.console_text(a)
    adaptor.pid = 200  # container rebuilt
    await vms.sync(await get_repo().topology(pid))
    assert opened[-1] == (200, "vm0")
    adaptor.pid = None  # e.g. a kind that attaches its own ports
    await vms.sync(await get_repo().topology(pid))
    assert "cannot be linked" in (await port())["why"] and not vms.relay.linked((a, 0))
    adaptor.pid = 300
    await vms.sync(await get_repo().topology(pid))
    assert vms.relay.linked((a, 0))
    await client.delete(f"/api/links/{link}")
    assert not vms._taps and not vms.relay.linked((a, 0))
    for end in ends:
        end.close()


async def test_vm_to_sr_linux_tap_takes_the_port_name(client, vms, monkeypatch):
    import socket

    from app.store import get_repo

    pid = await project(client)
    a = await vm_node(client, pid, "a", (await add_image(client, raw_image(vms.images / "a"))).json()["id"])
    srl = (await client.post("/api/nodes", json={
        "project_id": pid, "name": "srl", "nos": "srl", "mode": "emul",
        "interfaces": [{"id": "s1", "node_id": "", "name": "ethernet-1/1"}]})).json()["id"]
    await client.post("/api/links", json={"project_id": pid, "a_iface": "a-i0", "b_iface": "s1"})
    opened = []

    def tap(container_pid, name):
        opened.append(name)
        ours, _theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        opened.append(_theirs)
        return ours.detach()

    class Adaptor:
        def netns_pid(self, node_id):
            return 100

    monkeypatch.setattr(vm_lab, "open_tap", tap)
    monkeypatch.setattr(emul_lab.get_emul_lab_manager(), "container_lab", lambda p: (Adaptor(), [srl]))
    await call(client, a, "start")
    await vms.sync(await get_repo().topology(pid))
    assert opened[0] == "e1-1" and vms.relay.linked((a, 0))
    assert "interface e1-1" in (await client.get(f"/api/nodes/{a}/vm")).json()["ports"][0]["why"]
    opened[1].close()


async def test_tap_helper_refuses_bad_input():
    from engine.emulation.netns_tap import TapFailed, open_tap

    for pid, name in ((1, "vm0"), (os.getpid(), "a b"), (os.getpid(), "x" * 16), (os.getpid(), "-x"), (2**22 + 5, "vm0")):
        with pytest.raises(TapFailed):
            open_tap(pid, name)


FAKE_WIRE = """
import os, socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
s.bind(sys.argv[1])
while os.read(0, 4096):
    pass
"""


async def test_cable_to_a_cloud_node_is_a_nat_uplink(client, vms, monkeypatch, tmp_path):
    from app.store import get_repo
    from engine.emulation import cloud_nat

    wire = program(tmp_path, "netgeo-wire", FAKE_WIRE)
    program(tmp_path, "passt", "")
    monkeypatch.setenv("NETGEO_WIRE", wire)
    monkeypatch.setattr(cloud_nat, "CLEAN_ENV", {"PATH": str(tmp_path)})
    pid = await project(client)
    img = (await add_image(client, raw_image(vms.images / "a"))).json()["id"]
    a = await vm_node(client, pid, "a", img)

    async def cloud(name, uplink):
        r = await client.post("/api/nodes", json={
            "project_id": pid, "name": name, "kind": "cloud", "intent": uplink and {"uplink": uplink},
            "interfaces": [{"id": f"{name}-0", "node_id": "", "name": "eth0"}]})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    nat = await cloud("net", {"adapter": "eth0", "mode": "nat"})
    await cloud("unset", None)
    for n, name in enumerate(("net", "unset")):
        await client.post("/api/links", json={"project_id": pid, "a_iface": f"a-i{n}", "b_iface": f"{name}-0"})
    await call(client, a, "start")
    ports = (await client.get(f"/api/nodes/{a}/vm")).json()["ports"]
    assert ports[0]["connected"] and ports[0]["why"] is None
    assert not ports[1]["connected"] and "choose NAT" in ports[1]["why"]  # no internet unless asked for
    proc = vms._clouds[nat][1].proc
    await vms.sync(await get_repo().topology(pid))
    assert vms._clouds[nat][1].proc is proc  # one process per cloud node, kept

    await call(client, a, "stop")
    assert not vms._clouds and (nat, 0) not in vms.relay.ports and proc.poll() == 0  # gone with the last VM
