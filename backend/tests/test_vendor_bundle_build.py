"""VB-A harness for built vendor bundles (decision C8, checklist a-h), run for every vendor bundle.

Builds the real `.ngpack` with scripts/build_vendor_pack.py and checks it the way the app will
use it: byte-identical rebuild, install/enable/disable/uninstall through the pack API, no
duplicates against the category packs, GLBs, module references, tiers, NOS profile, zero logo bytes.
"""
from __future__ import annotations

import asyncio
import json
import re
import struct
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi import HTTPException

from app.api import device_types as dt
from app.services import configgen
from app.services.device_pack_archive import (
    MODULE_CATEGORIES,
    install_archive,
    validate_glb,
)
from engine.emulation.kinds import KINDS
from tests.test_cli_runcfg import DIALECTS, _leave, _session, _want
from tests.test_configgen_golden import CASES, _node, _ros_lint

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_vendor_pack as bvp
import glb_logo_prune as prune

PACKS = ROOT / "network/devices/packs"
BUNDLES = ROOT / "network/devices/bundles"
VENDORS = sorted(p.stem for p in BUNDLES.glob("*.json") if p.name not in ("schema.json", "nos_registry.json"))
REGISTRY = json.loads((BUNDLES / "nos_registry.json").read_text(encoding="utf-8"))["vendors"]
TARGETS = yaml.safe_load((ROOT / "config-gen/targets.yaml").read_text(encoding="utf-8"))["targets"]
per_vendor = pytest.mark.parametrize("vendor", VENDORS)


@pytest.fixture(scope="session")
def built(tmp_path_factory) -> dict[str, Path]:
    """vendor -> public-profile archive, built once per session (rebuilt elsewhere for the determinism check)."""
    out = tmp_path_factory.mktemp("ngpack")
    return {v: bvp.build(v, "public", out) for v in VENDORS}


_ZIPS: dict[Path, dict[str, bytes]] = {}


def _zip(path: Path) -> dict[str, bytes]:
    if path not in _ZIPS:
        with zipfile.ZipFile(path) as z:
            _ZIPS[path] = {n: z.read(n) for n in z.namelist()}
    return _ZIPS[path]


def _docs(files: dict[str, bytes], prefix: str) -> list[dict]:
    key = prefix.rstrip("/")
    return [r for n, raw in sorted(files.items()) if n.startswith(prefix) for r in json.loads(raw)[key]]


def _source_records(bundle: dict, kind: str) -> dict[str, dict]:
    """ref -> record, read straight from the category packs."""
    key = "id" if kind == "devices" else "part"
    found = {}
    for ref in bundle[kind]:
        pack, ident = ref.split(":", 1)
        for f in sorted((PACKS / pack / kind).glob("*.json")):
            for rec in json.loads(f.read_text(encoding="utf-8"))[kind]:
                if rec[key] == ident:
                    found[ref] = rec
    return found


def _bundle(vendor: str) -> dict:
    return json.loads((BUNDLES / f"{vendor}.json").read_text(encoding="utf-8"))


@pytest.fixture
def pack_env(tmp_path, monkeypatch):
    """Empty bundled-packs dir + a temp user pack root, like the removable-pack tests."""
    root = tmp_path / "installed"
    monkeypatch.setattr(dt, "_PACKS_DIR", tmp_path / "bundled")
    monkeypatch.setattr(dt, "_USER_PACKS_DIR", root)
    monkeypatch.setattr(dt, "_USER_PACKS_STATE_FILE", root / "enabled.json")
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "bundled-state.json")
    monkeypatch.setattr(dt, "get_repo", lambda: SimpleNamespace(_nodes={}))
    return root


def _types(prefix: str = "") -> list[dt.DeviceType]:
    return [t for t in asyncio.run(dt.list_device_types()) if t.id.startswith(prefix)]


# ----------------------------------------------------------------- (a) deterministic build
@per_vendor
def test_a_build_is_byte_identical(vendor, built, tmp_path):
    again = bvp.build(vendor, "public", tmp_path)
    assert again.read_bytes() == built[vendor].read_bytes()
    with zipfile.ZipFile(built[vendor]) as z:
        names = [i.filename for i in z.infolist()]
        assert names[:2] == ["manifest.json", "index.json"] and names[2:] == sorted(names[2:])
        assert {i.date_time for i in z.infolist()} == {(1980, 1, 1, 0, 0, 0)}
        assert {i.create_system for i in z.infolist()} == {3}


@per_vendor
def test_a_index_has_hashes_digest_and_no_code(vendor, built):
    import hashlib

    files = _zip(built[vendor])
    index, manifest = json.loads(files["index.json"]), json.loads(files["manifest.json"])
    body = {n: raw for n, raw in files.items() if n not in ("manifest.json", "index.json")}
    assert index["files"] == {n: hashlib.sha256(raw).hexdigest() for n, raw in sorted(body.items())}
    assert index["digest"] == hashlib.sha256("".join(f"{n} {h}\n" for n, h in index["files"].items()).encode()).hexdigest()
    assert index["signature"] is None and index["nos_profile"] == _bundle(vendor)["nos_profile"]
    assert manifest["type"] == "vendor" and manifest["id"] == vendor and manifest["enabled_by_default"] is False
    assert {e["path"] for e in manifest["files"]} == set(body) | {"index.json"}
    assert {n.rsplit(".", 1)[-1] for n in files} <= {"json", "glb"}  # no executable payload, no NOS image
    assert index["publishable"] is True and index["rights"]["logo_profile"] == "public"


# ----------------------------------------------------------------- (b) lifecycle + dedupe
@per_vendor
def test_b_install_enable_disable_uninstall(vendor, built, pack_env, monkeypatch):
    bundle = _bundle(vendor)
    manifest = install_archive(built[vendor], pack_env, set())
    assert manifest["device_count"] == len(bundle["devices"])
    assert not _types(f"{vendor}:")
    with pytest.raises(HTTPException) as error:
        asyncio.run(dt.device_pack_asset(vendor, "never-installed.glb"))
    assert error.value.status_code == 404
    dt._set_pack_enabled(vendor, True)
    assert sorted(t.id for t in _types(f"{vendor}:")) == sorted(f"{vendor}:{r.split(':', 1)[1]}" for r in bundle["devices"])
    served = {r: a for r, a in bundle["assets"]["devices"].items()}
    for ref, asset in served.items():
        got = asyncio.run(dt.device_pack_asset(vendor, Path(asset["glb"]).name)).body
        assert got == _zip(built[vendor])[f"assets/{Path(asset['glb']).name}"]
        assert next(t for t in _types(f"{vendor}:") if t.id == f"{vendor}:{ref.split(':', 1)[1]}").chassis_asset
    dt._set_pack_enabled(vendor, False)
    assert not _types(f"{vendor}:")
    for asset in served.values():
        with pytest.raises(HTTPException) as error:
            asyncio.run(dt.device_pack_asset(vendor, Path(asset["glb"]).name))
        assert error.value.status_code == 404
    device = f"{vendor}:{bundle['devices'][0].split(':', 1)[1]}"
    monkeypatch.setattr(dt, "get_repo", lambda: SimpleNamespace(_nodes={"n": SimpleNamespace(device_type_id=device)}))
    with pytest.raises(HTTPException) as error:
        asyncio.run(dt.uninstall_device_pack(vendor))
    assert error.value.status_code == 409 and (pack_env / vendor).is_dir()
    monkeypatch.setattr(dt, "get_repo", lambda: SimpleNamespace(_nodes={}))
    assert asyncio.run(dt.uninstall_device_pack(vendor)) == {"deleted": vendor}
    assert not (pack_env / vendor).exists()


@per_vendor
def test_b_dedupe_rule_bundle_never_repeats_a_core_device(vendor, built, tmp_path, monkeypatch):
    """Rule: a vendor bundle (manifest.vendor_bundle) does not list a device id that a non-bundle
    enabled pack lists. With the core pack off, the bundle supplies the device."""
    monkeypatch.setattr(dt, "_PACKS_DIR", PACKS)
    monkeypatch.setattr(dt, "_USER_PACKS_DIR", tmp_path / "installed")
    monkeypatch.setattr(dt, "_USER_PACKS_STATE_FILE", tmp_path / "installed/enabled.json")
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "bundled-state.json")
    monkeypatch.setattr(dt, "get_repo", lambda: SimpleNamespace(_nodes={}))
    bundle = _bundle(vendor)
    install_archive(built[vendor], tmp_path / "installed", set())
    dt._set_pack_enabled(vendor, True)
    refs = [r.split(":", 1) for r in bundle["devices"]]
    core_packs = sorted({p for p, _ in refs})

    def core_state(on: set[str]) -> None:  # explicit overrides, whatever each pack's default is
        dt._save_pack_overrides({p: p in on for p in core_packs}, dt._PACKS_STATE_FILE)

    def listed(bare: str) -> list[str]:
        return [t.id for t in _types() if t.id.endswith(":" + bare) and t.id.split(":")[0] in (*core_packs, vendor)]

    core_state(set(core_packs))
    assert all(listed(b) == [f"{p}:{b}"] for p, b in refs), "core pack enabled: listed once, by the core pack"
    core_state(set())
    assert all(listed(b) == [f"{vendor}:{b}"] for _, b in refs), "core packs off: the bundle supplies each device once"
    one = core_packs[0]
    core_state({one})
    assert all(listed(b) == [f"{p if p == one else vendor}:{b}"] for p, b in refs)
    parts = [m["part"] for m in dt._load_enabled_pack_modules()]
    assert len(parts) == len(set(parts))


# ----------------------------------------------------------------- (c) GLB or placeholder
@per_vendor
def test_c_every_device_has_a_valid_glb_or_a_placeholder_reason(vendor, built):
    bundle, files = _bundle(vendor), _zip(built[vendor])
    index = json.loads(files["index.json"])
    for ref in (*bundle["devices"], *bundle["modules"]):
        if ref in index["archive"]:
            validate_glb(files[index["archive"][ref]], ref)
            assert ref not in index["asset_status"]
        else:
            status = index["asset_status"][ref]
            assert status["status"] == "placeholder" and status["reason"]
    for ref, path in index["archive"].items():
        validate_glb(files[path], ref)  # rackmount accessories too
    assert len(index["archive"]) >= len(bundle["assets"]["devices"]) + len(bundle["assets"]["modules"])


# ----------------------------------------------------------------- (d) references resolve
@per_vendor
def test_d_module_and_device_references_resolve(vendor, built):
    files = _zip(built[vendor])
    devices, modules = _docs(files, "devices/"), _docs(files, "modules/")
    parts = {m["part"] for m in modules}
    core = [d for f in PACKS.glob("*/devices/*.json") for d in json.loads(f.read_text(encoding="utf-8"))["devices"]]
    device_ids = {d["id"] for d in (*devices, *core)}
    slot_types = {s["slot_type"] for d in (*devices, *core) for s in d.get("slots", [])}
    assert {m["category"] for m in modules} <= MODULE_CATEGORIES
    for d in devices:
        refs = [d.get("network_module")]
        for s in d.get("slots", []):
            refs += [s.get("default_module"), s.get("blank_part")]
            assert s["slot_type"] in slot_types
        assembly = d.get("default_assembly", {})
        refs += [b.get("sku") for b in assembly.get("power_supply_bays", [])] + [assembly.get("fan_trays", {}).get("sku")]
        assert [r for r in refs if r and r not in parts] == [], f"{d['id']}: slot/assembly parts missing from the bundle"
    for m in modules:
        for host in m.get("compatible_hosts", []):
            if host.startswith("device:"):  # device:<id> or device:<pack>:<id>
                assert host.split(":")[-1] in device_ids, f"{m['part']}: {host}"
            elif host.startswith("slot_type:"):
                assert host.split(":", 1)[1] in slot_types, f"{m['part']}: {host}"
    bundle = _bundle(vendor)
    assert len(devices) == len(bundle["devices"]) and len(modules) == len(bundle["modules"])


@per_vendor
def test_d_records_are_the_pack_records_unchanged(vendor, built):
    files, bundle = _zip(built[vendor]), _bundle(vendor)
    assert sorted(_docs(files, "devices/"), key=lambda d: d["id"]) == sorted(_source_records(bundle, "devices").values(), key=lambda d: d["id"])
    assert sorted(_docs(files, "modules/"), key=lambda m: m["part"]) == sorted(_source_records(bundle, "modules").values(), key=lambda m: m["part"])


# ----------------------------------------------------------------- (e) tiers and EoS
# C8 e: a shipped record's field_provenance carries only V (vendor-domain, model-bound) or UNVERIFIED.
@per_vendor
def test_e_tiers_are_only_v_or_unverified(vendor, built):
    for rec in (*_docs(_zip(built[vendor]), "devices/"), *_docs(_zip(built[vendor]), "modules/")):
        statuses = {p["status"] for p in (rec.get("field_provenance") or {}).values() if isinstance(p, dict)}
        assert statuses <= {"V", "UNVERIFIED"}, f"{rec.get('id') or rec['part']}: {statuses}"


def test_e_no_pack_provenance_status_outside_v_or_unverified():
    """Same rule at the source: every field_provenance entry in every pack JSON, bundled or core."""
    def entries(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "field_provenance" and isinstance(value, dict):
                    yield from (v for v in value.values() if isinstance(v, dict))
                else:
                    yield from entries(value)
        elif isinstance(node, list):
            for item in node:
                yield from entries(item)

    bad = sorted({(f.relative_to(PACKS).as_posix(), e.get("status")) for f in PACKS.rglob("*.json")
                  for e in entries(json.loads(f.read_text(encoding="utf-8"))) if e.get("status") not in ("V", "UNVERIFIED")},
                 key=str)
    assert bad == [], f"provenance status must be V or UNVERIFIED: {bad}"


@per_vendor
def test_e_eos_is_flagged_with_evidence(vendor, built):
    files, bundle = _zip(built[vendor]), _bundle(vendor)
    for rec in (*_docs(files, "devices/"), *_docs(files, "modules/")):
        assert rec.get("lifecycle_status", "current") in ("current", "eos")
    source = _source_records(bundle, "devices")
    flagged = {r["id"] for r in _docs(files, "devices/") if r.get("lifecycle_status") == "eos"}
    assert flagged == {r["id"] for r in source.values() if r.get("lifecycle_status") == "eos"}
    for rec in _docs(files, "devices/"):
        if rec["id"] in flagged:  # an EoS device carries its evidence in the record, and the loader surfaces it
            assert rec.get("field_provenance", {}).get("lifecycle")
            assert dt._device_json_to_type(vendor, rec).lifecycle_status == "eos"


# ----------------------------------------------------------------- (f) NOS profile
NOS_VENDORS = [v for v in VENDORS if v in REGISTRY]


def _targets(vendor: str) -> list[str]:
    return [r["nos"] for r in REGISTRY[vendor]]


NOS_TARGETS = sorted({n for v in NOS_VENDORS for n in _targets(v)})


@per_vendor
def test_f_nos_profile_matches_registry_and_targets(vendor, built):
    profile = json.loads(_zip(built[vendor])["index.json"])["nos_profile"]
    if vendor not in REGISTRY:  # no NOS named for this vendor: the bundle says so, and ships none
        assert profile == "hardware-only"
        return
    assert [t["nos_id"] for t in profile["targets"]] == _targets(vendor)
    for t, row in zip(profile["targets"], REGISTRY[vendor]):
        assert (t["dialect_level"], t["oracle_level"], t["byoi_kind"]) == (row["dialect_level"], row["oracle_level"], row["byoi_kind"])
        assert t["oracle_level"] == ("lint" if t["nos_id"] == "routeros" else TARGETS[t["nos_id"]]["oracle"])
        if t["byoi_kind"]:
            assert KINDS[t["byoi_kind"]].requires_ack


@pytest.mark.parametrize("nos", NOS_TARGETS)
def test_f_golden_render_for_the_targets_yaml_version(nos):
    example, case = CASES[nos]
    out = configgen.render(_node(example, case), nos)
    t = TARGETS[nos]
    assert out.startswith(f"{t['comment']} target: {t['vendor']} {t['version']}\n")
    assert out == (Path(__file__).parent / "golden" / nos / f"{case}.cfg").read_text(encoding="utf-8")
    if nos == "routeros":
        assert _ros_lint(out) == []  # oracle level `lint`


def _paste_junos(s, render: str) -> None:
    """Junos deep dialect (3.6): config-gen's set render goes in through `load set terminal` (input ends on a ^D
    line) and only the commit makes it the active configuration."""
    s.execute("configure")
    s.execute("load set terminal")
    assert s.execute(render + "\n^D") == "load complete\n"
    assert s.execute("commit") == "commit complete\n"
    s.execute("exit")


@pytest.mark.parametrize("nos", [n for n in NOS_TARGETS if n in DIALECTS])
def test_f_console_enters_config_mode_and_shows_the_3_2_round_trip(nos):
    s, render = _session(nos)
    enter, _, show_run, *_ = DIALECTS[nos]
    want = _want(nos, render)  # Junos: `| display set` is the effective set statements (no `#` comments, no `delete`)
    if nos == "ios":
        s.execute("enable")  # IOS show running-config is privileged EXEC only
    assert s.execute(show_run) == want
    if nos == "junos":
        assert not any(ln.startswith("#") for ln in want.splitlines())
        _paste_junos(s, render)  # onto the live box: still the render
        assert s.execute(show_run) == want
        empty, _ = _session(nos, empty=True)  # and into a fresh box: the same effective config appears
        assert empty.execute(show_run) == ""
        _paste_junos(empty, render)
        assert empty.execute(show_run) == want
        return
    assert not any(DIALECTS[nos][4] in s.execute(cmd) for cmd in enter)  # config mode accepted (SR OS keeps its prompt)
    assert s.execute(render) == ""
    _leave(s, nos)
    assert s.execute(show_run) == render


# ----------------------------------------------------------------- (g) logos
def _scan_glb(raw: bytes) -> None:
    """Fail on any trace of a logo: names, orphan images, orphan BIN bytes."""
    doc, blob = prune.parse(raw)
    assert prune.logo_names(doc) == []
    used_textures = {r["index"] for m in doc.get("materials", []) for r in prune._tex_refs(m)}
    assert {t.get("source", t.get("extensions", {}).get("EXT_texture_webp", {}).get("source")) for i, t in enumerate(doc.get("textures", [])) if i in used_textures} == set(range(len(doc.get("images", []))))
    assert len(used_textures) == len(doc.get("textures", []))
    views = {a["bufferView"] for a in doc["accessors"]} | {i["bufferView"] for i in doc.get("images", [])}
    assert views == set(range(len(doc["bufferViews"]))), "orphan bufferView"
    stored = 0
    for v in doc["bufferViews"]:
        ext = next(iter(v.get("extensions", {}).values()), v)
        stored += ext["byteLength"] + (-ext["byteLength"] % 4)
    assert stored == len(blob), "dead bytes left in the BIN chunk"


@per_vendor
def test_g_public_profile_has_zero_logo_bytes(vendor, built):
    files = _zip(built[vendor])
    glbs = {n: raw for n, raw in files.items() if n.endswith(".glb")}
    if not glbs:  # nothing to scan: every reference is a placeholder with a reason (checked in (c))
        assert json.loads(files["index.json"])["archive"] == {} and len(json.loads(files["index.json"])["asset_status"]) == len(_bundle(vendor)["devices"]) + len(_bundle(vendor)["modules"])
    for raw in glbs.values():
        _scan_glb(raw)
    index = json.loads(files["index.json"])
    assert index["rights"]["trademark_pending"] is False and index["rights"]["trademark_pending_assets"] == []
    assert json.loads(files["manifest.json"])["rights_note"].count("trademark_pending") == 0
    assert all(not a.get("trademark_pending") for a in json.loads(files["manifest.json"])["assets"])
    # every source GLB that had a logo is reported, and its logo-only streams are gone from the output
    for ref in index["rights"]["logos_removed_from"]:
        rel = _bundle(vendor)["assets"]["devices"][ref]["glb"].lstrip("/")
        src = next(p for p in (bvp.PUBLIC / ("3d-local/" + rel[3:]), bvp.PUBLIC / rel) if p.is_file()).read_bytes()
        out = files[index["archive"][ref]]
        kept = _stored_ranges(out)
        gone = [b for b in _stored_ranges(src) if b not in kept]
        assert gone and all(len(b) >= 8 and b not in out for b in gone)


def _stored_ranges(raw: bytes) -> list[bytes]:
    doc, blob = prune.parse(raw)
    out = []
    for v in doc["bufferViews"]:
        ext = next(iter(v.get("extensions", {}).values()), v)
        start = ext.get("byteOffset", 0)
        out.append(blob[start:start + ext["byteLength"]])
    return out


# Tracked GLBs are logo-free; the logo originals live in the git-ignored overlay (absent in CI).
LOGO_ORIGINAL = ROOT / "frontend/public/3d-local/brands/mikrotik/rb5009ug-s-in.glb"
needs_overlay = pytest.mark.skipif(not LOGO_ORIGINAL.is_file(), reason="logo overlay frontend/public/3d-local not present")


@needs_overlay
def test_g_pruned_glb_keeps_every_other_stream_byte_for_byte():
    src = LOGO_ORIGINAL.read_bytes()
    out, removed = prune.prune(src)
    assert removed == ["logo"] and len(out) < len(src)
    validate_glb(out, "rb5009")
    before, after = _stored_ranges(src), _stored_ranges(out)
    assert len(after) == len(before) - 5  # 4 logo geometry views + 1 logo texture image
    assert all(b in before for b in after)
    assert prune.prune(out) == (out, [])  # idempotent
    assert prune.prune(src)[0] == out  # deterministic
    tracked = (ROOT / "frontend/public/3d/brands/mikrotik/rb5009ug-s-in.glb").read_bytes()  # the pruned one, its textures as WebP
    assert prune.prune(tracked) == (tracked, [])
    validate_glb(tracked, "rb5009")


def test_g_logo_mesh_on_a_non_logo_node_is_reported_not_shipped():
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "body"}],
           "meshes": [{"name": "logo-plate", "primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"bufferView": 0, "componentType": 5126, "count": 3, "type": "VEC3"}],
           "bufferViews": [{"buffer": 0, "byteLength": 36}], "buffers": [{"byteLength": 36}]}
    with pytest.raises(ValueError, match="logo"):
        prune.prune(prune.pack(doc, struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)))


def test_g_plain_glb_without_meshopt_prunes_and_validates():
    tri = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    prim = lambda a, m: {"attributes": {"POSITION": a}, "material": m}
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1]}],
           "nodes": [{"mesh": 0, "name": "body"}, {"mesh": 1, "name": "Logo"}],
           "meshes": [{"primitives": [prim(0, 0)]}, {"primitives": [prim(1, 1)]}],
           "materials": [{"name": "steel"}, {"name": "ink", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}],
           "textures": [{"source": 0}], "images": [{"bufferView": 2, "mimeType": "image/png"}],
           "accessors": [{"bufferView": v, "componentType": 5126, "count": 3, "type": "VEC3"} for v in (0, 1)],
           "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 36}, {"buffer": 0, "byteOffset": 36, "byteLength": 36},
                           {"buffer": 0, "byteOffset": 72, "byteLength": 8}],
           "buffers": [{"byteLength": 80}]}
    raw = prune.pack(doc, tri + tri[::-1] + b"PNGDATA!")
    out, removed = prune.prune(raw)
    validate_glb(out, "plain")
    new, blob = prune.parse(out)
    assert removed == ["Logo"] and len(new["nodes"]) == len(new["meshes"]) == len(new["materials"]) == 1
    assert "textures" not in new and "images" not in new and blob == tri and b"PNGDATA!" not in out


# ----------------------------------------------------------------- pending profile (never publishable)
@needs_overlay
def test_pending_profile_keeps_logos_only_under_build(tmp_path, monkeypatch):
    monkeypatch.setattr(bvp, "BUILD", tmp_path / "build")
    with pytest.raises(SystemExit, match="C3"):
        bvp.build("cisco", "pending")
    with pytest.raises(SystemExit, match="only under"):
        bvp.build("mikrotik", "pending", tmp_path / "elsewhere")
    path = bvp.build("mikrotik", "pending")
    assert path.is_relative_to(tmp_path / "build") and path.name.endswith("-pending.ngpack")
    files = _zip(path)
    index, manifest = json.loads(files["index.json"]), json.loads(files["manifest.json"])
    assert index["publishable"] is False and index["rights"]["logo_profile"] == "pending"
    assert index["rights"]["trademark_pending_assets"] and not index["rights"]["logos_removed_from"]
    assert any(a.get("trademark_pending") for a in manifest["assets"])
    assert re.search("permission is pending", manifest["rights_note"])
    assert any(prune.logo_names(prune.parse(raw)[0]) for n, raw in files.items() if n.endswith(".glb"))
    install_archive(path, tmp_path / "installed", set())  # still a valid pack for local testing
