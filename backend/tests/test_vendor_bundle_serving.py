"""VB-2: module and rackmount-accessory GLBs of an installed vendor bundle are served (and withdrawn on disable).

Chassis GLBs were already bound at install; module GLBs (`module-glb`, keyed by part) and accessories
(`rackmount-accessory-glb`, keyed by device) are now manifest assets too. They are served from
`/api/device-packs/<id>/assets/...`, and `GET /api/device-packs/module-assets` is the part -> URL lookup
that stands in for the frontend's static MODULE_ASSET_URLS.
"""
from __future__ import annotations

import asyncio
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import device_types as dt
from app.services.device_pack_archive import install_archive

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import build_vendor_pack as bvp  # noqa: E402

BUNDLES = ROOT / "network/devices/bundles"


def _has_extra_glbs(vendor: str) -> bool:
    assets = json.loads((BUNDLES / f"{vendor}.json").read_text(encoding="utf-8"))["assets"]
    return bool(assets["modules"]) or any("rackmount_accessory" in a for a in assets["devices"].values())


VENDORS = sorted(p.stem for p in BUNDLES.glob("*.json") if p.name not in ("schema.json", "nos_registry.json") and _has_extra_glbs(p.stem))


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path / "installed"
    monkeypatch.setattr(dt, "_PACKS_DIR", tmp_path / "bundled")
    monkeypatch.setattr(dt, "_USER_PACKS_DIR", root)
    monkeypatch.setattr(dt, "_USER_PACKS_STATE_FILE", root / "enabled.json")
    monkeypatch.setattr(dt, "_PACKS_STATE_FILE", tmp_path / "bundled-state.json")
    monkeypatch.setattr(dt, "get_repo", lambda: SimpleNamespace(_nodes={}))
    return root


def _get(vendor: str, url: str) -> bytes:
    prefix = f"/api/device-packs/{vendor}/assets/"
    assert url.startswith(prefix)
    return asyncio.run(dt.device_pack_asset(vendor, url[len(prefix):])).body


def _404(vendor: str, url: str) -> None:
    with pytest.raises(HTTPException) as error:
        _get(vendor, url)
    assert error.value.status_code == 404


def _pack(vendor: str) -> dt.DevicePack:
    return next(p for p in asyncio.run(dt.list_device_packs()) if p.id == vendor)


def test_there_are_vendors_with_module_glbs():
    assert {"cisco", "huawei", "mikrotik"} <= set(VENDORS)


@pytest.mark.parametrize("vendor", VENDORS)
def test_module_and_accessory_glbs_are_served_only_while_enabled(vendor, env, tmp_path):
    bundle = json.loads((BUNDLES / f"{vendor}.json").read_text(encoding="utf-8"))
    archive = bvp.build(vendor, "public", tmp_path / "out")
    with zipfile.ZipFile(archive) as z:
        files = {n: z.read(n) for n in z.namelist()}
    index = json.loads(files["index.json"])
    parts = {r.split(":", 1)[1]: index["archive"][r] for r in bundle["assets"]["modules"]}
    accessories = {r.split(":", 1)[1]: index["archive"][r + "#rackmount_accessory"]
                   for r, a in bundle["assets"]["devices"].items() if "rackmount_accessory" in a}
    assert parts or accessories
    install_archive(archive, env, set())

    # installed but disabled: nothing is served or listed
    assert asyncio.run(dt.device_module_assets()) == {}
    for path in (*parts.values(), *accessories.values()):
        _404(vendor, f"/api/device-packs/{vendor}/{path}")

    dt._set_pack_enabled(vendor, True)
    lookup = asyncio.run(dt.device_module_assets())
    assert lookup == {part: f"/api/device-packs/{vendor}/{path}" for part, path in parts.items()}
    assert _pack(vendor).module_assets == lookup
    for part, url in lookup.items():
        assert _get(vendor, url) == files[parts[part]]  # exact archive bytes, validated GLB
    registry = _pack(vendor).assets
    for device, path in accessories.items():
        asset = registry[f"{vendor}:{device}"]
        assert asset.rackmountAccessory == f"/api/device-packs/{vendor}/{path}"
        assert _get(vendor, asset.rackmountAccessory) == files[path]

    # anything the manifest does not bind stays a 404
    _404(vendor, f"/api/device-packs/{vendor}/assets/nope.glb")
    _404(vendor, f"/api/device-packs/{vendor}/assets/../index.json")

    dt._set_pack_enabled(vendor, False)
    assert asyncio.run(dt.device_module_assets()) == {}
    for url in (*lookup.values(), *(a.rackmountAccessory for a in registry.values() if a.rackmountAccessory)):
        _404(vendor, url)


def _rewrite_assets(archive: Path, target: Path, edit) -> Path:
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(target, "w") as out:
        for info in src.infolist():
            raw = src.read(info.filename)
            if info.filename == "manifest.json":
                manifest = json.loads(raw)
                edit(manifest["assets"])
                raw = json.dumps(manifest).encode()
            out.writestr(info, raw)
    return target


def test_installer_rejects_module_assets_that_do_not_bind(env, tmp_path):
    archive = bvp.build("cisco", "public", tmp_path / "out")

    def first_module(assets):
        return next(a for a in assets if a["kind"] == "module-glb")

    bad = {
        "unknown part": lambda assets: first_module(assets).update(part="NO-SUCH-PART"),
        "duplicate binding": lambda assets: assets.append(dict(first_module(assets))),
        "wrong folder": lambda assets: first_module(assets).update(path=first_module(assets)["path"].replace("assets/modules/", "assets/")),
        "unknown kind": lambda assets: first_module(assets).update(kind="module-png"),
    }
    for name, edit in bad.items():
        with pytest.raises(ValueError, match="Invalid"):
            install_archive(_rewrite_assets(archive, tmp_path / f"{name.replace(' ', '-')}.ngpack", edit), env, set())
        assert not (env / "cisco").exists(), name
