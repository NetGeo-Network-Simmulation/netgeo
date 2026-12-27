"""In-app self-update service.

Lets an operator update NetGeo *from the running app*: check whether a newer
release exists on GitHub, then apply it (pull + rebuild + restart) via the
committed, auditable ``scripts/self-update.sh`` — never arbitrary code.

Design notes
------------
* **check** is read-only: it queries the public GitHub Releases API and compares
  the latest tag with the running version. Network failures degrade gracefully.
* **apply** writes a sentinel *trigger* file that a host-side watcher (or the
  backend itself, when ``UPDATE_INPROC`` is on and the repo + docker socket are
  mounted) acts on by running ``scripts/self-update.sh``. The backend never
  executes anything other than that one committed script.
* **status** reflects whatever ``scripts/self-update.sh`` last wrote to the
  status file, so the UI can show progress and survive the restart.

Standard library only — no new dependencies.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from app.core.config import APP_CHANNEL, get_settings
from app.core.fileio import write_private_text

_RELEASES_LATEST = "https://api.github.com/repos/{repo}/releases/latest"
_RELEASES = "https://api.github.com/repos/{repo}/releases?per_page=10"
_TAGS = "https://api.github.com/repos/{repo}/tags"
# Keep each request short so the worst case (releases/latest miss → tags fallback)
# stays well under the frontend's request timeout and never feels like a hang.
_HTTP_TIMEOUT = 4  # seconds per request


# --------------------------------------------------------------------------- #
# Semantic-ish version comparison (tolerant of "v" prefixes and suffixes).
# --------------------------------------------------------------------------- #
def normalize(version: str) -> str:
    return (version or "").strip().lstrip("vV")


def _parts(version: str) -> tuple[int, ...]:
    out: list[int] = []
    for chunk in normalize(version).split("-")[0].split("."):
        digits = ""
        for ch in chunk:
            if ch.isdigit():
                digits += ch
            else:
                break
        out.append(int(digits) if digits else 0)
    return tuple(out) or (0,)


def _rank(version: str) -> tuple:
    """Sort key: 1.3.0-alpha.1 < 1.3.0-alpha.2 < 1.3.0-beta.1 < 1.3.0."""
    pre = normalize(version).partition("-")[2]
    words = tuple((0, int(w), "") if w.isdigit() else (1, 0, w) for w in pre.split(".")) if pre else ()
    return (_parts(version) + (0,) * 8)[:8], not pre, words


def is_newer(candidate: str, current: str) -> bool:
    """True when ``candidate`` is a strictly higher version than ``current``."""
    return _rank(candidate) > _rank(current)


# --------------------------------------------------------------------------- #
# GitHub release lookup.
# --------------------------------------------------------------------------- #
def _get_json(url: str) -> object:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "netgeo-updater",
        },
    )
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _latest_release(repo: str) -> dict | None:
    """Latest published release, falling back to the newest tag.

    ``releases/latest`` never names a prerelease, so an alpha or beta build reads
    the release list instead and takes the highest version in it.

    The tags fallback only runs when GitHub *answered* but reported no published
    release (HTTP 404). On a network failure (timeout / DNS / connection refused)
    we return immediately rather than burning a second timeout on a host we just
    failed to reach — that keeps the worst-case latency to a single request.
    """
    try:
        if APP_CHANNEL == "stable":
            rel = _get_json(_RELEASES_LATEST.format(repo=repo))
        else:
            found = [r for r in _get_json(_RELEASES.format(repo=repo)) if r.get("tag_name") and not r.get("draft")]
            rel = max(found, key=lambda r: _rank(r["tag_name"]), default=None)
        if isinstance(rel, dict) and rel.get("tag_name"):
            return {
                "version": rel["tag_name"],
                "notes": rel.get("body") or "",
                "url": rel.get("html_url") or "",
                "published_at": rel.get("published_at") or "",
            }
    except urllib.error.HTTPError as exc:
        if exc.code != 404:  # 403 rate-limit, 5xx, etc. — GitHub reachable but unhappy.
            return None
        # 404 → repo has no published release yet; try the newest tag below.
    except (urllib.error.URLError, ValueError, OSError):
        return None  # GitHub unreachable — don't pay a second timeout.

    # No published release → newest tag.
    try:
        tags = _get_json(_TAGS.format(repo=repo))
        if isinstance(tags, list) and tags:
            tag = tags[0]
            return {
                "version": tag.get("name", ""),
                "notes": "",
                "url": f"https://github.com/{repo}/releases",
                "published_at": "",
            }
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError, OSError):
        pass
    return None


# --------------------------------------------------------------------------- #
# Opt-in for *automatic* checks (privacy: nothing leaves the machine unasked).
# --------------------------------------------------------------------------- #
_PREF = "auto_update_check"


def _prefs_path() -> Path | None:
    raw = get_settings().NETGEO_PREFS_STORE
    return Path(raw).expanduser() if raw else None


def auto_check_choice() -> bool | None:
    """What the user chose, or None when they were never asked."""
    path = _prefs_path()
    try:
        value = json.loads(path.read_text(encoding="utf-8")).get(_PREF) if path else None
    except (OSError, ValueError, AttributeError):
        value = None
    return value if isinstance(value, bool) else None


def auto_check_enabled() -> bool:
    """Stored choice if the user ever made one, else the env default (False)."""
    choice = auto_check_choice()
    return bool(get_settings().NETGEO_AUTO_UPDATE_CHECK) if choice is None else choice


def set_auto_check(enabled: bool) -> bool:
    path = _prefs_path()
    if path is None:  # persistence disabled (tests): keep the choice for this process
        get_settings().NETGEO_AUTO_UPDATE_CHECK = enabled
        return enabled
    try:
        prefs = json.loads(path.read_text(encoding="utf-8"))
        prefs = prefs if isinstance(prefs, dict) else {}
    except (OSError, ValueError):
        prefs = {}
    prefs[_PREF] = enabled
    write_private_text(path, json.dumps(prefs))
    return enabled


# --------------------------------------------------------------------------- #
# Public API used by the router.
# --------------------------------------------------------------------------- #
def _can_apply(version: str) -> bool:
    """Only a server install has something that carries out an update (self-update.sh, stable releases only).
    The desktop app and a bare container get a download link instead."""
    settings = get_settings()
    if getattr(sys, "frozen", False) or "-" in version:
        return False
    return settings.UPDATE_INPROC or os.access(Path(settings.UPDATE_TRIGGER_FILE).parent, os.W_OK)


def check() -> dict:
    """Compare the running version with the latest GitHub release.

    Always returns a structured payload — never raises. A failure to reach GitHub
    is reported via the ``error`` field with the current version still populated,
    so the UI can tell "GitHub unreachable" apart from "backend unreachable".
    """
    settings = get_settings()
    current = settings.APP_VERSION if APP_CHANNEL == "stable" else f"{settings.APP_VERSION}-{APP_CHANNEL}"
    latest = _latest_release(settings.GITHUB_REPO)
    if latest is None:
        return {
            "current": current,
            "latest": None,
            "update_available": False,
            "checked_at": int(time.time()),
            "can_apply": False,
            "token_required": bool(settings.UPDATE_TOKEN),
            "error": "Could not reach GitHub to check for updates.",
        }
    return {
        "current": current,
        "latest": normalize(latest["version"]),
        "update_available": is_newer(latest["version"], current),
        "notes": latest["notes"],
        "url": latest["url"],
        "published_at": latest["published_at"],
        "checked_at": int(time.time()),
        # UPDATE_TOKEN is an optional extra header the UI must collect when configured.
        "can_apply": _can_apply(latest["version"]),
        "token_required": bool(settings.UPDATE_TOKEN),
    }


def status() -> dict:
    settings = get_settings()
    path = Path(settings.UPDATE_STATUS_FILE)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"state": "idle"}


def _write_status(state: str, message: str = "") -> None:
    settings = get_settings()
    path = Path(settings.UPDATE_STATUS_FILE)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"state": state, "message": message, "at": int(time.time())}),
            encoding="utf-8",
        )
    except OSError:
        pass


def apply() -> dict:
    """Request an update. Returns the queued status; the actual work happens
    out-of-process so the API can return before the server restarts."""
    settings = get_settings()
    target = check()
    if not target.get("update_available"):
        return {"state": "up-to-date", "message": "Already on the latest version."}
    if not target["can_apply"]:
        return {"state": "error", "message": f"This copy cannot update itself. Download the new version from {target['url']}"}

    trigger = Path(settings.UPDATE_TRIGGER_FILE)
    try:
        trigger.parent.mkdir(parents=True, exist_ok=True)
        trigger.write_text(
            json.dumps(
                {
                    "requested_at": int(time.time()),
                    "from": settings.APP_VERSION,
                    "to": target.get("latest"),
                    "branch": settings.UPDATE_BRANCH,
                }
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        return {"state": "error", "message": f"Cannot write update trigger: {exc}"}

    _write_status("queued", f"Update to {target.get('latest')} requested.")

    if settings.UPDATE_INPROC:
        script = Path(__file__).resolve().parents[3] / "scripts" / "self-update.sh"
        if script.exists():
            try:
                # Detached: it will rebuild + restart this very process.
                subprocess.Popen(
                    ["bash", str(script), "--apply"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                _write_status("updating", "Running self-update.sh…")
            except OSError as exc:
                return {"state": "error", "message": f"Failed to launch updater: {exc}"}
        else:
            return {
                "state": "error",
                "message": f"Updater script not found at {script}.",
            }

    return {
        "state": "queued",
        "message": f"Updating to {target.get('latest')}. The app will restart shortly.",
        "to": target.get("latest"),
    }
