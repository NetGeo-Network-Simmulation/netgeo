"""The user's own VirtualBox machines as devices, against a stand-in for VBoxManage."""
from __future__ import annotations

import asyncio
import io
import json
import os
import socket
import threading

import pytest

from engine.emulation import vbox_adaptor as vbox
from engine.emulation.vm_adaptor import VmError, VmSpec
from engine.emulation.vm_images import ImageFacts
from engine.emulation.vm_relay import Relay
from engine.netstack.device import Device

A, B = "07f8f3b9-b23e-4e88-8bd5-807ae5b3ecd7", "05d0f55a-9447-4fbe-bc2d-d3e34bb94628"


class FakeBox:
    """Enough of VBoxManage: settings change only while off, a running machine takes controlvm."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.ignores_power_button = False
        self.vms = {u: {"name": n, "memory": "256", "cpus": "1", "vmstate": "poweroff", "nic1": "nat", "nic2": "bridged",
                        "bridgeadapter2": "Wi-Fi 6", "nic3": "null", "cableconnected1": "on", "cableconnected2": "on",
                        "cableconnected3": "off", "uart1": "off"} for u, n in ((A, "chr one"), (B, "chr two"))}

    def manage(self, *args, timeout=30) -> str:
        self.calls.append(args)
        if args[0] == "list":
            want = self.vms.items() if args[1] == "vms" else [(u, v) for u, v in self.vms.items() if v["vmstate"] == "running"]
            return "".join(f'"{v["name"]}" {{{u}}}\r\n' for u, v in want)
        vm = self.vms.get(args[1])
        if vm is None:
            raise VmError("VirtualBox refused: Could not find a registered machine")
        if args[0] == "showvminfo":
            return "".join(f'{k.replace("vmstate", "VMState")}="{v}"\r\n' for k, v in vm.items())
        if args[0] == "modifyvm":
            assert vm["vmstate"] in ("poweroff", "aborted"), "settings changed on a machine that is on"
            if args[2].startswith("--uart"):
                vm[args[2].lstrip("-")] = " ".join(args[3:])
                return ""
            for option, value in zip(args[2::2], args[3::2], strict=True):
                vm[option.lstrip("-") + ("." + value.split("=")[0] if "property" in option else "")] = value
        elif args[0] == "startvm":
            vm["vmstate"] = "running"
        elif args[2] == "acpipowerbutton":
            vm["vmstate"] = "running" if self.ignores_power_button else "poweroff"
        elif args[2] == "savestate":
            vm["vmstate"] = "saved"
        elif args[2].startswith("nic") and "property" not in args[2]:
            vm[args[2]] = args[3]
        return ""


@pytest.fixture
def box(monkeypatch, tmp_path):
    fake = FakeBox()
    monkeypatch.setattr(vbox, "manage", fake.manage)
    monkeypatch.setattr(vbox, "STOP_WAIT_S", 0.0)
    monkeypatch.delenv("NETGEO_WINDOWS_HELPER", raising=False)
    fake.relay = Relay()
    fake.adaptor = vbox.VirtualBoxAdaptor(tmp_path / "run", tmp_path, fake.relay)
    yield fake
    for node in list(fake.adaptor.vms):
        fake.adaptor.detach(node)


async def start(box, node, uuid, wired=(0,), nics=3):
    box.adaptor.prepare(node, VmSpec("virtualbox", ImageFacts(uuid, "virtualbox", 0, 0, uuid), 256, nics=nics, wired=wired))
    await box.adaptor.spawn(Device(name=node, node_id=node, nos="frr", mode="emul"))


def port_of(vm: dict, n: int, what: str) -> int:
    return int(vm[f"nicproperty{n}.{what}"].split("=")[1])


async def test_frames_flow_between_two_machines_and_settings_come_back(box):
    before = {u: dict(v) for u, v in box.vms.items()}
    await start(box, "a", A)
    await start(box, "b", B)
    assert box.vms[A]["nic1"] == "generic" and box.vms[A]["nic2"] == "bridged"  # no cable: the user's own setting stays
    box.relay.set_links([(("a", 0), ("b", 0))], {"a", "b"})
    ends = {}
    for uuid in (A, B):  # what VirtualBox does with a UDPTunnel
        ends[uuid] = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ends[uuid].bind(("127.0.0.1", port_of(box.vms[uuid], 1, "sport")))
        ends[uuid].settimeout(5)
    frame = b"\xff" * 12 + b"\x08\x00" + b"hello" * 10
    ends[A].sendto(frame, ("127.0.0.1", port_of(box.vms[A], 1, "dport")))
    assert ends[B].recv(2000) == frame
    for sock in ends.values():
        sock.close()
    await box.adaptor.stop("a")
    await box.adaptor.stop("b")
    for uuid, was in before.items():
        assert {k: box.vms[uuid][k] for k in was} == was


async def test_a_machine_that_stays_on_is_saved_not_cut_off_and_given_back_later(box):
    box.ignores_power_button = True
    await start(box, "a", A)
    await box.adaptor.stop("a")
    assert box.vms[A]["vmstate"] == "saved"
    assert not any("poweroff" in c for c in box.calls)
    assert box.vms[A]["nic1"] == "generic"  # locked while saved
    box.vms[A]["vmstate"] = "poweroff"
    box.adaptor.restore_all()
    assert box.vms[A]["nic1"] == "nat"


async def test_restore_keeps_the_target_of_a_bridged_adapter(box):
    await start(box, "a", A, wired=(1,))
    assert box.vms[A]["nic2"] == "generic"
    await box.adaptor.stop("a")
    assert (box.vms[A]["nic2"], box.vms[A]["bridgeadapter2"]) == ("bridged", "Wi-Fi 6")


async def test_cable_drawn_while_it_runs(box):
    await start(box, "a", A, wired=())
    box.adaptor.carrier("a", 0, False)  # no cable: nothing is touched
    assert box.vms[A]["nic1"] == "nat"
    box.adaptor.carrier("a", 2, True)
    live = [c[2:] for c in box.calls if c[0] == "controlvm"]
    assert live[0] == ("nic3", "null") and live[-2:] == [("nic3", "generic", "UDPTunnel"), ("setlinkstate3", "on")]
    count = len(box.calls)
    box.adaptor.carrier("a", 2, True)  # again: no work
    assert len(box.calls) == count
    box.vms[A]["nic3"] = "none"
    await start(box, "b", B, wired=())
    box.vms[B]["nic3"] = "none"
    box.adaptor.carrier("b", 2, True)
    assert "switched off in VirtualBox" in box.adaptor.refused["b", 2]


async def test_shut_down_in_its_own_window(box):
    await start(box, "a", A)
    assert not box.adaptor.ended("a")
    box.vms[A]["vmstate"] = "poweroff"
    box.adaptor.vms["a"].proc._checked = 0
    assert box.adaptor.ended("a")
    assert box.vms[A]["nic1"] == "nat" and not box.adaptor.vms


async def test_one_machine_is_one_device(box):
    await start(box, "a", A)
    with pytest.raises(VmError, match="already another device"):
        await start(box, "b", A)
    with pytest.raises(VmError):
        await start(box, "c", "--help")


def test_machine_list_and_names_with_quotes(box):
    assert vbox.parse_list('"my "odd" vm" {' + A + "}\r\n") == {A: 'my "odd" vm'}
    assert [(m["name"], m["adapters"]) for m in vbox.machines()] == [("chr one", 3), ("chr two", 3)]


def test_wire_between_wsl_and_windows():
    """serve_wire over two pipes: a channel is opened, and frames go both ways."""
    in_r, in_w = (os.fdopen(fd, mode, 0) for fd, mode in zip(os.pipe(), ("rb", "wb"), strict=True))
    out_r, out_w = (os.fdopen(fd, mode, 0) for fd, mode in zip(os.pipe(), ("rb", "wb"), strict=True))
    thread = threading.Thread(target=vbox.serve_wire, args=(in_r, out_w), daemon=True)
    thread.start()
    head = vbox._HEAD
    message = b'{"open": 3}'
    in_w.write(head.pack(0xFFFF, len(message)) + message)
    channel, data = vbox._read_message(out_r)
    answer = json.loads(data)
    assert (channel, answer["open"]) == (0xFFFF, 3)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as virtualbox:
        virtualbox.bind(("127.0.0.1", answer["theirs"]))
        virtualbox.settimeout(5)
        virtualbox.sendto(b"to the lab", ("127.0.0.1", answer["ours"]))
        assert vbox._read_message(out_r) == (3, b"to the lab")
        in_w.write(head.pack(3, 9) + b"to the vm")
        assert virtualbox.recv(100) == b"to the vm"
    in_w.close()
    thread.join(5)
    assert not thread.is_alive()
    with pytest.raises(EOFError):
        vbox._read_message(io.BytesIO(b"\0"))


async def test_api_offers_machines_only_to_the_desktop_app(client, monkeypatch, box, tmp_path):
    from app.core.config import get_settings
    from app.services import vm_lab

    got = (await client.get("/api/emulation/virtualbox")).json()
    assert got["machines"] == [] and "desktop app" in got["reason"]
    monkeypatch.setattr(vm_lab, "native_session_enabled", lambda: True)
    monkeypatch.setattr(vbox, "program", lambda: "VBoxManage")
    monkeypatch.setattr(get_settings(), "NETGEO_VM_STORE", str(tmp_path / "store"))
    lab = vm_lab.VmLab()
    monkeypatch.setattr(vm_lab, "_lab", lab)
    assert len((await client.get("/api/emulation/virtualbox")).json()["machines"]) == 2
    pid = (await client.post("/api/projects", json={"name": "v"})).json()["id"]
    ids = []
    for name, uuid in (("a", A), ("b", B)):
        r = await client.post("/api/nodes", json={
            "project_id": pid, "name": name, "kind": "router", "nos": "routeros", "mode": "emul",
            "vm": {"kind": "virtualbox", "image": uuid, "ram_mb": 256, "nics": 3},
            "interfaces": [{"id": f"{name}-1", "node_id": "", "name": "ether1"}]})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
    link = (await client.post("/api/links", json={"project_id": pid, "a_iface": "a-1", "b_iface": "b-1"})).json()["id"]
    for node in ids:
        r = await client.post(f"/api/nodes/{node}/vm/start")
        assert r.status_code == 200 and r.json()["state"] == "running", r.text
    status = (await client.get(f"/api/nodes/{ids[0]}/vm")).json()
    assert status["ports"][0] | {"rx": 0, "tx": 0} == status["ports"][0] and status["ports"][0]["connected"]
    await client.delete(f"/api/links/{link}")
    assert ("controlvm", A, "setlinkstate1", "off") in box.calls
    box.vms[A]["vmstate"] = "poweroff"  # shut down in its own window
    lab._adaptors["virtualbox"].vms[ids[0]].proc._checked = 0
    got = (await client.get(f"/api/nodes/{ids[0]}/vm")).json()
    assert got["state"] == "stopped" and got["error"] is None
    monkeypatch.setattr(box, "ignores_power_button", True)
    got = (await client.post(f"/api/nodes/{ids[1]}/vm/stop")).json()
    assert got["state"] == "stopped" and "VirtualBox saved it" in got["error"]
    monkeypatch.setattr(box, "ignores_power_button", False)
    assert (await client.post(f"/api/nodes/{ids[1]}/vm/start")).json()["error"] is None
    await client.delete(f"/api/nodes/{ids[1]}")  # answers at once, the machine shuts down behind it
    for _ in range(50):
        if box.vms[B]["nic1"] == "nat":
            break
        await asyncio.sleep(0.05)
    assert box.vms[B]["vmstate"] == "poweroff" and box.vms[B]["nic1"] == "nat"


async def _console_text(box, node, want: bytes) -> bytes:
    for _ in range(100):
        if want in (text := box.relay.console_text(node)):
            return text
        await asyncio.sleep(0.05)
    return box.relay.console_text(node)


async def test_the_serial_port_is_the_console_and_is_given_back(box):
    await start(box, "r1", A)
    vm = box.vms[A]
    assert vm["uart1"] == "0x3F8 4" and vm["uart-mode1"].startswith("tcpclient 127.0.0.1:")
    with pytest.raises(VmError, match="no serial line"):       # VirtualBox has not connected yet
        box.adaptor.open_serial("r1")
    with socket.create_connection(("127.0.0.1", int(vm["uart-mode1"].rsplit(":", 1)[1])), timeout=5) as line:
        line.sendall(b"MikroTik Login: ")
        assert b"Login" in await _console_text(box, "r1", b"Login")
        session = box.adaptor.open_serial("r1")
        assert b"Login" in session.pending
        session.sock.sendall(b"admin\r")
        assert await asyncio.to_thread(line.recv, 100) == b"admin\r"
        session.sock.close()
        await box.adaptor.stop("r1")
    assert vm["uart1"] == "off" and not box.relay.consoles


async def test_a_serial_port_the_user_set_up_is_left_alone(box):
    box.vms[A]["uart1"] = "0x3f8,4"
    await start(box, "r1", A)
    assert box.vms[A]["uart1"] == "0x3f8,4" and "uart-mode1" not in box.vms[A]
    with pytest.raises(VmError, match="first serial port is in use"):
        box.adaptor.open_serial("r1")


@pytest.mark.skipif(not hasattr(socket, "AF_UNIX") or os.name == "nt", reason="the engine's end runs on Linux")
def test_the_serial_line_crosses_the_helper(tmp_path):
    import sys
    from pathlib import Path

    script = tmp_path / "helper.py"
    script.write_text(f"import sys; sys.path.insert(0, {str(Path(vbox.__file__).parents[2])!r})\n"
                      "from engine.emulation.vbox_adaptor import serve_wire\nserve_wire(sys.stdin.buffer, sys.stdout.buffer)\n")
    wire = vbox.RemoteWire([sys.executable, str(script)])
    try:
        ours, port = wire.line()
        ours.setblocking(True)
        ours.settimeout(5)
        with socket.create_connection(("127.0.0.1", port), timeout=5) as line:
            line.sendall(b"boot text" * 20000)
            got = b""
            while len(got) < 180000:
                got += ours.recv(65536)
            assert got == b"boot text" * 20000
            ours.sendall(b"ls\r")
            line.settimeout(5)
            assert line.recv(10) == b"ls\r"
        frames, _mine, _theirs = wire.open()   # frames still pass next to it
        assert frames.type == socket.SOCK_SEQPACKET
    finally:
        wire.close()
