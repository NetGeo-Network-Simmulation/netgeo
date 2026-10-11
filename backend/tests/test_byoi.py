"""Bring-your-own-image registry (slice 2.4): registration, per-user EULA acks, the lab gate.

No podman: ``byoi._store`` is a fake local image store and the lab runs on the same
recording fakes as test_ovs_lab.py. The five hard rules each have a test below.
"""
from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.core.security import create_access_token
from app.services import byoi
from app.services.byoi import ByoiRefused, ImageRegistry
from app.services.emul_lab import get_emul_lab_manager
from engine.emulation.kinds import KINDS, KindSpec
from engine.emulation.podman_adaptor import PUSH_STRATEGIES, ImageNotLocal
from engine.netstack.device import Device
from tests.test_emul_quota import adaptor_with
from tests.test_ovs_lab import LabClient, _link, _node

APP = Path(__file__).resolve().parents[1]
IMAGE_ID = "a" * 64
DIGEST = "sha256:" + "b" * 64
REF = "localhost/vendor/nos:1.0"
EULA_TEXT = "By using this software you agree to the vendor license."
EULA_URL = "https://vendor.example/legal/eula"
PING = "/api/lab/{}/ping"


class FakeStore:
    """The local podman image store: only these refs exist."""

    def __init__(self, refs=(REF,)):
        self.refs = set(refs)
        self.pulled: list[str] = []
        self.images = self

    def get(self, ref):
        from podman.errors import ImageNotFound

        if ref not in self.refs and ref != IMAGE_ID:
            raise ImageNotFound(ref)
        return type("Image", (), {"attrs": {"Id": f"sha256:{IMAGE_ID}", "Digest": DIGEST}})()

    def pull(self, *a, **kw):  # must never run
        self.pulled.append(a[0] if a else "")


@pytest.fixture
def store(monkeypatch, tmp_path):
    fake = FakeStore()
    monkeypatch.setattr(byoi, "_store", lambda: fake)
    monkeypatch.setattr(byoi, "_registry", ImageRegistry(tmp_path / "images.json"))
    return fake


@pytest.fixture
def eula_kind(monkeypatch):
    """A made-up EULA-class kind on a Nos value that has no real kind yet."""
    monkeypatch.setitem(KINDS, "eos", KindSpec(
        image="", license_class="eula", bundlable=False, mem_limit_mb=64, console_cmd=("dummyctl",),
        oneshot_flag="-c", push_strategy="byoi-test-noop"))
    monkeypatch.setitem(PUSH_STRATEGIES, "byoi-test-noop", lambda *a: {"applied": True})


class RecordingClient(LabClient):
    def __init__(self):
        super().__init__()
        self.created_from: list[str] = []

    def create(self, image, name, labels, **kw):
        self.created_from.append(image)
        return super().create(image, name, labels, **kw)


@pytest.fixture
def lab(monkeypatch):
    manager = get_emul_lab_manager()
    monkeypatch.setattr(manager, "_holds_lease", lambda: True)
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr(manager, "_labs", {})
    fake = RecordingClient()
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", lambda **kw: adaptor_with(
        fake, lease_guard=lambda: True, image_overrides=kw.get("image_overrides")))
    return fake


def as_user(name: str) -> dict:
    token = create_access_token(sub=name, role="admin", secret=get_settings().SECRET_KEY)
    return {"Authorization": f"Bearer {token}"}


async def register(client: AsyncClient, headers=None, ref=REF, kind="eos"):
    return await client.post("/api/emulation/images", json={"image_ref": ref, "kind": kind}, headers=headers)


async def ack(client: AsyncClient, row_id, headers=None, text=EULA_TEXT, url=EULA_URL, accepted=True):
    return await client.post(f"/api/emulation/images/{row_id}/ack", headers=headers,
                             json={"accepted": accepted, "text": text, "url": url})


async def eos_pair(client: AsyncClient) -> str:
    pid = (await client.post("/api/projects", json={"name": "Byoi"})).json()["id"]
    a = await _node(client, pid, "e1", "router", "eos")
    b = await _node(client, pid, "e2", "router", "eos")
    await _link(client, pid, a["interfaces"][0]["id"], b["interfaces"][0]["id"])
    return pid


async def ping(client: AsyncClient, pid: str, headers=None):
    return await client.post(PING.format(pid), json={"src": "e1", "dst": "e2", "count": 1}, headers=headers)


# --- registration ---------------------------------------------------------------
async def test_register_records_id_and_digest_and_rejects_absent_tag(client, store, eula_kind):
    resp = await register(client)
    assert resp.status_code == 201, resp.text
    row = resp.json()
    assert (row["image_id"], row["digest"], row["kind"], row["license_class"]) == (IMAGE_ID, DIGEST, "eos", "eula")
    assert row["eula_ack"] is None

    missing = await register(client, ref="localhost/vendor/nos:9.9")
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "BYOI_IMAGE_NOT_LOCAL"
    assert store.pulled == []  # asked the local store, never pulled


async def test_only_ack_gated_kinds_take_a_user_image(client, store, eula_kind):
    resp = await register(client, kind="frr")
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "BYOI_BAD_KIND"
    assert (await register(client, kind="nope")).status_code == 422


async def test_registry_persists_across_restart(tmp_path, store, eula_kind):
    path = tmp_path / "persist.json"
    first = ImageRegistry(path)
    row = first.register("alice", REF, "eos")
    first.ack("alice", row.id, EULA_TEXT, EULA_URL)
    again = ImageRegistry(path).list("alice")
    assert [r.id for r in again] == [row.id] and again[0].eula_ack.user == "alice"


# --- acceptance: a lab refuses without an ack and accepts after -------------------
async def test_lab_refuses_without_image_then_without_ack_then_runs(client, store, eula_kind, lab, caplog):
    caplog.set_level(logging.INFO, logger="netgeo.audit")
    pid = await eos_pair(client)

    no_image = await ping(client, pid)
    assert no_image.status_code == 422 and no_image.json()["error"]["code"] == "BYOI_IMAGE_REQUIRED"

    row = (await register(client)).json()
    no_ack = await ping(client, pid)
    assert no_ack.status_code == 403 and no_ack.json()["error"]["code"] == "BYOI_ACK_REQUIRED"
    assert not lab.store and not lab.created_from  # refused before any container existed

    assert (await ack(client, row["id"])).status_code == 200
    ok = await ping(client, pid)
    assert ok.status_code == 200, ok.text
    assert lab.created_from == [IMAGE_ID, IMAGE_ID]  # run from the pinned ID, not a tag

    audit = [r.getMessage() for r in caplog.records if r.name == "netgeo.audit"]
    assert any(m.startswith("byoi.refused") and "kind=eos" in m for m in audit)
    assert any(m.startswith("byoi.register") for m in audit)
    assert any(m.startswith("byoi.ack") and "text_sha256=" in m for m in audit)
    assert any(m.startswith("byoi.lab.up") and f"image_id={IMAGE_ID}" in m for m in audit)


def test_no_acting_user_fails_closed(store, eula_kind):
    registry = byoi.get_registry()
    row = registry.register("alice", REF, "eos")
    registry.ack("alice", row.id, EULA_TEXT, EULA_URL)
    with pytest.raises(ByoiRefused):
        registry.resolve(None, {"eos"})
    assert registry.resolve("alice", {"eos"}) == {"eos": IMAGE_ID}


# --- hard rule 1: nothing pulls an EULA image -------------------------------------
@pytest.mark.parametrize("path", ["app/services/byoi.py", "app/api/emulation_images.py",
                                  "app/services/emul_lab.py", "engine/emulation/kinds.py"])
def test_rule1_no_pull_in_byoi_paths(path):
    assert not re.search(r"\bpull\s*\(", (APP / path).read_text(encoding="utf-8")), path


async def test_rule1_adaptor_never_pulls_an_eula_image_even_if_marked_bundlable(monkeypatch):
    monkeypatch.setitem(KINDS, "eos", KindSpec(
        image="vendor.example/nos:1", license_class="eula", bundlable=True, mem_limit_mb=64))

    class Absent(FakeStore):
        def exists(self, _):
            return False

        containers = None

    fake = Absent()
    fake.containers = type("C", (), {"list": staticmethod(lambda **kw: [])})()
    adaptor = adaptor_with(fake, image_overrides={"eos": IMAGE_ID})
    with pytest.raises(ImageNotLocal):
        await adaptor.spawn(Device(name="e1", node_id="e1", nos="eos", mode="emul"))
    assert fake.pulled == []


# --- hard rule 2: exports never carry images or the registry ------------------------
async def test_rule2_project_archive_has_no_image_data(client, store, eula_kind):
    pid = await eos_pair(client)
    row = (await register(client)).json()
    await ack(client, row["id"])
    archive = (await client.get(f"/api/projects/{pid}/archive")).text
    for needle in (IMAGE_ID, DIGEST, REF, row["id"], "text_hash", "eula_ack", EULA_URL):
        assert needle not in archive, needle


@pytest.mark.parametrize("path", ["app/services/archive.py", "app/store/memory.py"])
def test_rule2_export_code_never_touches_the_image_store(path):
    source = (APP / path).read_text(encoding="utf-8")
    assert not re.search(r"byoi|podman|images_store|IMAGES_STORE", source), path


# --- hard rule 3: no vendor download URLs in code ----------------------------------
def test_rule3_no_vendor_download_urls_in_code():
    sources = [*(APP / "app").rglob("*.py"), *(APP / "engine" / "emulation").rglob("*.py")]
    download = re.compile(r"https?://\S*(download|\.iso|\.qcow2|\.tar|\.tgz|\.zip|\.bin|\.vmdk|\.ova)\S*", re.IGNORECASE)
    assert [str(p) for p in sources if download.search(p.read_text(encoding="utf-8"))] == []
    for name in ("app/services/byoi.py", "app/api/emulation_images.py", "engine/emulation/kinds.py"):
        assert not re.search(r"https?://", (APP / name).read_text(encoding="utf-8")), name


def test_rule3_eula_kinds_carry_no_registry_image():
    for name, spec in KINDS.items():
        if spec.requires_ack:
            assert spec.image == "" or spec.image.startswith("localhost/"), name


# --- hard rule 4: the ack stores the hash of the displayed text ----------------------
async def test_rule4_ack_stores_sha256_of_the_shown_text(client, store, eula_kind):
    row = (await register(client)).json()
    stored = (await ack(client, row["id"])).json()["eula_ack"]
    assert stored["text_hash"] == hashlib.sha256(EULA_TEXT.encode()).hexdigest()
    assert EULA_TEXT not in str(stored)  # the text itself is not kept
    assert stored["user"] == row["owner"] and stored["url"] == EULA_URL and stored["time"]
    other = (await ack(client, row["id"], text=EULA_TEXT + " v2")).json()["eula_ack"]
    assert other["text_hash"] != stored["text_hash"]


async def test_rule4_ack_needs_acceptance_text_and_an_https_url(client, store, eula_kind):
    row = (await register(client)).json()
    assert (await ack(client, row["id"], accepted=False)).status_code == 403
    assert (await ack(client, row["id"], text="")).status_code == 422
    assert (await ack(client, row["id"], url="http://vendor.example/eula")).status_code == 422
    assert (await ack(client, "missing")).status_code == 404


# --- hard rule 5: acks are per user -------------------------------------------------
async def test_rule5_acks_are_per_user(client, store, eula_kind, lab):
    bob = as_user("bob")
    pid = await eos_pair(client)
    row = (await register(client)).json()
    await ack(client, row["id"])
    assert (await ping(client, pid)).status_code == 200  # the acking user runs the lab

    assert (await client.get("/api/emulation/images", headers=bob)).json() == []
    assert (await ack(client, row["id"], headers=bob)).status_code == 404  # not his row
    refused = await ping(client, pid, headers=bob)  # not even through the already-built lab
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "BYOI_IMAGE_REQUIRED"

    bobs = (await register(client, headers=bob)).json()
    assert (await ping(client, pid, headers=bob)).status_code == 403
    await ack(client, bobs["id"], headers=bob)
    assert (await ping(client, pid, headers=bob)).status_code == 200
    assert [r["id"] for r in (await client.get("/api/emulation/images")).json()] == [row["id"]]
