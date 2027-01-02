"""Virtual machine nodes (QEMU, Dynamips) that run the user's own NOS image.

Sits beside the container lab of :mod:`app.services.emul_lab` and shares its lease, BYOI registry, console and
capture paths. Unlike a container lab a VM has its own start/stop: it takes minutes to boot, so editing the
topology only re-plugs cables. Every call acts as the signed-in user and only on VMs that user started.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import sys
from pathlib import Path

from app.core.config import get_settings
from app.core.native_session import native_session_enabled
from app.exceptions.base import NotFound, SimulationError
from app.models import LinkStatus, Node, NodeKind, NodeMode, Topology
from app.services import byoi
from engine.emulation import vbox_adaptor
from engine.emulation.cloud_nat import CloudFailed, CloudNat
from engine.emulation.kinds import KINDS
from engine.emulation.netns_tap import TapFailed, open_tap
from engine.emulation.vm_adaptor import (
    DynamipsAdaptor,
    QemuAdaptor,
    VmAdaptor,
    VmError,
    VmSpec,
    available_mb,
    bwrap_argv,
    bwrap_path,
    reap_orphans,
    vm_id,
)
from engine.emulation.vm_images import ImageFacts
from engine.emulation.vm_kinds import VM_KINDS, port_names
from engine.emulation.vm_relay import PortKey, Relay
from engine.netstack.device import Device

logger = logging.getLogger(__name__)

OVERHEAD_MB = 150  # QEMU's own memory beside the guest RAM (about 60-120 MB measured on RouterOS)


class VmRefused(SimulationError):
    """A VM request was refused; ``code`` says why, the message is for the user."""


def is_vm(node: Node) -> bool:
    return node.vm is not None and node.mode == NodeMode.emul


def vm_enabled() -> str | None:
    """None when VMs may run here, else the reason in plain words."""
    settings = get_settings()
    if not sys.platform.startswith("linux"):
        if sys.platform == "win32":
            return "Virtual machines run in Linux: choose your WSL system in Settings > Runtime."
        return "Virtual machines need Linux with KVM; on this system use simulated devices."
    if settings.NETGEO_VM == "off":
        return "Virtual machines are switched off on this installation."
    if settings.NETGEO_VM == "on":
        if not settings.NETGEO_VM_IMAGE_DIR and not native_session_enabled():
            return "Virtual machines need NETGEO_VM_IMAGE_DIR on a server: ask the administrator."
        return None
    if not native_session_enabled():
        return "Virtual machines run only in the desktop app; a server administrator can enable them."
    return None


def vbox_enabled() -> str | None:
    """None when the user's VirtualBox machines may be used here: only by the desktop app, never by a server."""
    if not native_session_enabled():
        return "VirtualBox machines can be used only in the desktop app."
    return None if vbox_adaptor.program() else "VirtualBox is not installed on this computer."


def sandboxed(argv: list[str], image: str) -> list[str]:
    """``argv`` (a qemu-img call) confined to read ``image``, when bubblewrap is available."""
    bwrap = bwrap_path()
    return bwrap_argv(bwrap, argv, [image], [], "/") if bwrap else argv


def nic_map(node: Node) -> dict[str, int]:
    """Interface id -> VM port: by the port's native name when it matches, the rest in order."""
    vm = node.vm
    names = port_names(vm.kind, vm.nics, vm.chassis, vm.slots, vm.wics)
    free = dict(enumerate(names))
    out: dict[str, int] = {}
    wired = [i for i in node.interfaces if i.type != "wifi"]
    for iface in wired:
        nic = next((n for n, name in free.items() if name.lower() == iface.name.lower()), None)
        if nic is not None:
            out[iface.id] = nic
            del free[nic]
    data_first = sorted(free, key=lambda n: names[n] in ("fxp0", "Management1"))  # management ports last
    for iface in sorted((i for i in wired if i.id not in out), key=lambda i: i.peer_link_id is None):
        if not data_first:
            break
        out[iface.id] = data_first.pop(0)
    return out


def _tree_bytes(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_blocks * 512
            except OSError:
                continue
    return total


def _group_rss_mb(pgid: int) -> int:
    pages = 0
    for entry in os.scandir("/proc"):
        if entry.name.isdigit():
            try:
                stat = Path(entry.path, "stat").read_text().rsplit(")", 1)[1].split()
                if int(stat[2]) == pgid:
                    pages += int(stat[21])
            except (OSError, IndexError, ValueError):
                continue
    return pages * os.sysconf("SC_PAGE_SIZE") // (1 << 20)


class VmLab:
    def __init__(self) -> None:
        self.relay = Relay()
        self._adaptors: dict[str, VmAdaptor] = {}
        self._lock = asyncio.Lock()
        self._sync_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._owner: dict[str, str] = {}  # node id -> user who started it
        self._project: dict[str, str] = {}
        self._errors: dict[str, str] = {}
        self._taps: dict[str, tuple[str, int, str]] = {}  # container interface id -> (project, container pid, tap name)
        self._tap_errors: dict[str, str] = {}  # also the reason a cable to a cloud node stays out
        self._clouds: dict[str, tuple[str, CloudNat]] = {}  # cloud node id -> (project, its uplink process)

    # --- wiring --------------------------------------------------------------------------------
    @staticmethod
    def run_root() -> Path:
        from app.services import emul_lab

        if emul_lab.LEASE_PATH is None:
            raise VmRefused("Virtual machines need Linux.", code="VM_OFF")
        return emul_lab.LEASE_PATH.parent / "netgeo-vm"

    @staticmethod
    def data_root() -> Path:
        return Path(get_settings().NETGEO_VM_STORE).expanduser()

    def adaptor(self, kind: str) -> VmAdaptor:
        engine = VM_KINDS[kind].engine
        if engine == "virtualbox" and engine not in self._adaptors:
            root = self.data_root()
            vbox = self._adaptors[engine] = vbox_adaptor.VirtualBoxAdaptor(root / "virtualbox", root, self.relay)
            vbox.restore_all()
        if engine not in self._adaptors:
            cls = QemuAdaptor if engine == "qemu" else DynamipsAdaptor
            self._adaptors[engine] = cls(self.run_root(), self.data_root(), self.relay, bwrap=bwrap_path())
        return self._adaptors[engine]

    def _live(self) -> dict[str, VmAdaptor]:
        return {nid: a for a in self._adaptors.values() for nid in a.vms}

    def is_live(self, node_id: str) -> bool:
        return node_id in self._live()

    def has_project(self, project_id: str) -> bool:
        return (project_id in self._project.values() or any(t[0] == project_id for t in self._taps.values())
                or any(c[0] == project_id for c in self._clouds.values()))

    def reap(self) -> int:
        """Kill VMs left by a crash; called with the emulation lease held."""
        if not sys.platform.startswith("linux"):
            return 0
        return reap_orphans(self.run_root(), frozenset(i for a in self._adaptors.values() for i in a.live_ids()))

    def _node(self, topo: Topology, node_id: str) -> Node:
        node = next((n for n in topo.nodes if n.id == node_id), None)
        if node is None:
            raise NotFound("device not found in this project")
        if not is_vm(node):
            raise VmRefused("this device has no virtual machine", code="VM_NO_SETTINGS")
        return node

    def _mine(self, node_id: str) -> str:
        """The signed-in user; refuses a VM somebody else started."""
        user = byoi.acting_user.get()
        if not user:
            raise VmRefused("sign in first", code="VM_NOT_YOURS", status_code=403)
        if self._owner.get(node_id, user) != user:
            raise VmRefused("another user started this VM", code="VM_NOT_YOURS", status_code=403)
        return user

    # --- limits --------------------------------------------------------------------------------
    @staticmethod
    def limits() -> dict[str, int]:
        s = get_settings()
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1 << 20) if hasattr(os, "sysconf") else 0
        return {"vms": s.EMUL_VM_MAX, "ram_mb": s.EMUL_VM_RAM_MB or total * 6 // 10,
                "vcpus": s.EMUL_VM_VCPUS or os.cpu_count() or 1, "disk_mb": s.EMUL_VM_DISK_GB * 1024,
                "host_ram_mb": total}

    def usage(self, user: str) -> dict[str, int]:
        mine = [a.vms[n].spec for n, a in self._live().items()
                if a.name != "virtualbox" and self._owner.get(n) == user and a.running(n)]
        return {"vms": len(mine), "ram_mb": sum(s.ram_mb for s in mine), "vcpus": sum(s.vcpus for s in mine),
                "disk_mb": sum(b for _, o, b in self.disks() if o == user) >> 20}

    def disks(self) -> list[tuple[str, str, int]]:
        """(node id, owner, bytes) of every saved disk."""
        out = []
        root = self.data_root()
        for path in sorted(root.glob("*.json")) if root.is_dir() else []:
            try:
                meta = json.loads(path.read_text())
                out.append((str(meta["node"]), str(meta.get("owner", "")),
                             _tree_bytes(path.with_suffix("")) + _tree_bytes(root / "dynamips" / path.stem)))
            except (OSError, ValueError, KeyError):
                continue
        return out

    def _check_quota(self, user: str, node: Node) -> int:
        """Refuse what does not fit; returns how large this VM's files may grow."""
        limit, used, vm = self.limits(), self.usage(user), node.vm
        if used["vms"] + 1 > limit["vms"]:
            raise VmRefused(f"You already run {used['vms']} virtual machines, the limit is {limit['vms']}. Stop one first.",
                            code="VM_QUOTA", status_code=429)
        if used["ram_mb"] + vm.ram_mb > limit["ram_mb"]:
            raise VmRefused(f"Not enough RAM in your limit: {used['ram_mb']} MB in use + {vm.ram_mb} MB for this VM is "
                            f"more than {limit['ram_mb']} MB.", code="VM_QUOTA", status_code=429)
        if vm.vcpus > limit["vcpus"] or used["vcpus"] + vm.vcpus > limit["vcpus"] * 2:
            raise VmRefused(f"Too many CPUs: this VM asks for {vm.vcpus}, your VMs already use {used['vcpus']}, and the "
                            f"limit is {limit['vcpus']} per VM and {limit['vcpus'] * 2} in total.", code="VM_QUOTA",
                            status_code=429)
        free = available_mb()
        need = vm.ram_mb + OVERHEAD_MB + get_settings().EMUL_VM_RAM_RESERVE_MB
        if free is not None and need > free:
            raise VmRefused(f"Not enough free memory on this computer: {free} MB are free and this VM needs about {need} "
                            "MB. Close other programs or lower its RAM.", code="VM_NO_RAM")
        left = limit["disk_mb"] - used["disk_mb"]
        if left < 64:
            raise VmRefused(f"Your saved VM disks already use {used['disk_mb']} MB of {limit['disk_mb']} MB. Erase a disk "
                            "you no longer need.", code="VM_QUOTA", status_code=429)
        return (left << 20) + sum(b for n, _, b in self.disks() if n == node.id)

    # --- lifecycle -----------------------------------------------------------------------------
    async def start(self, topo: Topology, node_id: str) -> dict:
        from app.services.emul_lab import get_emul_lab_manager

        node = self._node(topo, node_id)
        vbox = VM_KINDS[node.vm.kind].engine == "virtualbox"
        if reason := vbox_enabled() if vbox else vm_enabled():
            raise VmRefused(reason, code="VM_OFF")
        user = self._mine(node_id)
        if node.power_state == "off":
            raise VmRefused("The device is powered off; switch it on first.", code="VM_POWERED_OFF")
        if vbox:
            await self._start_vbox(topo, node, user)
            await self.sync(topo)
            return await asyncio.to_thread(self.status, topo, node_id)
        async with self._lock:
            manager = get_emul_lab_manager()
            if not manager._holds_lease():
                await manager.reconcile_stale()
            image = byoi.get_registry().vm_image(user, node.vm.image, node.vm.kind)
            adaptor = self.adaptor(node.vm.kind)
            limit = await asyncio.to_thread(self._check_quota, user, node)
            self._errors.pop(node_id, None)
            v = node.vm
            adaptor.prepare(node_id, VmSpec(
                kind=v.kind, image=image, ram_mb=v.ram_mb, vcpus=v.vcpus, nic_model=v.nic_model, nics=v.nics,
                disk_bus=v.disk_bus, chassis=v.chassis, slots=list(v.slots), wics=list(v.wics), idle_pc=v.idle_pc,
                owner=user, max_file_bytes=limit))
            self._owner[node_id], self._project[node_id] = user, topo.project.id
            try:
                await adaptor.spawn(Device(name=node.name, node_id=node_id, nos=str(node.nos), mode="emul"))
            except VmError as exc:
                self._drop(node_id)
                self._errors[node_id] = str(exc)
                raise VmRefused(str(exc), code=exc.code) from None
            except OSError as exc:
                logger.warning("vm %s did not start: %r", vm_id(node_id), exc)
                self._drop(node_id)
                raise VmRefused("The VM could not be started.", code="VM_FAILED") from None
            byoi.audit.info("vm.start user=%s kind=%s vm=%s", user, v.kind, vm_id(node_id))
        await self.sync(topo)
        return self.status(topo, node_id)

    async def _start_vbox(self, topo: Topology, node: Node, user: str) -> None:
        linked = {i for link in topo.links if link.status == LinkStatus.up for i in (link.a_iface, link.b_iface)}
        wired = tuple(sorted(nic for iface, nic in nic_map(node).items() if iface in linked))
        uuid = node.vm.image or ""
        async with self._lock:
            adaptor = await asyncio.to_thread(self.adaptor, node.vm.kind)
            self._errors.pop(node.id, None)
            adaptor.prepare(node.id, VmSpec(kind=node.vm.kind, image=ImageFacts(uuid, "virtualbox", 0, 0, uuid),
                                            ram_mb=node.vm.ram_mb, nics=node.vm.nics, owner=user, wired=wired))
            self._owner[node.id], self._project[node.id] = user, topo.project.id
            try:
                await adaptor.spawn(Device(name=node.name, node_id=node.id, nos=str(node.nos), mode="emul"))
            except (VmError, OSError) as exc:
                self._drop(node.id)
                self._errors[node.id] = why = str(exc) if isinstance(exc, VmError) else "The machine could not be started."
                raise VmRefused(why, code=getattr(exc, "code", "VM_FAILED")) from None
            byoi.audit.info("vm.start user=%s kind=virtualbox vm=%s", user, vm_id(node.id))

    async def stop(self, topo: Topology, node_id: str) -> dict:
        self._node(topo, node_id)
        self._mine(node_id)
        await self._stop(node_id)
        await self.sync(topo)
        return self.status(topo, node_id)

    async def _stop(self, node_id: str) -> None:
        adaptor = self._live().get(node_id)
        if adaptor is not None:
            await adaptor.stop(node_id)
            if adaptor.name == "virtualbox" and node_id in adaptor.saved:
                adaptor.saved.discard(node_id)
                self._errors[node_id] = ("The machine did not shut down when asked, so VirtualBox saved it. The next start "
                                         "continues where it was.")
        self._drop(node_id)

    def _drop(self, node_id: str) -> None:
        self._owner.pop(node_id, None)
        self._project.pop(node_id, None)

    async def reload(self, topo: Topology, node_id: str) -> dict:
        self._node(topo, node_id)
        self._mine(node_id)
        adaptor = self._live().get(node_id)
        if adaptor is None:
            raise VmRefused("The VM is stopped.", code="VM_STOPPED")
        try:
            await adaptor.reload(node_id)
        except (VmError, OSError) as exc:
            raise VmRefused(str(exc) if isinstance(exc, VmError) else "The VM did not answer.", code="VM_FAILED") from exc
        await self.sync(topo)
        return self.status(topo, node_id)

    async def find_idle_pc(self, topo: Topology, node_id: str) -> list[dict]:
        node = self._node(topo, node_id)
        self._mine(node_id)
        if VM_KINDS[node.vm.kind].engine != "dynamips":
            raise VmRefused("Idle-PC exists only for Dynamips routers.", code="VM_UNSUPPORTED")
        try:
            return await self.adaptor(node.vm.kind).find_idle_pc(node_id)
        except VmError as exc:
            raise VmRefused(str(exc), code=exc.code) from None

    async def erase_disk(self, node_id: str) -> None:
        """Delete a saved disk for good (the device may already be gone from its project)."""
        user = self._mine(node_id)
        owner = next((o for n, o, _ in self.disks() if n == node_id), None)
        if owner is None:
            raise NotFound("no saved disk for this device")
        if owner != user:
            raise VmRefused("this disk belongs to another user", code="VM_NOT_YOURS", status_code=403)
        if node_id in self._live():
            raise VmRefused("Stop the VM before erasing its disk.", code="VM_RUNNING")
        for folder in (self.data_root() / vm_id(node_id), self.data_root() / "dynamips" / vm_id(node_id)):
            await asyncio.to_thread(shutil.rmtree, folder, True)
        (self.data_root() / f"{vm_id(node_id)}.json").unlink(missing_ok=True)

    async def stop_project(self, project_id: str) -> None:
        for node_id in [n for n, p in self._project.items() if p == project_id]:
            await self._stop(node_id)
        for iface_id in [i for i, t in self._taps.items() if t[0] == project_id]:
            self._untap(iface_id)
        for node_id in [n for n, c in self._clouds.items() if c[0] == project_id]:
            self._uncloud(node_id)

    async def shutdown_all(self) -> None:
        """NetGeo ends. VirtualBox machines are the user's own and have their own window: they stay as they are, and
        their adapters are given back at the next start (``restore_all``)."""
        if vbox := self._adaptors.pop("virtualbox", None):
            for node_id in list(vbox.vms):
                vbox.detach(node_id)
                self._drop(node_id)
        await asyncio.gather(*(self._stop(n) for n in list(self._live())), return_exceptions=True)
        for node_id in list(self._clouds):
            self._uncloud(node_id)

    # --- links ---------------------------------------------------------------------------------
    async def sync(self, topo: Topology) -> None:
        """Bring running VMs in line with the project: stop removed ones, plug and unplug cables."""
        async with self._sync_lock:
            await self._sync(topo)

    async def _sync(self, topo: Topology) -> None:
        pid = topo.project.id
        mine = {n for n, p in self._project.items() if p == pid}
        if not mine and not self.has_project(pid):
            return
        nodes = {n.id: n for n in topo.nodes}
        for node_id in list(mine):
            node = nodes.get(node_id)
            if node is None or not is_vm(node) or node.power_state == "off":
                if (adaptor := self._live().get(node_id)) and adaptor.name == "virtualbox":
                    task = asyncio.create_task(self._stop(node_id))  # its shutdown takes up to half a minute
                    self._tasks.add(task)
                    task.add_done_callback(self._tasks.discard)
                else:
                    await self._stop(node_id)
                mine.discard(node_id)
        live = self._live()
        owner = {i.id: n.id for n in topo.nodes for i in n.interfaces}
        maps = {n: nic_map(nodes[n]) for n in mine if n in live}
        pairs, wanted, clouds = [], set(), set()
        for link in topo.links:
            if link.status != LinkStatus.up:
                continue
            ends = [(owner.get(i), maps.get(owner.get(i), {}).get(i)) for i in (link.a_iface, link.b_iface)]
            if all(nic is not None for _, nic in ends):
                pairs.append((ends[0], ends[1]))
            elif any(nic is not None for _, nic in ends):
                vm_end, iface_id = (ends[0], link.b_iface) if ends[0][1] is not None else (ends[1], link.a_iface)
                peer = nodes.get(owner.get(iface_id, ""))
                if peer and peer.kind == NodeKind.cloud:
                    if peer.id in clouds:
                        self._tap_errors[iface_id] = f"{peer.name} takes one cable only"
                    elif key := await asyncio.to_thread(self._cloud, pid, peer, iface_id):
                        clouds.add(peer.id)
                        pairs.append((vm_end, key))
                elif peer and peer.mode == NodeMode.emul and not is_vm(peer):
                    wanted.add(iface_id)
                    if key := await asyncio.to_thread(self._tap, pid, peer, iface_id):
                        pairs.append((vm_end, key))
        for iface_id in [i for i, t in self._taps.items() if t[0] == pid and i not in wanted]:
            self._untap(iface_id)
        for node_id in [n for n, c in self._clouds.items() if c[0] == pid and n not in clouds]:
            self._uncloud(node_id)
        self.relay.set_links(pairs, mine)
        await asyncio.to_thread(self._carriers, [n for n in maps])

    def _tap(self, project_id: str, node: Node, iface_id: str) -> PortKey | None:
        """The relay port of a container interface, made on first use (and again after the container restarts)."""
        from app.services.emul_lab import get_emul_lab_manager

        lab = get_emul_lab_manager().container_lab(project_id)
        if lab is None or node.id not in lab[1]:
            self._untap(iface_id)
            self._tap_errors[iface_id] = f"{node.name} (container) is not running; open its console to start it"
            return None
        try:
            pid = lab[0].netns_pid(node.id)
        except Exception:  # noqa: BLE001 - podman, ownership or kind: the cable just stays out
            self._untap(iface_id)
            self._tap_errors[iface_id] = f"a {node.nos} container cannot be linked to a VM yet"
            return None
        key = (f"tap:{iface_id}", 0)
        known = self._taps.get(iface_id)
        if known and known[1] == pid and key in self.relay.ports:
            return key
        self._untap(iface_id)
        used = {t[2] for t in self._taps.values() if t[1] == pid}
        spec, iface = KINDS.get(str(node.nos)), next((i for i in node.interfaces if i.id == iface_id), None)
        try:  # a kind that names its own ports (SR Linux: e1-N) sees the tap under that name
            name = spec.port_name(iface.name) if spec and spec.port_name and iface else None
        except ValueError:
            self._tap_errors[iface_id] = f"{iface.name} is not a data port of {node.name}"
            return None
        name = name or next(f"vm{n}" for n in range(len(used) + 1) if f"vm{n}" not in used)  # podman owns ethN
        try:
            self.relay.add_tap(key, open_tap(pid, name))
        except (TapFailed, OSError) as exc:
            self._tap_errors[iface_id] = str(exc) if isinstance(exc, TapFailed) else "the container is gone"
            return None
        self._taps[iface_id] = (project_id, pid, name)
        self._tap_errors.pop(iface_id, None)
        return key

    def _untap(self, iface_id: str) -> None:
        self._taps.pop(iface_id, None)
        self.relay.remove_port((f"tap:{iface_id}", 0))

    def _cloud(self, project_id: str, node: Node, iface_id: str) -> PortKey | None:
        """The relay port of a cloud node's NAT uplink, made on first use (and again if its process died)."""
        uplink = (node.intent or {}).get("uplink")
        mode = uplink.get("mode") if isinstance(uplink, dict) else None
        if mode != "nat" or node.power_state == "off":  # the internet only when it was asked for
            self._uncloud(node.id)
            self._tap_errors[iface_id] = (f"{node.name} is powered off" if node.power_state == "off" else
                                          "bridge mode is not available yet, choose NAT" if mode == "bridge" else
                                          f"choose NAT in the properties of {node.name}")
            return None
        key = (node.id, 0)
        known = self._clouds.get(node.id)
        if known and known[1].alive() and key in self.relay.ports:
            return key
        self._uncloud(node.id)
        try:
            nat = CloudNat(self.run_root())
        except (CloudFailed, OSError) as exc:
            self._tap_errors[iface_id] = str(exc) if isinstance(exc, CloudFailed) else "the cloud uplink could not be made"
            return None
        self._clouds[node.id] = (project_id, nat)
        try:
            self.relay.add_port(key, nat.local, nat.remote)
        except OSError:
            self._uncloud(node.id)
            self._tap_errors[iface_id] = "the cloud uplink could not be made"
            return None
        self._tap_errors.pop(iface_id, None)
        return key

    def _uncloud(self, node_id: str) -> None:
        self.relay.remove_port((node_id, 0))
        if known := self._clouds.pop(node_id, None):
            known[1].close()

    def _carriers(self, node_ids: list[str]) -> None:
        live = self._live()
        for node_id in node_ids:
            if adaptor := live.get(node_id):
                for nic in range(adaptor.vms[node_id].ports):
                    adaptor.carrier(node_id, nic, self.relay.linked((node_id, nic)))

    # --- views ---------------------------------------------------------------------------------
    def status(self, topo: Topology, node_id: str) -> dict:
        node = self._node(topo, node_id)
        adaptor = self._live().get(node_id)
        vbox = adaptor is not None and adaptor.name == "virtualbox"
        if vbox and adaptor.ended(node_id):  # shut down in its own window
            self._drop(node_id)
            adaptor = None
        state, error, rss = "stopped", self._errors.get(node_id), None
        boot = adaptor.vms[node_id].proc.pid if adaptor else None
        if adaptor is not None:
            if adaptor.running(node_id):
                state, error, rss = "running", None, None if vbox else _group_rss_mb(adaptor.vms[node_id].proc.pid)
            else:
                state, error = "failed", str(adaptor.failure(adaptor.vms[node_id]))
        names = port_names(node.vm.kind, node.vm.nics, node.vm.chassis, node.vm.slots, node.vm.wics)
        by_nic = {nic: i for i, nic in nic_map(node).items()}
        ifaces = {i.id: i for i in node.interfaces}
        peers = {i.id: n for n in topo.nodes for i in n.interfaces}
        ends = {a: b for link in topo.links for a, b in ((link.a_iface, link.b_iface), (link.b_iface, link.a_iface))}
        ports = []
        for nic, name in enumerate(names):
            iface = ifaces.get(by_nic.get(nic, ""))
            peer = peers.get(ends.get(iface.id, "")) if iface else None
            port = self.relay.ports.get((node_id, nic))
            why, peer_iface = None, ends.get(iface.id) if iface else None
            if peer_iface in self._taps and port and port.peer:
                why = f"in {peer.name} this link is interface {self._taps[peer_iface][2]}"
            elif peer is not None and peer.kind == NodeKind.cloud and not (port and port.peer):
                why = self._tap_errors.get(peer_iface) if state == "running" else None
            elif peer is not None and not (port and port.peer):
                why = (f"{peer.name} is simulated; traffic between a VM and a simulated device is not possible yet"
                       if peer.mode != NodeMode.emul else
                       (self._tap_errors.get(peer_iface) if state == "running" else None)
                       if not is_vm(peer) else f"{peer.name} is stopped, or the link is down" if state == "running" else None)
            if adaptor is not None and vbox and (refused := adaptor.refused.get((node_id, nic))):
                why = refused
            ports.append({"nic": nic, "name": name, "interface_id": iface.id if iface else None,
                          "interface": iface.name if iface else None, "peer": peer.name if peer else None,
                          "connected": bool(port and port.peer), "why": why,
                          "rx": port.tx if port else 0, "tx": port.rx if port else 0, "drops": port.drops if port else 0})
        disk = next((b for n, _, b in self.disks() if n == node_id), 0)
        owner = self._owner.get(node_id)
        return {"node_id": node_id, "state": state, "error": error, "ports": ports, "disk_mb": round(disk / (1 << 20), 1),
                "rss_mb": rss, "boot": boot, "mine": owner is None or owner == byoi.acting_user.get()}

    def host(self, user: str) -> dict:
        """Everything the UI needs to offer (or explain) VMs on this computer."""
        reason = vm_enabled()
        kinds = [{"key": k, "label": v.label, "engine": v.engine, "nos": v.nos, "ram_mb": v.ram_mb, "vcpus": v.vcpus,
                  "nic_model": v.nic_model, "nics": v.nics, "disk_bus": v.disk_bus, "vendor_url": v.vendor_url,
                  "doc": v.doc, "verified": v.verified, "note": v.note, **_dynamips_choices(k)}
                 for k, v in VM_KINDS.items()]
        out: dict = {"enabled": reason is None, "reason": reason, "kinds": kinds, "virtualbox": {"reason": vbox_enabled()}}
        if reason is None:
            kvm = ("ok" if os.access("/dev/kvm", os.R_OK | os.W_OK)
                   else "denied" if os.path.exists("/dev/kvm") else "missing")
            out |= {"qemu": bool(shutil.which(QemuAdaptor.binary) and shutil.which("qemu-img")), "kvm": kvm,
                    "dynamips": bool(shutil.which(DynamipsAdaptor.binary)), "sandbox": bool(bwrap_path()),
                    "free_ram_mb": available_mb(), "limits": self.limits(), "usage": self.usage(user),
                    "disks": [{"node_id": n, "mb": round(b / (1 << 20), 1), "running": n in self._live()}
                              for n, o, b in self.disks() if o == user]}
        return out

    # --- console and capture (same shapes as the container lab) -----------------------------------
    def open_console(self, topo: Topology, node_id: str):
        self._node(topo, node_id)
        self._mine(node_id)
        adaptor = self._live().get(node_id)
        if adaptor is None:
            raise VmRefused("The VM is stopped. Start it in Properties.", code="VM_STOPPED")
        if adaptor.name == "virtualbox":
            raise VmRefused("The screen and keyboard of this machine are in its VirtualBox window.", code="VM_UNSUPPORTED")
        try:
            return adaptor.open_serial(node_id)
        except (VmError, RuntimeError) as exc:
            raise VmRefused("The VM has stopped. Start it in Properties.", code="VM_STOPPED") from exc

    def capture_target(self, topo: Topology, node_id: str, interface_id: str) -> tuple[VmAdaptor, str]:
        node = self._node(topo, node_id)
        self._mine(node_id)
        adaptor = self._live().get(node_id)
        nic = nic_map(node).get(interface_id)
        if adaptor is None or not adaptor.running(node_id):
            raise VmRefused("Start the VM before capturing.", code="VM_STOPPED")
        if nic is None:
            raise VmRefused("This interface has no port in the VM.", code="VM_UNSUPPORTED")
        return adaptor, str(nic)


def _dynamips_choices(kind: str) -> dict:
    from engine.emulation.vm_kinds import _SLOTS_BY_CHASSIS, PLATFORMS

    plat = PLATFORMS.get(kind)
    if plat is None:
        return {}
    return {"chassis": [{"name": c, "slots": _SLOTS_BY_CHASSIS.get(c, plat.slots), "slot0": built}
                        for c, built in plat.chassis.items()],
            "default_chassis": plat.default_chassis or next(iter(plat.chassis)),
            "modules": list(plat.modules), "wics": list(plat.wics)}


_lab = VmLab()


def get_vm_lab() -> VmLab:
    return _lab
