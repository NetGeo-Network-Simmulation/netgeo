"""Read-only loader for the per-vendor CLI reference trees in ``network/cli-reference/*.json``.

The trees describe what a real NOS accepts (names, arguments, one-line help); the completion layer
uses them only to attach help text and to list commands the simulator does not implement.
Schema: ``network/cli-reference/README.md``.
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path

_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[4])) / "network" / "cli-reference"


def _merge(base: list[dict], over: list[dict]) -> list[dict]:
    out = {n["name"]: n for n in base}
    for n in over:
        old = out.get(n["name"])
        if old and old["kind"] == n["kind"] == "keyword":
            n = {**old, **n, "children": _merge(old.get("children", []), n.get("children", []))}
        out[n["name"]] = n
    return list(out.values())


@lru_cache(maxsize=None)
def _modes(dialect: str) -> dict[str, list[dict]]:
    try:
        doc = json.loads((_DIR / f"{dialect}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    raw = doc.get("modes", {})

    def resolve(name: str) -> list[dict]:
        spec = raw[name]
        base = resolve(spec["extends"]) if spec.get("extends") in raw else []
        return _merge(base, spec.get("children", []))

    return {name: resolve(name) for name in raw}


def children(dialect: str, mode: str, tokens: list[str]) -> list[dict] | None:
    """Child nodes after ``tokens`` in ``mode``; None when the tokens leave the reference tree."""
    level = _modes(dialect).get(mode)
    if level is None:
        return None
    for token in tokens:
        low = token.lower()
        hit = [n for n in level if n["kind"] == "keyword" and n["name"].lower() == low]
        if not hit:
            hit = [n for n in level if n["kind"] == "keyword" and n["name"].lower().startswith(low)]
        if len(hit) != 1:
            hit = [n for n in level if n["kind"] == "arg"][:1] if not hit else []
        if not hit:
            return None
        if hit[0]["kind"] == "arg" and hit[0].get("type") == "line":
            return []  # free text swallows the rest of the line
        level = hit[0].get("children", [])
    return level
