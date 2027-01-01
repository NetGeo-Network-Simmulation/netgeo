"""Sketsa repository PostgreSQL async (target produksi).

Mengimplementasikan *surface* yang sama dengan :class:`MemoryRepository`
(``app/store/memory.py``) memakai SQLAlchemy 2.0 async + asyncpg, sehingga
lapisan API tidak berubah sama sekali (Dependency Inversion — lihat
``app/store/__init__.py``). Untuk mengaktifkannya, ganti ``get_repo()`` agar
mengembalikan ``PostgresRepository(session_factory)``; kontrak API/skema tetap.

Status: **sketsa, TIDAK terpasang** — ``get_repo()`` hanya mengembalikan
``MemoryRepository``; tidak ada kode produksi yang memakai modul ini. Pemetaan
ORM <-> Pydantic sudah mencakup semua entitas yang dipersist state.json
(``memory._PERSISTED``) dan ``tests/test_postgres_mapping.py`` menjaga agar field
model baru tanpa kolom gagal keras, bukan hilang diam-diam. Belum dipindahkan:
invarian penempatan di ``MemoryRepository.update_node`` (konflik RU, site vs
rak). DDL kanonik ada di ``infra/db/migrations/`` (tree yang ditarget modul
ini, lihat README-nya); ``0002_store_full_model`` menambah kolom/tabelnya.

Catatan pemetaan:
- Node/Link/Project memakai satu kolom per field; objek bersarang (``interfaces``,
  ``radio``, ``mount``, ``installed_modules``) disimpan sebagai JSON. ``None``
  pada ``installed_modules`` (= "pakai default_module") tetap dibedakan dari
  ``[]`` (= sengaja kosong): ``None`` menjadi SQL NULL.
- Entitas fisik/edu/RF (site, rak, kabel, jalur fiber, studi RF, aktivitas, hasil
  nilai, snapshot impor) disimpan sebagai dokumen JSON utuh (``data``) ditambah
  kolom kunci untuk query/cascade, sehingga field baru ikut tersimpan.
- ``Project.mode`` disimpan tetapi selalu diturunkan ulang saat ``topology()``
  (sama dengan MemoryRepository).
- ``config artifacts`` append-only (riwayat), diurut ``generated_at``.

Catatan lingkungan:
- Modul ini dirancang untuk **Python 3.12** (tech-stack WAJIB, MASTER_SPEC §2)
  dengan SQLAlchemy 2.0. Di Python 3.14 (bleeding-edge) terdapat bug resolusi
  tipe pada ``Mapped[X | None]`` di SQLAlchemy 2.0.35 (``make_union_type``),
  sehingga *konfigurasi mapper* (saat import) bisa gagal, dan ``asyncpg==0.29.0``
  (requirements.txt) tidak ter-build di 3.14. Ini TIDAK memengaruhi jalur default
  backend: ``MemoryRepository`` adalah store default. Aktifkan PostgresRepository
  hanya pada runtime 3.12 sesuai spec, atau naikkan pin asyncpg/SQLAlchemy dulu.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    delete,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.exceptions.base import Conflict
from app.models import (
    Activity,
    Annotation,
    Cable,
    ConfigArtifact,
    FiberPath,
    GradeResult,
    ImportSnapshot,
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
from app.models.schemas import IGNORE_UNKNOWN_FIELDS
from app.services.physical import apply_physical, apply_power
from app.store.memory import MemoryRepository, NotFound, _unique_node_name
from app.utils.ids import new_id


# --- ORM (ringkas; DDL kanonik ada di infra/db/migrations) ------------------
class Base(DeclarativeBase):
    """Declarative base untuk model ORM NetGeo."""


class ProjectRow(Base):
    __tablename__ = "projects"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, default="")
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    mode: Mapped[str] = mapped_column(String(16), default="pure-sim")
    annotations: Mapped[list] = mapped_column(JSON, default=list)


class NodeRow(Base):
    __tablename__ = "nodes"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(32))
    nos: Mapped[str] = mapped_column(String(32))
    nos_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    os: Mapped[str] = mapped_column(String(16), default="linux", server_default="linux")
    mode: Mapped[str] = mapped_column(String(8))
    x: Mapped[float] = mapped_column(Float, default=0.0)
    y: Mapped[float] = mapped_column(Float, default=0.0)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    radio: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="stopped")
    config_ref: Mapped[str | None] = mapped_column(String(36), nullable=True)
    # topologi graph JSON-serializable (MASTER_SPEC §2)
    interfaces: Mapped[list] = mapped_column(JSON, default=list)
    intent: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # Penempatan fisik (NG-PH-01). Tanpa FK ke racks/sites: MemoryRepository juga tidak memaksanya.
    rack_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    ru_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ru_span: Mapped[int] = mapped_column(Integer, default=1)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    device_type_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    mount: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    vm: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # None (SQL NULL) = default_module berlaku; [] = sengaja kosong.
    installed_modules: Mapped[list | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    power_state: Mapped[str] = mapped_column(String(3), default="on")
    uid_led: Mapped[bool] = mapped_column(Boolean, default=False)


class LinkRow(Base):
    __tablename__ = "links"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    a_iface: Mapped[str] = mapped_column(String(36), index=True)
    b_iface: Mapped[str] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(16))
    bandwidth: Mapped[int] = mapped_column(Integer)
    delay: Mapped[float] = mapped_column(Float)
    loss: Mapped[float] = mapped_column(Float)
    mtu: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="up")


class ScenarioRow(Base):
    __tablename__ = "scenarios"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    steps: Mapped[list] = mapped_column(JSON, default=list)
    expected_outcomes: Mapped[list] = mapped_column(JSON, default=list)


class ConfigRow(Base):
    __tablename__ = "config_artifacts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    node_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("nodes.id", ondelete="CASCADE"), index=True
    )
    vendor: Mapped[str] = mapped_column(String(32))
    format: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# Entitas dokumen: ``data`` = model_dump(mode="json") utuh, kolom lain hanya kunci query/cascade.
class SiteRow(Base):
    __tablename__ = "sites"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class RackRow(Base):
    __tablename__ = "racks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    site_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    data: Mapped[dict] = mapped_column(JSON)


class CableRow(Base):
    __tablename__ = "cables"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    link_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class PowerFeedRow(Base):
    __tablename__ = "power_feeds"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class FiberPathRow(Base):
    __tablename__ = "fiber_paths"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class RfStudyRow(Base):
    __tablename__ = "rf_studies"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class WhatIfRow(Base):
    __tablename__ = "whatif_scenarios"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class TelemetryRow(Base):
    __tablename__ = "telemetry_samples"
    iface_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class ActivityRow(Base):
    __tablename__ = "activities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class GradeResultRow(Base):
    __tablename__ = "grade_results"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    activity_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class ImportSnapshotRow(Base):
    __tablename__ = "import_snapshots"
    # satu snapshot per node (impor ulang menimpa), seperti MemoryRepository
    node_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON)


# --- mappers ORM <-> Pydantic ----------------------------------------------
# Model kolom-per-field (Project/Node/Link/Scenario/Config): kolom == nama field, jadi
# ``Row(**dump)`` menolak (TypeError) field model yang tak punya kolom, bukan membuangnya diam-diam.
def _row(row_cls, model):
    values = model.model_dump(mode="json")
    for col in row_cls.__table__.columns:
        if isinstance(col.type, DateTime) and values.get(col.name):
            values[col.name] = datetime.fromisoformat(values[col.name])
    return row_cls(**values)


def _loading(model_cls, data):
    token = IGNORE_UNKNOWN_FIELDS.set(True)
    try:
        return model_cls.model_validate(data)
    finally:
        IGNORE_UNKNOWN_FIELDS.reset(token)


def _out(model_cls, row):
    return _loading(model_cls, {c.name: getattr(row, c.name) for c in row.__table__.columns})


def _doc(row_cls, model, **keys):
    return row_cls(data=model.model_dump(mode="json"), **keys)


# Persisted entity -> (ORM row, document key columns). Kolom-per-field di atas, dokumen di bawah.
_DOCS: dict[type, tuple[type, tuple[str, ...]]] = {
    Site: (SiteRow, ("id", "project_id")),
    Rack: (RackRow, ("id", "project_id", "site_id")),
    Cable: (CableRow, ("id", "project_id", "link_id")),
    PowerFeed: (PowerFeedRow, ("id", "project_id")),
    FiberPath: (FiberPathRow, ("id", "project_id")),
    RfStudy: (RfStudyRow, ("id", "project_id")),
    WhatIfScenario: (WhatIfRow, ("id", "project_id")),
    TelemetrySample: (TelemetryRow, ("iface_id", "project_id")),
    Activity: (ActivityRow, ("id",)),
    GradeResult: (GradeResultRow, ("id", "activity_id")),
    ImportSnapshot: (ImportSnapshotRow, ("node_id", "project_id")),
}


def _doc_row(model):
    row_cls, keys = _DOCS[type(model)]
    return _doc(row_cls, model, **{k: getattr(model, k) for k in keys})


def _doc_out(model_cls, row):
    return _loading(model_cls, row.data)


def _project_out(row: ProjectRow) -> Project:
    return _out(Project, row)


def _node_out(row: NodeRow) -> Node:
    return _out(Node, row)


def _link_out(row: LinkRow) -> Link:
    return _out(Link, row)


def _config_out(row: ConfigRow) -> ConfigArtifact:
    return _out(ConfigArtifact, row)


def _scenario_out(row: ScenarioRow) -> Scenario:
    return _out(Scenario, row)


def _apply(row, model, cls) -> None:
    """Overwrite ``row``'s columns from a (revalidated) ``model``."""
    fresh = _row(cls, model)
    for col in cls.__table__.columns:
        setattr(row, col.name, getattr(fresh, col.name))


class PostgresRepository:
    """Implementasi async dari surface ``MemoryRepository`` di atas SQLAlchemy.

    Setiap method membuka satu transaksi (``async with session.begin()``) agar
    operasi (mis. cascade delete node->link) atomik di sisi DB.
    """

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._sf = session_factory

    @asynccontextmanager
    async def _txn(self) -> AsyncIterator[AsyncSession]:
        async with self._sf() as session, session.begin():
            yield session

    # --- generic document helpers ------------------------------------------
    async def _add_doc(self, model):
        async with self._txn() as s:
            s.add(_doc_row(model))
        return model

    async def _get_doc(self, model_cls, key: str):
        async with self._sf() as s:
            row = await s.get(_DOCS[model_cls][0], key)
            if row is None:
                raise NotFound(key)
            return _doc_out(model_cls, row)

    async def _list_docs(self, model_cls, **where):
        row_cls = _DOCS[model_cls][0]
        async with self._sf() as s:
            stmt = select(row_cls)
            for col, val in where.items():
                stmt = stmt.where(getattr(row_cls, col) == val)
            return [_doc_out(model_cls, r) for r in (await s.execute(stmt)).scalars()]

    async def _update_doc(self, model_cls, key: str, patch: dict, keep_none: bool = False):
        row_cls, keys = _DOCS[model_cls]
        async with self._txn() as s:
            row = await s.get(row_cls, key)
            if row is None:
                raise NotFound(key)
            # revalidate the merged dict (same as MemoryRepository): a bad patch is rejected, not stored raw
            updated = model_cls.model_validate(
                {**row.data, **{k: v for k, v in patch.items() if keep_none or v is not None or k in MemoryRepository._NULLABLE_DOC_FIELDS}}
            )
            row.data = updated.model_dump(mode="json")
            for k in keys:
                setattr(row, k, getattr(updated, k))
            return updated

    async def _delete_doc(self, model_cls, key: str) -> None:
        async with self._txn() as s:
            row = await s.get(_DOCS[model_cls][0], key)
            if row is None:
                raise NotFound(key)
            await s.delete(row)

    # --- projects -----------------------------------------------------------
    async def list_projects(self) -> list[Project]:
        async with self._sf() as s:
            rows = (await s.execute(select(ProjectRow))).scalars().all()
            return [_project_out(r) for r in rows]

    async def get_project(self, pid: str) -> Project:
        async with self._sf() as s:
            row = await s.get(ProjectRow, pid)
            if row is None:
                raise NotFound(pid)
            return _project_out(row)

    async def create_project(self, name: str, description: str = "") -> Project:
        proj = Project(id=new_id(), name=name, description=description)
        async with self._txn() as s:
            s.add(_row(ProjectRow, proj))
        return proj

    async def delete_project(self, pid: str) -> None:
        async with self._txn() as s:
            if await s.get(ProjectRow, pid) is None:
                raise NotFound(pid)
            node_ids = (await s.execute(select(NodeRow.id).where(NodeRow.project_id == pid))).scalars().all()
            if node_ids:
                await s.execute(delete(ConfigRow).where(ConfigRow.node_id.in_(node_ids)))
            for cls in (NodeRow, LinkRow, ScenarioRow, SiteRow, RackRow, CableRow,
                        PowerFeedRow, FiberPathRow, RfStudyRow, ImportSnapshotRow, WhatIfRow, TelemetryRow):
                await s.execute(delete(cls).where(cls.project_id == pid))
            await s.execute(delete(ProjectRow).where(ProjectRow.id == pid))

    async def export_project(self, pid: str) -> dict:
        proj = await self.get_project(pid)  # raises NotFound
        async with self._sf() as s:
            nodes = [_node_out(r) for r in (await s.execute(select(NodeRow).where(NodeRow.project_id == pid))).scalars()]
            links = [_link_out(r) for r in (await s.execute(select(LinkRow).where(LinkRow.project_id == pid))).scalars()]
            scenarios = [_scenario_out(r) for r in
                         (await s.execute(select(ScenarioRow).where(ScenarioRow.project_id == pid))).scalars()]
            node_ids = [n.id for n in nodes]
            configs = [_config_out(r) for r in (await s.execute(
                select(ConfigRow).where(ConfigRow.node_id.in_(node_ids)).order_by(ConfigRow.generated_at)
            )).scalars()] if node_ids else []
        return {
            "project": proj, "nodes": nodes, "links": links,
            "sites": await self.list_sites(pid),
            "racks": await self._list_docs(Rack, project_id=pid),
            "cables": await self._list_docs(Cable, project_id=pid),
            "power_feeds": await self._list_docs(PowerFeed, project_id=pid),
            "scenarios": scenarios, "configs": configs,
        }

    async def topology(self, pid: str) -> Topology:
        data = await self.export_project(pid)
        proj = data["project"]
        # `mode` reflects the nodes' actual mode, recomputed on every read (see MemoryRepository.topology)
        derived = derive_project_mode(data["nodes"])
        if proj.mode != derived:
            proj = proj.model_copy(update={"mode": derived})
        return apply_power(apply_physical(Topology(
            project=proj, nodes=data["nodes"], links=data["links"],
            annotations=proj.annotations, sites=data["sites"], racks=data["racks"], cables=data["cables"],
        )))

    async def update_annotations(self, pid: str, annotations: list[Annotation]) -> list[Annotation]:
        async with self._txn() as s:
            row = await s.get(ProjectRow, pid)
            if row is None:
                raise NotFound(pid)
            row.annotations = [item.model_dump(mode="json") for item in annotations]
        return annotations

    # --- nodes --------------------------------------------------------------
    async def get_node(self, nid: str) -> Node:
        async with self._sf() as s:
            row = await s.get(NodeRow, nid)
            if row is None:
                raise NotFound(nid)
            return _node_out(row)

    async def add_node(self, node: Node) -> Node:
        async with self._txn() as s:
            # the store is the authority on per-project unique names (see MemoryRepository.add_node)
            taken = set((await s.execute(select(NodeRow.name).where(NodeRow.project_id == node.project_id))).scalars())
            unique = _unique_node_name(node.name, taken)
            if unique != node.name:
                node = node.model_copy(update={"name": unique})
            s.add(_row(NodeRow, node))
        return node

    async def update_node(self, nid: str, patch: dict) -> Node:
        async with self._txn() as s:
            row = await s.get(NodeRow, nid)
            if row is None:
                raise NotFound(nid)
            # same None-means-"not provided" rule as MemoryRepository, except for nullable fields
            filtered = {
                k: v for k, v in patch.items()
                if v is not None or k in MemoryRepository._NULLABLE_NODE_FIELDS
            }
            # ponytail: rack/RU/site invariants of MemoryRepository.update_node are not ported (store is not wired)
            updated = Node.model_validate({**_node_out(row).model_dump(), **filtered})
            _apply(row, updated, NodeRow)
            return updated

    async def delete_node(self, nid: str) -> None:
        async with self._txn() as s:
            row = await s.get(NodeRow, nid)
            if row is None:
                raise NotFound(nid)
            iface_ids = {i["id"] for i in (row.interfaces or [])}
            if iface_ids:
                dead = (await s.execute(select(LinkRow.id).where(
                    LinkRow.a_iface.in_(iface_ids) | LinkRow.b_iface.in_(iface_ids)
                ))).scalars().all()
                if dead:
                    await s.execute(delete(CableRow).where(CableRow.link_id.in_(dead)))
                    await s.execute(delete(LinkRow).where(LinkRow.id.in_(dead)))
            await s.execute(delete(ImportSnapshotRow).where(ImportSnapshotRow.node_id == nid))
            if iface_ids:
                await s.execute(delete(TelemetryRow).where(TelemetryRow.iface_id.in_(iface_ids)))
            for fid, data in (await s.execute(select(PowerFeedRow.id, PowerFeedRow.data).where(
                    PowerFeedRow.project_id == row.project_id))).all():
                if nid in (data.get("from_node_id"), data.get("to_node_id")):
                    await s.execute(delete(PowerFeedRow).where(PowerFeedRow.id == fid))
            await s.execute(delete(ConfigRow).where(ConfigRow.node_id == nid))
            await s.delete(row)

    # --- links --------------------------------------------------------------
    async def add_link(self, link: Link) -> Link:
        async with self._txn() as s:
            # Mirror of MemoryRepository.add_link's per-interface guard: one
            # interface may only be an endpoint of one live link at a time.
            # Query-in-txn is enough here (no DB constraint; txn races are
            # tolerated for this app — see memory.py for the invariant note).
            ids = (link.a_iface, link.b_iface)
            rows = (await s.execute(
                select(LinkRow.a_iface, LinkRow.b_iface).where(
                    (LinkRow.project_id == link.project_id)
                    & (LinkRow.a_iface.in_(ids) | LinkRow.b_iface.in_(ids))
                )
            )).all()
            occupied = {i for row in rows for i in row}
            busy = [iid for iid in ids if iid in occupied]
            if busy:
                raise Conflict(
                    f"interface(s) already in use by another link: {', '.join(busy)}"
                )
            s.add(_row(LinkRow, link))
        return link

    async def get_link(self, lid: str) -> Link:
        async with self._sf() as s:
            row = await s.get(LinkRow, lid)
            if row is None:
                raise NotFound(lid)
            return _link_out(row)

    async def update_link(self, lid: str, patch: dict) -> Link:
        async with self._txn() as s:
            row = await s.get(LinkRow, lid)
            if row is None:
                raise NotFound(lid)
            updated = Link.model_validate(
                {**_link_out(row).model_dump(), **{k: v for k, v in patch.items() if v is not None}}
            )
            _apply(row, updated, LinkRow)
            return updated

    async def delete_link(self, lid: str) -> None:
        async with self._txn() as s:
            row = await s.get(LinkRow, lid)
            if row is None:
                raise NotFound(lid)
            await s.execute(delete(CableRow).where(CableRow.link_id == lid))
            await s.delete(row)

    # --- physical plant (NG-PH-01/02) ---------------------------------------
    async def add_site(self, site: Site) -> Site:
        return await self._add_doc(site)

    async def list_sites(self, pid: str) -> list[Site]:
        return await self._list_docs(Site, project_id=pid)

    async def get_site(self, sid: str) -> Site:
        return await self._get_doc(Site, sid)

    async def update_site(self, sid: str, patch: dict) -> Site:
        return await self._update_doc(Site, sid, patch)

    async def delete_site(self, sid: str) -> None:
        # Racks/nodes keep working without a site: clear the back-reference, do not cascade.
        async with self._txn() as s:
            row = await s.get(SiteRow, sid)
            if row is None:
                raise NotFound(sid)
            for rack in (await s.execute(select(RackRow).where(RackRow.site_id == sid))).scalars():
                rack.data = {**rack.data, "site_id": None}
                rack.site_id = None
            for node in (await s.execute(select(NodeRow).where(NodeRow.site_id == sid))).scalars():
                node.site_id = None
            await s.delete(row)

    async def add_rack(self, rack: Rack) -> Rack:
        return await self._add_doc(rack)

    async def get_rack(self, rid: str) -> Rack:
        return await self._get_doc(Rack, rid)

    async def update_rack(self, rid: str, patch: dict) -> Rack:
        return await self._update_doc(Rack, rid, patch)

    async def delete_rack(self, rid: str) -> None:
        async with self._txn() as s:
            row = await s.get(RackRow, rid)
            if row is None:
                raise NotFound(rid)
            for node in (await s.execute(select(NodeRow).where(NodeRow.rack_id == rid))).scalars():
                node.rack_id = node.ru_start = None
            await s.delete(row)

    async def add_cable(self, cable: Cable) -> Cable:
        async with self._txn() as s:
            if await s.get(LinkRow, cable.link_id) is None:
                raise NotFound(cable.link_id)
            s.add(_doc_row(cable))
        return cable

    async def get_cable(self, cid: str) -> Cable:
        return await self._get_doc(Cable, cid)

    async def update_cable(self, cid: str, patch: dict) -> Cable:
        return await self._update_doc(Cable, cid, patch)

    async def delete_cable(self, cid: str) -> None:
        await self._delete_doc(Cable, cid)

    # --- power feeds (PWR-2a) ------------------------------------------------
    async def add_power_feed(self, feed: PowerFeed) -> PowerFeed:
        async with self._txn() as s:
            for nid in (feed.from_node_id, feed.to_node_id):
                if nid is not None and await s.get(NodeRow, nid) is None:
                    raise NotFound(nid)
            s.add(_doc_row(feed))
        return feed

    async def list_power_feeds(self, pid: str) -> list[PowerFeed]:
        return await self._list_docs(PowerFeed, project_id=pid)

    async def get_power_feed(self, fid: str) -> PowerFeed:
        return await self._get_doc(PowerFeed, fid)

    async def update_power_feed(self, fid: str, patch: dict) -> PowerFeed:
        return await self._update_doc(PowerFeed, fid, patch)

    async def delete_power_feed(self, fid: str) -> None:
        await self._delete_doc(PowerFeed, fid)

    # --- scenarios ----------------------------------------------------------
    async def list_scenarios(self, pid: str) -> list[Scenario]:
        async with self._sf() as s:
            rows = (await s.execute(
                select(ScenarioRow).where(ScenarioRow.project_id == pid)
            )).scalars().all()
            return [_scenario_out(r) for r in rows]

    async def add_scenario(self, scenario: Scenario) -> Scenario:
        async with self._txn() as s:
            s.add(_row(ScenarioRow, scenario))
        return scenario

    # --- education activities (NG-EDU-01) / graded attempts (NG-EDU-03) ------
    async def list_activities(self) -> list[Activity]:
        return await self._list_docs(Activity)

    async def get_activity(self, aid: str) -> Activity:
        return await self._get_doc(Activity, aid)

    async def add_activity(self, activity: Activity) -> Activity:
        return await self._add_doc(activity)

    async def update_activity(self, aid: str, patch: dict) -> Activity:
        return await self._update_doc(Activity, aid, patch, keep_none=True)

    async def delete_activity(self, aid: str) -> None:
        await self._delete_doc(Activity, aid)

    async def add_grade_result(self, result: GradeResult) -> GradeResult:
        return await self._add_doc(result)

    async def list_grade_results(self, activity_id: str) -> list[GradeResult]:
        return await self._list_docs(GradeResult, activity_id=activity_id)

    # --- fiber plant (NG-FI-01) ---------------------------------------------
    async def list_fiber_paths(self, pid: str) -> list[FiberPath]:
        return await self._list_docs(FiberPath, project_id=pid)

    async def get_fiber_path(self, fid: str) -> FiberPath:
        return await self._get_doc(FiberPath, fid)

    async def add_fiber_path(self, path: FiberPath) -> FiberPath:
        return await self._add_doc(path)

    async def update_fiber_path(self, fid: str, patch: dict) -> FiberPath:
        return await self._update_doc(FiberPath, fid, patch)

    async def delete_fiber_path(self, fid: str) -> None:
        await self._delete_doc(FiberPath, fid)

    # --- RF study persistence (R4 cross-cutting) ----------------------------
    # --- saved what-if scenarios (NG-TW-05) ------------------------------------
    async def list_whatif(self, pid: str) -> list[WhatIfScenario]:
        return await self._list_docs(WhatIfScenario, project_id=pid)

    async def get_whatif(self, sid: str) -> WhatIfScenario:
        return await self._get_doc(WhatIfScenario, sid)

    async def add_whatif(self, scenario: WhatIfScenario) -> WhatIfScenario:
        return await self._add_doc(scenario)

    async def delete_whatif(self, sid: str) -> None:
        await self._delete_doc(WhatIfScenario, sid)

    # --- reported telemetry (NG-TW-04): latest per interface -------------------
    async def list_telemetry(self, pid: str) -> list[TelemetrySample]:
        return await self._list_docs(TelemetrySample, project_id=pid)

    async def save_telemetry(self, samples: list[TelemetrySample]) -> None:
        async with self._txn() as s:
            for sample in samples:
                row = await s.get(TelemetryRow, sample.iface_id)
                if row is None or _doc_out(TelemetrySample, row).ts <= sample.ts:
                    await s.merge(_doc_row(sample))

    async def list_rf_studies(self, pid: str) -> list[RfStudy]:
        return await self._list_docs(RfStudy, project_id=pid)

    async def get_rf_study(self, sid: str) -> RfStudy:
        return await self._get_doc(RfStudy, sid)

    async def add_rf_study(self, study: RfStudy) -> RfStudy:
        return await self._add_doc(study)

    async def delete_rf_study(self, sid: str) -> None:
        await self._delete_doc(RfStudy, sid)

    # --- import snapshots (NG-TW-03): latest per node wins -------------------
    async def save_import_snapshot(self, snap: ImportSnapshot) -> ImportSnapshot:
        async with self._txn() as s:
            await s.merge(_doc_row(snap))
        return snap

    async def get_import_snapshot(self, node_id: str) -> ImportSnapshot | None:
        async with self._sf() as s:
            row = await s.get(ImportSnapshotRow, node_id)
            return None if row is None else _doc_out(ImportSnapshot, row)

    async def delete_import_snapshot(self, node_id: str) -> None:
        async with self._txn() as s:
            await s.execute(delete(ImportSnapshotRow).where(ImportSnapshotRow.node_id == node_id))

    # --- config artifacts (append-only) -------------------------------------
    async def add_config(self, artifact: ConfigArtifact) -> ConfigArtifact:
        async with self._txn() as s:
            s.add(_row(ConfigRow, artifact))
        return artifact

    async def configs_for_node(self, nid: str) -> list[ConfigArtifact]:
        async with self._sf() as s:
            rows = (await s.execute(
                select(ConfigRow)
                .where(ConfigRow.node_id == nid)
                .order_by(ConfigRow.generated_at)
            )).scalars().all()
            return [_config_out(r) for r in rows]
