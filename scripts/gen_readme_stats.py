#!/usr/bin/env python3
"""Generate the README progress charts from real repo data (stdlib only, deterministic).

Reads: device packs (network/devices/packs), bundles + nos_registry.json, config-gen/targets.yaml,
backend/tests, backend/app/core/config.py and the git history (weekly snapshots, first-parent).
Writes .github/readme/*.{en,id}.svg (hand-drawn, xkcd-ish: seeded wobble, double strokes, no external
fonts), stats.json, history.json, and refreshes the `<!-- stats:begin -->...<!-- stats:end -->`
line in README.md / README.en.md.

Usage: python scripts/gen_readme_stats.py [--check]   (--check exits 1 if anything is stale)

The history chart/JSON depend on the checkout's git history (shallow clones, merge refs), so --check only
requires them to exist; everything else is compared byte for byte. Re-run the script to refresh them.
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
GIT_DERIVED = {"history", "history-tests"}  # + history.json; skipped by --check content compare

T = {  # strings per language; numbers are never hard-coded here
    "hero_t": ("NetGeo in numbers", "NetGeo dalam angka"),
    "hero_s": ("Counted from the repo on every update, never typed by hand.",
               "Dihitung dari repo di setiap pembaruan, bukan diketik manual."),
    "version": ("version", "versi"), "vendors": ("vendors", "vendor"), "devices": ("device records", "data perangkat"),
    "modules": ("modules", "modul"), "targets": ("config targets", "target konfigurasi"),
    "tests": ("test functions", "fungsi uji"), "glb": ("3D model files", "berkas model 3D"),
    "cat_t": ("Device library by category", "Pustaka perangkat per kategori"),
    "cat_s": ("Bars = device records; the number at the right = plug-in modules.",
              "Batang = data perangkat; angka di kanan = modul."),
    "mod": ("modules", "modul"),
    "d3_t": ("3D model coverage", "Cakupan model 3D"),
    "d3_s": ("Honest meter: the rest still wear a placeholder.", "Meter jujur: sisanya masih pakai placeholder."),
    "d3_dev": ("devices with a model", "perangkat bermodel"), "d3_mod": ("modules with a model", "modul bermodel"),
    "d3_ph": ("asset entries still marked placeholder in bundles", "entri aset masih berstatus placeholder di bundle"),
    "ev_t": ("How well is each fact sourced?", "Seberapa kuat sumber tiap fakta?"),
    "ev_s": ("V = checked against a source; UNVERIFIED = still waiting for one.",
             "V = dicek ke sumber; UNVERIFIED = masih menunggu sumber."),
    "ev_all": ("all packs", "semua pack"),
    "nos_t": ("Console realism per NOS", "Kedalaman konsol per NOS"),
    "nos_s": ("deep = own command tables; fallback = borrows the base Cisco-like CLI.",
              "deep = tabel perintah sendiri; fallback = meminjam CLI dasar mirip Cisco."),
    "nos_rows": ("vendor NOS rows in the registry", "baris NOS vendor di registry"),
    "lvl_deep": ("deep", "deep"), "lvl_prompt": ("prompt", "prompt"), "lvl_shape": ("shape", "shape"),
    "lvl_fallback": ("fallback", "fallback"),
    "hist_t": ("Growing, week by week", "Tumbuh, pekan demi pekan"),
    "hist_s": ("Weekly snapshots read from git history.", "Cuplikan mingguan dari riwayat git."),
    "hist2_t": ("The test suite, week by week", "Suite uji, pekan demi pekan"),
    "hist2_s": ("Test functions under backend/tests.", "Fungsi uji di backend/tests."),
    "no_hist": ("not enough git history here", "riwayat git belum cukup"),
}
SERIES = {"devices": ("a", "devices"), "modules": ("b", "modules"), "glb_files": ("c", "glb"), "tests": ("a", "tests")}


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
        "nos": {"config_targets": len(targets), "registry_vendors": len(registry),
                "registry_rows": sum(levels.values()), "dialect_levels": dict(sorted(levels.items()))},
        "backend_tests": {"functions": tests},
    }


TEST_RE = re.compile(r"^\s*(?:async\s+)?def test_", re.M)
PACK_RE = re.compile(r"^network/devices/packs/[^/]+/(devices|modules)/[^/]+\.json$")


def _git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(ROOT), *args], input=data, capture_output=True, check=True).stdout


def _blob_counts(oids: list[str], paths: dict[str, str], cache: dict[str, tuple[int, int]]) -> None:
    """Fill cache[oid] = (items, tests) for blobs not seen yet, with one `git cat-file --batch`."""
    todo = [o for o in dict.fromkeys(oids) if o not in cache]
    if not todo:
        return
    raw = _git("cat-file", "--batch", data=("\n".join(todo) + "\n").encode())
    pos = 0
    for oid in todo:
        eol = raw.index(b"\n", pos)
        size = int(raw[pos:eol].split()[2])
        body = raw[eol + 1:eol + 1 + size]
        pos = eol + 1 + size + 1
        path = paths[oid]
        if path.endswith(".json"):
            try:
                doc = json.loads(body)
                items = [i for i in doc.get("devices", doc.get("modules", [])) if inv.norm(i["vendor"]) not in inv.NON_VENDORS]
            except (ValueError, KeyError, TypeError, AttributeError):
                items = []
            cache[oid] = (len(items), 0)
        else:
            cache[oid] = (0, len(TEST_RE.findall(body.decode("utf-8", "replace"))))


def history() -> dict:
    """Weekly first-parent snapshots (<= MAX_SAMPLES) of devices / modules / GLB files / test functions."""
    empty = {"dates": [], "devices": [], "modules": [], "glb_files": [], "tests": []}
    try:
        log = _git("log", "--first-parent", "--format=%H %cs", "HEAD").decode().split("\n")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return empty
    weeks: dict[tuple[int, int], tuple[str, str]] = {}
    for line in reversed([x for x in log if x]):  # oldest first, so the last commit of a week wins
        sha, day = line.split()
        weeks[date.fromisoformat(day).isocalendar()[:2]] = (sha, day)
    picks = list(weeks.values())
    if len(picks) > MAX_SAMPLES:
        idx = sorted({round(i * (len(picks) - 1) / (MAX_SAMPLES - 1)) for i in range(MAX_SAMPLES)})
        picks = [picks[i] for i in idx]
    out, cache = empty, {}
    for sha, day in picks:
        tree = _git("ls-tree", "-r", "-z", sha, "--", "network/devices/packs", "frontend/public/3d", "backend/tests")
        glb, paths, oids = 0, {}, []
        for ent in filter(None, tree.decode().split("\0")):
            meta, path = ent.split("\t", 1)
            oid = meta.split()[2]
            if path.startswith("frontend/public/3d/") and path.endswith(".glb"):
                glb += 1
            elif PACK_RE.match(path) or (path.startswith("backend/tests/") and path.endswith(".py")):
                paths[oid] = path
                oids.append(oid)
        _blob_counts(oids, paths, cache)
        dev = sum(cache[o][0] for o in oids if paths[o].startswith("network/") and paths[o].split("/")[4] == "devices")
        mod = sum(cache[o][0] for o in oids if paths[o].startswith("network/") and paths[o].split("/")[4] == "modules")
        tst = sum(cache[o][1] for o in oids if paths[o].endswith(".py"))
        for k, v in zip(("dates", "devices", "modules", "glb_files", "tests"), (day, dev, mod, glb, tst)):
            out[k].append(v)
    return out


# ---------------------------------------------------------------- hand-drawn primitives
W = 720
FONT = "xkcd Script, Humor Sans, Comic Neue, Comic Sans MS, cursive"
CSS = f"""<style>
:root{{--bg:#16191f;--ink:#f4f4f2;--mut:#b6bac2;--trk:#262b34;--a:#ff6b5b;--b:#ffb347;--c:#5fd3c5}}
@media (prefers-color-scheme:light){{:root{{--bg:#fffdf8;--ink:#1d1d1d;--mut:#55575c;--trk:#ece7dc;--a:#e0452f;--b:#c77700;--c:#12877a}}}}
text{{font-family:{FONT};fill:var(--ink)}}
.t{{font-size:24px;font-weight:700}}.s{{font-size:14px;fill:var(--mut)}}.l{{font-size:15px}}.v{{font-size:15px;font-weight:700}}
.big{{font-size:34px;font-weight:700}}.m{{fill:var(--mut)}}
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

    def stroke(self, d: str, color="var(--ink)", w=2.4, extra="") -> str:
        return f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"{extra}/>'

    def line(self, x1, y1, x2, y2, color="var(--ink)", w=2.4, amp=None) -> str:
        return self.stroke(self.d_line(x1, y1, x2, y2, amp), color, w)

    def box(self, x, y, w, h, color="var(--ink)", sw=2.2, rad=8) -> str:
        return self.stroke(self.d_rrect(x, y, w, h, min(rad, h / 2), 1.1), color, sw)

    def fill(self, x, y, w, h, color: str) -> str:
        """Solid jittered blob plus a hatch of short diagonal scribbles: the 'coloured in' look."""
        a, n = 1.4, self.n
        c = [(x + self.j(a), y + self.j(a)), (x + w + self.j(a), y + self.j(a)), (x + w + self.j(a), y + h + self.j(a)), (x + self.j(a), y + h + self.j(a))]
        blob = f'<path d="M{n(c[0][0])} {n(c[0][1])}L{n(c[1][0])} {n(c[1][1])}L{n(c[2][0])} {n(c[2][1])}L{n(c[3][0])} {n(c[3][1])}Z" fill="{color}" fill-opacity=".85"/>'
        hatch, xx = [], x + 5
        while xx < x + w - 2:
            hatch.append(self.d_line(xx, y + h - 2, min(xx + h * .6, x + w - 1), y + 2, 0.5))
            xx += 9
        return blob + (self.stroke("".join(hatch), "var(--bg)", 1.1, ' stroke-opacity=".45"') if hatch else "")

    def squiggle(self, x, y, w, color="var(--a)") -> str:
        n, pts, xx, up = self.n, [], x, True
        d = f"M{n(x)} {n(y)}"
        while xx < x + w:
            xx += 9
            d += f"Q{n(xx - 4.5 + self.j(.6))} {n(y + (-3.2 if up else 3.2) + self.j(.6))} {n(xx)} {n(y + self.j(.5))}"
            up = not up
        return self.stroke(d, color, 2.4)


def txt(x, y, s, cls="l", anchor="start", extra="") -> str:
    return f'<text x="{x}" y="{y}" class="{cls}" text-anchor="{anchor}"{extra}>{escape(str(s))}</text>'


def svg_open(height: int, label: str, width: int = W) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
            f'role="img" aria-label="{escape(label)}">\n<title>{escape(label)}</title>\n{CSS}\n')


def frame(sk: Sketch, lang: int, key_t: str, key_s: str, height: int, body: str) -> str:
    label = T[key_t][lang]
    return (svg_open(height, label)
            + f'<rect x="2" y="2" width="{W - 4}" height="{height - 4}" rx="18" fill="var(--bg)"/>\n'
            + sk.stroke(sk.d_rrect(3, 3, W - 6, height - 6, 16, 1.6), "var(--ink)", 2.2, ' stroke-opacity=".7"') + "\n"
            + txt(28, 44, label, "t") + "\n" + sk.squiggle(28, 56, min(300, 11 * len(label))) + "\n"
            + txt(28, 80, T[key_s][lang], "s") + "\n"
            + f"{body}\n</svg>\n")


def bar_rows(sk, rows, x0, top, bar_w, accent, row_h=30, label_x=28, val_fmt=str, extra=None) -> str:
    """rows: [(label, value, color)] -> labels, sketchy axis and coloured-in bars with the value after the bar."""
    peak = max((v for _, v, _ in rows), default=1) or 1
    out = [sk.line(x0, top - 6, x0, top + len(rows) * row_h, "var(--ink)", 2.4)]
    for i, (label, v, color) in enumerate(rows):
        y = top + i * row_h
        bw = max(8, round(bar_w * v / peak)) if v else 0
        out.append(txt(label_x, y + 17, label))
        if bw:
            out.append(sk.fill(x0 + 3, y + 2, bw, 20, f"var(--{color})"))
            out.append(sk.box(x0 + 3, y + 2, bw, 20, "var(--ink)", 1.6, 4))
        out.append(txt(x0 + 3 + bw + 10, y + 18, val_fmt(v), "v"))
        if extra:
            out.append(extra(i))
    return "\n".join(out)


# ---------------------------------------------------------------- charts
def chart_hero(s: dict, lang: int) -> str:
    sk = Sketch(f"hero-{lang}")
    tiles = [(f"v{s['version']}", "version"), (s["vendors"], "vendors"), (s["devices"], "devices"),
             (s["modules"], "modules"), (s["nos"]["config_targets"], "targets"), (s["backend_tests"]["functions"], "tests")]
    body = []
    for i, (val, key) in enumerate(tiles):
        x, y = 28 + (i % 3) * 223, 100 + (i // 3) * 104
        body.append(sk.fill(x + 2, y + 2, 205, 86, "var(--trk)").replace('fill-opacity=".85"', 'fill-opacity="1"'))
        body.append(sk.box(x, y, 209, 90, "var(--ink)", 2.2, 14))
        body.append(txt(x + 18, y + 48, val, "big", extra=f' style="fill:var(--{("a", "b", "c")[i % 3]})"'))
        body.append(txt(x + 18, y + 74, T[key][lang], "l m"))
    return frame(sk, lang, "hero_t", "hero_s", 320, "\n".join(body))


def chart_categories(s: dict, lang: int) -> str:
    sk = Sketch(f"categories-{lang}")
    cats = sorted(s["categories"].items(), key=lambda kv: (-kv[1]["devices"], kv[0]))
    mods = [c["modules"] for _, c in cats]
    extra = lambda i: txt(W - 28, 100 + i * 30 + 18, f"+ {mods[i]} {T['mod'][lang]}", "s", "end") if mods[i] else ""  # noqa: E731
    body = bar_rows(sk, [(n, c["devices"], "a") for n, c in cats], 190, 100, 300, "a", extra=extra)
    return frame(sk, lang, "cat_t", "cat_s", 118 + len(cats) * 30, body)


def chart_3d(s: dict, lang: int) -> str:
    sk = Sketch(f"3d-{lang}")
    d = s["three_d"]
    meters = [(T["d3_dev"][lang], d["devices_with_glb"], s["devices"], "a"), (T["d3_mod"][lang], d["modules_with_glb"], s["modules"], "c")]
    body = []
    for i, (label, have, total, color) in enumerate(meters):
        y = 112 + i * 70
        body.append(txt(28, y, label) + txt(W - 28, y, f"{have} / {total}  ({round(100 * have / total)}%)", "v", "end"))
        body.append(sk.fill(30, y + 12, round((W - 60) * have / total), 24, f"var(--{color})"))
        body.append(sk.box(28, y + 10, W - 56, 28, "var(--ink)", 2.2, 10))
    ph = d["bundle_asset_status"].get("placeholder", 0)
    body.append(txt(28, 262, f"{d['glb_files']} GLB files in the app  |  {ph} {T['d3_ph'][lang]}", "s"))
    return frame(sk, lang, "d3_t", "d3_s", 284, "\n".join(body))


def chart_evidence(s: dict, lang: int) -> str:
    sk = Sketch(f"evidence-{lang}")
    prov = dict(s["provenance"])
    tot: Counter = Counter()
    for c in prov.values():
        tot.update(c)
    rows = [(T["ev_all"][lang], tot)] + sorted(prov.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
    body = [sk.line(190, 94, 190, 100 + len(rows) * 30 + 14, "var(--ink)", 2.4)]
    for i, (name, c) in enumerate(rows):
        y = 100 + i * 30 + (14 if i else 0)
        n = sum(c.values()) or 1
        v = c.get("V", 0)
        body.append(txt(28, y + 17, name, "v" if i == 0 else "l"))
        body.append(sk.fill(193, y + 2, max(6, round(330 * v / n)), 20, "var(--c)"))
        body.append(sk.box(193, y + 2, 330, 20, "var(--ink)", 1.8, 5))
        body.append(txt(W - 28, y + 18, f"V {v} | UNVERIFIED {n - v}", "s", "end"))
    ly = 100 + len(rows) * 30 + 34
    body.append(sk.fill(28, ly, 16, 14, "var(--c)") + txt(52, ly + 13, "V", "s") + sk.box(86, ly, 16, 14, "var(--ink)", 1.6, 3) + txt(110, ly + 13, "UNVERIFIED", "s"))
    return frame(sk, lang, "ev_t", "ev_s", ly + 36, "\n".join(body))


def chart_nos(s: dict, lang: int) -> str:
    sk = Sketch(f"nos-{lang}")
    n = s["nos"]
    colors = {"deep": "c", "prompt": "b", "shape": "b", "fallback": "a"}
    rows = [(T["lvl_" + lv][lang], n["dialect_levels"].get(lv, 0), colors[lv]) for lv in ("deep", "prompt", "shape", "fallback")]
    body = bar_rows(sk, rows, 150, 100, 340, "a", row_h=36)
    body += "\n" + txt(28, 100 + 4 * 36 + 22, f"{n['registry_rows']} {T['nos_rows'][lang]}  |  {n['config_targets']} {T['targets'][lang]}", "s")
    return frame(sk, lang, "nos_t", "nos_s", 100 + 4 * 36 + 44, body)


def nice_max(v: float) -> int:
    mag = 10 ** math.floor(math.log10(max(v, 1)))
    return int(next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= v * 1.05))


def chart_history(h: dict, lang: int, name: str, keys: list[str], tkey: str, skey: str) -> str:
    sk = Sketch(f"{name}-{lang}")
    H, x0, x1, y0, y1 = 410, 84, W - 44, 112, 410 - 62
    dates = h["dates"]
    if len(dates) < 2:
        return frame(sk, lang, tkey, skey, 160, txt(28, 120, T["no_hist"][lang], "l"))
    ymax = nice_max(max(max(h[k]) for k in keys))
    ords = [date.fromisoformat(d).toordinal() for d in dates]
    span = max(1, ords[-1] - ords[0])
    X = lambda i: x0 + (x1 - x0) * (ords[i] - ords[0]) / span  # noqa: E731
    Y = lambda v: y1 - (y1 - y0) * v / ymax  # noqa: E731
    body = [sk.line(x0, y0 - 10, x0, y1, "var(--ink)", 2.6), sk.line(x0, y1, x1 + 8, y1, "var(--ink)", 2.6)]
    for t in range(0, 5):  # y ticks
        v = ymax * t / 4
        body.append(sk.line(x0 - 6, Y(v), x0, Y(v), "var(--ink)", 2, .5) + txt(x0 - 12, round(Y(v)) + 5, round(v), "s", "end"))
    for i in sorted({round(k * (len(dates) - 1) / 4) for k in range(5)}):  # x ticks
        body.append(sk.line(X(i), y1, X(i), y1 + 6, "var(--ink)", 2, .5) + txt(round(X(i)), y1 + 24, dates[i][5:], "s", "middle"))
    for k in keys:
        color = f"var(--{SERIES[k][0]})"
        pts = [(X(i), Y(v)) for i, v in enumerate(h[k])]
        body.append("".join(sk.line(*pts[i], *pts[i + 1], color, 3.6, 1.1) for i in range(len(pts) - 1)))
        body.append("".join(f'<circle cx="{sk.n(px)}" cy="{sk.n(py)}" r="3.6" fill="var(--bg)" stroke="{color}" stroke-width="2.2"/>' for px, py in pts[-1:]))
        body.append(txt(round(pts[-1][0]) - 8, round(pts[-1][1]) - 12, h[k][-1], "v", "end", f' style="fill:{color}"'))
    lh = 26 * len(keys) + 14  # legend box in the empty top-left of the plot
    body.append(f'<rect x="{x0 + 18}" y="{y0 - 4}" width="250" height="{lh}" rx="10" fill="var(--bg)"/>' + sk.box(x0 + 18, y0 - 4, 250, lh, "var(--ink)", 2, 8))
    for r, k in enumerate(keys):
        ly = y0 + 22 + r * 26 - 4
        body.append(sk.line(x0 + 32, ly - 5, x0 + 62, ly - 5, f"var(--{SERIES[k][0]})", 3.6, 1) + txt(x0 + 72, ly, T[SERIES[k][1]][lang], "l"))
    return frame(sk, lang, tkey, skey, H, "\n".join(body))


def chart_hist_main(s, lang): return chart_history(s["_history"], lang, "history", ["devices", "modules", "glb_files"], "hist_t", "hist_s")
def chart_hist_tests(s, lang): return chart_history(s["_history"], lang, "history-tests", ["tests"], "hist2_t", "hist2_s")


CHARTS = {"hero": chart_hero, "history": chart_hist_main, "history-tests": chart_hist_tests, "categories": chart_categories,
          "3d": chart_3d, "evidence": chart_evidence, "nos": chart_nos}


# ---------------------------------------------------------------- README line + driver
def stats_line(s: dict, lang: int) -> str:
    t = s["three_d"]
    parts = [f"v{s['version']}", f"{s['vendors']} {T['vendors'][lang]}", f"{s['devices']} {T['devices'][lang]}",
             f"{s['modules']} {T['modules'][lang]}",
             f"{t['devices_with_glb']}/{s['devices']} {T['d3_dev'][lang]}",
             f"{s['nos']['config_targets']} {T['targets'][lang]}", f"{s['backend_tests']['functions']} {T['tests'][lang]}"]
    return "<!-- stats:begin -->" + " | ".join(parts) + "<!-- stats:end -->"


def expected_files() -> dict[Path, str]:
    s = collect()
    s["_history"] = hist = history()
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


def is_git_derived(p: Path) -> bool:
    return p.name == "history.json" or p.name.split(".")[0] in GIT_DERIVED


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if committed charts/JSON/README line are stale")
    check = ap.parse_args().check
    files = expected_files()
    short_history = len(json.loads(files[OUT / "history.json"])["dates"]) < 2

    def differs(p: Path, text: str) -> bool:
        if not p.is_file():
            return True
        if is_git_derived(p):  # depends on the checkout's history; --check only needs it to exist
            return False if check or short_history else p.read_text(encoding="utf-8").replace("\r\n", "\n") != text
        return p.read_text(encoding="utf-8").replace("\r\n", "\n") != text

    stale = [p for p, text in files.items() if differs(p, text)]
    if check:
        for p in stale:
            print(f"STALE {p.relative_to(ROOT)}: run python scripts/gen_readme_stats.py")
        print("OK readme stats are current" if not stale else f"{len(stale)} stale file(s)")
        return 1 if stale else 0
    OUT.mkdir(parents=True, exist_ok=True)
    for p in stale:
        p.write_text(files[p], encoding="utf-8", newline="\n")
    print(f"wrote {len(stale)} file(s), {len(files) - len(stale)} already current")
    return 0


if __name__ == "__main__":
    sys.exit(main())
