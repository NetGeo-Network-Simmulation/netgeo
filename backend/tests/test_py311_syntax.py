"""The native bundle is built with Python 3.11: newer-only syntax (e.g. PEP 701 f-string quotes) must not land."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def test_backend_and_packaging_parse_as_python_311():
    ruff = shutil.which("ruff") or str(Path(sys.executable).with_name("ruff"))
    if not Path(ruff).exists():
        pytest.fail("ruff is required for the Python 3.11 syntax gate")
    r = subprocess.run(
        [ruff, "check", "--no-cache", "--isolated", "--target-version", "py311", "--select", "E9",
         "--exclude", ".venv", str(ROOT / "backend"), str(ROOT / "packaging"), str(ROOT / "scripts")],
        capture_output=True, text=True, check=False,
    )
    assert r.returncode == 0, r.stdout[-4000:]
