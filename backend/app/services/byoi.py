"""Bring-your-own-image (BYOI) registry for EULA-gated NOS images.

NetGeo never pulls, bundles or exports a proprietary image. A user points at an
image that is *already in the local podman store*; we record its ID/digest, and
the user acknowledges the vendor EULA themselves. An ``eula``-class kind
(``KindSpec.requires_ack``) is usable only through an acknowledged row owned by
the acting user. Rows and acknowledgements are per-user, never global.

Persistence follows the auth store: one JSON file, tmp + replace, mode 0600. It
lives outside ``state.json`` so project archives can never carry it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from pydantic import BaseModel

from app.core.config import get_settings
from app.core.fileio import write_private_text
from app.exceptions.base import SimulationError
from app.utils.ids import new_id
from engine.emulation.kinds import KINDS
from engine.emulation.vm_images import (
    ImageFacts,
    ImageRejected,
    check_disk,
    check_ios,
    still_same,
)
from engine.emulation.vm_kinds import VM_KINDS

logger = logging.getLogger(__name__)
audit = logging.getLogger("netgeo.audit")

# Set by the auth dependencies (HTTP and WS); None means "no authenticated user",
# which every check below treats as "no ack" (fail closed).
acting_user: ContextVar[str | None] = ContextVar("netgeo_acting_user", default=None)

MAX_EULA_TEXT = 256 * 1024


class ByoiRefused(SimulationError):
    """A BYOI precondition failed; ``code`` says which one."""


class EulaAck(BaseModel):
    user: str
    time: str
    text_hash: str  # sha256 of the exact text the user was shown
    url: str  # the vendor's official EULA page


class ImageRow(BaseModel):
    id: str
    owner: str
    image_ref: str  # what the user typed (tag, ID or digest); informational
    image_id: str  # what we actually run: immutable, so a re-tag cannot swap the image
    digest: str
    kind: str
    license_class: str
    registered: str
    eula_ack: EulaAck | None = None
    # VM images only. ``path`` stays in the registry file: API answers and logs carry the file name alone.
    path: str = ""
    fmt: str = ""
    size: int = 0
    virtual_size: int = 0

    def public(self) -> ImageRow:
        return self.model_copy(update={"path": ""})


def _store():
    """The local podman client (same socket code the adaptor uses). Never used to pull."""
    from engine.emulation.podman_adaptor import PodmanAdaptor

    return PodmanAdaptor()._get_client()


def check_vm_image(kind: str, path: str) -> ImageFacts:
    """Validate a VM image file (untrusted). Raises ByoiRefused with a plain reason."""
    from app.services.vm_lab import sandboxed, vm_enabled
    from app.services.wsl_host import linux_path

    settings, path = get_settings(), linux_path(path)
    if reason := vm_enabled():
        raise ByoiRefused(reason, code="VM_OFF")
    own = (str(Path(settings.NETGEO_VM_STORE).expanduser()),
           str(Path(settings.NETGEO_IMAGES_STORE or "~/.config/netgeo/x").expanduser().parent))
    try:
        if VM_KINDS[kind].engine == "virtualbox":
            raise ByoiRefused("choose VirtualBox machines in the device's Properties", code="VM_IMAGE_REJECTED")
        if VM_KINDS[kind].engine == "dynamips":
            return check_ios(path, settings.NETGEO_VM_IMAGE_DIR, own)
        return check_disk(path, shutil.which("qemu-img"), settings.NETGEO_VM_IMAGE_DIR, own, wrap=sandboxed)
    except ImageRejected as exc:
        raise ByoiRefused(str(exc), code="VM_IMAGE_REJECTED") from None
    except OSError:  # its text would carry the full path
        raise ByoiRefused("the image file could not be read", code="VM_IMAGE_REJECTED") from None


def lookup_image(ref: str) -> tuple[str, str]:
    """(image_id, digest) of ``ref`` from the local store; refuses a ref that is not there."""
    from podman.errors import APIError, ImageNotFound, NotFound

    if not ref or len(ref) > 256 or ref.startswith("-") or any(c.isspace() or ord(c) < 32 for c in ref):
        raise ByoiRefused("image reference must be one nonempty token", code="BYOI_BAD_REF")
    try:
        attrs = _store().images.get(ref).attrs
    except (NotFound, ImageNotFound) as exc:
        raise ByoiRefused(
            f"image {ref!r} is not in the local podman store. NetGeo never pulls it: "
            "obtain it yourself under the vendor's license and load it into podman first.",
            code="BYOI_IMAGE_NOT_LOCAL",
        ) from exc
    except APIError as exc:
        raise ByoiRefused(f"podman could not inspect {ref!r}", code="BYOI_BAD_REF") from exc
    image_id = str(attrs.get("Id") or "").removeprefix("sha256:")
    if not image_id:
        raise ByoiRefused(f"podman returned no ID for {ref!r}", code="BYOI_IMAGE_NOT_LOCAL")
    digest = attrs.get("Digest") or next((d.split("@")[-1] for d in attrs.get("RepoDigests") or []), "")
    return image_id, digest


class ImageRegistry:
    def __init__(self, path: str | os.PathLike | None) -> None:
        self._path = Path(path).expanduser() if path else None
        self._rows: dict[str, ImageRow] = {}
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.is_file():
            return
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self._rows = {r["id"]: ImageRow.model_validate(r) for r in data.get("images", [])}
        except Exception:
            logger.warning("Image registry %s is unreadable; starting empty.", self._path, exc_info=True)

    def _save(self) -> None:
        if self._path is None:
            return
        write_private_text(
            self._path,
            json.dumps({"images": [r.model_dump(mode="json") for r in self._rows.values()]}, indent=2),
        )

    def list(self, user: str) -> list[ImageRow]:
        with self._lock:
            return [r for r in self._rows.values() if r.owner == user]

    def register(self, user: str, image_ref: str, kind: str) -> ImageRow:
        spec = VM_KINDS.get(kind) or KINDS.get(kind)
        if spec is None or not spec.requires_ack:
            raise ByoiRefused(f"kind {kind!r} does not take a user-supplied image", code="BYOI_BAD_KIND")
        extra: dict = {}
        if kind in VM_KINDS:
            facts = check_vm_image(kind, image_ref)
            image_ref, image_id, digest = os.path.basename(facts.path), facts.identity, ""
            extra = {"path": facts.path, "fmt": facts.fmt, "size": facts.size, "virtual_size": facts.virtual_size}
        else:
            image_id, digest = lookup_image(image_ref)
        row = ImageRow(
            id=new_id(), owner=user, image_ref=image_ref, image_id=image_id, digest=digest, kind=kind,
            license_class=spec.license_class, registered=datetime.now(UTC).isoformat(), **extra,
        )
        with self._lock:
            self._rows[row.id] = row
            self._save()
        audit.info("byoi.register user=%s kind=%s image_id=%s", user, kind, image_id)
        return row

    def ack(self, user: str, row_id: str, text: str, url: str) -> ImageRow:
        """Record that ``user`` read ``text`` (stored as its hash) at ``url``. Own rows only."""
        with self._lock:
            row = self._rows.get(row_id)
            if row is None or row.owner != user:  # same answer for "missing" and "someone else's"
                raise ByoiRefused("image not found", code="NOT_FOUND", status_code=404)
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname:
                raise ByoiRefused("the EULA url must be the vendor's https page", code="BYOI_BAD_URL")
            if not text.strip() or len(text) > MAX_EULA_TEXT:
                raise ByoiRefused("the displayed EULA text is required", code="BYOI_BAD_TEXT")
            row.eula_ack = EulaAck(
                user=user, time=datetime.now(UTC).isoformat(),
                text_hash=hashlib.sha256(text.encode()).hexdigest(), url=url,
            )
            self._save()
        audit.info("byoi.ack user=%s kind=%s image_id=%s text_sha256=%s url=%s",
                   user, row.kind, row.image_id, row.eula_ack.text_hash, url)
        return row

    def forget(self, user: str, row_id: str) -> None:
        """Drop a row. The user's file or container image is not touched."""
        with self._lock:
            row = self._rows.get(row_id)
            if row is None or row.owner != user:
                raise ByoiRefused("image not found", code="NOT_FOUND", status_code=404)
            del self._rows[row_id]
            self._save()
        audit.info("byoi.forget user=%s kind=%s", user, row.kind)

    def vm_image(self, user: str | None, row_id: str | None, kind: str) -> ImageFacts:
        """The checked, acknowledged image of a VM, or ByoiRefused. Re-checked on every start."""
        row = next((r for r in self.list(user) if r.id == row_id and r.kind == kind), None) if user else None
        if row is None:
            raise ByoiRefused("this device has no image: choose one of your images first", code="BYOI_IMAGE_REQUIRED")
        if not row.eula_ack or row.eula_ack.user != user:
            audit.warning("byoi.refused user=%s kind=%s reason=no ack", user, kind)
            raise ByoiRefused("accept the vendor licence for this image first", code="BYOI_ACK_REQUIRED", status_code=403)
        if not still_same(row.path, row.image_id):
            raise ByoiRefused(f"{row.image_ref} was moved or changed since you added it; add it again",
                              code="VM_IMAGE_CHANGED")
        return ImageFacts(row.path, row.fmt, row.size, row.virtual_size, row.image_id)

    def resolve(self, user: str | None, kinds: set[str]) -> dict[str, str]:
        """kind -> image ID of the user's newest acknowledged row, or ByoiRefused."""
        found: dict[str, str] = {}
        for kind in sorted(kinds):
            rows = [r for r in self.list(user) if r.kind == kind] if user else []
            acked = [r for r in rows if r.eula_ack and r.eula_ack.user == user]
            if not acked:
                reason = "has no registered image" if not rows else "has an image but no EULA acknowledgement"
                audit.warning("byoi.refused user=%s kind=%s reason=%s", user, kind, reason)
                if rows:
                    raise ByoiRefused(
                        f"kind {kind!r}: acknowledge the vendor EULA for your image first "
                        "(POST /api/emulation/images/{id}/ack)", code="BYOI_ACK_REQUIRED", status_code=403)
                raise ByoiRefused(
                    f"kind {kind!r} needs an image you supply: load it into podman, then register it "
                    "(POST /api/emulation/images)", code="BYOI_IMAGE_REQUIRED")
            found[kind] = acked[-1].image_id
        return found


_registry: ImageRegistry | None = None


def get_registry() -> ImageRegistry:
    global _registry
    if _registry is None:
        _registry = ImageRegistry(get_settings().NETGEO_IMAGES_STORE)
    return _registry

