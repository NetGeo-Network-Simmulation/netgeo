"""Persistent NOS containers (FRR, BIRD, OVS, VyOS, SR Linux, cEOS) for one active pure-emulation project lab."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import sys
import tempfile
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.exceptions.base import Conflict, NotFound, SimulationError
from app.models import NodeMode, Topology
from app.models.schemas import NODE_UI_ONLY_FIELDS
from app.services import byoi, configgen
from app.services.vm_lab import get_vm_lab, is_vm
from engine.emulation.ip_alloc import segment_plan
from engine.emulation.kinds import KINDS, is_routing, routing_kinds_text, srl_chassis
from engine.emulation.podman_adaptor import (
    CONTAINER_PREFIX,
    LINK_NETWORK_PREFIX,
    ImageNotLocal,
    LicenseMissing,
    LocalImageMissing,
    PodmanAdaptor,
    QuotaExceeded,
    shell_escape_attempt,
    socket_reachable,
)
from engine.emulation.pty_exec import PtySession
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device

if os.name == "posix" and hasattr(os, "getuid"):
    _runtime_dir = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
    if not _runtime_dir.is_dir():
        _runtime_dir = Path(tempfile.gettempdir()) / f"netgeo-{os.getuid()}"
    LEASE_PATH: Path | None = _runtime_dir / "netgeo-emulation.lock"
else:
    LEASE_PATH = None


class EmulationLeaseUnavailable(SimulationError):
    pass


class UnsupportedOnChassis(SimulationError):
    """The intent needs a feature the node's hardware variant does not have. Raised before anything
    is spawned, so a 7220 IXR never boots just to refuse the config at commit time."""

    code = "unsupported_on_chassis"


def check_l3vpn_chassis(topo: Topology) -> None:
    """L3VPN (VRFs + BGP, the condition config-gen's SR Linux template renders VPN lines on) needs the
    ``ipvpn`` feature, which only the 7250 IXR chassis have (kinds.SRL_CHASSIS)."""
    for n in topo.nodes:
        intent = n.intent or {}
        if str(n.nos) != "srl" or not (intent.get("vrfs") and intent.get("bgp")):
            continue
        try:
            has_ipvpn = srl_chassis(n.nos_type).ipvpn
        except ValueError:  # unknown type: the API refuses it, a hand-edited state file is not ours to judge here
            continue
        if not has_ipvpn:
            raise UnsupportedOnChassis(
                f"node {n.name!r}: L3VPN (VRFs with BGP) needs an IP-VPN chassis; SR Linux type "
                f"{n.nos_type or 'ixr-d3l (default)'} has no ipvpn feature (7220 IXR). L3VPN needs a licensed "
                "7250 IXR (ixr-6, ixr-6e or ixr-6e-gen3-qsfpdd). Config export still works.")


class EmulQuotaExceeded(SimulationError):
    # A SimulationError subclass so lab.py's `except SimulationError: raise`
    # lets it through unwrapped; the AppException handler renders the 429.
    status_code = 429
    code = "EMUL_QUOTA_EXCEEDED"


CAPTURE_IO_GRACE_SECONDS = 5
VM_VIEWERS = 4  # consoles open at once on one VM
VM_CONSOLE_SECONDS = 24 * 3600
OVS_UNSUPPORTED = "console/capture not supported for ovs nodes yet"
BIRD_CAPTURE_UNSUPPORTED = "capture not supported for bird nodes: the capture image is FRR-only"


@dataclass
class CaptureSession:
    project_id: str
    node_id: str
    interface_id: str
    fingerprint: str
    path: str
    task: asyncio.Task | None = None
    state: str = "running"
    pcap: bytes | None = None
    error: str | None = None
    vm_adaptor: object | None = None  # set for a VM node: its adaptor, not the project's container lab


def _containers(topo: Topology) -> Topology:
    """The project without its VM nodes and their links: what the container lab builds."""
    if not any(is_vm(n) for n in topo.nodes):
        return topo
    nodes = [n for n in topo.nodes if not is_vm(n)]
    ifaces = {i.id for n in nodes for i in n.interfaces}
    return topo.model_copy(update={
        "nodes": nodes, "links": [l for l in topo.links if l.a_iface in ifaces and l.b_iface in ifaces]})


def _vm_node(topo: Topology, node_id: str) -> bool:
    return any(n.id == node_id and is_vm(n) for n in topo.nodes)


class EmulLabManager:
    def __init__(self) -> None:
        self._labs: dict[str, tuple[str, PodmanAdaptor, list[str], list[str]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._lease_fd: int | None = None
        self._lease_pid: int | None = None
        self._captures: dict[str, CaptureSession] = {}
        self._ptys: dict[tuple[str, str], PtySession] = {}

    def _holds_lease(self) -> bool:
        return self._lease_fd is not None and self._lease_pid == os.getpid()

    def acquire_lease(self) -> None:
        if LEASE_PATH is None or os.name != "posix":
            raise EmulationLeaseUnavailable("emulation unavailable: Podman rootless requires Linux")
        import fcntl

        if self._lease_fd is not None and self._lease_pid == os.getpid():
            return
        if self._lease_fd is not None:  # inherited across fork; never share the parent's lease
            os.close(self._lease_fd)
            self._lease_fd = None
            self._lease_pid = None
        LEASE_PATH.parent.mkdir(mode=0o700, exist_ok=True)
        runtime_stat = LEASE_PATH.parent.stat()
        if runtime_stat.st_uid != os.getuid() or runtime_stat.st_mode & 0o077:
            raise EmulationLeaseUnavailable("emulation unavailable: insecure runtime directory")
        fd = os.open(LEASE_PATH, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            os.close(fd)
            raise EmulationLeaseUnavailable("emulation unavailable: another NetGeo backend owns the Podman lab") from exc
        self._lease_fd = fd
        self._lease_pid = os.getpid()

    def release_lease(self) -> None:
        if self._lease_fd is not None:
            import fcntl

            fd, self._lease_fd = self._lease_fd, None
            if self._lease_pid == os.getpid():
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
            self._lease_pid = None

    def _lock(self, project_id: str) -> asyncio.Lock:
        return self._locks.setdefault(project_id, asyncio.Lock())

    async def destroy(self, project_id: str) -> None:
        async with self._lock(project_id):
            await self._destroy(project_id)

    async def shutdown_all(self) -> None:
        """Try every lab even if one project fails to clean up."""
        errors = []
        await get_vm_lab().shutdown_all()
        try:
            for project_id in list(self._labs):
                try:
                    await self.destroy(project_id)
                except Exception as exc:  # noqa: BLE001 - isolate per-project cleanup
                    errors.append(f"{project_id}: {exc}")
        finally:
            self.release_lease()
        if errors:
            raise SimulationError("emulation shutdown cleanup failed: " + "; ".join(errors))

    async def prune(self) -> int:
        """Manual reconcile: drop live in-memory labs first so none caches a dead container."""
        for project_id in list(self._labs):
            await self.destroy(project_id)
        return await self.reconcile_stale()

    async def reconcile_stale(self) -> int:
        """Remove only our labeled containers and link networks after a forced exit.

        Names and all three ownership labels must match. Older/unlabeled
        resources and other Podman workloads are never touched. Returns the
        number of containers removed; 0 (no-op) when Podman is unreachable.

        ponytail: assumes a single-process backend. Lab state is in-memory, so
        every labeled container is an orphan at startup; the lease below makes
        a second process refuse instead of racing. Revisit if the backend ever
        runs multi-worker.
        """
        self.acquire_lease()
        get_vm_lab().reap()
        if not socket_reachable():
            return 0
        adaptor = PodmanAdaptor()
        client = adaptor._get_client()

        def owned(labels) -> bool:
            return bool(labels and labels.get("netgeo.managed") == "true"
                        and labels.get("netgeo.project") and labels.get("netgeo.lab"))

        def network_labels(network):
            attrs = network.attrs or {}
            return attrs.get("Labels") or attrs.get("labels") or {}

        networks = [n for n in client.networks.list()
                    if n.name.startswith(LINK_NETWORK_PREFIX)
                    and owned(network_labels(n))
                    and network_labels(n).get("netgeo.link") == n.name[len(LINK_NETWORK_PREFIX):]]
        containers = [c for c in client.containers.list(all=True)
                      if c.name.startswith(CONTAINER_PREFIX)
                      and owned(c.labels)
                      and (c.labels or {}).get("netgeo.kind") in KINDS]
        errors = []
        for network in networks:
            try:
                await adaptor.destroy_link(network.name[len(LINK_NETWORK_PREFIX):])
            except Exception as exc:  # noqa: BLE001 - continue with other resources
                errors.append(f"network {network.name}: {exc}")
        for container in containers:
            try:
                await adaptor.destroy(container.name[len(CONTAINER_PREFIX):])
            except Exception as exc:  # noqa: BLE001 - continue with other resources
                errors.append(f"container {container.name}: {exc}")
        if errors:
            raise SimulationError("stale NetGeo cleanup failed: " + "; ".join(errors))
        return len(containers)

    async def _destroy(self, project_id: str) -> None:
        for (pid, nid), pty in list(self._ptys.items()):
            if pid == project_id and not get_vm_lab().is_live(nid.split("#")[0]):  # a VM outlives container lab rebuilds
                pty.close()
        for capture_id, session in list(self._captures.items()):
            if session.project_id == project_id and session.vm_adaptor is None:
                await self.cancel_capture(project_id, capture_id)
        lab = self._labs.get(project_id)
        if lab is None:
            return
        self.acquire_lease()
        _, adaptor, nodes, links = lab
        errors = []
        for link_id in reversed(links):
            try:
                await adaptor.destroy_link(link_id)
            except Exception as exc:  # noqa: BLE001 - continue cleaning remaining resources
                errors.append(exc)
        for node_id in reversed(nodes):
            try:
                await adaptor.destroy(node_id)
            except Exception as exc:  # noqa: BLE001 - continue cleaning remaining resources
                errors.append(exc)
        if errors:
            raise SimulationError(f"emulation cleanup failed: {errors[0]}")
        self._labs.pop(project_id, None)

    @staticmethod
    def _byoi_images(topo: Topology) -> dict[str, str]:
        """kind -> image ID for every EULA kind in ``topo``; refuses unless the acting
        user registered an image and acknowledged its EULA. Checked on every call, so a
        lab built by one user is not usable by another who has not acknowledged."""
        kinds = {str(n.nos) for n in topo.nodes if (s := KINDS.get(str(n.nos))) and s.requires_ack}
        return byoi.get_registry().resolve(byoi.acting_user.get(), kinds) if kinds else {}

    async def _get(self, topo: Topology) -> PodmanAdaptor:
        full, topo = topo, _containers(topo)
        check_l3vpn_chassis(topo)  # pure, so it fails before the lease / podman are touched
        images = self._byoi_images(topo)
        if not self._holds_lease():
            await self.reconcile_stale()
        pid = topo.project.id
        fingerprint = self._fingerprint(topo, images)
        cached = self._labs.get(pid)
        if cached and cached[0] == fingerprint:
            return cached[1]
        await self._destroy(pid)
        if topo.project.mode != "pure-emul" or any(n.mode != NodeMode.emul for n in topo.nodes):
            raise SimulationError("mixed-mode forwarding unsupported: all lab nodes must be emulated")
        for n in topo.nodes:
            if str(n.nos) == "ovs" and str(n.kind) != "switch":
                raise SimulationError(f"node {n.name!r}: nos=ovs is an L2 switch, kind must be 'switch'")
            if str(n.nos) == "bird" and str(n.kind) != "router":
                raise SimulationError(f"node {n.name!r}: nos=bird is a router daemon, kind must be 'router'")
        settings = get_settings()
        adaptor = PodmanAdaptor(
            project_id=pid, lab_id=fingerprint[:16], lease_guard=self._holds_lease,
            max_nodes_per_project=settings.MAX_EMUL_NODES_PER_PROJECT,
            ram_budget_mb=settings.EMUL_RAM_BUDGET_MB, srl_license=settings.EMUL_SRL_LICENSE_FILE or None,
            **({"image_overrides": images} if images else {}),
        )
        for kind, image_id in images.items():
            byoi.audit.info("byoi.lab.up user=%s project=%s kind=%s image_id=%s",
                            byoi.acting_user.get(), pid, kind, image_id)
        if hasattr(adaptor, "use_local_capture_image"):
            adaptor.use_local_capture_image()
        nodes: list[str] = []
        links: list[str] = []
        self._labs[pid] = (fingerprint, adaptor, nodes, links)
        try:
            for node in topo.nodes:
                nodes.append(node.id)  # also clean a partially created container
                await adaptor.spawn(Device(name=node.name, node_id=node.id, nos=str(node.nos), mode="emul",
                                           nos_type=node.nos_type))
            ifaces = {i.id: (node, i) for node in topo.nodes for i in node.interfaces}
            try:
                plan = self._segment_plan(topo)
            except ValueError as exc:
                raise SimulationError(str(exc)) from exc
            for link in topo.links:
                if link.a_iface not in ifaces or link.b_iface not in ifaces:
                    raise SimulationError(f"emulation link {link.id!r} has an unknown endpoint")
                a_node, a = ifaces[link.a_iface]
                b_node, b = ifaces[link.b_iface]
                a_name, b_name = (self._port_name(n, i) for n, i in ((a_node, a), (b_node, b)))
                links.append(link.id)  # clean a partially created network
                members = {node_id: ip for (node_id, link_id), ip in plan.items() if link_id == link.id}
                await adaptor.wire_link(
                    LinkModel(id=link.id, a_iface=a.id, b_iface=b.id),
                    InterfaceModel(id=a.id, node_id=a_node.id, name=a_name),
                    InterfaceModel(id=b.id, node_id=b_node.id, name=b_name),
                    **({"segment_addresses": members} if members else {}),
                )
            if any(KINDS[str(n.nos)].start_after_links for n in topo.nodes if str(n.nos) in KINDS):
                await adaptor.start_deferred()
        except QuotaExceeded as exc:
            await self._destroy(pid)
            raise EmulQuotaExceeded(str(exc)) from exc
        except (LocalImageMissing, ImageNotLocal, LicenseMissing) as exc:
            await self._destroy(pid)
            raise SimulationError(str(exc)) from exc
        except Exception:
            await self._destroy(pid)
            raise
        await get_vm_lab().sync(full)  # plug running VMs into the new containers
        return adaptor

    def container_lab(self, project_id: str) -> tuple[PodmanAdaptor, list[str]] | None:
        """The project's running container lab: (adaptor, node ids)."""
        lab = self._labs.get(project_id)
        return (lab[1], lab[2]) if lab else None

    @staticmethod
    def _port_name(node, iface) -> str:
        """The interface name the adaptor wires. A kind that renames its data ports at the
        container (SR Linux, `ethernet-1/N` -> `e1-N`) needs the same native name config-gen
        writes into its config, or the config would configure a port that is not there."""
        spec = KINDS.get(str(node.nos))
        return configgen.native_names(node)[iface.id] if spec and spec.port_name else iface.name

    @staticmethod
    def _segment_plan(topo: Topology) -> dict[tuple[str, str], str]:
        """Pure function of the topology, so ping can recompute it instead of storing it."""
        owner = {i.id: n.id for n in topo.nodes for i in n.interfaces}
        return segment_plan(
            [n.id for n in topo.nodes if str(n.nos) == "ovs"],
            [(l.id, owner[l.a_iface], owner[l.b_iface]) for l in topo.links
             if l.a_iface in owner and l.b_iface in owner],
        )

    @staticmethod
    def _fingerprint(topo: Topology, images: dict[str, str] | None = None) -> str:
        """Topology identity of a lab. Includes the image each kind runs (the user's registered BYOI
        image id, else the kind's pinned tag) and every node's ``nos_type``, so registering a different
        image or bumping a pinned tag rebuilds the lab instead of silently reusing the old one."""
        images = images or {}
        used = {str(n.nos): images.get(str(n.nos)) or (KINDS[str(n.nos)].image if str(n.nos) in KINDS else "")
                for n in topo.nodes}
        return hashlib.sha256(json.dumps(
            {"nodes": [n.model_dump(mode="json", exclude=NODE_UI_ONLY_FIELDS) for n in topo.nodes],
             "links": [l.model_dump(mode="json") for l in topo.links],
             "images": used,
             "nos_types": {n.id: n.nos_type for n in topo.nodes}},
            sort_keys=True,
        ).encode()).hexdigest()

    def _lab_fingerprint(self, topo: Topology) -> str:
        """The fingerprint ``_get`` would build now. A caller without an acknowledged image resolves
        nothing, so its fingerprint differs from the lab's and the lab reads as expired for it."""
        topo = _containers(topo)
        try:
            images = self._byoi_images(topo)
        except byoi.ByoiRefused:
            images = {}
        return self._fingerprint(topo, images)

    def capture_available(self, topo: Topology) -> bool:
        lab = self._labs.get(topo.project.id)
        return bool(lab and lab[0] == self._lab_fingerprint(topo) and self._holds_lease()
                    and getattr(lab[1], "capture_enabled", False))

    async def start_capture(self, topo: Topology, node_id: str, interface_id: str, duration: int = 15) -> str:
        pid = topo.project.id
        if _vm_node(topo, node_id):
            return await self._start_vm_capture(topo, node_id, interface_id, duration)
        if any(n.id == node_id and str(n.nos) == "ovs" for n in topo.nodes):
            raise SimulationError(OVS_UNSUPPORTED)
        if any(n.id == node_id and str(n.nos) == "bird" for n in topo.nodes):
            raise SimulationError(BIRD_CAPTURE_UNSUPPORTED)
        if sys.platform != "linux":
            raise SimulationError("emulated capture unsupported: rootless Podman requires Linux")
        if not 1 <= duration <= 15:
            raise SimulationError("capture duration must be 1 to 15 seconds")
        async with self._lock(pid):
            node = next((n for n in topo.nodes if n.id == node_id), None)
            if topo.project.mode != "pure-emul" or node is None or node.mode != NodeMode.emul or str(node.nos) != "frr":
                raise SimulationError("capture target must be an FRR node in this pure-emul project")
            if not any(i.id == interface_id for i in node.interfaces):
                raise SimulationError("interface does not belong to capture node")
            link = next((l for l in topo.links if interface_id in (l.a_iface, l.b_iface)), None)
            if link is None:
                raise SimulationError("capture interface is not linked")
            adaptor = await self._get(topo)
            if not adaptor.capture_enabled:
                raise SimulationError(
                    "emulated capture unavailable in this lab: build the local FRR capture image, "
                    f"then POST /api/lab/{pid}/rebuild to use it"
                )
            self._check_capture_limits(pid, node_id)
            interface = await asyncio.to_thread(adaptor.capture_interface, node_id, link.id)
            capture_id = uuid.uuid4().hex
            path = f"/tmp/netgeo-capture-{capture_id}.pcap"
            session = CaptureSession(pid, node_id, interface_id, self._lab_fingerprint(topo), path)
            self._captures[capture_id] = session
            session.task = asyncio.create_task(self._run_capture(adaptor, session, interface, duration))
            return capture_id

    def _check_capture_limits(self, pid: str, node_id: str) -> None:
        if sum(s.project_id == pid for s in self._captures.values()) >= 4 or len(self._captures) >= 32:
            raise SimulationError("capture session limit reached; delete an earlier capture")
        if any(s.project_id == pid and s.node_id == node_id and s.state in ("running", "stopping", "cancelling")
               for s in self._captures.values()):
            raise SimulationError("one active capture per node is allowed")

    async def _start_vm_capture(self, topo: Topology, node_id: str, interface_id: str, duration: int) -> str:
        """Capture on a VM port: taken where the frames pass through NetGeo, so any image works."""
        if not 1 <= duration <= 15:
            raise SimulationError("capture duration must be 1 to 15 seconds")
        pid = topo.project.id
        async with self._lock(pid):
            adaptor, interface = get_vm_lab().capture_target(topo, node_id, interface_id)
            self._check_capture_limits(pid, node_id)
            capture_id = uuid.uuid4().hex
            session = CaptureSession(pid, node_id, interface_id, "", "", vm_adaptor=adaptor)
            self._captures[capture_id] = session
            session.task = asyncio.create_task(self._run_capture(adaptor, session, interface, duration))
            return capture_id

    async def _run_capture(self, adaptor: PodmanAdaptor, session: CaptureSession, interface: str, duration: int) -> None:
        worker = asyncio.create_task(asyncio.to_thread(
            adaptor.capture_pcap, session.node_id, interface, session.path, duration,
        ))
        try:
            data = await asyncio.wait_for(
                asyncio.shield(worker),
                timeout=duration + CAPTURE_IO_GRACE_SECONDS,
            )
            if session.state == "running" and self._holds_lease():
                session.pcap = data
                session.state = "complete"
        except TimeoutError:
            session.state = "stopping"
            try:
                await worker  # keep this node occupied until the Podman exec really ends
            except Exception:  # noqa: BLE001, S110 - worker failure is irrelevant; the timeout error below is reported
                pass
            if session.state == "stopping":
                session.error = "TimeoutError"
                session.state = "error"
        except Exception as exc:  # noqa: BLE001 - present bounded failure without leaking container details
            if session.state == "running":
                session.error = type(exc).__name__
                session.state = "error"

    async def capture_status(self, topo: Topology, capture_id: str) -> dict:
        session = self._captures.get(capture_id)
        if session is None or session.project_id != topo.project.id:
            raise NotFound("capture not found in this project")
        if (session.vm_adaptor is None and session.fingerprint != self._lab_fingerprint(topo)) or not self._holds_lease():
            await self.cancel_capture(topo.project.id, capture_id)
            raise Conflict("capture expired with the lab topology or lease")
        return {"id": capture_id, "node_id": session.node_id, "interface_id": session.interface_id,
                "state": session.state, "size": len(session.pcap or b""), "error": session.error}

    async def capture_bytes(self, topo: Topology, capture_id: str) -> bytes:
        status = await self.capture_status(topo, capture_id)
        if status["state"] != "complete":
            raise Conflict("capture result is not complete")
        return self._captures[capture_id].pcap or b""

    async def cancel_capture(self, project_id: str, capture_id: str) -> None:
        session = self._captures.get(capture_id)
        if session is None or session.project_id != project_id:
            raise NotFound("capture not found in this project")
        session.state = "cancelling"
        session.pcap = None
        lab = self._labs.get(project_id)
        adaptor = session.vm_adaptor or (lab[1] if lab else None)
        if adaptor and self._holds_lease():
            worker = asyncio.create_task(asyncio.to_thread(adaptor.stop_capture, session.node_id, session.path))
            try:
                await asyncio.wait_for(
                    asyncio.shield(worker),
                    timeout=CAPTURE_IO_GRACE_SECONDS,
                )
            except Exception:  # noqa: BLE001 - any stop failure/timeout must still drain the worker below
                try:
                    await worker  # no later stop can race a new capture on this node
                except Exception:  # noqa: BLE001, S110 - teardown must finish whatever podman raised
                    pass  # destroy still removes owned container; timeout caps tcpdump at 15s
        if session.task:
            await session.task
        self._captures.pop(capture_id, None)

    async def ping(self, topo: Topology, src_id: str, dst_id: str, link_id: str, count: int) -> dict:
        """``link_id`` is the destination's link: its direct /29 address, or its
        address in the shared OVS segment when that link hangs off a switch."""
        pid = topo.project.id
        async with self._lock(pid):
            adaptor = await self._get(topo)
            segment_ip = self._segment_plan(topo).get((dst_id, link_id))
            dest_ip = segment_ip.split("/")[0] if segment_ip else await adaptor.link_address(dst_id, link_id)
            result = await adaptor.ping(src_id, dest_ip, count=count)
            return {**result, "src": src_id, "dst": dst_id, "path": "emulation"}

    async def push_config(self, topo: Topology, node_id: str, content: str, fmt: str) -> dict:
        async with self._lock(topo.project.id):
            if not self._is_routing_target(topo, node_id):
                raise SimulationError(f"configuration target must be a routing node ({routing_kinds_text()}) in a pure-emul project")
            adaptor = await self._get(topo)
            return await adaptor.push_config(node_id, content, fmt)

    @staticmethod
    def _require_routing(topo: Topology, node_id: str, what: str) -> None:
        node = next((n for n in topo.nodes if n.id == node_id), None)
        if node is not None and is_vm(node):
            raise SimulationError("this device is a virtual machine: type in its interactive console")
        if node is not None and str(node.nos) == "ovs":
            raise SimulationError(OVS_UNSUPPORTED)
        if not EmulLabManager._is_routing_target(topo, node_id):
            raise SimulationError(f"{what} target must be a routing node ({routing_kinds_text()}) in a pure-emul project")

    @staticmethod
    def _is_routing_target(topo: Topology, node_id: str) -> bool:
        return topo.project.mode == "pure-emul" and any(
            n.id == node_id and n.mode == NodeMode.emul and not is_vm(n) and is_routing(n.nos) for n in topo.nodes
        )

    async def command(self, topo: Topology, node_id: str, command: str) -> str:
        async with self._lock(topo.project.id):
            self._require_routing(topo, node_id, "console")
            if shell_escape_attempt(command):
                raise SimulationError("shell escapes are not available from the console")
            adaptor = await self._get(topo)
            return await adaptor.command(node_id, command)

    def pty_supported(self, topo: Topology, node_id: str) -> bool:
        """Advertised in the console banner; False means command-per-request only."""
        return _vm_node(topo, node_id) or (self._is_routing_target(topo, node_id) and socket_reachable())

    async def open_pty(self, topo: Topology, node_id: str, cols: int = 80, rows: int = 24) -> PtySession:
        """Open the node's one interactive session. Holds the project lock only to
        open it, never for the session's lifetime. Ends with the lab (``_destroy``)."""
        pid = topo.project.id
        async with self._lock(pid):
            key = (pid, node_id)
            settings = get_settings()
            idle = settings.EMUL_PTY_IDLE_TIMEOUT_S
            longest = settings.EMUL_PTY_MAX_SECONDS
            if _vm_node(topo, node_id):  # a serial line: several viewers, no process to pin
                if sum(k[0] == pid and k[1].split("#")[0] == node_id for k in self._ptys) >= VM_VIEWERS:
                    raise Conflict("this console is already open in several windows; close one first")
                key = (pid, f"{node_id}#{uuid.uuid4().hex}")
                exe = get_vm_lab().open_console(topo, node_id)
                idle = longest = VM_CONSOLE_SECONDS
            else:
                self._require_routing(topo, node_id, "console")
                adaptor = await self._get(topo)  # first: a rebuild closes a stale session
                if key in self._ptys:
                    raise Conflict("an interactive console is already open for this node")
                exe = await adaptor.open_pty(node_id, cols, rows)
            session = PtySession(
                exe, idle, longest, settings.EMUL_PTY_MAX_BUFFER_BYTES,
                on_close=lambda s: self._ptys.pop(key, None) if self._ptys.get(key) is s else None,
            )
            self._ptys[key] = session
            return session


_manager = EmulLabManager()


def get_emul_lab_manager() -> EmulLabManager:
    return _manager
