#!/usr/bin/env python3
"""Generate THIRD_PARTY_NOTICES.md + sbom/netgeo.cdx.json and lint licences (stdlib only).

    python scripts/gen_third_party.py           # (re)write both files + licence cache
    python scripts/gen_third_party.py --check   # fail if committed files are stale (CI)

Inputs
  Python : backend/requirements.txt, packaging/requirements.txt (runtime: installed in the
           Docker image / bundled by PyInstaller), backend/requirements-{batfish,yang}.txt and
           pyinstaller (test/build only, not distributed).
  npm    : frontend/package-lock.json ("dev": true => not distributed). A missing licence field
           falls back to frontend/node_modules/<pkg>/package.json when installed.
Python licence data comes from the installed distribution metadata (importlib.metadata), walking
Requires-Dist for the transitive closure. That is environment-dependent, so write mode stores the
resolved closure in scripts/third_party_python.json and --check reads only that file: output is
deterministic and CI needs no pip install.

Licence lint: a distributed (runtime) component whose licence cannot be satisfied by a permissive
or file-level-copyleft (MPL/EPL/CDDL) alternative - i.e. GPL/AGPL/SSPL/LGPL, or unknown - fails
unless listed in scripts/license_allowlist.json with a reason. Exit codes: 0 ok, 1 stale, 2 lint.
This is an engineering check, not legal advice.
"""
from __future__ import annotations

import argparse
import importlib.metadata as md
import json
import re
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "scripts" / "third_party_python.json"
ALLOW = ROOT / "scripts" / "license_allowlist.json"
NOTICES = ROOT / "THIRD_PARTY_NOTICES.md"
SBOM = ROOT / "sbom" / "netgeo.cdx.json"
LOCK = ROOT / "frontend" / "package-lock.json"

# Repo-bundled assets that are neither pip nor npm packages (not shipped in the app: scope "dev").
ASSETS = [{"eco": "asset", "name": "Patrick Hand (subset, outlined into README chart SVGs)", "version": "2012",
           "scope": "dev", "license": "OFL-1.1", "url": "https://github.com/google/fonts/tree/main/ofl/patrickhand",
           "purl": "pkg:generic/patrick-hand@2012"}]

# (file, scope). Whole backend/requirements.txt is "runtime": the Docker image pip-installs it all.
PY_FILES = [
    ("backend/requirements.txt", "runtime"),
    ("packaging/requirements.txt", "runtime"),
    ("backend/requirements-batfish.txt", "dev"),
    ("backend/requirements-yang.txt", "dev"),
]
BUILD_ONLY = {"pyinstaller"}  # build tool; its bootloader exception covers the produced binaries

# Licence token -> family. Order matters (lgpl before gpl).
FAMILIES = [
    ("strong", r"agpl|affero|sspl|server side public|\bgpl|gnu general public|general public license"),
    ("lgpl", r"lgpl|lesser general"),
    ("weak", r"\bmpl|mozilla|\bepl|eclipse|cddl"),
    ("permissive", r"\bmit\b|bsd|isc|apache|psf|python software foundation|zlib|unlicense|cc0|0bsd|"
                   r"\bofl|open font|cc-by|blessing|hpnd|public domain"),
]
RANK = {"permissive": 0, "weak": 1, "lgpl": 2, "strong": 3, "unknown": 4}
SPDX = [  # (regex on lowercased raw, SPDX id)
    (r"^(mit|mit license|the mit license)$", "MIT"),
    (r"^(apache[- ]?2(\.0)?|apache software license|apache license,? version 2\.0|apache license 2\.0|apache license)$", "Apache-2.0"),
    (r"^(bsd[- ]3[- ]clause|bsd 3-clause license|3-clause bsd license)$", "BSD-3-Clause"),
    (r"^(bsd[- ]2[- ]clause|2-clause bsd license)$", "BSD-2-Clause"),
    (r"^isc( license.*)?$", "ISC"),
    (r"^(mozilla public license 2\.0.*|mpl[- ]2\.0)$", "MPL-2.0"),
    (r"^(python software foundation license|psf[- ]2\.0)$", "PSF-2.0"),
    (r"^(ofl[- ]1\.1|sil open font license 1\.1)$", "OFL-1.1"),
]
SPDX_OK = {"MIT", "Apache-2.0", "BSD-3-Clause", "BSD-2-Clause", "ISC", "MPL-2.0", "PSF-2.0", "OFL-1.1",
           "CC-BY-4.0", "LGPL-3.0-only", "GPL-2.0-only", "GPL-3.0", "GPL-3.0-only", "GPL-2.0-or-later",
           "0BSD", "Unlicense", "CC0-1.0", "BlueOak-1.0.0", "Python-2.0"}


def split_top(expr: str, op: str) -> list[str]:
    parts, depth, cur = [], 0, []
    for tok in re.split(r"(\(|\)|\s+)", expr):
        if tok == "(":
            depth += 1
        elif tok == ")":
            depth -= 1
        if depth == 0 and tok.upper() == op:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(tok)
    parts.append("".join(cur).strip())
    return [p for p in parts if p]


def wrapped(expr: str) -> bool:
    if not (expr.startswith("(") and expr.endswith(")")):
        return False
    depth = 0
    for i, ch in enumerate(expr):
        depth += (ch == "(") - (ch == ")")
        if depth == 0 and i < len(expr) - 1:
            return False
    return True


def family(expr: str) -> str:
    expr = expr.strip()
    while wrapped(expr):
        expr = expr[1:-1].strip()
    ors = split_top(expr, "OR")
    if len(ors) > 1:
        return min((family(p) for p in ors), key=RANK.get)
    ands = split_top(expr, "AND")
    if len(ands) > 1:
        return max((family(p) for p in ands), key=RANK.get)
    low = expr.lower()
    for fam, rx in FAMILIES:
        if re.search(rx, low):
            return fam
    return "unknown"


def norm_license(raw: str) -> str:
    raw = re.sub(r"\s+", " ", (raw or "").strip())
    if not raw or raw.upper() in ("UNKNOWN", "NONE"):
        return "UNKNOWN"
    for rx, sid in SPDX:
        if re.match(rx, raw.lower()):
            return sid
    return raw[:100]


def py_license(meta) -> str:
    expr = meta.get("License-Expression")
    if expr:
        return norm_license(expr)
    lic = (meta.get("License") or "").strip()
    if lic and "\n" not in lic and len(lic) <= 80 and lic.upper() != "UNKNOWN":
        return norm_license(lic)
    cls = [c.split("::")[-1].strip() for c in meta.get_all("Classifier", []) if c.startswith("License ::")]
    cls = [c for c in cls if c.lower() not in ("osi approved",)]
    if cls:
        return " OR ".join(sorted({norm_license(c) for c in cls}))
    return norm_license(lic.splitlines()[0] if lic else "")


def sniff_license_file(d) -> str:
    """Last resort for packages with empty metadata: classify the shipped licence text."""
    for f in d.files or []:
        if "licen" in f.name.lower() or "copying" in f.name.lower():
            t = re.sub(r"\s+", " ", d.locate_file(f).read_text(encoding="utf-8", errors="replace")).lower()
            if "permission is hereby granted, free of charge" in t:
                return "MIT"
            if "apache license" in t and "version 2.0" in t:
                return "Apache-2.0"
            if "redistribution and use in source and binary forms" in t:
                return "BSD-3-Clause" if "neither the name" in t else "BSD-2-Clause"
    return "UNKNOWN"


def py_url(meta, name: str) -> str:
    urls = {}
    for p in meta.get_all("Project-URL", []):
        k, _, v = p.partition(",")
        urls[k.strip().lower()] = v.strip()
    for k in ("homepage", "home", "source", "repository", "source code", "github"):
        if urls.get(k):
            return urls[k]
    return meta.get("Home-page") or f"https://pypi.org/project/{name}/"


def pkey(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def parse_pins() -> list[dict]:
    pins = {}
    for rel, scope in PY_FILES:
        for line in (ROOT / rel).read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            m = re.match(r"([A-Za-z0-9_.-]+)(?:\[([^\]]*)\])?==([^\s;]+)", line)
            if not m:
                continue
            name, extras, ver = m.group(1), m.group(2) or "", m.group(3)
            sc = "dev" if pkey(name) in BUILD_ONLY else scope
            k = pkey(name)
            if k in pins and pins[k]["scope"] == "runtime":
                sc = "runtime"
            pins[k] = {"name": name, "version": ver, "scope": sc,
                       "extras": [e.strip() for e in extras.split(",") if e.strip()]}
    return list(pins.values())


def walk_env(pins: list[dict]) -> dict:
    """Resolve the closure of the pinned roots from installed metadata."""
    found: dict[str, dict] = {}
    unresolved: set[str] = set()

    def visit(name: str, extras: list[str], scope: str) -> None:
        k = pkey(name)
        try:
            d = md.distribution(name)
        except md.PackageNotFoundError:
            unresolved.add(k)
            return
        e = found.setdefault(k, {"name": d.metadata["Name"], "version": d.version, "scope": scope,
                                 "license": py_license(d.metadata), "url": py_url(d.metadata, name)})
        if e["license"] == "UNKNOWN":
            e["license"] = sniff_license_file(d)
        seen_before = e.get("_seen", set())
        if scope == "runtime":
            e["scope"] = "runtime"
        key = (scope, tuple(extras))
        if key in seen_before:
            return
        e["_seen"] = seen_before | {key}
        for req in d.requires or []:
            body, _, marker = req.partition(";")
            m = re.match(r"\s*([A-Za-z0-9_.-]+)(?:\[([^\]]*)\])?", body)
            em = re.findall(r"extra\s*==\s*['\"]([^'\"]+)['\"]", marker)
            if em and not (set(em) & set(extras)):
                continue
            sub = [x.strip() for x in (m.group(2) or "").split(",") if x.strip()]
            visit(m.group(1), sub, scope)

    for p in pins:
        visit(p["name"], p["extras"], p["scope"])
    for e in found.values():
        e.pop("_seen", None)
    found["__unresolved__"] = sorted(unresolved - found.keys())
    return found


def python_components(write: bool) -> tuple[list[dict], list[str]]:
    pins = parse_pins()
    if write:
        fresh = walk_env(pins)
        missing = [p["name"] for p in pins if pkey(p["name"]) not in fresh]
        if missing:
            sys.exit(f"write mode needs every pinned package installed; missing: {', '.join(missing)}")
        CACHE.write_text(json.dumps(dict(sorted(fresh.items())), indent=2) + "\n", encoding="utf-8")
    cache = json.loads(CACHE.read_text(encoding="utf-8"))
    unresolved = cache.pop("__unresolved__", [])
    out = {k: dict(v) for k, v in cache.items()}
    for p in pins:
        k = pkey(p["name"])
        if k not in out:
            sys.exit(f"{p['name']} is pinned but missing from {CACHE.name}; run without --check in an "
                     f"environment with it installed")
        if write and out[k]["version"] != p["version"]:
            print(f"note: {p['name']} pinned {p['version']}, metadata read from installed {out[k]['version']}",
                  file=sys.stderr)
        out[k]["version"] = p["version"]
        if p["scope"] == "runtime":
            out[k]["scope"] = "runtime"
    # Cache scope can only grow stale towards "runtime"; pins decide the roots, the cache the rest.
    return [dict(v, eco="pypi", key=k) for k, v in sorted(out.items())], unresolved


def npm_components() -> list[dict]:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    out = []
    for path, p in lock["packages"].items():
        if not path:
            continue
        name = path.rsplit("node_modules/", 1)[1]
        lic = p.get("license")
        if not lic:
            pj = ROOT / "frontend" / path / "package.json"
            if pj.exists():
                lic = json.loads(pj.read_text(encoding="utf-8")).get("license")
        out.append({"eco": "npm", "name": name, "version": p["version"],
                    "scope": "dev" if p.get("dev") or p.get("devOptional") else "runtime",
                    "license": norm_license(lic if isinstance(lic, str) else ""),
                    "url": f"https://www.npmjs.com/package/{name}"})
    # the same package at two versions (nested node_modules) is two components; de-dup identical ones
    uniq = {(c["name"], c["version"]): c for c in out}
    return [uniq[k] for k in sorted(uniq)]


def lint(comps: list[dict]) -> tuple[list[dict], list[dict]]:
    allow = json.loads(ALLOW.read_text(encoding="utf-8"))["allow"] if ALLOW.exists() else []
    allowed = {(a["ecosystem"], pkey(a["name"])): a for a in allow}
    bad, excused = [], []
    for c in comps:
        c["family"] = family(c["license"]) if c["license"] != "UNKNOWN" else "unknown"
        if c["scope"] != "runtime" or c["family"] in ("permissive", "weak"):
            continue
        a = allowed.get((c["eco"], pkey(c["name"])))
        (excused if a else bad).append(dict(c, reason=a["reason"] if a else ""))
    return bad, excused


def app_version() -> str:
    m = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "backend/app/core/config.py").read_text("utf-8"), re.M)
    return m.group(1) if m else "0"


def purl(c: dict) -> str:
    if c["eco"] == "asset":
        return c["purl"]
    if c["eco"] == "npm":
        n = c["name"].replace("@", "%40", 1)
        return f"pkg:npm/{n}@{c['version']}"
    return f"pkg:pypi/{pkey(c['name'])}@{c['version']}"


def esc(s: str) -> str:
    return s.replace("|", "\\|")


def render_notices(comps, bad, excused, ver, unresolved) -> str:
    rt = [c for c in comps if c["scope"] == "runtime"]
    dv = [c for c in comps if c["scope"] != "runtime"]
    L = ["# Third-party notices", "",
         "<!-- GENERATED by scripts/gen_third_party.py - do not edit; `python scripts/gen_third_party.py` "
         "rewrites, `--check` fails when stale. -->", "",
         f"NetGeo {ver} is licensed under Apache-2.0 (see [LICENSE](LICENSE), [NOTICE](NOTICE)). It depends on "
         "the third-party packages below; each stays under its own licence and copyright. The "
         "machine-readable list is [sbom/netgeo.cdx.json](sbom/netgeo.cdx.json) (CycloneDX 1.5).", "",
         f"- Distributed (runtime) components: **{len(rt)}** "
         f"({sum(c['eco'] == 'pypi' for c in rt)} Python, {sum(c['eco'] == 'npm' for c in rt)} npm)",
         f"- Development/build/test only (not distributed): **{len(dv)}**", "",
         "Licence strings are read from each package's own metadata and are not independently verified. "
         "Python entries not pinned in a requirements file are transitive dependencies resolved from an "
         "installed environment at generation time.", "",
         "## Licence-lint findings", ""]
    if bad:
        L += ["**Failing** (distributed, copyleft or unknown licence, no allowlist entry):", ""]
        L += [f"- `{c['name']}` {c['version']} - {c['license']}" for c in bad]
        L.append("")
    if excused:
        L += ["Allowed by [scripts/license_allowlist.json](scripts/license_allowlist.json) "
              "(copyleft licence, reason recorded; each needs a maintainer decision before release):", ""]
        L += ["| Package | Version | Licence | Reason |", "|---|---|---|---|"]
        L += [f"| {c['name']} | {c['version']} | {esc(c['license'])} | {esc(c['reason'])} |" for c in excused]
        L.append("")
    if not bad and not excused:
        L += ["No distributed component carries a GPL/AGPL/LGPL/unknown licence.", ""]
    L += ["## Not covered by this list", "",
          "- Python transitive dependencies that were not installed on the machine that generated this "
          "list (platform-specific ones, for example `uvloop` on Linux) are missing"
          + (f": {', '.join(f'`{u}`' for u in unresolved)}" if unresolved else "")
          + ". Regenerate on Linux to include them.",
          "- The Qt libraries (including QtWebEngine/Chromium) shipped inside the PySide6 wheels carry their own "
          "additional licences that this list does not enumerate.",
          "- Container base images (Python, nginx, PostgreSQL, Redis), operating-system packages pulled in by "
          "the `.deb`/`.rpm` dependencies, and the FRR/BIRD/OVS images built from `packaging/nos/` are "
          "separate artifacts; see [LEGAL.md](LEGAL.md).",
          "- Project-authored assets (3D models under `frontend/public/3d/`, device packs) are Apache-2.0 "
          "unless a file states otherwise; vendor names and logos are trademarks of their owners.", ""]
    for title, group in (("Distributed (runtime) components", rt),
                         ("Development, build and test components (not distributed)", dv)):
        L += [f"## {title}", ""]
        for eco, label in (("pypi", "Python"), ("npm", "npm"), ("asset", "Bundled assets")):
            g = [c for c in group if c["eco"] == eco]
            if not g:
                continue
            L += [f"### {label} ({len(g)})", "", "| Name | Version | Licence | URL |", "|---|---|---|---|"]
            L += [f"| {esc(c['name'])} | {c['version']} | {esc(c['license'])} | {c['url']} |" for c in g]
            L.append("")
    return "\n".join(L).rstrip() + "\n"


def render_sbom(comps, ver) -> str:
    items = []
    for c in comps:
        lic = c["license"]
        if lic == "UNKNOWN":
            licenses = []
        elif re.fullmatch(r"[A-Za-z0-9.+\-() ]+", lic) and all(
                t in SPDX_OK or t in ("OR", "AND") for t in re.findall(r"[A-Za-z0-9.+\-]+", lic)):
            licenses = [{"expression": lic}] if re.search(r"\b(OR|AND)\b", lic) else [{"license": {"id": lic}}]
        else:
            licenses = [{"license": {"name": lic}}]
        items.append({"type": "data" if c["eco"] == "asset" else "library", "bom-ref": purl(c), "name": c["name"], "version": c["version"],
                      "scope": "required" if c["scope"] == "runtime" else "excluded",
                      "licenses": licenses, "purl": purl(c),
                      "externalReferences": [{"type": "website", "url": c["url"]}]})
    items.sort(key=lambda i: i["bom-ref"])
    serial = uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(items, sort_keys=True))
    doc = {"bomFormat": "CycloneDX", "specVersion": "1.5", "serialNumber": f"urn:uuid:{serial}", "version": 1,
           "metadata": {"tools": {"components": [{"type": "application", "name": "gen_third_party.py"}]},
                        "component": {"type": "application", "name": "netgeo", "version": ver,
                                      "licenses": [{"license": {"id": "Apache-2.0"}}]}},
           "components": items}
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def selftest() -> int:
    assert family("MIT") == "permissive" and family("(MIT OR Apache-2.0)") == "permissive"
    assert family("LGPL-3.0-only OR GPL-2.0-only OR MIT") == "permissive"
    assert family("LGPL-3.0-only OR GPL-3.0-only") == "lgpl"
    assert family("MIT AND GPL-2.0-or-later") == "strong" and family("AGPL-3.0-only") == "strong"
    assert family("MPL-2.0") == "weak" and family("Whatever Licence") == "unknown"
    assert norm_license("Apache License, Version 2.0") == "Apache-2.0" and norm_license("") == "UNKNOWN"
    print("selftest ok")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="fail if generated files are stale; write nothing")
    ap.add_argument("--selftest", action="store_true", help="run the licence-classifier assertions and exit")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    py, unresolved = python_components(write=not args.check)
    comps = py + npm_components() + [dict(a) for a in ASSETS]
    bad, excused = lint(comps)
    ver = app_version()
    outs = {NOTICES: render_notices(comps, bad, excused, ver, unresolved), SBOM: render_sbom(comps, ver)}
    rc = 0
    for path, text in outs.items():
        rel = path.relative_to(ROOT).as_posix()
        if args.check:
            have = path.read_bytes().replace(b"\r\n", b"\n").decode("utf-8") if path.exists() else None
            if have != text:
                print(f"STALE: {rel} (run python scripts/gen_third_party.py)")
                rc = 1
        else:
            path.parent.mkdir(exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {rel}")
    for c in bad:
        print(f"LICENCE LINT FAIL: {c['eco']}:{c['name']} {c['version']} [{c['license']}] is distributed")
    for c in excused:
        print(f"licence lint allowlisted: {c['eco']}:{c['name']} [{c['license']}] - {c['reason']}")
    print(f"{len(comps)} components ({sum(c['scope'] == 'runtime' for c in comps)} distributed)")
    return 2 if bad else rc


if __name__ == "__main__":
    sys.exit(main())
