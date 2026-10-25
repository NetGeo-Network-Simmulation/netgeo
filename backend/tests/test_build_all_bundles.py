"""scripts/build_all_bundles.py isolates per-vendor failures: the rest still build, exit code is non-zero."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load():
    sys.path.insert(0, str(ROOT / "scripts"))
    spec = importlib.util.spec_from_file_location("build_all_bundles_under_test", ROOT / "scripts" / "build_all_bundles.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_one_failing_vendor_does_not_stop_the_others(monkeypatch, tmp_path, capsys):
    mod = _load()
    picked = mod.vendors()[:3]
    broken = picked[1]
    real_build = mod.bvp.build

    def flaky(vendor, profile="public", out_dir=None):
        if vendor == broken:
            raise RuntimeError("forced failure")
        return real_build(vendor, profile, out_dir)

    monkeypatch.setattr(mod, "vendors", lambda: picked)
    monkeypatch.setattr(mod, "OUT", tmp_path)
    monkeypatch.setattr(mod.bvp, "build", flaky)
    monkeypatch.setattr(sys, "argv", ["build_all_bundles.py", "--no-tests"])

    assert mod.main() == 1
    names = [p.name for p in tmp_path.glob("*.ngpack")]
    assert len(names) == len(picked) - 1
    assert not any(n.startswith(f"{broken}-") for n in names)
    assert all(any(n.startswith(f"{v}-") for n in names) for v in picked if v != broken)
    assert f"{broken}: RuntimeError: forced failure" in capsys.readouterr().err
    assert f"Build failures: 1/{len(picked)}" in (tmp_path / "REPORT.md").read_text(encoding="utf-8")
