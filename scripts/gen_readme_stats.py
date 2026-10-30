#!/usr/bin/env python3
"""Generate the README progress charts from real repo data (stdlib only, deterministic).

Reads: device packs (network/devices/packs), bundles + nos_registry.json, config-gen/targets.yaml,
backend/tests, backend/app/core/config.py and the git history (weekly snapshots, first-parent).
Writes .github/readme/*.{en,id}.svg (hand-drawn, xkcd-ish: seeded wobble, double strokes, no external
fonts), stats.json, history.json, and refreshes the `<!-- stats:begin -->...<!-- stats:end -->`
line in README.md / README.en.md.

Usage: python scripts/gen_readme_stats.py [--check]   (--check exits 1 if anything is stale)

The git history differs per checkout (shallow clones, merge refs), so --check redraws every chart from the committed
history.json and compares byte for byte; a normal run re-reads git and refreshes history.json.
"""
from __future__ import annotations

import argparse
import json
import math
import random
import re
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import vendor_inventory as inv  # noqa: E402

OUT = ROOT / ".github" / "readme"
LANGS = ("en", "id")
MAX_SAMPLES = 40

T = {  # strings per language; numbers are never hard-coded here
    "hero_t": ("NetGeo in numbers", "NetGeo dalam angka"),
    "version": ("version", "versi"), "vendors": ("vendors", "vendor"), "devices": ("device records", "data perangkat"),
    "modules": ("modules", "modul"), "targets": ("config targets", "target konfigurasi"),
    "tests": ("test functions", "fungsi uji"), "glb": ("3D model files", "berkas model 3D"),
    "cat_t": ("Device library by category", "Pustaka perangkat per kategori"),
    "d3_t": ("3D model coverage", "Cakupan model 3D"),
    "d3_dev": ("devices with a model", "perangkat bermodel"),
    "ev_t": ("How many facts are sourced?", "Berapa fakta yang bersumber?"),
    "nos_t": ("Console depth per NOS", "Kedalaman konsol per NOS"),
    "nos_rows": ("vendor NOS rows in the registry", "baris NOS vendor di registry"),
    "lvl_deep": ("deep", "dalam"), "lvl_prompt": ("prompt", "prompt"), "lvl_shape": ("shape", "bentuk"),
    "lvl_fallback": ("fallback", "cadangan"),
    "hist_t": ("Device records over time", "Data perangkat dari waktu ke waktu"),
    "d3_dev_line": ("{h} of {t} devices have a 3D model", "{h} dari {t} perangkat punya model 3D"),
    "ev_v": ("sourced (V)", "bersumber (V)"), "ev_u": ("UNVERIFIED", "belum terverifikasi"),
    "no_hist": ("not enough git history here", "riwayat git belum cukup"),
}


# ---------------------------------------------------------------- data
def collect() -> dict:
    data = inv.scan()
    devs, mods = data["devices"], data["modules"]
    cats: dict[str, dict] = {}
    for d in devs.values():
        cats.setdefault(d["pack"], {"devices": 0, "modules": 0})["devices"] += 1
    for m in mods.values():
        cats.setdefault(m["pack"], {"devices": 0, "modules": 0})["modules"] += 1
    prov: dict[str, Counter] = {}
    for path in sorted(inv.PACKS.glob("*/devices/*.json")):
        pack = path.parts[-3]
        for dev in json.loads(path.read_text(encoding="utf-8"))["devices"]:
            for field in (dev.get("field_provenance") or {}).values():
                if isinstance(field, dict) and field.get("status"):
                    prov.setdefault(pack, Counter())[field["status"]] += 1
    registry = json.loads((inv.BUNDLES / "nos_registry.json").read_text(encoding="utf-8"))["vendors"]
    levels = Counter(row["dialect_level"] for rows in registry.values() for row in rows)
    bundle_status: Counter = Counter()
    for path in sorted(inv.BUNDLES.glob("*.json")):
        if path.name != "nos_registry.json":
            for entry in (json.loads(path.read_text(encoding="utf-8")).get("asset_status") or {}).values():
                bundle_status[entry.get("status", "unknown")] += 1
    tests = sum(len(re.findall(TEST_RE, p.read_text(encoding="utf-8"))) for p in sorted((ROOT / "backend" / "tests").rglob("*.py")))
    version = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "backend/app/core/config.py").read_text("utf-8"), re.M)[1]
    targets = sorted(inv._targets() - {"forgeos"})  # forgeos = the built-in simulator personality, not a vendor NOS
    return {
        "version": version, "vendors": len(data["vendors"]), "devices": len(devs), "modules": len(mods),
        "categories": {k: cats[k] for k in sorted(cats)},
        "three_d": {"devices_with_glb": sum(1 for d in devs.values() if d["glb"]),
                    "modules_with_glb": sum(1 for m in mods.values() if m["glb"]),
                    "glb_files": len(list((ROOT / "frontend/public/3d").rglob("*.glb"))),
                    "bundle_asset_status": dict(sorted(bundle_status.items()))},
        "provenance": {k: dict(sorted(prov[k].items())) for k in sorted(prov)},
        "nos": {"rows": sorted(({"vendor": v, "nos": r["nos"], "level": r["dialect_level"]} for v, rs in registry.items() for r in rs),
                              key=lambda r: (("fallback", "shape", "prompt", "deep").index(r["level"]), r["vendor"], r["nos"])),
                "config_targets": len(targets), "registry_vendors": len(registry),
                "registry_rows": sum(levels.values()), "dialect_levels": dict(sorted(levels.items()))},
        "backend_tests": {"functions": tests},
    }


TEST_RE = re.compile(r"^\s*(?:async\s+)?def test_", re.M)
PACK_RE = re.compile(r"^network/devices/packs/[^/]+/(devices|modules)/[^/]+\.json$")


def _git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], input=data, capture_output=True, check=True).stdout


def _batch(specs: list[str]) -> list[bytes]:
    """Contents of `git cat-file --batch` specs (an oid, or `<sha>:<path>` exactly like `git show <sha>:<path>`)."""
    raw = _git("cat-file", "--batch", data=("\n".join(specs) + "\n").encode())
    out, pos = [], 0
    for _ in specs:
        eol = raw.index(b"\n", pos)
        head = raw[pos:eol].split()
        if head[-1] == b"missing":
            raise KeyError(raw[pos:eol].decode())
        size = int(head[2])
        out.append(raw[eol + 1:eol + 1 + size])
        pos = eol + 1 + size + 1
    return out


def _count(path: str, body: bytes) -> tuple[int, int]:
    """(vendor items, test functions) in one pack JSON / test .py blob."""
    if path.endswith(".json"):
        try:
            doc = json.loads(body)
            return len([i for i in doc.get("devices", doc.get("modules", [])) if inv.norm(i["vendor"]) not in inv.NON_VENDORS]), 0
        except (ValueError, KeyError, TypeError, AttributeError):
            return 0, 0
    return 0, len(TEST_RE.findall(body.decode("utf-8", "replace")))


def _tree(sha: str) -> tuple[int, dict[str, str]]:
    """(GLB file count, {path: blob oid}) of the tracked pack JSONs and backend tests at `sha`."""
    glb, files = 0, {}
    tree = _git("ls-tree", "-r", "-z", sha, "--", "network/devices/packs", "frontend/public/3d", "backend/tests")
    for ent in filter(None, tree.decode().split("\0")):
        meta, path = ent.split("\t", 1)
        if path.startswith("frontend/public/3d/") and path.endswith(".glb"):
            glb += 1
        elif PACK_RE.match(path) or (path.startswith("backend/tests/") and path.endswith(".py")):
            files[path] = meta.split()[2]
    return glb, files


def _totals(files: dict[str, tuple[int, int]]) -> tuple[int, int, int]:
    kind = lambda p: p.split("/")[4] if p.startswith("network/") else ""  # noqa: E731
    return (sum(c[0] for p, c in files.items() if kind(p) == "devices"), sum(c[0] for p, c in files.items() if kind(p) == "modules"),
            sum(c[1] for p, c in files.items() if p.endswith(".py")))


def history() -> dict:
    """Real samples: per ISO week the LAST first-parent commit of that week, at its own date (<= MAX_SAMPLES)."""
    try:
        log = _git("log", "--first-parent", "--format=%H %cs", "HEAD").decode().split("\n")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {"rows": []}
    commits = [tuple(x.split()) for x in reversed([x for x in log if x])]  # oldest first
    weeks: dict[tuple[int, int], tuple[str, str]] = {}
    for sha, day in commits:
        weeks[date.fromisoformat(day).isocalendar()[:2]] = (sha, day)  # later commit of the same week wins
    picks = list(weeks.values()) if len(weeks) >= 8 else commits[-MAX_SAMPLES:]
    if len(picks) > MAX_SAMPLES:
        picks = [picks[i] for i in sorted({round(i * (len(picks) - 1) / (MAX_SAMPLES - 1)) for i in range(MAX_SAMPLES)})]
    rows, cache = [], {}
    for sha, day in picks:
        glb, files = _tree(sha)
        todo = [o for o in dict.fromkeys(files.values()) if o not in cache]
        by_oid = {o: p for p, o in files.items()}
        for o, body in zip(todo, _batch(todo)):
            cache[o] = _count(by_oid[o], body)
        dev, mod, tst = _totals({p: cache[o] for p, o in files.items()})
        rows.append({"date": day, "sha": sha[:12], "devices": dev, "modules": mod, "glb_files": glb, "tests": tst})
    return {"rows": rows}


def columns(h: dict) -> dict:
    return {k: [r[k] for r in h["rows"]] for k in ("date", "sha", "devices", "modules", "glb_files", "tests")} | {"dates": [r["date"] for r in h["rows"]]}


def verify_history(h: dict) -> list[str]:
    """Recompute every plotted value from `git show <sha>:<path>` and check dates; returns problems (and prints the table)."""
    rows, problems = h["rows"], []
    print("date        sha           devices modules glb_files tests")
    for r in rows:
        print(f"{r['date']}  {r['sha']}  {r['devices']:>7} {r['modules']:>7} {r['glb_files']:>9} {r['tests']:>5}")
    if any(a["date"] > b["date"] for a, b in zip(rows, rows[1:])):
        problems.append("history dates are not non-decreasing")
    skipped = 0
    for r in rows:
        try:
            full = _git("rev-parse", "--verify", "-q", r["sha"] + "^{commit}").decode().strip()
        except (subprocess.CalledProcessError, FileNotFoundError):
            skipped += 1  # commit not in this clone (shallow, or rewritten by a rebase merge)
            continue
        if _git("show", "-s", "--format=%cs", full).decode().strip() != r["date"]:
            problems.append(f"{r['sha']}: commit date differs from {r['date']}")
        glb, files = _tree(full)
        bodies = _batch([f"{full}:{p}" for p in files])
        got = _totals({p: _count(p, b) for p, b in zip(files, bodies)})
        if got != (r["devices"], r["modules"], r["tests"]) or glb != r["glb_files"]:
            problems.append(f"{r['sha']} {r['date']}: git says devices/modules/tests/glb = {got}/{glb}, table says "
                            f"{r['devices']}/{r['modules']}/{r['tests']}/{r['glb_files']}")
    if skipped:
        print(f"note: {skipped} sampled commit(s) not present in this clone; their rows were not re-verified")
    return problems


# ---------------------------------------------------------------- hand-drawn primitives
W = 720
GLYPHS = json.loads((ROOT / "scripts" / "fonts" / "patrickhand-glyphs.json").read_text(encoding="utf-8"))  # OFL-1.1 outlines
UPM = GLYPHS["upm"]
SIZES = {"t": 22, "l": 16, "s": 13, "big": 34}
# Text is drawn as glyph outlines (<use> of paths), not <text>: no viewer needs the font, a font loader, or a fallback.
CSS = """<style>
:root{--ink:#1d1d1d;--mut:#55575c;--a:#e0452f}
@media (prefers-color-scheme:dark){:root{--ink:#f4f4f2;--mut:#b6bac2;--a:#ff6b5b}}
</style>"""


class Sketch:
    """Seeded pen: every stroke is drawn twice with a little wobble, like rough.js."""

    def __init__(self, seed: str):
        self.r = random.Random(seed)

    def j(self, a: float) -> float:
        return self.r.uniform(-a, a)

    @staticmethod
    def n(v: float) -> str:
        return f"{v:.1f}"

    def d_line(self, x1, y1, x2, y2, amp: float | None = None) -> str:
        length = math.hypot(x2 - x1, y2 - y1)
        a = amp if amp is not None else min(1.9, 0.6 + length / 140)
        n, parts = self.n, []
        for _ in range(2):
            p = [(x1 + self.j(a), y1 + self.j(a)), (x1 + (x2 - x1) * .33 + self.j(a * 1.5), y1 + (y2 - y1) * .33 + self.j(a * 1.5)),
                 (x1 + (x2 - x1) * .66 + self.j(a * 1.5), y1 + (y2 - y1) * .66 + self.j(a * 1.5)), (x2 + self.j(a), y2 + self.j(a))]
            parts.append(f"M{n(p[0][0])} {n(p[0][1])}C{n(p[1][0])} {n(p[1][1])} {n(p[2][0])} {n(p[2][1])} {n(p[3][0])} {n(p[3][1])}")
        return "".join(parts)

    def d_monotone(self, pts, amp=1.1) -> str:
        """Monotone cubic (Fritsch-Carlson: no overshoot) sampled every ~9px, then hand-wobbled; drawn twice."""
        h = [pts[i + 1][0] - pts[i][0] for i in range(len(pts) - 1)]
        d = [(pts[i + 1][1] - pts[i][1]) / h[i] for i in range(len(h))]
        m = [d[0]] + [0 if d[i - 1] * d[i] <= 0 else (d[i - 1] + d[i]) / 2 for i in range(1, len(d))] + [d[-1]]
        for i, di in enumerate(d):
            if di == 0:
                m[i] = m[i + 1] = 0
            else:
                a, b = m[i] / di, m[i + 1] / di
                if a * a + b * b > 9:
                    t = 3 / math.hypot(a, b)
                    m[i], m[i + 1] = t * a * di, t * b * di
        base = [pts[0]]
        for i, hi in enumerate(h):
            k = max(2, math.ceil(hi / 9))
            for j in range(1, k + 1):
                t = j / k
                y = ((2 * t ** 3 - 3 * t ** 2 + 1) * pts[i][1] + (t ** 3 - 2 * t ** 2 + t) * hi * m[i]
                     + (-2 * t ** 3 + 3 * t ** 2) * pts[i + 1][1] + (t ** 3 - t ** 2) * hi * m[i + 1])
                base.append((pts[i][0] + hi * t, y))
        n, out = self.n, []
        for _ in range(2):
            q = [(x + self.j(amp * .6), y + self.j(amp)) for x, y in base]
            path = f"M{n(q[0][0])} {n(q[0][1])}"
            for i in range(1, len(q) - 1):
                path += f"Q{n(q[i][0])} {n(q[i][1])} {n((q[i][0] + q[i + 1][0]) / 2)} {n((q[i][1] + q[i + 1][1]) / 2)}"
            out.append(path + f"L{n(q[-1][0])} {n(q[-1][1])}")
        return "".join(out)

    def d_rrect(self, x, y, w, h, rad=8, amp=1.2) -> str:
        n, parts = self.n, []
        for _ in range(2):
            def q(px, py):
                return px + self.j(amp), py + self.j(amp)
            pts = [q(x + rad, y), q(x + w - rad, y), q(x + w, y), q(x + w, y + rad), q(x + w, y + h - rad), q(x + w, y + h),
                   q(x + w - rad, y + h), q(x + rad, y + h), q(x, y + h), q(x, y + h - rad), q(x, y + rad), q(x, y), q(x + rad + 3, y)]
            s = f"M{n(pts[0][0])} {n(pts[0][1])}L{n(pts[1][0])} {n(pts[1][1])}Q{n(pts[2][0])} {n(pts[2][1])} {n(pts[3][0])} {n(pts[3][1])}"
            s += f"L{n(pts[4][0])} {n(pts[4][1])}Q{n(pts[5][0])} {n(pts[5][1])} {n(pts[6][0])} {n(pts[6][1])}L{n(pts[7][0])} {n(pts[7][1])}"
            s += f"Q{n(pts[8][0])} {n(pts[8][1])} {n(pts[9][0])} {n(pts[9][1])}L{n(pts[10][0])} {n(pts[10][1])}"
            s += f"Q{n(pts[11][0])} {n(pts[11][1])} {n(pts[12][0])} {n(pts[12][1])}"
            parts.append(s)
        return "".join(parts)

    def d_ring(self, cx, cy, r, a0, a1, amp=.8) -> str:
        k = max(6, round(56 * (a1 - a0) / (2 * math.pi)))
        pts = [(cx + (r + self.j(amp)) * math.cos(a0 + (a1 - a0) * i / k), cy + (r + self.j(amp)) * math.sin(a0 + (a1 - a0) * i / k)) for i in range(k + 1)]
        return "M" + "L".join(f"{self.n(x)} {self.n(y)}" for x, y in pts)

    def stroke(self, d: str, color="var(--ink)", w=2.4, extra="") -> str:
        return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"{extra}/>'

    def line(self, x1, y1, x2, y2, color="var(--ink)", w=2.4, amp=None) -> str:
        return self.stroke(self.d_line(x1, y1, x2, y2, amp), color, w)

    def curve(self, pts, color="var(--a)", w=3.6, amp=1.1) -> str:
        return self.stroke(self.d_monotone(pts, amp), color, w)

    def box(self, x, y, w, h, color="var(--ink)", sw=2.2, rad=8) -> str:
        return self.stroke(self.d_rrect(x, y, w, h, min(rad, h / 2), 1.1), color, sw)

    def blob(self, x, y, w, h, color="var(--a)", opacity=.8) -> str:
        a, n = 1.3, self.n
        c = [(x + self.j(a), y + self.j(a)), (x + w + self.j(a), y + self.j(a)), (x + w + self.j(a), y + h + self.j(a)), (x + self.j(a), y + h + self.j(a))]
        return f'<path d="M{n(c[0][0])} {n(c[0][1])}L{n(c[1][0])} {n(c[1][1])}L{n(c[2][0])} {n(c[2][1])}L{n(c[3][0])} {n(c[3][1])}Z" fill="{color}" fill-opacity="{opacity}"/>'

    def axes(self, x0, y0, x1, y1) -> str:
        return self.line(x0, y0 - 8, x0, y1, "var(--ink)", 2.6) + self.line(x0, y1, x1, y1, "var(--ink)", 2.6)


MONTHS = (("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"),
          ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"))
PACK_LABELS = {"cell-site": ("cell-site", "situs seluler"), "firewalls": ("firewalls", "firewall"), "modules": ("modules", "modul"),
               "olt": ("OLT", "OLT"), "onu": ("ONU", "ONU"), "optical-transport": ("optical transport", "transport optik"),
               "passive": ("passive", "pasif"), "power": ("power", "daya"), "routers": ("routers", "router"),
               "servers": ("servers", "server"), "switches": ("switches", "switch"), "wireless-ap": ("wireless AP", "AP nirkabel")}


def day_label(iso: str, lang: int) -> str:
    """'2026-10-30' -> 'Oct 30' (en) / '30 Okt' (id)."""
    m, d = MONTHS[lang][int(iso[5:7]) - 1], int(iso[8:])
    return f"{m} {d}" if lang == 0 else f"{d} {m}"


def txt(x, y, s, cls="l", anchor="start", extra="") -> str:
    """Hand-lettered text as glyph outlines: <use> of per-glyph paths (see GLYPHS)."""
    parts = cls.split()
    size = int(m[1]) if (m := re.search(r"font-size:(\d+)px", extra)) else SIZES.get(parts[0], 16)
    fill = m[1] if (m := re.search(r"fill:([^;\"]+)", extra)) else ("var(--mut)" if parts[0] == "s" or "m" in parts[1:] else "var(--ink)")
    chars = [c if c in GLYPHS["glyphs"] else " " for c in str(s)]
    width = sum(GLYPHS["glyphs"][c]["w"] for c in chars) * size / UPM
    x0 = x - (width if anchor == "end" else width / 2 if anchor == "middle" else 0)
    uses, dx = [], 0
    for c in chars:
        if GLYPHS["glyphs"][c]["d"]:
            uses.append(f'<use xlink:href="#g{ord(c)}" x="{dx}"/>')
        dx += GLYPHS["glyphs"][c]["w"]
    return f'<g transform="translate({x0:.1f},{y}) scale({size / UPM:.4f},{-size / UPM:.4f})" fill="{fill}">{"".join(uses)}</g>'


def frame(lang: int, key_t: str, height: int, body: str) -> str:
    """Transparent canvas: only a small centred hand-written title and the drawing."""
    label = T[key_t][lang]
    content = f'{txt(W // 2, 30, label, "t", "middle")}\n{body}'
    defs = "".join(f'<path id="g{i}" d="{GLYPHS["glyphs"][chr(int(i))]["d"]}"/>' for i in sorted(set(re.findall(r'xlink:href="#g(\d+)"', content)), key=int))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 {W} {height}" '
            f'width="{W}" height="{height}" role="img" aria-label="{escape(label)}">\n<title>{escape(label)}</title>\n{CSS}\n'
            f'<defs>{defs}</defs>\n{content}\n</svg>\n')


# ---------------------------------------------------------------- charts (one idea each, nothing else)
def chart_history(s: dict, lang: int) -> str:
    """One coral line (device records over time), labelled at its end, tiny legend box."""
    sk = Sketch(f"history-{lang}")
    h = s["_history"]
    dates, vals = h["dates"], h["devices"]
    if len(dates) < 2:
        return frame(lang, "hist_t", 120, txt(W // 2, 80, T["no_hist"][lang], "l", "middle"))
    H, x0, x1, y0, y1 = 380, 76, W - 64, 70, 380 - 56
    step, n = nice_ticks(max(vals))
    ymax = step * n
    ords = [date.fromisoformat(d).toordinal() for d in dates]
    X0 = ords[0]
    X = lambda o: x0 + (x1 - x0) * (o - X0) / max(1, ords[-1] - X0)  # noqa: E731
    Y = lambda v: y1 - (y1 - y0) * v / ymax  # noqa: E731
    pts = [(X(o), Y(v)) for o, v in zip(ords, vals)]
    body = [sk.axes(x0, y0, x1 + 12, y1), x_ticks(sk, dates, ords, X, y1, lang)]
    body += [sk.line(x0 - 7, Y(i * step), x0, Y(i * step), "var(--ink)", 2, .4) + txt(x0 - 12, round(Y(i * step)) + 5, i * step, "s", "end") for i in range(n + 1)]
    body += [sk.curve(pts, "var(--a)", 4),
             f'<circle cx="{sk.n(pts[-1][0])}" cy="{sk.n(pts[-1][1])}" r="5" fill="none" stroke="var(--a)" stroke-width="3"/>',
             txt(round(pts[-1][0]) - 12, round(pts[-1][1]) - 4, vals[-1], "l", "end", ' style="fill:var(--a)"'),
             sk.box(x0 + 20, y0 + 2, 190, 34, "var(--ink)", 2, 8), sk.line(x0 + 32, y0 + 19, x0 + 62, y0 + 19, "var(--a)", 3.6, 1),
             txt(x0 + 72, y0 + 24, T["devices"][lang], "s")]
    return frame(lang, "hist_t", H, "\n".join(body))


def chart_hero(s: dict, lang: int) -> str:
    """Four tiny axes-and-line panels with the current number under each; no boxes."""
    sk = Sketch(f"hero-{lang}")
    h = s["_history"]
    cols = [("devices", s["devices"], "devices"), ("modules", s["modules"], "modules"),
            ("glb_files", s["three_d"]["glb_files"], "glb"), ("tests", s["backend_tests"]["functions"], "tests")]
    ords = [date.fromisoformat(d).toordinal() for d in h["dates"]]
    body = []
    for i, (hk, val, key) in enumerate(cols):
        cx = 30 + 82 + i * 165
        x0, x1, y0, y1 = cx - 60, cx + 70, 56, 132
        body.append(sk.axes(x0, y0, x1, y1))
        if len(ords) > 1:
            step, n = nice_ticks(max(h[hk]), 3)
            X = lambda o: x0 + 4 + (x1 - x0 - 12) * (o - ords[0]) / max(1, ords[-1] - ords[0])  # noqa: E731
            Y = lambda v: y1 - (y1 - y0 - 8) * v / (step * n)  # noqa: E731
            body.append(x_ticks(sk, h["dates"], ords, X, y1, lang, "s", 4, 17).replace('class="s"', 'class="s" style="font-size:10px"'))
            body += [sk.line(x0 - 5, Y(k * step), x0, Y(k * step), "var(--ink)", 1.6, .3) + txt(x0 - 8, round(Y(k * step)) + 4, k * step, "s", "end", ' style="font-size:10px"') for k in range(n + 1)]
            body.append(sk.curve([(X(o), Y(v)) for o, v in zip(ords, h[hk])], "var(--a)", 3))
        body.append(txt(cx + 5, 184, val, "big", "middle", ' style="fill:var(--a)"') + txt(cx + 5, 206, T[key][lang], "s", "middle"))
    return frame(lang, "hero_t", 226, "\n".join(body))


def chart_categories(s: dict, lang: int) -> str:
    """Hand-coloured bars, one per category, value after each bar."""
    sk = Sketch(f"categories-{lang}")
    rows = sorted(((n, c["devices"]) for n, c in s["categories"].items() if c["devices"]), key=lambda kv: (-kv[1], kv[0]))
    x0, top = 190, 62
    step, n = nice_ticks(max(v for _, v in rows), 4)
    scale, yb = 330 / (step * n), top + len(rows) * 28
    body = [sk.axes(x0, top, x0 + 346, yb)]
    for i, (name, v) in enumerate(rows):
        y, bw = top + i * 28, max(8, round(scale * v))
        body += [txt(x0 - 12, y + 17, PACK_LABELS.get(name, (name, name))[lang], "l", "end"), sk.blob(x0 + 3, y + 3, bw, 18), sk.box(x0 + 3, y + 3, bw, 18, "var(--ink)", 1.6, 4),
                 txt(x0 + bw + 14, y + 18, v, "l")]
    body += [sk.line(x0 + scale * k * step, yb, x0 + scale * k * step, yb + 6, "var(--ink)", 2, .4) + txt(round(x0 + scale * k * step), yb + 24, k * step, "s", "middle") for k in range(n + 1)]
    return frame(lang, "cat_t", yb + 40, "\n".join(body))


def chart_3d(s: dict, lang: int) -> str:
    """A hand-drawn ring: share of device records that already have a 3D model."""
    sk = Sketch(f"3d-{lang}")
    d = s["three_d"]
    frac = d["devices_with_glb"] / s["devices"]
    cx, cy, r = W // 2, 168, 80
    body = [sk.stroke(sk.d_ring(cx, cy, r, -math.pi / 2, -math.pi / 2 + 2 * math.pi * frac, .7), "var(--a)", 24, ' stroke-opacity=".9"'),
            sk.stroke(sk.d_ring(cx, cy, r + 13, 0, 2 * math.pi), "var(--ink)", 2), sk.stroke(sk.d_ring(cx, cy, r - 13, 0, 2 * math.pi), "var(--ink)", 2),
            txt(cx, cy + 14, f"{round(100 * frac)}%", "big", "middle"),
            txt(cx, 290, T["d3_dev_line"][lang].format(h=d["devices_with_glb"], t=s["devices"]), "s", "middle")]
    return frame(lang, "d3_t", 308, "\n".join(body))


def chart_evidence(s: dict, lang: int) -> str:
    """A 10x10 waffle: filled squares = facts checked against a source (V), empty = UNVERIFIED."""
    sk = Sketch(f"evidence-{lang}")
    tot: Counter = Counter()
    for c in s["provenance"].values():
        tot.update(c)
    n, v = sum(tot.values()), tot.get("V", 0)
    filled, x0, y0 = round(100 * v / n), (W - 290) // 2, 56
    body = []
    for k in range(100):
        x, y = x0 + (k % 10) * 29, y0 + (k // 10) * 29
        q = [(x + sk.j(.9), y + sk.j(.9)), (x + 22 + sk.j(.9), y + sk.j(.9)), (x + 22 + sk.j(.9), y + 22 + sk.j(.9)), (x + sk.j(.9), y + 22 + sk.j(.9))]
        d = "M" + "L".join(f"{sk.n(px)} {sk.n(py)}" for px, py in q) + "Z"
        body.append(f'<path d="{d}" fill="var(--a)" fill-opacity=".85" stroke="var(--ink)" stroke-width="1.4" stroke-linejoin="round"/>' if k < filled
                    else f'<path d="{d}" fill="none" stroke="var(--ink)" stroke-opacity=".6" stroke-width="1.6" stroke-linejoin="round"/>')
    ly = y0 + 10 * 29 + 18
    body += [sk.box(W // 2 - 230, ly, 460, 34, "var(--ink)", 2, 8), sk.blob(W // 2 - 214, ly + 10, 14, 14),
             txt(W // 2 - 192, ly + 23, f"{T['ev_v'][lang]} {v}", "s"), sk.box(W // 2 + 6, ly + 10, 14, 14, "var(--ink)", 1.6, 3),
             txt(W // 2 + 28, ly + 23, f"{T['ev_u'][lang]} {n - v}", "s")]
    return frame(lang, "ev_t", ly + 56, "\n".join(body))


def chart_nos(s: dict, lang: int) -> str:
    """Lollipops: how deep each vendor NOS console goes, from borrowed (fallback) to its own tables (deep)."""
    sk = Sketch(f"nos-{lang}")
    rows = s["nos"]["rows"]
    order = ["fallback", "shape", "prompt", "deep"]
    X = lambda lv: 290 + order.index(lv) * 120  # noqa: E731
    body = [sk.line(220, 70, X("deep") + 16, 70, "var(--ink)", 2.2)]
    body += [txt(X(lv), 56, T["lvl_" + lv][lang], "s", "middle") + sk.line(X(lv), 64, X(lv), 76, "var(--ink)", 2, .4) for lv in order]
    for i, r in enumerate(rows):
        y = 92 + i * 28
        body += [txt(30, y + 5, f"{r['vendor']} / {r['nos']}", "l"), sk.line(220, y, X(r["level"]), y, "var(--ink)", 2, .8),
                 f'<circle cx="{X(r["level"])}" cy="{y}" r="8" fill="var(--a)" fill-opacity=".9" stroke="var(--ink)" stroke-width="2"/>']
    return frame(lang, "nos_t", 92 + len(rows) * 28 + 6, "\n".join(body))


def nice_ticks(top: float, maxn: int = 5) -> tuple[int, int]:
    """(step, n): the roundest 1/2/5 x 10^k step that covers `top` in at most `maxn` intervals."""
    step = next(m * 10 ** e for e in range(9) for m in (1, 2, 5) if math.ceil(top / (m * 10 ** e)) <= maxn)
    return step, max(1, math.ceil(top / step))


def month_starts(dates: list[str]) -> list[tuple[int, int]]:
    """[(ordinal, month 1-12)] for every first-of-month inside the date range."""
    first, last = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
    y, m, out = first.year, first.month, []
    while True:
        d = date(y, m, 1)
        if d > last:
            return out
        if d >= first:
            out.append((d.toordinal(), m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


def x_ticks(sk: Sketch, dates, ords, X, y1, lang, cls="s", tick=6, label_dy=24) -> str:
    return "".join(sk.line(X(o), y1, X(o), y1 + tick, "var(--ink)", 2, .4) + txt(round(X(o)), y1 + label_dy, MONTHS[lang][m - 1], cls, "middle")
                   for o, m in month_starts(dates))


CHARTS = {"hero": chart_hero, "history": chart_history, "categories": chart_categories, "3d": chart_3d,
          "evidence": chart_evidence, "nos": chart_nos}


# ---------------------------------------------------------------- README line + driver
def stats_line(s: dict, lang: int) -> str:
    t = s["three_d"]
    parts = [f"v{s['version']}", f"{s['vendors']} {T['vendors'][lang]}", f"{s['devices']} {T['devices'][lang]}",
             f"{s['modules']} {T['modules'][lang]}",
             f"{t['devices_with_glb']}/{s['devices']} {T['d3_dev'][lang]}",
             f"{s['nos']['config_targets']} {T['targets'][lang]}", f"{s['backend_tests']['functions']} {T['tests'][lang]}"]
    return "<!-- stats:begin -->" + " | ".join(parts) + "<!-- stats:end -->"


def expected_files(hist: dict | None = None) -> dict[Path, str]:
    s = collect()
    hist = hist or history()
    s["_history"] = columns(hist)
    files = {OUT / "stats.json": json.dumps({k: v for k, v in s.items() if k != "_history"}, indent=2, sort_keys=True) + "\n",
             OUT / "history.json": json.dumps(hist, indent=1) + "\n"}
    for name, fn in CHARTS.items():
        for i, lang in enumerate(LANGS):
            files[OUT / f"{name}.{lang}.svg"] = fn(s, i)
    for fname, i in (("README.en.md", 0), ("README.md", 1)):
        path = ROOT / fname
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        new, n = re.subn(r"<!-- stats:begin -->.*?<!-- stats:end -->", lambda _: stats_line(s, i), text, flags=re.S)
        if n != 1:
            raise SystemExit(f"{fname}: need exactly one stats:begin/stats:end marker pair (found {n})")
        files[path] = new
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if committed charts/JSON/README line are stale")
    check = ap.parse_args().check
    committed = OUT / "history.json"
    saved = json.loads(committed.read_text(encoding="utf-8")) if committed.is_file() else None
    if saved is not None and "rows" not in saved:
        saved = None  # old column format: regenerate
    # --check redraws from the committed history.json (git history differs per checkout) but re-verifies every row against git;
    # a normal run re-reads git, keeping the saved file when this clone has too little history (shallow).
    fresh = None if check else history()
    hist = saved if (check or len(fresh["rows"]) < 2) and saved else fresh
    problems = verify_history(hist)
    files = expected_files(hist)
    stale = [p for p, text in files.items() if not p.is_file() or p.read_text(encoding="utf-8").replace("\r\n", "\n") != text]
    for msg in problems:
        print(f"HISTORY MISMATCH: {msg}")
    if check:
        for p in stale:
            print(f"STALE {p.relative_to(ROOT)}: run python scripts/gen_readme_stats.py")
        print("OK readme stats are current" if not (stale or problems) else f"{len(stale)} stale file(s), {len(problems)} history problem(s)")
        return 1 if stale or problems else 0
    if problems:
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    for p in stale:
        p.write_text(files[p], encoding="utf-8", newline="\n")
    print(f"wrote {len(stale)} file(s), {len(files) - len(stale)} already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
