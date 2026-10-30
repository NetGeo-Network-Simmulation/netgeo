"""Guard (founder decision 24): only application, install and legal files may be tracked."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import check_repo_allowlist as guard  # noqa: E402


def test_tracked_files_follow_repo_allowlist():
    bad = guard.violations()
    assert not bad, "scripts/repo_allowlist.txt violations:\n" + "\n".join(bad[:30])
