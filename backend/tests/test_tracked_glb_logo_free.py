"""Guard (decision 5/C12): no tracked 3D model may carry vendor-logo nodes, meshes, materials or textures."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import glb_logo_prune as prune  # noqa: E402


def test_tracked_glbs_have_no_logo_bytes():
    tracked = subprocess.run(["git", "ls-files", "frontend/public/3d"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.split()
    glbs = [f for f in tracked if f.endswith(".glb")]
    assert glbs, "no tracked GLBs found"
    bad = []
    for rel in glbs:
        raw = (ROOT / rel).read_bytes()
        if prune.logo_names(prune.parse(raw)[0]) or prune.prune(raw)[1]:
            bad.append(rel)
    assert not bad, f"{len(bad)} tracked GLB(s) carry a logo; run `python3 scripts/glb_logo_prune.py`: {bad[:5]}"
