"""Live-lab endpoints: packet-level diagnostics over the netstack engine.

Every endpoint operates on the project's living lab (built and cached by
:mod:`app.services.netlab`), so a ping here traverses the same simulated
network the device consoles are attached to. Engine work is CPU-bound and
synchronous — it is offloaded to a worker thread to keep the event loop live.
"""

from __future__ import annotations

from collections import deque
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.api.deps import repo, translate_not_found
from app.exceptions.base import NotFound, SimulationError
from app.models import Link, Node, NodeMode, Topology, project_capabilities
from app.services import cliwriteback, netlab, notify
from app.services import console as console_service
from app.store import MemoryRepository
from app.store import NotFound as StoreNotFound
from engine.emulation.kinds import is_routing, routing_kinds_text

router = APIRouter(prefix="/lab", tags=["lab"])
_EMUL_CAPTURE_REASON = (
    "emulated packet capture unsupported in this build: FRR 10.7.1 has no tcpdump/dumpcap; "
    "use pure-sim captures until a capture-capable image and runtime support are available"
)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PingRequest(_Body):
    src: str  # node id or name
    dst: str  # IPv4 address, or node id/name (first IP used)
    count: int = 4


class TracerouteRequest(_Body):
    src: str
    dst: str
    max_hops: int = 16


class CliRequest(_Body):
    node: str  # node id or name
    command: str


class EmulCaptureRequest(_Body):
    node_id: str
    interface_id: str
    duration: int = Field(default=15, ge=1, le=15)


@router.post("/{project_id}/emul-captures", status_code=202)
async def start_emul_capture(project_id: str, body: EmulCaptureRequest,
                             r: Annotated[MemoryRepository, Depends(repo)]):
    from app.services.emul_lab import get_emul_lab_manager
    topo = await _topo(r, project_id)
    capture_id = await get_emul_lab_manager().start_capture(
        topo, body.node_id, body.interface_id, body.duration,
    )
    return {"id": capture_id, "state": "running"}


@router.get("/{project_id}/emul-captures/{capture_id}")
async def emul_capture_status(project_id: str, capture_id: str,
                              r: Annotated[MemoryRepository, Depends(repo)]):
    from app.services.emul_lab import get_emul_lab_manager
    return await get_emul_lab_manager().capture_status(await _topo(r, project_id), capture_id)


@router.get("/{project_id}/emul-captures/{capture_id}/pcap")
async def emul_capture_pcap(project_id: str, capture_id: str,
                            r: Annotated[MemoryRepository, Depends(repo)]):
    from app.services.emul_lab import get_emul_lab_manager
    data = await get_emul_lab_manager().capture_bytes(await _topo(r, project_id), capture_id)
    return Response(data, media_type="application/vnd.tcpdump.pcap",
                    headers={"Content-Disposition": f'attachment; filename="capture-{capture_id}.pcap"'})


@router.delete("/{project_id}/emul-captures/{capture_id}", status_code=204)
async def cancel_emul_capture(project_id: str, capture_id: str,
                              r: Annotated[MemoryRepository, Depends(repo)]):
    from app.services.emul_lab import get_emul_lab_manager
    manager = get_emul_lab_manager()
    await manager.capture_status(await _topo(r, project_id), capture_id)
    await manager.cancel_capture(project_id, capture_id)
    return Response(status_code=204)


class ModeRequest(_Body):
    mode: str  # "realtime" | "simulation"


class StepRequest(_Body):
    events: int | None = None  # dispatch at most N events
    duration: float | None = None  # or advance the clock this many sim-seconds


class SeekRequest(_Body):
    seq: int  # ledger cursor (0 = pristine lab)


class LinkQosRequest(_Body):
    enabled: bool = False
    # None = RFC 4594/8622 default table; an int selects the legacy threshold split.
    ef_min_dscp: int | None = Field(default=None, ge=0, le=63)
    af_min_dscp: int | None = Field(default=None, ge=0, le=63)
    depth_per_class: int = Field(default=32, ge=1)
    police_bps: tuple[float | None, float | None, float | None] = (None, None, None)
    police_burst_bytes: int = Field(default=8192, ge=0)
    shaper_bps: float | None = Field(default=None, gt=0)
    shaper_burst_bytes: int = Field(default=8192, ge=0)

    @model_validator(mode="after")
    def valid_rates(self):
        if self.ef_min_dscp is not None and (self.af_min_dscp or 0) > self.ef_min_dscp:
            raise ValueError("af_min_dscp must not exceed ef_min_dscp")
        if any(rate is not None and rate <= 0 for rate in self.police_bps):
            raise ValueError("police_bps rates must be positive")
        return self


async def _topo(r: MemoryRepository, project_id: str):
    try:
        return await r.topology(project_id)
    except StoreNotFound as exc:
        raise translate_not_found(exc) from exc


async def _locked(project_id: str, fn):
    """Run ``fn`` in the threadpool while holding the project's lab lock.

    Every lab endpoint below mutates the same cached ``Lab``/``Network`` on a
    real OS worker thread (``run_in_threadpool``), which isn't thread-safe —
    two concurrent requests on one project can interleave inside the engine
    and corrupt shared state such as the ledger's seq counter (F62).
    """
    return await run_in_threadpool(netlab.get_lab_manager().call_locked, project_id, fn)


def _lab_for(topo):
    lab = netlab.get_lab_manager().get(topo)
    netlab.get_lab_run_manager().offset_for(topo.project.id, lab)
    return lab


def _resolve_dst(lab: netlab.Lab, ref: str) -> str:
    """Accept a literal IPv4/IPv6 or a node reference (first address wins,
    IPv4 preferred for backward compatibility)."""
    import ipaddress

    try:
        ipaddress.ip_address(ref)
        return ref
    except ValueError:
        pass
    dev = lab.net.find_device(ref)
    if dev is not None:
        ips = dev.all_ips()
        if ips:
            return str(ips[0].ip)
        ips6 = dev.all_ips6()
        if ips6:
            return str(ips6[0].ip)
    raise NotFound(f"cannot resolve destination '{ref}' to an IP address")


def _topo_node(topo: Topology, ref: str) -> Node | None:
    """Find a stored ``Node`` by id or name — same lookup ``lab.net.find_device``
    does inside the engine. Used here (rather than building/reusing the lab and
    reading ``Device.mode``, which ``build_network`` does thread through) so the
    emul-vs-sim branch below can be taken without building a ``Network`` for a
    node pair that might never touch the DES kernel at all."""
    for n in topo.nodes:
        if n.id == ref or n.name == ref:
            return n
    return None


def _direct_link(topo: Topology, a: Node, b: Node) -> Link | None:
    """The link directly wiring ``a`` and ``b``'s interfaces, if any."""
    a_ifaces = {i.id for i in a.interfaces}
    b_ifaces = {i.id for i in b.interfaces}
    for link in topo.links:
        ends = {link.a_iface, link.b_iface}
        if ends & a_ifaces and ends & b_ifaces:
            return link
    return None


def _switched_link(topo: Topology, a: Node, b: Node) -> Link | None:
    """``b``'s link into the ovs chain that also reaches ``a`` (BFS over ovs
    nodes only), else ``None``."""
    owner = {i.id: n for n in topo.nodes for i in n.interfaces}
    adj: dict[str, list[tuple[Link, Node]]] = {}
    for link in topo.links:
        x, y = owner.get(link.a_iface), owner.get(link.b_iface)
        if x and y:
            adj.setdefault(x.id, []).append((link, y))
            adj.setdefault(y.id, []).append((link, x))
    queue = deque(n for _, n in adj.get(a.id, []) if str(n.nos) == "ovs")
    seen = {a.id, *(n.id for n in queue)}
    while queue:
        for link, n in adj.get(queue.popleft().id, []):
            if n.id == b.id:
                return link
            if str(n.nos) == "ovs" and n.id not in seen:
                seen.add(n.id)
                queue.append(n)
    return None


async def _emul_ping(topo: Topology, src: Node, dst: Node, link: Link, count: int) -> dict:
    """Ping over the project's living emulated lab; no DES journal is recorded."""
    from app.services.emul_lab import get_emul_lab_manager
    try:
        return await get_emul_lab_manager().ping(topo, src.id, dst.id, link.id, count)
    except SimulationError:
        raise
    except Exception as exc:
        raise SimulationError(f"emulation ping failed: {exc}") from exc


@router.post("/{project_id}/ping")
async def lab_ping(
    project_id: str, body: PingRequest, r: Annotated[MemoryRepository, Depends(repo)]
):
    topo = await _topo(r, project_id)

    src_node = _topo_node(topo, body.src)
    if src_node is not None and src_node.mode == NodeMode.emul:
        dst_node = _topo_node(topo, body.dst)
        if dst_node is None or dst_node.mode != NodeMode.emul:
            raise SimulationError(
                f"mixed-mode ping unsupported: src={src_node.name!r} is mode=emul but "
                f"dst={body.dst!r} is not a mode=emul node in this project (N-5 scope: "
                "both endpoints must be emulated)"
            )
        if not (is_routing(src_node.nos) and is_routing(dst_node.nos)):
            raise SimulationError(
                f"emulated ping endpoints must be routing nodes ({routing_kinds_text()}); ovs switches have no IP")
        link = _direct_link(topo, src_node, dst_node)
        if link is None:
            link = _switched_link(topo, src_node, dst_node)
            if link is None:
                raise SimulationError(
                    f"no direct link or ovs-switched path between {src_node.name!r} and "
                    f"{dst_node.name!r}: other multi-hop emulation ping is out of scope (N-5)"
                )
        return await _emul_ping(topo, src_node, dst_node, link, min(body.count, 50))
    if src_node is not None and any(n.mode == NodeMode.emul for n in topo.nodes):
        raise SimulationError("mixed-mode forwarding unsupported: sim-to-emul ping")
    if src_node is not None and (down := console_service.powered_off(src_node)) is not None:
        raise SimulationError(down)

    def work():
        lab = _lab_for(topo)
        dst = _resolve_dst(lab, body.dst)
        report = lab.do_ping(body.src, dst, count=min(body.count, 50))
        return {
            **report.as_dict(),
            "ident": report.ident,
            "done": report.done,
            "mode": lab.mode,
        }

    try:
        return await _locked(project_id, work)
    except NotFound:
        raise
    except ValueError as exc:
        raise SimulationError(str(exc)) from exc


@router.post("/{project_id}/traceroute")
async def lab_traceroute(
    project_id: str,
    body: TracerouteRequest,
    r: Annotated[MemoryRepository, Depends(repo)],
):
    topo = await _topo(r, project_id)
    src_node = _topo_node(topo, body.src)
    if src_node is not None and (down := console_service.powered_off(src_node)) is not None:
        raise SimulationError(down)

    def work():
        lab = _lab_for(topo)
        dst = _resolve_dst(lab, body.dst)
        report = lab.do_traceroute(body.src, dst, max_hops=min(body.max_hops, 32))
        return {**report.as_dict(), "mode": lab.mode}

    try:
        return await _locked(project_id, work)
    except NotFound:
        raise
    except ValueError as exc:
        raise SimulationError(str(exc)) from exc


@router.post("/{project_id}/cli")
async def lab_cli(
    project_id: str, body: CliRequest, r: Annotated[MemoryRepository, Depends(repo)]
):
    topo = await _topo(r, project_id)
    stored = _topo_node(topo, body.node)
    if stored is not None and (down := console_service.powered_off(stored)) is not None:
        return {"node": body.node, "output": down, "prompt": f"{stored.name}> "}

    def work():
        lab = _lab_for(topo)
        output = lab.do_cli(body.node, body.command)
        if output is None:
            raise NotFound(f"node '{body.node}' not found in lab")
        session = lab.session_for(body.node)
        patch = stored and cliwriteback.node_patch(stored, lab.net.find_device(body.node), session)
        return lab, {"node": body.node, "output": output, "prompt": session.prompt}, patch

    try:
        lab, out, patch = await _locked(project_id, work)
    except NotFound:
        raise
    except ValueError as exc:
        raise SimulationError(str(exc)) from exc
    out["output"] += await cliwriteback.persist(r, project_id, lab, stored, patch)  # edits survive restart + feed config-gen
    return out


@router.get("/{project_id}/telnet")
async def lab_telnet(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
):
    """List (and lazily open) the opt-in loopback Telnet port for each sim node."""
    from app.services.telnet_console import get_telnet_console_manager

    topo = await _topo(r, project_id)
    try:
        return await get_telnet_console_manager().sync(topo)
    except OSError as exc:
        raise SimulationError(f"could not open telnet console listener: {exc}") from exc


@router.get("/{project_id}/ledger")
async def lab_ledger(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    from_seq: int = 0,
    limit: int = 500,
    type_prefix: str | None = None,
    node: str | None = None,
):
    """Event ledger of the living lab (NG-SIM-01): replay hash + recent records."""
    topo = await _topo(r, project_id)

    def work():
        lab = _lab_for(topo)
        k = lab.net.kernel
        offset = netlab.get_lab_run_manager().offset_for(project_id, lab)
        records = k.tail(from_seq, min(limit, 2000), type_prefix, node)
        if offset:
            records = [{**r, "t": round(r["t"] + offset, 9)} for r in records]
        return {
            "hash": k.trace_hash,
            "total": k.dispatched,
            "mode": lab.mode,
            "sim_time": round(lab.net.now + offset, 9),
            "pending_events": lab.net.kernel.pending,
            "records": records,
        }

    return await _locked(project_id, work)


@router.post("/{project_id}/mode")
async def lab_mode(
    project_id: str, body: ModeRequest, r: Annotated[MemoryRepository, Depends(repo)]
):
    """Switch realtime <-> simulation mode (NG-SIM-01, PT parity)."""
    if body.mode not in ("realtime", "simulation"):
        raise SimulationError("mode must be 'realtime' or 'simulation'")
    topo = await _topo(r, project_id)

    def work():
        lab = _lab_for(topo)
        lab.do_mode(body.mode)
        return {"project_id": project_id, "mode": lab.mode, "seq": lab.net.kernel.dispatched}

    return await _locked(project_id, work)


@router.post("/{project_id}/step")
async def lab_step(
    project_id: str, body: StepRequest, r: Annotated[MemoryRepository, Depends(repo)]
):
    """Advance the simulation: N events (default 1) or a sim-time slice."""
    topo = await _topo(r, project_id)

    def work():
        lab = _lab_for(topo)
        if body.duration is not None:
            dispatched = lab.do_run(until=lab.net.now + max(0.0, body.duration))
        else:
            dispatched = lab.do_run(
                until=None, max_events=max(1, min(body.events or 1, 100_000))
            )
        k = lab.net.kernel
        return {
            "project_id": project_id,
            "dispatched": dispatched,
            "seq": k.dispatched,
            "sim_time": round(lab.net.now, 9),
            "pending_events": lab.net.kernel.pending,
            "records": k.tail(k.dispatched - dispatched, min(dispatched, 500)),
        }

    return await _locked(project_id, work)


@router.put("/{project_id}/links/{link_id}/qos")
async def lab_link_qos(
    project_id: str,
    link_id: str,
    body: LinkQosRequest,
    r: Annotated[MemoryRepository, Depends(repo)],
):
    """Apply a journaled QoS profile to a live simulated link."""
    topo = await _topo(r, project_id)
    if not any(link.id == link_id for link in topo.links):
        raise NotFound(f"link '{link_id}' not found in project")

    def work():
        lab = _lab_for(topo)
        if not lab.do_set_link_qos(link_id, body.model_dump()):
            raise NotFound(f"link '{link_id}' not found in lab")
        return {"project_id": project_id, "link_id": link_id, "qos": body.model_dump()}

    return await _locked(project_id, work)


@router.post("/{project_id}/seek")
async def lab_seek(
    project_id: str, body: SeekRequest, r: Annotated[MemoryRepository, Depends(repo)]
):
    """Move the ledger cursor to event ``seq`` — step-back included.

    Determinism makes this cheap: the lab is rebuilt and the stimulus journal
    replayed with the scheduler capped at the target event (NG-SIM-01)."""
    topo = await _topo(r, project_id)

    def work():
        lab = netlab.get_lab_manager().seek(topo, body.seq)
        return {
            "project_id": project_id,
            "mode": lab.mode,
            "seq": lab.net.kernel.dispatched,
            "hash": lab.net.kernel.trace_hash,
            "sim_time": round(lab.net.now, 9),
            "pending_events": lab.net.kernel.pending,
        }

    return await _locked(project_id, work)


@router.get("/{project_id}/captures")
async def lab_captures(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    link_id: str | None = None,
    limit: int = 100,
    filter: str | None = None,
):
    """Capture records, optionally narrowed by a Wireshark-style display
    filter (NG-CAP-02), e.g. ``icmp && ip.addr==10.0.0.1``."""
    topo = await _topo(r, project_id)
    if topo.project.mode != "pure-sim":
        raise SimulationError(_EMUL_CAPTURE_REASON)

    def work():
        from engine.netstack.filterlang import compile_filter

        try:
            predicate = compile_filter(filter or "")
        except ValueError as exc:
            raise SimulationError(f"bad display filter: {exc}") from exc
        lab = _lab_for(topo)
        records = lab.net.capture.records(link_id=link_id, limit=1000)
        rows = [rec.as_dict() for rec in records]
        if filter:
            rows = [row for row in rows if predicate(row)]
        rows = rows[-min(limit, 1000) :]
        return {
            "project_id": project_id,
            "link_id": link_id,
            "filter": filter,
            "count": len(rows),
            "records": rows,
        }

    return await _locked(project_id, work)


@router.get("/{project_id}/pcapng")
async def lab_pcapng(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    link_id: str | None = None,
):
    """Export captured frames as a real .pcapng (NG-CAP-01) — opens in
    Wireshark/tshark with native protocol decode."""
    topo = await _topo(r, project_id)
    if topo.project.mode != "pure-sim":
        raise SimulationError(_EMUL_CAPTURE_REASON)

    def work():
        from engine.netstack.pcapng import write_pcapng

        lab = _lab_for(topo)
        records = lab.net.capture.records(link_id=link_id, limit=1000)
        return write_pcapng(records)

    data = await _locked(project_id, work)
    name = f"netgeo-{project_id[:8]}{('-' + link_id[:8]) if link_id else ''}.pcapng"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.get("/{project_id}/tables/{node_ref}")
async def lab_tables(
    project_id: str, node_ref: str, r: Annotated[MemoryRepository, Depends(repo)]
):
    """Live control-plane state of one device: RIB, ARP, MAC, protocols, NAT."""
    topo = await _topo(r, project_id)

    def work():
        lab = _lab_for(topo)
        dev = lab.net.find_device(node_ref)
        if dev is None:
            raise NotFound(f"node '{node_ref}' not found in lab")
        out: dict = {
            "node": dev.name,
            "kind": dev.kind,
            "interfaces": [i.brief() for i in dev.interfaces.values()],
        }
        arp = getattr(dev, "arp_table", None)
        if arp is not None:
            out["arp"] = [
                {"ip": str(ip), "mac": str(mac), "iface": ifname}
                for ip, (mac, ifname) in sorted(arp.items())
            ]
        nd = getattr(dev, "nd_cache", None)
        if nd is not None:
            out["neighbors6"] = [
                {"ip": str(ip), "mac": str(mac), "iface": ifname}
                for ip, (mac, ifname) in sorted(nd.items(), key=lambda kv: str(kv[0]))
            ]
        if hasattr(dev, "route_table_rows"):
            out["routes"] = dev.route_table_rows()
            out["routes6"] = dev.route_table_rows6()
            out["nat"] = dev.nat_rows()
        if hasattr(dev, "mac_table_rows"):
            out["mac_table"] = dev.mac_table_rows()
        for proc in getattr(dev, "processes", []):
            proto = getattr(proc, "proto", "")
            if proto == "ospf":
                out["ospf_neighbors"] = proc.neighbor_rows()
            elif proto == "bgp":
                out["bgp_peers"] = proc.summary_rows()
            elif proto == "vrrp":
                out.setdefault("vrrp", []).append(proc.status_row())
            elif proto == "ldp":
                out["mpls_forwarding"] = dev.mpls_forwarding_rows()
            elif proto == "l3vpn":
                out["vrfs"] = {
                    name: dev.vrf_route_rows(name) for name in dev.vrf_names()
                }
            elif proto == "vxlan":
                out["vxlan"] = {
                    "mac_vni": proc.mac_vni_rows(),
                    "vtep": proc.vtep_rows(),
                    "evpn": proc.evpn_rows(),
                }
        # QoS per-class counters (NG-SIM-11 §2.6) — present on all devices.
        _cls = ("EF", "AF", "BE", "NC", "LE")
        qos_rows = []
        for i in dev.interfaces.values():
            cfg = i.attachment.qos if i.attachment is not None else None
            enabled = cfg is not None and cfg.enabled
            qos_rows.append(
                {
                    "iface": i.name,
                    "qos_enabled": enabled,
                    "police_bps": cfg.police_bps if cfg else (None, None, None),
                    "police_burst_bytes": cfg.police_burst_bytes if cfg else None,
                    "shaper_bps": cfg.shaper_bps if cfg else None,
                    "shaper_burst_bytes": cfg.shaper_burst_bytes if cfg else None,
                    "drops_policed": i.counters.drops_policed,
                    "shaper_delays": i.counters.shaper_delays,
                    "classes": [
                        {
                            "class": _cls[ci],
                            "tx_frames": i.counters.tx_by_class[ci],
                            "drops": i.counters.drops_queue_by_class[ci],
                            "drops_policed": i.counters.drops_policed_by_class[ci],
                        }
                        for ci in range(len(_cls))
                    ],
                }
            )
        out["qos"] = qos_rows
        return out

    return await _locked(project_id, work)


@router.get("/{project_id}/status")
async def lab_status(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    topo = await _topo(r, project_id)
    from app.services.emul_lab import get_emul_lab_manager
    capture = {"supported": topo.project.mode == "pure-sim"}
    if not capture["supported"]:
        capture["reason"] = _EMUL_CAPTURE_REASON
    emul_capture = {"supported": get_emul_lab_manager().capture_available(topo)}
    if not emul_capture["supported"]:
        emul_capture["reason"] = (
            "requires a rootless lab using the locally built FRR capture image; "
            f"POST /api/lab/{project_id}/rebuild after building the image"
        )

    def work():
        lab = _lab_for(topo)
        return {
            "project_id": project_id,
            "stats": lab.net.stats(),
            "events": lab.net.events_log[-50:],
            "warnings": [{"kind": "duplicate_ip", **d} for d in lab.net.duplicate_ips()]  # RC23 N-18
            + [{"kind": "bad_ip", **d} for d in getattr(lab.net, "bad_ips", ())],  # T-27
            "capabilities": project_capabilities(topo.project.mode),
            "capture": capture,
            "emul_capture": emul_capture,
        }

    return await _locked(project_id, work)


@router.post("/{project_id}/rebuild")
async def lab_rebuild(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    """Force a fresh lab (drops live CLI state and captures)."""
    topo = await _topo(r, project_id)
    from app.services.emul_lab import get_emul_lab_manager
    from app.services.telnet_console import get_telnet_console_manager
    await get_emul_lab_manager().destroy(project_id)
    await get_telnet_console_manager().close_project(project_id)
    netlab.get_lab_manager().invalidate(project_id)

    def work():
        lab = _lab_for(topo)
        return {"project_id": project_id, "stats": lab.net.stats()}

    return await _locked(project_id, work)


@router.post("/{project_id}/auto-address")
async def lab_auto_address(
    project_id: str,
    r: Annotated[MemoryRepository, Depends(repo)],
    dry_run: bool = False,
):
    """Auto-assign dual-stack (IPv4 + IPv6 ULA) addressing to the whole
    topology and persist it (NG-TD-03).

    /30 + /64 for router-to-router links, /24 + /64 per switch broadcast
    domain, host default gateways (v4 and v6) pointed at the first router in
    their domain.

    With ``dry_run=true`` the plan is computed and summarized for the
    addressing wizard's Preview step but NOTHING is persisted — no node update,
    no gateway write, no lab invalidation — so the wizard can show the plan
    before the operator commits.
    """
    topo = await _topo(r, project_id)
    plan = netlab.plan_auto_addressing(topo)

    if dry_run:
        return {
            "project_id": project_id,
            "dry_run": True,
            "nodes_updated": 0,
            "plan": plan,
            "summary": netlab.summarize_plan(plan),
        }

    changed = 0
    for node in topo.nodes:
        node_assign = plan["assignments"].get(node.id) or {}
        node_assign6 = plan["assignments6"].get(node.id) or {}
        gateway = plan["gateways"].get(node.id)
        gateway6 = plan["gateways6"].get(node.id)
        if not node_assign and not node_assign6 and not gateway and not gateway6:
            continue
        interfaces = []
        for iface in node.interfaces:
            # v4 first so callers reading ip[0] keep seeing the IPv4 CIDR.
            ips = [
                ip
                for ip in (node_assign.get(iface.id), node_assign6.get(iface.id))
                if ip
            ]
            interfaces.append(iface.model_copy(update={"ip": ips}) if ips else iface)
        patch: dict = {"interfaces": interfaces}
        if gateway or gateway6:
            intent = dict(node.intent or {})
            if gateway:
                intent["gateway"] = gateway
            if gateway6:
                intent["gateway6"] = gateway6
            patch["intent"] = intent
        updated = await r.update_node(node.id, patch)
        await notify.node_changed(r, updated)
        changed += 1

    netlab.get_lab_manager().invalidate(project_id)
    return {
        "project_id": project_id,
        "dry_run": False,
        "nodes_updated": changed,
        "plan": plan,
        "summary": netlab.summarize_plan(plan),
    }


# ---------------------------------------------------------------------------
# Continuous run lifecycle (S3-a) — Jalur B's equivalent of ``/simulate/*``.
# Nested under ``/run`` (not reusing ``/{project_id}/step`` or
# ``/{project_id}/status`` above) because those already mean something else:
# a single synchronous dispatch and a stats snapshot, not a background-run
# lifecycle. Response shape mirrors ``app/api/simulate.py`` exactly.
# ---------------------------------------------------------------------------


@router.post("/{project_id}/run")
async def lab_run(project_id: str, r: Annotated[MemoryRepository, Depends(repo)], speed: float = 1.0):
    topo = await _topo(r, project_id)
    try:
        return await netlab.get_lab_run_manager().start(topo, speed)
    except Exception as exc:
        raise SimulationError(str(exc)) from exc


@router.post("/{project_id}/run/pause")
async def lab_run_pause(project_id: str):
    return netlab.get_lab_run_manager().pause(project_id)


@router.post("/{project_id}/run/resume")
async def lab_run_resume(project_id: str):
    return netlab.get_lab_run_manager().resume(project_id)


@router.post("/{project_id}/run/step")
async def lab_run_step(project_id: str, r: Annotated[MemoryRepository, Depends(repo)]):
    topo = await _topo(r, project_id)
    try:
        return await netlab.get_lab_run_manager().step(topo)
    except Exception as exc:
        raise SimulationError(str(exc)) from exc


@router.post("/{project_id}/run/stop")
async def lab_run_stop(project_id: str):
    from app.services.emul_lab import get_emul_lab_manager
    from app.services.telnet_console import get_telnet_console_manager

    async def teardown() -> None:
        await get_emul_lab_manager().destroy(project_id)
        await get_telnet_console_manager().close_project(project_id)

    return await netlab.get_lab_run_manager().stop(project_id, before=teardown)


@router.get("/{project_id}/run/status")
async def lab_run_status(project_id: str):
    return netlab.get_lab_run_manager().status(project_id)
