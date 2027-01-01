"""In-memory repository (v0.1 default).

A process-local store so the backend is **runnable and importable without a live
PostgreSQL** — matching the secureops/storagehub "imports OK" smoke-test style.
The async PostgreSQL repository (``infra/db/schema.sql``) is the production
target; both implement the same :class:`Repository` surface so the API layer is
storage-agnostic. Swap via ``app.store.get_repo``.

Thread-safety: guarded by a single ``asyncio.Lock`` — adequate for the single
-worker dev server. Production uses Postgres row-level guarantees instead.
"""
from __future__ import annotations

import asyncio
import atexit
import json
import logging
import re
import shutil
import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import get_settings
from app.core.fileio import write_private_text
from app.models import (
    Activity,
    Annotation,
    Cable,
    ConfigArtifact,
    FiberPath,
    GradeResult,
    ImportSnapshot,
    Interface,
    Link,
    Node,
    PowerFeed,
    Project,
    Rack,
    RfStudy,
    Scenario,
    Site,
    TelemetrySample,
    Topology,
    WhatIfScenario,
    derive_project_mode,
)
from app.models.schemas import IGNORE_UNKNOWN_FIELDS, VmConfig
from app.services.physical import apply_physical, apply_power
from app.utils.ids import new_id

logger = logging.getLogger(__name__)


class NotFound(KeyError):
    """Raised when a resource id does not resolve. Mapped to HTTP 404."""


_TRAILING_DIGITS = re.compile(r"^(.*?)(\d+)$")

# (attribute, model class, dict key field) — drives disk load/save (S2 PERSIST-01).
# Every entry is a pure-data pydantic model; MemoryRepository never holds an
# engine/Network/LabManager object, so there is nothing else to persist.
_PERSISTED: list[tuple[str, type, str]] = [
    ("_projects", Project, "id"),
    ("_nodes", Node, "id"),
    ("_links", Link, "id"),
    ("_scenarios", Scenario, "id"),
    ("_configs", ConfigArtifact, "id"),
    ("_sites", Site, "id"),
    ("_racks", Rack, "id"),
    ("_cables", Cable, "id"),
    ("_power_feeds", PowerFeed, "id"),
    ("_fiber_paths", FiberPath, "id"),
    ("_rf_studies", RfStudy, "id"),
    ("_activities", Activity, "id"),
    ("_grade_results", GradeResult, "id"),
    ("_import_snapshots", ImportSnapshot, "node_id"),  # keyed by node, not its own id
    ("_whatif", WhatIfScenario, "id"),
    ("_telemetry", TelemetrySample, "iface_id"),
]


def _unique_node_name(proposed: str, taken: set[str]) -> str:
    """Return ``proposed`` if free, else the next non-colliding name for its base.

    The base is ``proposed`` with any trailing digits stripped (so ``EdgeRouter1``
    -> base ``EdgeRouter``). We then pick ``base`` + one above the highest existing
    suffix for that base, scanning *all* current names rather than trusting a
    counter — this keeps auto-generated defaults unique even when several clients
    create nodes concurrently or the client suggests a stale number.

    Manually chosen names are unaffected: this only rewrites a name that already
    collides with an existing node in the same project.
    """
    if proposed not in taken:
        return proposed
    m = _TRAILING_DIGITS.match(proposed)
    base = m.group(1) if m else proposed
    suffix_re = re.compile(rf"^{re.escape(base)}(\d+)$")
    highest = 0
    for name in taken:
        sm = suffix_re.match(name)
        if sm:
            highest = max(highest, int(sm.group(1)))
    n = highest + 1
    candidate = f"{base}{n}"
    while candidate in taken:
        n += 1
        candidate = f"{base}{n}"
    return candidate


class MemoryRepository:
    #: site / cable fields a PATCH may set back to null (a null for any other field means "leave it")
    _NULLABLE_DOC_FIELDS = frozenset({"room", "stock_length_m"})

    # Max one disk write per this many seconds (audit #3); <= 0 writes synchronously.
    FLUSH_INTERVAL = 1.0

    def __init__(self, state_path: str | Path | None = None, flush_interval: float | None = None) -> None:
        self._flush_interval = self.FLUSH_INTERVAL if flush_interval is None else flush_interval
        self._dirty = False
        self._batch = 0  # open batch() blocks
        self._io_lock = threading.Lock()
        self._wake = threading.Event()
        self._worker: threading.Thread | None = None
        self._lock = asyncio.Lock()
        self._projects: dict[str, Project] = {}
        self._iface_idx: dict[str, tuple[str, Interface]] | None = None
        self._nodes: dict[str, Node] = {}
        self._links: dict[str, Link] = {}
        self._scenarios: dict[str, Scenario] = {}
        self._configs: dict[str, ConfigArtifact] = {}
        self._configs_by_node: dict[str, list[str]] = defaultdict(list)
        # Physical plant (NG-PH-01/02)
        self._sites: dict[str, Site] = {}
        self._racks: dict[str, Rack] = {}
        self._cables: dict[str, Cable] = {}
        # Power feed graph (PWR-2a): outlet -> inlet edges between power devices and consumers
        self._power_feeds: dict[str, PowerFeed] = {}
        # Fiber plant (NG-FI-01)
        self._fiber_paths: dict[str, FiberPath] = {}
        # RF study persistence (R4 cross-cutting)
        self._rf_studies: dict[str, RfStudy] = {}
        self._whatif: dict[str, WhatIfScenario] = {}
        # Reported interface state (NG-TW-04): latest sample per interface id.
        self._telemetry: dict[str, TelemetrySample] = {}
        # Education activities (NG-EDU-01)
        self._activities: dict[str, Activity] = {}
        # Graded attempts (NG-EDU-03), keyed by result id.
        self._grade_results: dict[str, GradeResult] = {}
        # Import snapshots (NG-TW-03): latest snapshot per node_id (re-import overwrites).
        self._import_snapshots: dict[str, ImportSnapshot] = {}
        # Disk persistence (S2 PERSIST-01). state_path=None -> configured default;
        # "" (e.g. NETGEO_STATE_STORE="") disables it — same convention as auth store.
        raw = get_settings().NETGEO_STATE_STORE if state_path is None else state_path
        self._state_path = Path(raw).expanduser() if raw else None
        self.pruned_on_load = 0  # orphan links dropped by the last _load (ADF-01)
        self._save_error: str | None = None  # last _save failure, surfaced by /api/health
        self._load()

    def _rescue_path(self) -> Path:
        """state.corrupt-<UTC timestamp>; never an existing file."""
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        path = self._state_path.with_name(f"{self._state_path.stem}.corrupt-{stamp}")
        n = 1
        while path.exists():
            path = path.with_name(f"{path.name}-{n}")
            n += 1
        return path

    def _load(self) -> None:
        if self._state_path is None or not self._state_path.is_file():
            return
        try:
            data = json.loads(self._state_path.read_text(encoding="utf-8"))
            loaded: dict[str, dict] = {attr: {} for attr, _, _ in _PERSISTED}
            skipped = 0
            token = IGNORE_UNKNOWN_FIELDS.set(True)
            try:
                for attr, model, key in _PERSISTED:
                    for raw in data.get(attr, []):
                        try:
                            obj = model.model_validate(raw)
                        except Exception:
                            # One broken record must not hide every project (audit #6).
                            skipped += 1
                            logger.warning("Skipped unreadable %s record %r", attr, raw.get("id") if isinstance(raw, dict) else raw, exc_info=True)
                            continue
                        loaded[attr][getattr(obj, key)] = obj
            finally:
                IGNORE_UNKNOWN_FIELDS.reset(token)
            if skipped:  # keep the original: the next save would drop those records for good
                backup = self._rescue_path()
                shutil.copy2(self._state_path, backup)
                logger.warning("Skipped %d unreadable record(s); original kept at %s", skipped, backup)
            for attr, values in loaded.items():
                getattr(self, attr).update(values)
            for cfg in self._configs.values():
                self._configs_by_node[cfg.node_id].append(cfg.id)
            logger.info("Loaded state from %s", self._state_path)
            self._realias_device_types()
            self.pruned_on_load = self._prune_orphan_links()
            if self.pruned_on_load:
                self._save()
        except Exception:
            # Unreadable file (not JSON, wrong shape): rescue it before the next
            # _save() replaces it with an empty state.
            corrupt = self._rescue_path()
            self._state_path.replace(corrupt)
            logger.warning(
                "State store was corrupt — moved to %s and starting empty.", corrupt, exc_info=True
            )

    def _prune_orphan_links(self) -> int:
        """ADF-01: drop links (and their cables) whose endpoint interface no longer exists on any node.
        Idempotent; returns the count. Caller holds the lock (or is in __init__)."""
        live = {i.id for n in self._nodes.values() for i in n.interfaces}
        dead = [lid for lid, l in self._links.items() if l.a_iface not in live or l.b_iface not in live]
        for lid in dead:
            for end in (self._links[lid].a_iface, self._links[lid].b_iface):
                self._mark_iface(end, None)  # no-op for the end that no longer exists
            del self._links[lid]
            self._drop_cables_for_link(lid)
        if dead:
            logger.warning("Pruned %d orphan link(s) with a missing endpoint: %s", len(dead), ", ".join(dead))
        return len(dead)

    def _realias_device_types(self) -> None:
        """VB-2: a node saved against `<vendor>:<id>` keeps resolving when the core pack wins the dedupe,
        and the reverse. Best effort, never fails a load."""
        try:
            from app.api.device_types import (
                realias_nodes,  # lazy: the API layer imports this store
            )

            for node in realias_nodes(list(self._nodes.values())):
                self._nodes[node.id] = node
        except Exception:
            logger.warning("device type alias resolution skipped", exc_info=True)

    def iface_index(self) -> dict[str, tuple[str, Interface]]:
        """``iface id -> (node id, Interface)`` for the whole store; rebuilt lazily after any mutation (panel-state peers)."""
        if self._iface_idx is None:
            self._iface_idx = {i.id: (n.id, i) for n in self._nodes.values() for i in n.interfaces}
        return self._iface_idx

    def peek_node(self, nid: str) -> Node | None:
        return self._nodes.get(nid)

    def peek_link(self, lid: str) -> Link | None:
        return self._links.get(lid)

    def project_nodes(self, pid: str) -> list[Node]:
        return [n for n in self._nodes.values() if n.project_id == pid]

    def project_racks(self, pid: str) -> list[Rack]:
        return [k for k in self._racks.values() if k.project_id == pid]

    def _save(self, lazy: bool = False) -> None:
        """Mark state dirty and write it before returning (an acknowledged create/delete must
        survive a kill). ``lazy`` (high-rate edits: drags, writeback) coalesces to FLUSH_INTERVAL."""
        self._iface_idx = None
        if self._state_path is None:
            return
        self._dirty = True
        if self._batch:
            return
        if self._flush_interval <= 0 or not lazy:
            self.flush()
            return
        if self._worker is None:
            atexit.register(self.flush)  # a daemon thread dies with the process; drain on exit
            self._worker = threading.Thread(target=self._run_worker, name="state-flush", daemon=True)
            self._worker.start()
        self._wake.set()

    @contextmanager
    def batch(self):
        """Many edits, one disk write at the end: an import used to rewrite the whole state once per entity."""
        self._batch += 1
        try:
            yield
        finally:
            self._batch -= 1
            self.flush()

    def _run_worker(self) -> None:
        while True:
            self._wake.wait()
            self._wake.clear()
            self.flush()
            time.sleep(self._flush_interval)  # the rate cap; edits made meanwhile coalesce

    def flush(self) -> None:
        """Write pending changes now (shutdown, export). Atomic temp+rename+fsync; a failure
        leaves the old file in place and the state dirty so the next flush retries."""
        if self._state_path is None:
            return
        with self._io_lock:
            if not self._dirty:
                return
            self._dirty = False  # clear first: an edit during the write re-marks it
            try:
                write_private_text(self._state_path, "{" + ", ".join(
                    f'"{attr}": [{", ".join(obj.model_dump_json() for obj in list(getattr(self, attr).values()))}]'
                    for attr, _, _ in _PERSISTED) + "}")
                self._save_error = None
            except Exception as exc:
                self._dirty = True
                self._save_error = f"{type(exc).__name__}: {exc}"
                logger.exception("Failed to persist state to %s", self._state_path)

    def save_status(self) -> dict:
        return {"last_save_ok": self._save_error is None, "error": self._save_error}

    # --- projects -----------------------------------------------------------
    async def list_projects(self) -> list[Project]:
        return list(self._projects.values())

    async def get_project(self, pid: str) -> Project:
        try:
            return self._projects[pid]
        except KeyError as exc:
            raise NotFound(pid) from exc

    async def create_project(self, name: str, description: str = "") -> Project:
        async with self._lock:
            proj = Project(id=new_id(), name=name, description=description)
            self._projects[proj.id] = proj
            self._save()
            return proj

    async def delete_project(self, pid: str) -> None:
        async with self._lock:
            await self.get_project(pid)
            node_ids = {n.id for n in self._nodes.values() if n.project_id == pid}
            for attr in ("_nodes", "_links", "_scenarios", "_sites", "_racks",
                         "_cables", "_power_feeds", "_fiber_paths", "_rf_studies", "_import_snapshots", "_whatif", "_telemetry"):
                items = getattr(self, attr)
                for key, item in list(items.items()):
                    if item.project_id == pid:
                        del items[key]
            for key, config in list(self._configs.items()):
                if config.node_id in node_ids:
                    del self._configs[key]
            for node_id in node_ids:
                self._configs_by_node.pop(node_id, None)
            del self._projects[pid]
            self._save()

    async def export_project(self, pid: str) -> dict:
        """Raw per-project entities for archival (NG-WS-03).

        Unlike :meth:`topology` this does *not* fold cable physics into links:
        the archive must capture links exactly as stored so a round-trip does
        not double-apply propagation delay / re-derive ``errored`` on import.
        Raises :class:`NotFound` if the project id is unknown.
        """
        proj = await self.get_project(pid)  # raises NotFound
        self.flush()  # disk matches what is being exported
        node_ids = {n.id for n in self._nodes.values() if n.project_id == pid}
        return {
            "project": proj,
            "nodes": [n for n in self._nodes.values() if n.project_id == pid],
            "links": [l for l in self._links.values() if l.project_id == pid],
            "sites": [s for s in self._sites.values() if s.project_id == pid],
            "racks": [rk for rk in self._racks.values() if rk.project_id == pid],
            "cables": [c for c in self._cables.values() if c.project_id == pid],
            "power_feeds": [f for f in self._power_feeds.values() if f.project_id == pid],
            "scenarios": [s for s in self._scenarios.values() if s.project_id == pid],
            "configs": [c for c in self._configs.values() if c.node_id in node_ids],
            "fiber_paths": [f for f in self._fiber_paths.values() if f.project_id == pid],
            "rf_studies": [s for s in self._rf_studies.values() if s.project_id == pid],
            "whatif": [s for s in self._whatif.values() if s.project_id == pid],
        }

    async def topology(self, pid: str) -> Topology:
        proj = await self.get_project(pid)
        nodes = [n for n in self._nodes.values() if n.project_id == pid]
        links = [l for l in self._links.values() if l.project_id == pid]
        sites = [s for s in self._sites.values() if s.project_id == pid]
        racks = [rk for rk in self._racks.values() if rk.project_id == pid]
        cables = [c for c in self._cables.values() if c.project_id == pid]
        # N-6b: `mode` reflects the nodes' actual mode, recomputed on every
        # read — never persisted (the stored Project always keeps the
        # backward-compatible "pure-sim" default; see derive_project_mode).
        derived = derive_project_mode(nodes)
        if proj.mode != derived:
            proj = proj.model_copy(update={"mode": derived})
        topo = Topology(
            project=proj, nodes=nodes, links=links,
            annotations=proj.annotations, sites=sites, racks=racks, cables=cables,
        )
        # Fold cable physics (propagation delay + over-length errors, NG-PH-03)
        # into the links so every consumer — view, sim, lab — is consistent.
        return apply_power(apply_physical(topo))

    async def update_annotations(self, pid: str, annotations: list[Annotation]) -> list[Annotation]:
        """Replace the project's decorative canvas objects as one validated list."""
        async with self._lock:
            project = await self.get_project(pid)
            self._projects[pid] = project.model_copy(update={"annotations": annotations})
            self._save()
            return annotations

    # --- nodes --------------------------------------------------------------
    async def get_node(self, nid: str) -> Node:
        try:
            return self._nodes[nid]
        except KeyError as exc:
            raise NotFound(nid) from exc

    async def add_node(self, node: Node) -> Node:
        async with self._lock:
            # Enforce unique node names within a project. The store is the
            # authority so uniqueness holds even with multiple clients; the
            # final (possibly rewritten) name is returned to the caller.
            taken = {
                n.name for n in self._nodes.values() if n.project_id == node.project_id
            }
            unique = _unique_node_name(node.name, taken)
            if unique != node.name:
                node = node.model_copy(update={"name": unique})
            self._nodes[node.id] = node
            self._save()
            return node

    # Node fields whose value may legitimately be None (i.e. "clear this field"),
    # as opposed to fields where None simply means "not provided in this PATCH".
    _NULLABLE_NODE_FIELDS: frozenset[str] = frozenset(
        {"lat", "lon", "radio", "intent", "config_ref", "site_id", "device_type_id", "mount", "nos_type", "vm"}
    )

    async def update_node(self, nid: str, patch: dict) -> Node:
        async with self._lock:
            node = await self.get_node(nid)
            # Allow None only for genuinely nullable fields (clearing a geo position,
            # removing a radio, etc.).  For non-nullable fields (name, nos, mode, …)
            # a None value from a partial PATCH body means "not provided", so skip it.
            filtered = {
                k: v
                for k, v in patch.items()
                if v is not None or k in self._NULLABLE_NODE_FIELDS
            }
            if (name := filtered.get("name")) and name != node.name and any(
                    n.name == name and n.id != nid and n.project_id == node.project_id for n in self._nodes.values()):
                from app.exceptions.base import Conflict
                raise Conflict(f"another device is already named {name!r}", code="name_taken")
            # site_id is the truth. A node placed into a rack inherits the rack's
            # site so the two can never disagree; reject rather than reconcile
            # afterwards (NG-PH-01 A1.3).
            if "rack_id" in filtered and filtered["rack_id"] is not None:
                rack = self._racks.get(filtered["rack_id"])
                if rack is not None and rack.site_id is not None:
                    # effective site_id = what this patch explicitly says, else
                    # whatever the node already has — either way, it must not
                    # disagree with the target rack's site.
                    current = filtered.get("site_id", node.site_id)
                    if current is not None and current != rack.site_id:
                        from app.exceptions.base import Conflict
                        node_site = self._sites.get(current)
                        rack_site = self._sites.get(rack.site_id)
                        raise Conflict(
                            f"'{node.name}' belongs to site "
                            f"'{node_site.name if node_site else current}', which "
                            f"differs from rack '{rack.name}''s site "
                            f"'{rack_site.name if rack_site else rack.site_id}' — "
                            "cross-site moves aren't allowed."
                        )
                    filtered["site_id"] = rack.site_id

            # RU placement validation (NG-PH3D P2): a rack/RU change must land
            # in-range and on rack-units no other node already occupies.
            # Applies to first placement, re-placement, and cross-rack moves
            # alike — they're all the same "where does this node live" write.
            touches_placement = {"rack_id", "ru_start", "ru_span"} & filtered.keys()
            eff_rack_id = filtered.get("rack_id", node.rack_id)
            if touches_placement and eff_rack_id is not None:
                eff_ru_start = filtered.get("ru_start", node.ru_start)
                eff_ru_span = filtered.get("ru_span", node.ru_span) or 1
                if eff_ru_start is not None:
                    rack = self._racks.get(eff_rack_id)
                    if rack is not None:
                        lo, hi = eff_ru_start, eff_ru_start + eff_ru_span - 1
                        if lo < 1 or hi > rack.ru_height:
                            from app.exceptions.base import ValidationError
                            raise ValidationError(
                                f"RU {lo}-{hi} does not fit rack {rack.name!r} "
                                f"({rack.ru_height}U)"
                            )
                        for other in self._nodes.values():
                            if (
                                other.id == nid
                                or other.rack_id != eff_rack_id
                                or other.ru_start is None
                            ):
                                continue
                            o_lo = other.ru_start
                            o_hi = o_lo + (other.ru_span or 1) - 1
                            if lo <= o_hi and o_lo <= hi:
                                from app.exceptions.base import Conflict
                                raise Conflict(
                                    f"RU {lo}-{hi} conflicts with {other.name!r} "
                                    f"(U{o_lo}-U{o_hi}) in rack {rack.name!r}"
                                )

            if "interfaces" in filtered:  # PATCH bodies carry plain dicts; model_copy would store them raw
                filtered["interfaces"] = [Interface.model_validate(i) if isinstance(i, dict) else i
                                          for i in filtered["interfaces"]]
                # which cable sits in a port is this store's to say: a client's copy may be older than the last cable change
                cabled = {end: link.id for link in self._links.values() for end in (link.a_iface, link.b_iface)}
                filtered["interfaces"] = [i.model_copy(update={"peer_link_id": cabled.get(i.id)}) for i in filtered["interfaces"]]
            if isinstance(filtered.get("vm"), dict):
                filtered["vm"] = VmConfig.model_validate(filtered["vm"])
            updated = node.model_copy(update=filtered)
            self._nodes[nid] = updated
            if "interfaces" in filtered:
                self._prune_orphan_links()  # an interface removed here takes its link with it
            self._save(lazy=True)
            return updated

    async def place_nodes(self, project_id: str, placements: list[dict], guard=None) -> list[Node]:
        """All-or-nothing rack placement (auto-rack confirm): ``guard`` (sync, may raise) runs under
        the lock, every placement is validated with the ``update_node`` rules (range, overlap, site),
        then all are applied with one disk write. ponytail: not ported to the PostgresRepository sketch."""
        from app.exceptions.base import ValidationError
        async with self._lock:
            if guard is not None:
                guard()
            moving = {p["node_id"] for p in placements}
            used: dict[str, list[tuple[int, int, str]]] = defaultdict(list)
            for n in self._nodes.values():
                if n.rack_id and n.ru_start is not None and n.id not in moving:
                    used[n.rack_id].append((n.ru_start, n.ru_start + (n.ru_span or 1) - 1, n.name))
            problems, staged = [], []
            for p in placements:
                node, rack = self._nodes.get(p["node_id"]), self._racks.get(p["rack_id"])
                if node is None or node.project_id != project_id:
                    problems.append(f"unknown node {p['node_id']}")
                    continue
                if rack is None or rack.project_id != project_id:
                    problems.append(f"{node.name}: unknown rack {p['rack_id']}")
                    continue
                lo, hi = p["ru_start"], p["ru_start"] + p["ru_span"] - 1
                if lo < 1 or hi > rack.ru_height:
                    problems.append(f"{node.name}: RU {lo}-{hi} does not fit rack {rack.name!r} ({rack.ru_height}U)")
                elif rack.site_id and node.site_id and node.site_id != rack.site_id:
                    problems.append(f"{node.name}: belongs to another site than rack {rack.name!r}")
                elif clash := next((o for o in used[rack.id] if lo <= o[1] and o[0] <= hi), None):
                    problems.append(f"{node.name}: RU {lo}-{hi} clashes with {clash[2]!r} (U{clash[0]}-U{clash[1]}) in {rack.name!r}")
                else:
                    used[rack.id].append((lo, hi, node.name))
                    staged.append((node, rack, p))
            if problems:
                raise ValidationError("; ".join(problems), code="invalid_placement")
            out = []
            for node, rack, p in staged:
                updated = node.model_copy(update={"rack_id": rack.id, "ru_start": p["ru_start"], "ru_span": p["ru_span"],
                                                  "site_id": rack.site_id or node.site_id})
                self._nodes[node.id] = updated
                out.append(updated)
            self._save(lazy=True)
            return out

    async def delete_node(self, nid: str) -> None:
        async with self._lock:
            node = await self.get_node(nid)
            iface_ids = {i.id for i in node.interfaces}
            # cascade: drop links touching this node's interfaces
            dead = [lid for lid, l in self._links.items()
                    if l.a_iface in iface_ids or l.b_iface in iface_ids]
            for lid in dead:
                for end in (self._links[lid].a_iface, self._links[lid].b_iface):
                    if end not in iface_ids:
                        self._mark_iface(end, None)  # free the neighbour's port
                del self._links[lid]
                self._drop_cables_for_link(lid)
            for cid in self._configs_by_node.pop(nid, []):
                self._configs.pop(cid, None)
            # cascade: drop import snapshot for this node (NG-TW-03) and the power feeds touching it (PWR-2a)
            self._import_snapshots.pop(nid, None)
            for iface_id in iface_ids:
                self._telemetry.pop(iface_id, None)
            for fid in [f.id for f in self._power_feeds.values() if nid in (f.from_node_id, f.to_node_id)]:
                del self._power_feeds[fid]
            del self._nodes[nid]
            self._save()

    # --- links --------------------------------------------------------------
    async def add_link(self, link: Link) -> Link:
        async with self._lock:
            # Guard: an interface may only be an endpoint of one live link at a
            # time (the correct invariant is per-interface, not per-node-pair —
            # multi-link LAG between the same two nodes is intentionally allowed,
            # as long as each physical interface is only used once).
            occupied = {l.a_iface for l in self._links.values()} | {
                l.b_iface for l in self._links.values()
            }
            busy = [iid for iid in (link.a_iface, link.b_iface) if iid in occupied]
            if busy:
                from app.exceptions.base import Conflict
                raise Conflict(
                    f"interface(s) already in use by another link: {', '.join(busy)}"
                )
            self._links[link.id] = link
            self._save()
            return link

    async def add_link_atomic(self, build) -> Link:
        """Create a link and mark its ports used in ONE lock hold and one disk write, so no reader sees a
        used port without its link (QA RC4 F01/F16). ``build(nodes)`` is sync and pure: it returns
        ``(link, {node_id: updated Node})`` from the current nodes, and runs under the lock so two creates
        cannot pick the same free port."""
        async with self._lock:
            link, updated = build(self._nodes)
            occupied = {i for l in self._links.values() for i in (l.a_iface, l.b_iface)}
            busy = [iid for iid in (link.a_iface, link.b_iface) if iid in occupied]
            if busy:
                from app.exceptions.base import Conflict
                raise Conflict(f"interface(s) already in use by another link: {', '.join(busy)}")
            self._nodes.update(updated)
            self._links[link.id] = link
            self._save()
            return link

    async def get_link(self, lid: str) -> Link:
        try:
            return self._links[lid]
        except KeyError as exc:
            raise NotFound(lid) from exc

    async def update_link(self, lid: str, patch: dict) -> Link:
        async with self._lock:
            link = await self.get_link(lid)
            updated = link.model_copy(update={k: v for k, v in patch.items() if v is not None})
            self._links[lid] = updated
            self._save()
            return updated

    def _mark_iface(self, iface_id: str, link_id: str | None) -> None:
        """Point ``Interface.peer_link_id`` at ``link_id`` (None clears it). Caller holds the lock."""
        for nid, node in self._nodes.items():
            for i, iface in enumerate(node.interfaces):
                if iface.id == iface_id and iface.peer_link_id != link_id:
                    ifaces = list(node.interfaces)
                    ifaces[i] = iface.model_copy(update={"peer_link_id": link_id})
                    self._nodes[nid] = node.model_copy(update={"interfaces": ifaces})
                    return

    async def relink(self, lid: str, a_iface: str, b_iface: str, patch: dict | None = None) -> Link:
        """Atomically move a link's ends (re-port): one lock hold, one disk write. The Link id and
        its Cables stay; a full a<->b swap swaps each cable's transceiver pair with it.
        ponytail: not ported to the unwired PostgresRepository sketch."""
        async with self._lock:
            link = await self.get_link(lid)
            taken = {i for other in self._links.values() if other.id != lid for i in (other.a_iface, other.b_iface)}
            busy = [i for i in (a_iface, b_iface) if i in taken]
            if busy:
                from app.exceptions.base import Conflict
                raise Conflict(f"interface(s) already in use by another link: {', '.join(busy)}",
                               code="port_occupied")
            rest = {k: v for k, v in (patch or {}).items() if v is not None and k not in ("a_iface", "b_iface")}
            updated = link.model_copy(update={**rest, "a_iface": a_iface, "b_iface": b_iface})
            for old in {link.a_iface, link.b_iface} - {a_iface, b_iface}:
                self._mark_iface(old, None)
            for new in (a_iface, b_iface):
                self._mark_iface(new, lid)
            if (a_iface, b_iface) == (link.b_iface, link.a_iface):
                for cid, cable in self._cables.items():
                    if cable.link_id == lid:
                        self._cables[cid] = cable.model_copy(update={"transceivers": cable.transceivers[::-1]})
            self._links[lid] = updated
            self._save()
            return updated

    async def delete_link(self, lid: str) -> None:
        async with self._lock:
            link = await self.get_link(lid)
            del self._links[lid]
            for iid in (link.a_iface, link.b_iface):  # release the ports in the same hold as the link
                for node in self._nodes.values():
                    if any(i.id == iid and i.peer_link_id == lid for i in node.interfaces):
                        self._mark_iface(iid, None)
            self._drop_cables_for_link(lid)
            self._save()

    # --- physical plant (NG-PH-01/02) ---------------------------------------
    def _drop_cables_for_link(self, lid: str) -> None:
        """Cables realize a link; a link's removal takes its cables with it.
        Caller holds the lock (or is inside a cascading delete)."""
        for cid in [c.id for c in self._cables.values() if c.link_id == lid]:
            del self._cables[cid]

    async def add_site(self, site: Site) -> Site:
        async with self._lock:
            self._sites[site.id] = site
            self._save()
            return site

    async def list_sites(self, pid: str) -> list[Site]:
        return [s for s in self._sites.values() if s.project_id == pid]

    async def get_site(self, sid: str) -> Site:
        try:
            return self._sites[sid]
        except KeyError as exc:
            raise NotFound(sid) from exc

    async def update_site(self, sid: str, patch: dict) -> Site:
        async with self._lock:
            site = self._sites.get(sid)
            if site is None:
                raise NotFound(sid)
            # model_copy skips validation — revalidate the merged dict so a bad
            # lat/lon in the patch is rejected instead of stored raw.
            updated = Site.model_validate(
                {**site.model_dump(), **{k: v for k, v in patch.items() if v is not None or k in self._NULLABLE_DOC_FIELDS}}
            )
            self._sites[sid] = updated
            self._save()
            return updated

    async def delete_site(self, sid: str) -> None:
        async with self._lock:
            if sid not in self._sites:
                raise NotFound(sid)
            del self._sites[sid]
            # Racks/nodes keep working without a site — clear the back-reference
            # rather than cascading a delete the user did not ask for.
            for rid, rack in self._racks.items():
                if rack.site_id == sid:
                    self._racks[rid] = rack.model_copy(update={"site_id": None})
            for nid, node in self._nodes.items():
                if node.site_id == sid:
                    self._nodes[nid] = node.model_copy(update={"site_id": None})
            self._save()

    async def add_rack(self, rack: Rack) -> Rack:
        async with self._lock:
            self._racks[rack.id] = rack
            self._save()
            return rack

    async def get_rack(self, rid: str) -> Rack:
        try:
            return self._racks[rid]
        except KeyError as exc:
            raise NotFound(rid) from exc

    async def update_rack(self, rid: str, patch: dict) -> Rack:
        async with self._lock:
            rack = self._racks.get(rid)
            if rack is None:
                raise NotFound(rid)
            updated = Rack.model_validate(
                {**rack.model_dump(), **{k: v for k, v in patch.items() if v is not None}}
            )
            self._racks[rid] = updated
            self._save()
            return updated

    async def delete_rack(self, rid: str) -> None:
        async with self._lock:
            if rid not in self._racks:
                raise NotFound(rid)
            del self._racks[rid]
            for nid, node in self._nodes.items():   # the units stay in the topology, without a place
                if node.rack_id == rid:
                    self._nodes[nid] = node.model_copy(update={"rack_id": None, "ru_start": None})
            self._save()

    async def add_cable(self, cable: Cable) -> Cable:
        async with self._lock:
            if cable.link_id not in self._links:
                raise NotFound(cable.link_id)
            self._cables[cable.id] = cable
            self._save()
            return cable

    async def get_cable(self, cid: str) -> Cable:
        try:
            return self._cables[cid]
        except KeyError as exc:
            raise NotFound(cid) from exc

    async def update_cable(self, cid: str, patch: dict) -> Cable:
        async with self._lock:
            cable = self._cables.get(cid)
            if cable is None:
                raise NotFound(cid)
            # Re-validate nested transceiver metadata; model_copy(update=...)
            # deliberately skips Pydantic validation and would persist raw
            # dicts instead of CableTransceiver values.
            updated = Cable.model_validate(
                {**cable.model_dump(), **{k: v for k, v in patch.items() if v is not None or k in self._NULLABLE_DOC_FIELDS}}
            )
            self._cables[cid] = updated
            self._save()
            return updated

    async def delete_cable(self, cid: str) -> None:
        async with self._lock:
            if cid not in self._cables:
                raise NotFound(cid)
            del self._cables[cid]
            self._save()

    # --- power feeds (PWR-2a) ------------------------------------------------
    async def add_power_feed(self, feed: PowerFeed) -> PowerFeed:
        async with self._lock:
            for nid in (feed.from_node_id, feed.to_node_id):
                if nid is not None and nid not in self._nodes:
                    raise NotFound(nid)
            self._power_feeds[feed.id] = feed
            self._save()
            return feed

    async def list_power_feeds(self, pid: str) -> list[PowerFeed]:
        return [f for f in self._power_feeds.values() if f.project_id == pid]

    async def get_power_feed(self, fid: str) -> PowerFeed:
        try:
            return self._power_feeds[fid]
        except KeyError as exc:
            raise NotFound(fid) from exc

    async def update_power_feed(self, fid: str, patch: dict) -> PowerFeed:
        async with self._lock:
            feed = await self.get_power_feed(fid)
            updated = PowerFeed.model_validate({**feed.model_dump(), **{k: v for k, v in patch.items() if v is not None}})
            self._power_feeds[fid] = updated
            self._save()
            return updated

    async def delete_power_feed(self, fid: str) -> None:
        async with self._lock:
            await self.get_power_feed(fid)
            del self._power_feeds[fid]
            self._save()

    # --- scenarios ----------------------------------------------------------
    async def list_scenarios(self, pid: str) -> list[Scenario]:
        return [s for s in self._scenarios.values() if s.project_id == pid]

    async def add_scenario(self, scenario: Scenario) -> Scenario:
        async with self._lock:
            self._scenarios[scenario.id] = scenario
            self._save()
            return scenario

    # --- education activities (NG-EDU-01) -----------------------------------
    async def list_activities(self) -> list[Activity]:
        return list(self._activities.values())

    async def get_activity(self, aid: str) -> Activity:
        try:
            return self._activities[aid]
        except KeyError as exc:
            raise NotFound(aid) from exc

    async def add_activity(self, activity: Activity) -> Activity:
        async with self._lock:
            self._activities[activity.id] = activity
            self._save()
            return activity

    async def update_activity(self, aid: str, patch: dict) -> Activity:
        """``patch`` holds only the fields the caller sent; ``None`` clears (e.g. the time limit)."""
        async with self._lock:
            if aid not in self._activities:
                raise NotFound(aid)
            updated = Activity.model_validate({**self._activities[aid].model_dump(), **patch})
            self._activities[aid] = updated
            self._save()
            return updated

    async def delete_activity(self, aid: str) -> None:
        async with self._lock:
            if aid not in self._activities:
                raise NotFound(aid)
            del self._activities[aid]
            self._save()

    # --- graded attempts (NG-EDU-03) ----------------------------------------
    async def add_grade_result(self, result: GradeResult) -> GradeResult:
        async with self._lock:
            self._grade_results[result.id] = result
            self._save()
            return result

    async def list_grade_results(self, activity_id: str) -> list[GradeResult]:
        return [
            g for g in self._grade_results.values() if g.activity_id == activity_id
        ]

    # --- fiber plant (NG-FI-01) ---------------------------------------------
    async def list_fiber_paths(self, pid: str) -> list[FiberPath]:
        return [p for p in self._fiber_paths.values() if p.project_id == pid]

    async def get_fiber_path(self, fid: str) -> FiberPath:
        try:
            return self._fiber_paths[fid]
        except KeyError as exc:
            raise NotFound(fid) from exc

    async def add_fiber_path(self, path: FiberPath) -> FiberPath:
        async with self._lock:
            self._fiber_paths[path.id] = path
            self._save()
            return path

    async def update_fiber_path(self, fid: str, patch: dict) -> FiberPath:
        async with self._lock:
            path = self._fiber_paths.get(fid)
            if path is None:
                raise NotFound(fid)
            # model_copy skips validation → patched dicts would stay raw dicts
            # and crash loss_budget; revalidate the merged path instead.
            updated = FiberPath.model_validate(
                {**path.model_dump(), **{k: v for k, v in patch.items() if v is not None}}
            )
            self._fiber_paths[fid] = updated
            self._save()
            return updated

    async def delete_fiber_path(self, fid: str) -> None:
        async with self._lock:
            if fid not in self._fiber_paths:
                raise NotFound(fid)
            del self._fiber_paths[fid]
            self._save()

    # --- RF study persistence (R4 cross-cutting) ----------------------------
    # --- saved what-if scenarios (NG-TW-05) ------------------------------------
    async def list_whatif(self, pid: str) -> list[WhatIfScenario]:
        return [s for s in self._whatif.values() if s.project_id == pid]

    async def get_whatif(self, sid: str) -> WhatIfScenario:
        try:
            return self._whatif[sid]
        except KeyError as exc:
            raise NotFound(sid) from exc

    async def add_whatif(self, scenario: WhatIfScenario) -> WhatIfScenario:
        async with self._lock:
            self._whatif[scenario.id] = scenario
            self._save()
            return scenario

    async def delete_whatif(self, sid: str) -> None:
        async with self._lock:
            if sid not in self._whatif:
                raise NotFound(sid)
            del self._whatif[sid]
            self._save()

    # --- reported telemetry (NG-TW-04) -----------------------------------------
    async def list_telemetry(self, pid: str) -> list[TelemetrySample]:
        return [t for t in self._telemetry.values() if t.project_id == pid]

    async def save_telemetry(self, samples: list[TelemetrySample]) -> None:
        """Upsert per interface; an older reading never replaces a newer one."""
        async with self._lock:
            for sample in samples:
                old = self._telemetry.get(sample.iface_id)
                if old is None or old.ts <= sample.ts:
                    self._telemetry[sample.iface_id] = sample
            self._save(lazy=True)  # pushed often: coalesce the disk writes

    async def list_rf_studies(self, pid: str) -> list[RfStudy]:
        return [s for s in self._rf_studies.values() if s.project_id == pid]

    async def get_rf_study(self, sid: str) -> RfStudy:
        try:
            return self._rf_studies[sid]
        except KeyError as exc:
            raise NotFound(sid) from exc

    async def add_rf_study(self, study: RfStudy) -> RfStudy:
        async with self._lock:
            self._rf_studies[study.id] = study
            self._save()
            return study

    async def delete_rf_study(self, sid: str) -> None:
        async with self._lock:
            if sid not in self._rf_studies:
                raise NotFound(sid)
            del self._rf_studies[sid]
            self._save()

    # --- import snapshots (NG-TW-03) ----------------------------------------
    async def save_import_snapshot(self, snap: ImportSnapshot) -> ImportSnapshot:
        async with self._lock:
            self._import_snapshots[snap.node_id] = snap
            self._save()
            return snap

    async def get_import_snapshot(self, node_id: str) -> ImportSnapshot | None:
        return self._import_snapshots.get(node_id)

    async def delete_import_snapshot(self, node_id: str) -> None:
        async with self._lock:
            self._import_snapshots.pop(node_id, None)
            self._save()

    # --- config artifacts (append-only history) -----------------------------
    async def add_config(self, artifact: ConfigArtifact) -> ConfigArtifact:
        async with self._lock:
            ids = self._configs_by_node.get(artifact.node_id)
            if ids and self._configs[ids[-1]].content == artifact.content:
                return self._configs[ids[-1]]  # unchanged: don't grow the history
            self._configs[artifact.id] = artifact
            self._configs_by_node[artifact.node_id].append(artifact.id)
            self._save()
            return artifact

    async def configs_for_node(self, nid: str) -> list[ConfigArtifact]:
        return [self._configs[i] for i in self._configs_by_node.get(nid, [])]
