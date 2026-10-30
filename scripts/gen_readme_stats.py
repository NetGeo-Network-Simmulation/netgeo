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
    "hero_s": ("Counted from the repo on every update, never typed by hand.",
               "Dihitung dari repo di setiap pembaruan, bukan diketik manual."),
    "version": ("version", "versi"), "vendors": ("vendors", "vendor"), "devices": ("device records", "data perangkat"),
    "modules": ("modules", "modul"), "targets": ("config targets", "target konfigurasi"),
    "tests": ("test functions", "fungsi uji"), "glb": ("3D model files", "berkas model 3D"),
    "cat_t": ("Device library by category", "Pustaka perangkat per kategori"),
    "cat_s": ("Device records per category.", "Data perangkat per kategori."),
    "mod": ("modules", "modul"),
    "d3_t": ("3D model coverage", "Cakupan model 3D"),
    "d3_s": ("Honest ring: the rest still wear a placeholder.", "Cincin jujur: sisanya masih pakai placeholder."),
    "d3_dev": ("devices with a model", "perangkat bermodel"), "d3_mod": ("modules with a model", "modul bermodel"),
    "d3_ph": ("asset entries still marked placeholder in bundles", "entri aset masih berstatus placeholder di bundle"),
    "ev_t": ("How well is each fact sourced?", "Seberapa kuat sumber tiap fakta?"),
    "ev_s": ("V = checked against a source; empty = UNVERIFIED, still waiting for one.",
             "V = dicek ke sumber; kosong = UNVERIFIED, masih menunggu sumber."),
    "ev_all": ("all packs", "semua pack"),
    "nos_t": ("Console realism per NOS", "Kedalaman konsol per NOS"),
    "nos_s": ("Each dot is one vendor NOS: further right = its own command tables.",
              "Tiap titik satu NOS vendor: makin kanan = tabel perintah sendiri."),
    "nos_rows": ("vendor NOS rows in the registry", "baris NOS vendor di registry"),
    "lvl_deep": ("deep", "deep"), "lvl_prompt": ("prompt", "prompt"), "lvl_shape": ("shape", "shape"),
    "lvl_fallback": ("fallback", "fallback"),
    "hist_t": ("Device library, week by week", "Pustaka perangkat, pekan demi pekan"),
    "hist_s": ("Device records at the end of each week of git history.", "Data perangkat di akhir tiap pekan riwayat git."),
    "d3_dev_line": ("{h} of {t} devices have a 3D model", "{h} dari {t} perangkat punya model 3D"),
    "d3_mod_line": ("{h} of {t} modules too", "{h} dari {t} modul juga"),
    "d3_files_line": ("{f} GLB files; {p} bundle entries still placeholder", "{f} berkas GLB; {p} entri bundle masih placeholder"),
    "ev_big": ("of {n} device facts are sourced", "dari {n} fakta perangkat sudah bersumber"),
    "ev_cell": ("each square is about {k} facts", "tiap kotak sekitar {k} fakta"),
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


# ---------------------------------------------------------------- charts (one idea each)
def series_path(sk: Sketch, pts, color, w=3.6, amp=1.1) -> str:
    return "".join(sk.line(*pts[i], *pts[i + 1], color, w, amp) for i in range(len(pts) - 1))


def chart_hero(s: dict, lang: int) -> str:
    """Six stat cards; the four that have a git history carry a tiny sparkline."""
    sk = Sketch(f"hero-{lang}")
    h = s["_history"]
    cards = [(f"v{s['version']}", "version", None), (s["vendors"], "vendors", None),
             (s["devices"], "devices", "devices"), (s["modules"], "modules", "modules"),
             (s["three_d"]["glb_files"], "glb", "glb_files"), (s["backend_tests"]["functions"], "tests", "tests")]
    body = []
    for i, (val, key, hk) in enumerate(cards):
        x, y = 28 + (i % 3) * 223, 104 + (i // 3) * 122
        body.append(sk.box(x, y, 209, 106, "var(--ink)", 2.2, 14))
        body.append(txt(x + 18, y + 52, val, "big", extra=f' style="fill:var(--{("a", "b", "c")[i % 3]})"'))
        body.append(txt(x + 18, y + 84, T[key][lang], "l m"))
        if hk and len(h["dates"]) > 1:
            ords = [date.fromisoformat(d).toordinal() for d in h["dates"]]
            lo, hi, top = ords[0], ords[-1], max(h[hk]) or 1
            pts = [(x + 120 + 70 * (o - lo) / max(1, hi - lo), y + 56 - 34 * v / top) for o, v in zip(ords, h[hk])]
            body.append(series_path(sk, pts, f"var(--{('a', 'b', 'c')[i % 3]})", 2.4, .6))
    return frame(sk, lang, "hero_t", "hero_s", 350, "\n".join(body))


def chart_categories(s: dict, lang: int) -> str:
    sk = Sketch(f"categories-{lang}")
    cats = sorted(((n, c["devices"]) for n, c in s["categories"].items() if c["devices"]), key=lambda kv: (-kv[1], kv[0]))
    body = bar_rows(sk, [(n, v, "a") for n, v in cats], 190, 108, 330, "a", row_h=32)
    return frame(sk, lang, "cat_t", "cat_s", 130 + len(cats) * 32, body)


def ring_d(sk: Sketch, cx, cy, r, a0, a1, amp=.8) -> str:
    n = max(6, round(56 * (a1 - a0) / (2 * math.pi)))
    pts = [(cx + (r + sk.j(amp)) * math.cos(a0 + (a1 - a0) * k / n), cy + (r + sk.j(amp)) * math.sin(a0 + (a1 - a0) * k / n)) for k in range(n + 1)]
    return "M" + "L".join(f"{sk.n(x)} {sk.n(y)}" for x, y in pts)


def chart_3d(s: dict, lang: int) -> str:
    """A hand-drawn donut: share of device records that already have a 3D model."""
    sk = Sketch(f"3d-{lang}")
    d = s["three_d"]
    frac = d["devices_with_glb"] / s["devices"]
    cx, cy, r, start = 150, 214, 80, -math.pi / 2
    body = [sk.stroke(ring_d(sk, cx, cy, r, 0, 2 * math.pi, .3), "var(--trk)", 26),
            sk.stroke(ring_d(sk, cx, cy, r, start, start + 2 * math.pi * frac, .6), "var(--a)", 26),
            sk.stroke(ring_d(sk, cx, cy, r + 13, 0, 2 * math.pi), "var(--ink)", 2), sk.stroke(ring_d(sk, cx, cy, r - 13, 0, 2 * math.pi), "var(--ink)", 2),
            txt(cx, cy + 14, f"{round(100 * frac)}%", "big", "middle", ' style="font-size:44px"'),
            txt(330, 190, T["d3_dev_line"][lang].format(h=d["devices_with_glb"], t=s["devices"]), "l"),
            txt(330, 222, T["d3_mod_line"][lang].format(h=d["modules_with_glb"], t=s["modules"]), "l m"),
            txt(330, 254, T["d3_files_line"][lang].format(f=d["glb_files"], p=d["bundle_asset_status"].get("placeholder", 0)), "s")]
    return frame(sk, lang, "d3_t", "d3_s", 340, "\n".join(body))


def chart_evidence(s: dict, lang: int) -> str:
    """A 10x10 waffle: each square is ~1% of all device facts; filled = checked against a source (V)."""
    sk = Sketch(f"evidence-{lang}")
    tot: Counter = Counter()
    for c in s["provenance"].values():
        tot.update(c)
    n, v = sum(tot.values()), tot.get("V", 0)
    filled = round(100 * v / n)
    body = []
    for k in range(100):
        x, y = 36 + (k % 10) * 29, 104 + (k // 10) * 29
        a = .9
        q = [(x + sk.j(a), y + sk.j(a)), (x + 22 + sk.j(a), y + sk.j(a)), (x + 22 + sk.j(a), y + 22 + sk.j(a)), (x + sk.j(a), y + 22 + sk.j(a))]
        d = "M" + "L".join(f"{sk.n(px)} {sk.n(py)}" for px, py in q) + "Z"
        body.append(f'<path d="{d}" fill="var(--c)" fill-opacity=".9" stroke="var(--ink)" stroke-width="1.4" stroke-linejoin="round"/>' if k < filled
                    else f'<path d="{d}" fill="none" stroke="var(--ink)" stroke-opacity=".55" stroke-width="1.6" stroke-linejoin="round"/>')
    body += [txt(356, 168, f"{round(100 * v / n)}%", "big", extra=' style="font-size:60px;fill:var(--c)"'),
             txt(356, 204, T["ev_big"][lang].format(n=n), "l"),
             txt(356, 232, T["ev_cell"][lang].format(k=max(1, round(n / 100))), "s"),
             sk.fill(356, 266, 16, 14, "var(--c)") + txt(380, 279, "V", "s"),
             sk.box(420, 266, 16, 14, "var(--ink)", 1.6, 3) + txt(444, 279, "UNVERIFIED", "s")]
    return frame(sk, lang, "ev_t", "ev_s", 410, "\n".join(body))


def chart_nos(s: dict, lang: int) -> str:
    """Lollipops: how deep each vendor NOS console goes, from borrowed (fallback) to its own tables (deep)."""
    sk = Sketch(f"nos-{lang}")
    rows = s["nos"]["rows"]
    order = ["fallback", "shape", "prompt", "deep"]
    colors = {"fallback": "a", "shape": "b", "prompt": "b", "deep": "c"}
    X = lambda lv: 250 + order.index(lv) * 130  # noqa: E731
    body = [txt(X(lv), 112, T["lvl_" + lv][lang], "s", "middle") for lv in order]
    for i, r in enumerate(rows):
        y = 142 + i * 30
        body.append(txt(28, y + 5, f"{r['vendor']} / {r['nos']}"))
        body.append(sk.line(190, y, X(r["level"]), y, "var(--ink)", 2, .8))
        body.append(f'<circle cx="{X(r["level"])}" cy="{y}" r="8" fill="var(--{colors[r["level"]]})" stroke="var(--ink)" stroke-width="2"/>')
    end = 142 + len(rows) * 30 + 6
    body.append(txt(28, end + 14, f"{s['nos']['registry_rows']} {T['nos_rows'][lang]}  |  {s['nos']['config_targets']} {T['targets'][lang]}", "s"))
    return frame(sk, lang, "nos_t", "nos_s", end + 38, "\n".join(body))


def nice_max(v: float) -> int:
    mag = 10 ** math.floor(math.log10(max(v, 1)))
    return int(next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= v * 1.05))


def chart_history(s: dict, lang: int) -> str:
    """One line, one number: device records over time, labelled at the end (no legend)."""
    sk = Sketch(f"history-{lang}")
    h = s["_history"]
    dates, vals = h["dates"], h["devices"]
    if len(dates) < 2:
        return frame(sk, lang, "hist_t", "hist_s", 160, txt(28, 120, T["no_hist"][lang], "l"))
    H, x0, x1, y0, y1 = 380, 76, W - 70, 122, 380 - 58
    ymax = nice_max(max(vals))
    ords = [date.fromisoformat(d).toordinal() for d in dates]
    X = lambda i: x0 + (x1 - x0) * (ords[i] - ords[0]) / max(1, ords[-1] - ords[0])  # noqa: E731
    Y = lambda v: y1 - (y1 - y0) * v / ymax  # noqa: E731
    pts = [(X(i), Y(v)) for i, v in enumerate(vals)]
    body = [sk.line(x0, y0 - 10, x0, y1, "var(--ink)", 2.6), sk.line(x0, y1, x1 + 14, y1, "var(--ink)", 2.6),
            txt(x0 - 12, y1 + 5, 0, "s", "end"), txt(x0 - 12, y0 + 5, ymax, "s", "end"),
            txt(x0, y1 + 28, dates[0][5:], "s", "middle"), txt(round(X(len(dates) - 1)), y1 + 28, dates[-1][5:], "s", "middle"),
            series_path(sk, pts, "var(--a)", 4, 1.2),
            f'<circle cx="{sk.n(pts[-1][0])}" cy="{sk.n(pts[-1][1])}" r="5" fill="var(--bg)" stroke="var(--a)" stroke-width="3"/>',
            txt(x0 + 16, y0 + 34, vals[-1], "big", extra=' style="font-size:60px;fill:var(--a)"'),
            txt(x0 + 16, y0 + 62, T["devices"][lang], "l m")]
    return frame(sk, lang, "hist_t", "hist_s", H, "\n".join(body))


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
    s["_history"] = hist = hist or history()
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
    # --check redraws from the committed history.json (git history differs per checkout); a normal run re-reads git,
    # keeping the saved file when this clone has too little history (shallow).
    fresh = None if check else history()
    hist = saved if (check or len(fresh["dates"]) < 2) and saved else fresh
    files = expected_files(hist)
    stale = [p for p, text in files.items() if not p.is_file() or p.read_text(encoding="utf-8").replace("\r\n", "\n") != text]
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
