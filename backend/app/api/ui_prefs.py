"""Per-user UI preferences (theme, tour seen, dock/float layouts, recents).

The native app binds a random loopback port per launch, so the webview origin (and its localStorage) is new every time;
the server keeps these small key/value strings instead, and the browser keeps localStorage only as a cache.

GET /api/ui-prefs -> {"prefs": {key: str}}      PUT /api/ui-prefs {"prefs": {key: str | null}} merges (null deletes).
Stored under ``ui[<user>]`` in NETGEO_PREFS_STORE next to the update opt-in (kept in memory when persistence is off).
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.fileio import write_private_text
from app.exceptions.base import ValidationError

router = APIRouter(tags=["ui-prefs"])
_lock = threading.Lock()
_mem: dict[str, dict[str, str]] = {}
MAX_KEYS, MAX_VALUE, MAX_TOTAL = 200, 64_000, 1_000_000


class UiPrefs(BaseModel):
    prefs: dict[str, str | None]


def _path() -> Path | None:
    raw = get_settings().NETGEO_PREFS_STORE
    return Path(raw).expanduser() if raw else None


def _read(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(user: str) -> dict[str, str]:
    path = _path()
    return dict((_read(path).get("ui") or {}).get(user) or {}) if path else dict(_mem.get(user, {}))


@router.get("/ui-prefs")
def get_ui_prefs(claims: Annotated[dict, Depends(get_current_user)]) -> dict:
    return {"prefs": load(str(claims.get("sub")))}


@router.put("/ui-prefs")
def put_ui_prefs(body: UiPrefs, claims: Annotated[dict, Depends(get_current_user)]) -> dict:
    user = str(claims.get("sub"))
    with _lock:
        merged = load(user)
        for key, value in body.prefs.items():
            if len(key) > 200 or (value is not None and len(value) > MAX_VALUE):
                raise ValidationError(f"preference '{key[:40]}' is too large")
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
        if len(merged) > MAX_KEYS or sum(len(v) for v in merged.values()) > MAX_TOTAL:
            raise ValidationError("too many UI preferences")
        path = _path()
        if path is None:
            _mem[user] = merged
        else:
            data = _read(path)
            data.setdefault("ui", {})[user] = merged
            write_private_text(path, json.dumps(data))
    return {"prefs": merged}
