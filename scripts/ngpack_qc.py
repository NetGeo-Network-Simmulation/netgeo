"""Release QC gate for vendor .ngpack bundles (decision 29, 8 Nov 2026): only "truly real" devices are published.

`check_device(ref, bundle)` returns the list of failed rules ([] = ships). A device ships only if ALL hold:
  fidelity verified; evidence table with V chassis dims == pack; evidence ports == pack ports (count/order) and every
  port type maps to a standard cage/jack; PSU/fan/slot/LED/button hooks in the GLB match the pack and the evidence
  (anything unpublished is explicitly noted there); referenced modules resolve; GLB valid with port hooks and no logo
  item after the public prune; no UNVERIFIED physical provenance (dims, ports, power, weight, PSU, fans).
The VB-A harness result is a per-vendor rule applied by build_all_bundles.py.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_vendor_pack as bvp  # noqa: E402
import glb_logo_prune as prune  # noqa: E402
from app.services.panel import BUTTONS  # noqa: E402

EVIDENCE = bvp.ROOT / "network/devices/evidence"
# Pack port `type` -> standard connector. Integrated wifi/LTE radios are virtual
# anchors rather than physical connectors, so they have no cage/jack requirement.
STANDARD_TYPES = {"eth", "sfp", "sfp+", "sfp28", "qsfp", "console", "usb", "c13", "c20", "lc", "voice", "gpon"}
STANDARD_CAGES = {"sfp+", "sfp28", "qsfp+", "qsfp28", "qsfp-dd", "osfp"}
VIRTUAL_RADIO_TYPES = {"wifi", "lte"}
PHYSICAL_KEY = re.compile(r"dimension|port_inventory|power|weight|psu|fan|form_factor", re.I)
ARRANGEMENT_KEY = re.compile(r"arrangement|position|offset|led|brand_art", re.I)  # layout art cues, not physical values


def ifnames(dev: dict) -> list[str]:
    out: list[str] = []
    for p in dev.get("ports", []):
        pattern, count = p["pattern"], p.get("count", 1)
        out += [pattern.format(n=i + 1) for i in range(count)] if "{n}" in pattern else [pattern] * count
    return out


def _section(text: str, title: str) -> str:
    m = re.search(rf"^## {re.escape(title)}.*?\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


def _rows(section: str) -> list[list[str]]:
    return [[c.strip() for c in line.strip().strip("|").split("|")] for line in section.splitlines()
            if line.startswith("|") and not re.match(r"^\|[\s:|-]+\|?$", line)][1:]


def _is_v(status: str) -> bool:
    return bool(re.match(r"V\b", status)) and "UNVERIFIED" not in status


def _check_evidence(dev: dict, text: str) -> list[str]:
    why = []
    phys = dev.get("physical", {})
    chassis = next((r for r in _rows(_section(text, "Chassis")) if r and r[0].startswith("W x D x H")), None)
    m = chassis and re.match(r"(\d+(?:\.\d+)?) x (\d+(?:\.\d+)?) x (\d+(?:\.\d+)?) mm", chassis[1])
    if not m or not _is_v(chassis[2]):
        why.append("evidence chassis dims missing or not V")
    elif [float(x) for x in m.groups()] != [phys.get("width_mm"), phys.get("depth_mm"), phys.get("height_mm")]:
        why.append("evidence chassis dims differ from pack")
    expected, covered = ifnames(dev), 0
    for r in _rows(_section(text, "Ports")):
        o = re.fullmatch(r"(\d+)(?:-(\d+))?", r[0]) if len(r) > 1 else None
        if not o:
            continue
        lo, hi = int(o[1]), int(o[2] or o[1])
        names = expected[lo - 1:hi]
        if lo != covered + 1 or not names or len(names) != hi - lo + 1 or not 0 <= r[1].find(names[0]) <= r[1].rfind(names[-1]) or names[-1] not in r[1]:
            why.append(f"evidence ports row {r[0]} does not match pack order")
            break
        covered = hi
    else:
        if covered != len(expected):
            why.append(f"evidence ports cover {covered} of {len(expected)} pack ports")
    return why


def _check_hooks(dev: dict, nodes: dict[str, dict], text: str, modules: set[str]) -> list[str]:
    why = []
    ports = sorted((e for n, e in nodes.items() if n.startswith("port_")), key=lambda e: e["ordinal"])
    if not ports:
        return ["GLB has no port hooks"]
    if [p["ifname"] for p in ports] != ifnames(dev):
        why.append("GLB port hooks differ from pack ports")
    hooks = _section(text, "Hooks") + _section(text, "PSU, fans and slots")
    unpublished = bool(re.search(r"not published|unpublished|no anchor|not hooked", hooks, re.I))
    slots = dev.get("slots") or []
    for kind in ("psu", "fan"):
        n = len([x for x in nodes if x.startswith(f"{kind}_bay_")])
        want = sum(s["slot_type"] == kind for s in slots)
        if n != want and not (n < want and unpublished):
            why.append(f"{kind} anchors {n} != pack slots {want} (not noted as unpublished)")
    other = {f"slot_{s['id']}" for s in slots if s["slot_type"] not in ("psu", "fan")}
    if {x for x in nodes if x.startswith("slot_")} != other:
        why.append("GLB slot anchors differ from pack slots")
    for s in slots:
        if s.get("default_module") and s["default_module"] not in modules:
            why.append(f"slot {s['id']} default module {s['default_module']} not in the bundle")
    for led in (dev.get("physical", {}).get("leds") or []):
        if f"led_sys_{re.sub(r'[^a-z0-9]+', '_', led.lower())}" not in nodes and led not in hooks:
            why.append(f"LED {led} neither hooked nor noted")
    for name, e in nodes.items():
        if name.startswith("btn_") and (e.get("action") not in BUTTONS or name not in hooks):
            why.append(f"button {name} not a panel action or not in the evidence hooks")
    return why


def _check_ports_standard(dev: dict) -> list[str]:
    return [f"port {p['pattern']}: type {p['type']} has no standard cage/jack" for p in dev.get("ports", [])
            if p["type"] not in VIRTUAL_RADIO_TYPES
            and (p["type"] not in STANDARD_TYPES or (p.get("cage") and p["cage"] not in STANDARD_CAGES))]


def _check_provenance(dev: dict) -> list[str]:
    return [f"UNVERIFIED physical field: {k}" for k, v in (dev.get("field_provenance") or {}).items()
            if v.get("status") == "UNVERIFIED" and PHYSICAL_KEY.search(k) and not ARRANGEMENT_KEY.search(k)]


def check_device(ref: str, bundle: dict) -> list[str]:
    pack, dev_id = ref.split(":", 1)
    dev = bvp._records(pack, "devices")[dev_id][2]
    if dev.get("fidelity") != "verified":
        return [f"fidelity is {dev.get('fidelity', 'preview')}, not verified"]
    why = _check_ports_standard(dev) + _check_provenance(dev)
    ev = EVIDENCE / f"{dev_id}.md"
    text = ev.read_text(encoding="utf-8") if ev.is_file() else ""
    if not text:
        return why + ["no evidence table"]
    why += _check_evidence(dev, text)
    try:
        glb, _ = bvp._glb(bundle["assets"]["devices"][ref]["glb"], "public", ref)
        doc, _ = prune.parse(glb)
    except Exception as exc:  # noqa: BLE001
        return why + [f"GLB invalid: {exc}"]
    if items := prune.logo_names(doc):
        why.append(f"logo items in GLB: {items}")
    nodes = {n["name"]: n.get("extras", {}) for n in doc.get("nodes", []) if "name" in n}
    modules = {m.split(":", 1)[1] for m in bundle["modules"]}
    return why + _check_hooks(dev, nodes, text, modules)


def filter_bundle(bundle: dict, shipped: list[str]) -> dict:
    """The bundle manifest reduced to the shipped devices (and only the modules those devices seat by default)."""
    keep = set(shipped)
    need = {s["default_module"] for r in shipped for s in bvp._records(r.split(":")[0], "devices")[r.split(":", 1)[1]][2].get("slots") or []
            if s.get("default_module")}
    mods = [m for m in bundle["modules"] if m.split(":", 1)[1] in need]
    families = [{**f, "devices": [d for d in f["devices"] if d in keep]} for f in bundle["families"]]
    rights = {**bundle["rights"], "trademark_pending_assets": [a for a in bundle["rights"]["trademark_pending_assets"] if a in keep]}
    return {**bundle, "devices": shipped, "modules": mods, "families": [f for f in families if f["devices"]], "rights": rights,
            "assets": {"devices": {r: a for r, a in bundle["assets"]["devices"].items() if r in keep},
                       "modules": {m: a for m, a in bundle["assets"]["modules"].items() if m in mods}},
            "asset_status": {k: v for k, v in bundle["asset_status"].items() if k in keep}}
