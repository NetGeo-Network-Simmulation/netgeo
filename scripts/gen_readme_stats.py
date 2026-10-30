#!/usr/bin/env python3
"""Generate the README progress charts from real repo data (stdlib only, deterministic).

Reads: device packs (network/devices/packs), bundles + nos_registry.json, config-gen/targets.yaml,
backend/tests, backend/app/core/config.py.  Writes .github/readme/*.{en,id}.svg + stats.json and
refreshes the `<!-- stats:begin -->...<!-- stats:end -->` line in README.md / README.en.md.

Usage: python scripts/gen_readme_stats.py [--check]   (--check exits 1 if anything is stale)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import vendor_inventory as inv  # noqa: E402

OUT = ROOT / ".github" / "readme"
LANGS = ("en", "id")

T = {  # strings per language; numbers are never hard-coded here
    "hero_t": ("NetGeo by the numbers", "NetGeo dalam angka"),
    "hero_s": ("Counted from the repo on every update, never typed by hand.",
               "Dihitung dari repo di setiap pembaruan, bukan diketik manual."),
    "version": ("version", "versi"), "vendors": ("vendors", "vendor"), "devices": ("device records", "data perangkat"),
    "modules": ("modules", "modul"), "targets": ("config targets", "target konfigurasi"),
    "tests": ("test functions", "fungsi uji"), "glb": ("3D models shipped", "model 3D terkirim"),
    "cat_t": ("Device library by category", "Pustaka perangkat per kategori"),
    "cat_s": ("Bars = device records; the number after it = plug-in modules.",
              "Batang = data perangkat; angka di belakangnya = modul."),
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
    tests = sum(len(re.findall(r"^\s*(?:async\s+)?def test_", p.read_text(encoding="utf-8"), re.M))
                for p in sorted((ROOT / "backend" / "tests").rglob("*.py")))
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


# ---------------------------------------------------------------- svg
W = 720
CSS = """<style>
:root{--bg:#fffdf8;--fg:#1d2a35;--mut:#566774;--trk:#e6edf1;--a:#0e8f8a;--b:#d9801a;--c:#6b4fd0;--ln:#d5dee4}
@media (prefers-color-scheme:dark){:root{--bg:#14202a;--fg:#eaf1f6;--mut:#9fb2c0;--trk:#243746;--a:#3fd0c9;--b:#ffb454;--c:#a99bff;--ln:#2f4455}}
text{font-family:ui-rounded,'Segoe UI',system-ui,-apple-system,sans-serif;fill:var(--fg)}
.t{font-size:20px;font-weight:700}.s{font-size:13px;fill:var(--mut)}.l{font-size:13px}.v{font-size:13px;font-weight:700}
.big{font-size:30px;font-weight:800}.m{fill:var(--mut)}
</style>"""


def mascot(x: int, y: int) -> str:
    """A tiny smiling router with antennae; blinks nothing, costs nothing."""
    return (f'<g transform="translate({x},{y})" stroke="var(--fg)" stroke-width="2" stroke-linecap="round" fill="none">'
            '<path d="M12 14 L6 2 M48 14 L54 2"/><circle cx="6" cy="2" r="2.5" fill="var(--b)" stroke="none"/>'
            '<circle cx="54" cy="2" r="2.5" fill="var(--b)" stroke="none"/>'
            '<rect x="0" y="14" width="60" height="30" rx="9" fill="var(--a)"/>'
            '<circle cx="21" cy="26" r="3.5" fill="var(--bg)" stroke="none"/><circle cx="39" cy="26" r="3.5" fill="var(--bg)" stroke="none"/>'
            '<path d="M23 35 Q30 40 37 35" stroke="var(--bg)"/>'
            '<path d="M10 44 v5 M50 44 v5" /></g>')


def frame(lang: int, key_t: str, key_s: str, height: int, body: str, label: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" '
            f'role="img" aria-label="{escape(label)}">\n<title>{escape(label)}</title>\n{CSS}\n'
            f'<rect x="1" y="1" width="{W - 2}" height="{height - 2}" rx="18" fill="var(--bg)" stroke="var(--ln)" stroke-width="2"/>\n'
            f'<text x="28" y="40" class="t">{escape(T[key_t][lang])}</text>\n'
            f'<text x="28" y="62" class="s">{escape(T[key_s][lang])}</text>\n{mascot(W - 92, 16)}\n{body}\n</svg>\n')


def bar(x: int, y: int, w: int, h: int, frac: float, color: str, track: bool = True) -> str:
    out = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{h // 2}" fill="var(--trk)"/>' if track else ""
    fw = max(h, round(w * frac)) if frac > 0 else 0
    return out + (f'<rect x="{x}" y="{y}" width="{fw}" height="{h}" rx="{h // 2}" fill="var(--{color})"/>' if fw else "")


def chart_hero(s: dict, lang: int) -> str:
    tiles = [(f"v{s['version']}", "version"), (s["vendors"], "vendors"), (s["devices"], "devices"),
             (s["modules"], "modules"), (s["nos"]["config_targets"], "targets"), (s["backend_tests"]["functions"], "tests")]
    body = []
    for i, (val, key) in enumerate(tiles):
        x, y = 28 + (i % 3) * 223, 86 + (i // 3) * 96
        body.append(f'<rect x="{x}" y="{y}" width="209" height="82" rx="16" fill="var(--trk)"/>'
                    f'<text x="{x + 18}" y="{y + 44}" class="big" style="fill:var(--{"a" if i % 2 == 0 else "c"})">{escape(str(val))}</text>'
                    f'<text x="{x + 18}" y="{y + 66}" class="l m">{escape(T[key][lang])}</text>')
    return frame(lang, "hero_t", "hero_s", 292, "\n".join(body), T["hero_t"][lang])


def chart_categories(s: dict, lang: int) -> str:
    rows = sorted(s["categories"].items(), key=lambda kv: (-kv[1]["devices"], kv[0]))
    top = max(c["devices"] for _, c in rows) or 1
    body = []
    for i, (name, c) in enumerate(rows):
        y = 86 + i * 30
        bw = round(330 * c["devices"] / top)
        body.append(f'<text x="28" y="{y + 15}" class="l">{escape(name)}</text>'
                    f'{bar(170, y, 330, 20, c["devices"] / top, "a", track=False)}'
                    f'<text x="{170 + max(bw, 20) + 10}" y="{y + 15}" class="v">{c["devices"]}</text>'
                    + (f'<text x="{W - 28}" y="{y + 15}" class="s" text-anchor="end">+ {c["modules"]} {escape(T["mod"][lang])}</text>' if c["modules"] else ""))
    return frame(lang, "cat_t", "cat_s", 96 + len(rows) * 30, "\n".join(body), T["cat_t"][lang])


def chart_3d(s: dict, lang: int) -> str:
    d = s["three_d"]
    meters = [(T["d3_dev"][lang], d["devices_with_glb"], s["devices"], "a"),
              (T["d3_mod"][lang], d["modules_with_glb"], s["modules"], "c")]
    body = []
    for i, (label, have, total, color) in enumerate(meters):
        y = 92 + i * 62
        body.append(f'<text x="28" y="{y}" class="l">{escape(label)}</text>'
                    f'<text x="{W - 28}" y="{y}" class="v" text-anchor="end">{have} / {total}  ({round(100 * have / total)}%)</text>'
                    f'{bar(28, y + 12, W - 56, 18, have / total, color)}')
    ph = d["bundle_asset_status"].get("placeholder", 0)
    body.append(f'<text x="28" y="226" class="s">{d["glb_files"]} GLB files in the app  |  {ph} {escape(T["d3_ph"][lang])}</text>')
    return frame(lang, "d3_t", "d3_s", 246, "\n".join(body), T["d3_t"][lang])


def chart_evidence(s: dict, lang: int) -> str:
    prov = dict(s["provenance"])
    tot = Counter()
    for c in prov.values():
        tot.update(c)
    rows = [(T["ev_all"][lang], tot)] + sorted(prov.items(), key=lambda kv: (-sum(kv[1].values()), kv[0]))
    body = []
    for i, (name, c) in enumerate(rows):
        y = 90 + i * 30 + (14 if i else 0)
        n = sum(c.values()) or 1
        v = c.get("V", 0)
        body.append(f'<text x="28" y="{y + 15}" class="{"v" if i == 0 else "l"}">{escape(name)}</text>'
                    f'{bar(170, y, 380, 20, v / n, "a")}'
                    f'<text x="{W - 28}" y="{y + 15}" class="s" text-anchor="end">V {v} | UNVERIFIED {n - v}</text>')
    body.append(f'<rect x="28" y="{90 + len(rows) * 30 + 22}" width="14" height="14" rx="4" fill="var(--a)"/>'
                f'<text x="48" y="{90 + len(rows) * 30 + 34}" class="s">V (teal)</text>'
                f'<rect x="120" y="{90 + len(rows) * 30 + 22}" width="14" height="14" rx="4" fill="var(--trk)"/>'
                f'<text x="140" y="{90 + len(rows) * 30 + 34}" class="s">UNVERIFIED (grey)</text>')
    return frame(lang, "ev_t", "ev_s", 90 + len(rows) * 30 + 56, "\n".join(body), T["ev_t"][lang])


def chart_nos(s: dict, lang: int) -> str:
    n = s["nos"]
    order = ["deep", "prompt", "shape", "fallback"]
    top = max(n["dialect_levels"].values()) or 1
    body = []
    for i, lvl in enumerate(order):
        y = 90 + i * 36
        c = n["dialect_levels"].get(lvl, 0)
        body.append(f'<text x="28" y="{y + 15}" class="l">{escape(T["lvl_" + lvl][lang])}</text>'
                    f'{bar(130, y, 360, 22, c / top, "a" if lvl == "deep" else "b" if lvl == "fallback" else "c", track=False)}'
                    f'<text x="{130 + max(round(360 * c / top), 22) + 10}" y="{y + 16}" class="v">{c}</text>')
    body.append(f'<text x="28" y="{90 + 4 * 36 + 18}" class="s">{n["registry_rows"]} {escape(T["nos_rows"][lang])}  |  '
                f'{n["config_targets"]} {escape(T["targets"][lang])}</text>')
    return frame(lang, "nos_t", "nos_s", 90 + 4 * 36 + 40, "\n".join(body), T["nos_t"][lang])


CHARTS = {"hero": chart_hero, "categories": chart_categories, "3d": chart_3d, "evidence": chart_evidence, "nos": chart_nos}


# ---------------------------------------------------------------- README line
def stats_line(s: dict, lang: int) -> str:
    t = s["three_d"]
    parts = [f"v{s['version']}", f"{s['vendors']} {T['vendors'][lang]}", f"{s['devices']} {T['devices'][lang]}",
             f"{s['modules']} {T['modules'][lang]}",
             f"{t['devices_with_glb']}/{s['devices']} {T['d3_dev'][lang]}",
             f"{s['nos']['config_targets']} {T['targets'][lang]}", f"{s['backend_tests']['functions']} {T['tests'][lang]}"]
    return "<!-- stats:begin -->" + " | ".join(parts) + "<!-- stats:end -->"


def expected_files() -> dict[Path, str]:
    s = collect()
    files = {OUT / "stats.json": json.dumps(s, indent=2, sort_keys=True) + "\n"}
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
    files = expected_files()
    stale = [p for p, text in files.items()
             if not p.is_file() or p.read_text(encoding="utf-8").replace("\r\n", "\n") != text]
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
