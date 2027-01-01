"""Config generation service — the bridge to ``config-gen/``.

Turns a :class:`Node` (optionally carrying a ForgeOS *intent*) into a
vendor-specific device configuration. Two paths:

  1. **Direct vendor render** — pick the Jinja2 template for ``node.nos`` and
     render it against a normalized context built from the node + its intent.
  2. **ForgeOS compile** — when ``vendor`` differs from the node's native NOS,
     the same intent is compiled to *another* vendor's syntax. This is the
     "satu intent → banyak config vendor" promise of MASTER_SPEC §5.

Security: templates are rendered in a Jinja2 ``SandboxedEnvironment`` with
autoescape off (we emit CLI, not HTML) but attribute access locked down — see
security/hardening-guide.md §4 (SSTI mitigation).
"""
from __future__ import annotations

import difflib
import re
import sys
from datetime import datetime
from functools import cache, lru_cache
from ipaddress import ip_address, ip_interface, ip_network
from pathlib import Path

import yaml
from jinja2 import ChainableUndefined
from jinja2.sandbox import SandboxedEnvironment

from app.models import ConfigArtifact, ConfigFormat, Node
from app.services.ifnames import _LOOPBACK, native_name, pack_port_names
from app.utils.ids import new_id
from engine.emulation.kinds import SRL_DEFAULT_TYPE, srl_chassis
from engine.netstack.cli.runcfg import RunningConfig, Shape

# repo-root/config-gen/templates  (backend/app/services/ -> ../../../config-gen)
_CONFIGGEN_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3])) / "config-gen"
_TEMPLATE_DIR = _CONFIGGEN_DIR / "templates"

# node.nos / requested vendor -> template filename
_TEMPLATE_MAP: dict[str, str] = {
    "ios": "cisco_iosxe.j2",
    "iosxr": "cisco_iosxr.j2",
    "nxos": "cisco_nxos.j2",
    "junos": "junos.j2",
    "eos": "arista_eos.j2",
    "routeros": "mikrotik_routeros.j2",
    "vyos": "vyos.j2",
    "frr": "frr.j2",
    "bird": "bird.j2",
    "forgeos": "forgeos.j2",
    # Nokia SR OS — MD-CLI hierarchical flat-path syntax
    "sros": "nokia_sros.j2",
    # Nokia SR Linux — flat `set / ...` CLI
    "srl": "nokia_srlinux.j2",
    # Huawei VRP — VRP CLI syntax
    "vrp": "huawei_vrp.j2",
    # ZTE ZXROS — Cisco-like CLI, interface/IP/OSPF only (fidelity: shape)
    "zxr-os": "zte_zxros.j2",
}

# These are the formats accepted by each vendor's own configuration tools.
# SRL/SR OS templates currently render CLI, not JSON, so they use .conf.
_EXTENSIONS: dict[str, str] = {
    "routeros": ".rsc",
    "ios": ".cfg",
    "iosxr": ".cfg",
    "nxos": ".cfg",
    "junos": ".conf",
    "eos": ".cfg",
    "vyos": ".conf",
    "frr": ".conf",
    "vrp": ".cfg",
    "srl": ".conf",
    "sros": ".cfg",
    "bird": ".conf",
    "forgeos": ".cfg",
    "zxr-os": ".cfg",
}


class ConfigGenError(RuntimeError):
    """Raised when no template/strategy exists for a vendor."""


@lru_cache(maxsize=1)
def targets() -> dict[str, dict]:
    """``config-gen/targets.yaml``: per-nos vendor name, default version, comment leader."""
    return yaml.safe_load((_CONFIGGEN_DIR / "targets.yaml").read_text(encoding="utf-8"))["targets"]


# The version lands in a comment line and in ``frr version``: no whitespace or
# newlines, or a request could smuggle extra config lines.
_VERSION_RE = re.compile(r"[A-Za-z0-9._()-]{1,32}")


def _cidr_to_mask(cidr: str) -> str:
    """'10.0.0.1/24' or '24' -> dotted netmask '255.255.255.0'."""

    prefix = cidr.split("/")[1] if "/" in cidr else cidr
    bits = int(prefix)
    mask = (0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF
    return ".".join(str((mask >> (8 * i)) & 0xFF) for i in (3, 2, 1, 0))


def _cidr_to_wildcard(cidr: str) -> str:
    """'10.0.12.0/30' or '30' -> Cisco wildcard '0.0.0.3' (inverted netmask)."""

    return ".".join(str(255 - int(o)) for o in _cidr_to_mask(cidr).split("."))


def _net_addr(cidr: str) -> str:
    """'10.0.12.1/30' -> network address '10.0.12.0' (host bits cleared)."""

    return str(ip_network(cidr, strict=False).network_address)


def _area_id(area) -> str:
    """OSPF area 0 -> '0.0.0.0' (NX-OS running-config form); dotted input is kept."""

    return area if "." in str(area) else str(ip_interface(int(area)).ip)


def _ospf_areas(networks, interfaces) -> list[tuple]:
    """[(area, [interface names])] for dialects that enable OSPF per interface
    (IOS-XR, NX-OS) instead of IOS's ``network`` statements. An interface joins
    the first ``network`` whose prefix contains its first address."""

    areas: dict = {}
    taken: set[str] = set()
    for net in networks or []:
        prefix = ip_network(net["prefix"], strict=False)
        for ifc in interfaces:
            if ifc["name"] not in taken and ifc["ip"] and ip_interface(ifc["ip"][0]).ip in prefix:
                taken.add(ifc["name"])
                areas.setdefault(net["area"], []).append(ifc["name"])
    return list(areas.items())


def _ip_only(cidr: str) -> str:
    return cidr.split("/")[0]


def _prefixlen(cidr: str) -> str:
    return cidr.split("/")[1] if "/" in cidr else "32"


def _env() -> SandboxedEnvironment:
    from jinja2 import FileSystemLoader

    # ChainableUndefined (not StrictUndefined): ForgeOS intents are partial by
    # design — an absent optional key (e.g. neighbor.description) must render as
    # empty / falsy inside {% if %}, not raise. Deep access on a missing branch
    # also stays safe. (Finding from docs/academic verification pass.)
    env = SandboxedEnvironment(
        loader=FileSystemLoader(str(_TEMPLATE_DIR)),
        undefined=ChainableUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )
    env.filters["cidr_to_mask"] = _cidr_to_mask
    env.filters["cidr_to_wildcard"] = _cidr_to_wildcard
    env.filters["net_addr"] = _net_addr
    env.filters["area_id"] = _area_id
    env.filters["ospf_areas"] = _ospf_areas
    env.filters["ip_only"] = _ip_only
    env.filters["prefixlen"] = _prefixlen
    return env


def _pack_ports(device_type_id: str | None, vendor: str) -> list[tuple[str, int]]:
    """Port names of the pack device a node was created from, when that device runs
    ``vendor``. [] for hand-built nodes, disabled packs and devices of another NOS."""
    if not device_type_id:
        return []
    # ponytail: lazy import, the pack registry lives in the API layer; move it to a
    # service module if a second service needs it.
    from app.api.device_types import device_index

    dev = device_index().get(device_type_id)
    return pack_port_names(dev.ports, vendor) if dev and vendor in (dev.nos or []) else []


def _context(node: Node, version: str, vendor: str | None = None) -> dict:
    """Normalize a node + ForgeOS intent into a flat render context.

    The intent (if present) is the high-level, vendor-neutral description; node
    fields provide the physical reality (interfaces, names). Templates read from
    this single dict so every vendor template sees the same inputs.

    Interface names are rewritten once here to the target NOS's native form (see
    :mod:`app.services.ifnames`), in ``interfaces`` and in every intent reference
    (vrfs[].interfaces, isis.interfaces[].name, fhrp.interface), so templates
    never translate names themselves. Each interface also gets ``loopback``.
    """
    vendor = vendor or node.nos
    intent = node.intent or {}
    # ponytail: PATCH /nodes stores interfaces as raw dicts (model_copy
    # doesn't re-validate), so tolerate dict-or-model here.
    raw = [i.model_dump() if hasattr(i, "model_dump") else dict(i) for i in node.interfaces]
    speeds = {i["name"]: i.get("speed", 1000) for i in raw}
    ports = _pack_ports(node.device_type_id, vendor)

    def nm(name: str) -> str:
        return native_name(name, vendor, speeds.get(name, 1000), ports)

    # the templates write IPv4 lines; an IPv6-only port has none (its text is kept in the stored console config)
    interfaces = [{**i, "ip": [x for x in i.get("ip") or [] if ":" not in str(x)], "name": nm(i["name"]), "loopback": bool(_LOOPBACK.fullmatch(i["name"]))} for i in raw]
    vrfs = [{**v, "interfaces": [nm(n) for n in v["interfaces"]]} if v.get("interfaces") else v
            for v in intent.get("vrfs", [])]
    isis = intent.get("isis")
    if isis and isis.get("interfaces"):
        ifs = isis["interfaces"]  # the sim/console schema keeps names (list) or {name: metric}; templates want dicts
        mets = isis.get("metrics") or (ifs if isinstance(ifs, dict) else {})
        isis = {**isis, "interfaces": [{**c, "name": nm(c["name"])} if isinstance(c, dict) else {"name": nm(c), "metric": mets.get(c, 10)}
                                       for c in ifs]}
    if isis and isis.get("system_id") and not isis.get("net"):  # sim schema: NET = area + system-id + selector 00
        isis = {**isis, "net": f"{isis.get('area_id') or '49.0001'}.{isis['system_id']}.00"}
    if isis and isinstance(isis.get("level"), int):
        isis = {**isis, "level": {1: "level-1", 2: "level-2"}.get(isis["level"], "level-1-2")}
    fhrp = intent.get("fhrp")
    if fhrp and fhrp.get("interface"):
        fhrp = {**fhrp, "interface": nm(fhrp["interface"])}
    # Derived (no schema change): the loopback owning the BGP router-id sources iBGP;
    # VRFs + an iBGP neighbor mean an MPLS L3VPN PE, so those neighbors carry VPNv4 and
    # the IGP-facing, non-VRF ports run a label transport (LDP).
    bgp = intent.get("bgp") or {}
    if bgp.get("neighbors"):  # the console/sim store a neighbor's AS as "asn", templates read "remote_as" (R01)
        bgp = {**bgp, "neighbors": [{"remote_as": n.get("asn"), **n} for n in bgp["neighbors"]]}
    rid = bgp.get("router_id")
    source_if = next((i["name"] for i in interfaces
                      if i["loopback"] and any(_ip_only(a) == rid for a in i["ip"])), None)
    vpn_peers = [n["ip"] for n in bgp.get("neighbors") or [] if n.get("remote_as") == bgp.get("asn")] if vrfs else []
    loopbacks = {i["name"] for i in interfaces if i["loopback"]}
    in_vrf = {n for v in vrfs for n in v.get("interfaces", [])}
    igp = [n for _, names in _ospf_areas((intent.get("ospf") or {}).get("networks"), interfaces) for n in names]
    igp += [c["name"] for c in (isis or {}).get("interfaces", [])]
    mpls_ifaces = [n for n in dict.fromkeys(igp) if n not in loopbacks | in_vrf] if vpn_peers else []
    srl_type = (node.nos_type if node.nos == "srl" else None) or SRL_DEFAULT_TYPE
    try:
        srl_ipvpn = srl_chassis(srl_type).ipvpn
    except ValueError as exc:  # a hand-edited state file; the API refuses it
        raise ConfigGenError(str(exc)) from exc
    ospf = intent.get("ospf")
    if ospf and ospf.get("passive"):
        pas = {nm(n) for n in ospf["passive"]}
        by_name = {i["name"]: i for i in interfaces}
        ospf = {**ospf, "passive": sorted(pas), "networks": [
            {**n, "passive": any(_ip_only(a) and ip_address(_ip_only(a)) in ip_network(n["prefix"], strict=False)
                                 for p in pas if p in by_name for a in by_name[p]["ip"] if ":" not in a)}
            for n in ospf.get("networks") or []]}
    return {
        "gateway": intent.get("gateway"),
        "srl_type": srl_type,
        "srl_ipvpn": srl_ipvpn,
        "source_if": source_if,
        "vpn_peers": vpn_peers,
        "mpls_ifaces": mpls_ifaces,
        "vrf_ifaces": sorted(in_vrf),
        "hostname": node.name,
        "kind": node.kind,
        "host_os": str(getattr(node.os, "value", node.os)) if str(getattr(node.kind, "value", node.kind)) == "host" else None,
        "nos": node.nos,
        "target_version": version,
        "interfaces": interfaces,
        # intent sub-trees (see config-gen/forgeos/schema.md)
        "bgp": bgp or intent.get("bgp"),
        "ospf": ospf,
        "isis": isis,
        "vrfs": vrfs,
        "vlans": intent.get("vlans", []),
        "evpn": intent.get("evpn"),
        "fhrp": fhrp,
        "static_routes": intent.get("static_routes", []),
        "intent": intent,
    }


def native_names(node: Node, vendor: str | None = None) -> dict[str, str]:
    """Interface id -> the name :func:`render` writes for it on ``vendor`` (default: the node's NOS)."""
    return {i["id"]: i["name"] for i in _context(node, "", vendor)["interfaces"]}


def vendor_for(node: Node, requested: str | None) -> str:
    return (requested or node.nos or "forgeos").lower()


def generate(node: Node) -> str:  # convenience: native vendor
    return render(node, node.nos)


def render(node: Node, vendor: str, version: str | None = None) -> str:
    """Render ``node`` to ``vendor`` CLI text, headed by ``target: <vendor> <version>``.

    ``version`` defaults to the target registry's version for ``vendor``.
    """
    vendor = vendor.lower()
    template_name = _TEMPLATE_MAP.get(vendor)
    if template_name is None:
        raise ConfigGenError(f"no template for vendor '{vendor}'")
    target = targets()[vendor]
    version = version or str(target["version"])
    if not _VERSION_RE.fullmatch(version):
        raise ConfigGenError(f"invalid target version '{version}'")
    if not (_TEMPLATE_DIR / template_name).exists():
        raise ConfigGenError(
            f"template '{template_name}' missing under {_TEMPLATE_DIR}"
        )
    tmpl = _env().get_template(template_name)
    header = f"{target['comment']} target: {target['vendor']} {version}\n"
    return header + tmpl.render(**_context(node, version, vendor)).rstrip() + "\n"


_J2_COMMENT = re.compile(r"\{#.*?#\}", re.DOTALL)
_J2_MACRO = re.compile(r"\{%-?\s*macro\b.*?\{%-?\s*endmacro\s*-?%\}", re.DOTALL)
_J2_TAG = re.compile(r"\{%.*?%\}")
_J2_EXPR = re.compile(r"\{\{.*?\}\}")
_ARG = "\x01"


# Statements the simulation runs that the template never renders: they are typed, then kept in the stored text.
_TYPED_SHAPES = {"frr": [("router ospf", text) for text in (
    f"area {_ARG} stub", f"area {_ARG} stub no-summary", f"area {_ARG} default-cost {_ARG}", f"area {_ARG} range {_ARG}",
    f"redistribute {_ARG}", "default-information originate", "default-information originate always")]}


@cache
def console_shapes(vendor: str) -> tuple[Shape, ...]:
    """The statements a template can emit, as console grammar (Slice 3.2).

    Read from the template SOURCE so the console accepts exactly what config-gen
    renders and can never drift from it: Jinja tags are dropped, every ``{{ }}``
    becomes a wildcard argument, literal words stay literal. The template's own
    indentation is the statement's nesting depth; a line followed by a deeper one
    opens a block. Comment/separator lines (the dialect's leader) are not statements.
    """
    leader = targets()[vendor]["comment"]
    src = (_TEMPLATE_DIR / _TEMPLATE_MAP[vendor]).read_text(encoding="utf-8")
    src = _J2_MACRO.sub("", _J2_COMMENT.sub("", src))
    rows: list[tuple[int, str]] = []
    for raw in src.splitlines():
        line = _J2_TAG.sub("", raw)
        text = _J2_EXPR.sub(_ARG, line).strip()
        if not text or text.startswith(leader):
            continue
        rows.append((len(line) - len(line.lstrip(" ")), text))
    def rx(text: str) -> str:
        return re.escape(text).replace(re.escape(_ARG), ".*?").replace(r"\ ", r"\s+")

    shapes = []
    for n, (indent, text) in enumerate(rows):
        parent = next((t for i, t in reversed(rows[:n]) if i < indent), "")
        lit = len(text.replace(_ARG, "").replace(" ", ""))
        header = n + 1 < len(rows) and rows[n + 1][0] > indent
        shapes.append(Shape(indent, rx(text), header, lit, rx(parent) if parent else ""))
    for parent, text in _TYPED_SHAPES.get(vendor, ()):
        shapes.append(Shape(1, rx(text), False, len(text.replace(_ARG, "").replace(" ", "")), rx(parent)))
    return tuple(dict.fromkeys(shapes))


# Last line some dialects close their config file with, and their "remove" keyword.
_TRAILER = {"ios": "end", "iosxr": "end", "nxos": "end", "eos": "end", "vrp": "return"}
_NEGATIONS = {"vrp": ("undo",), **dict.fromkeys(("ios", "iosxr", "nxos", "eos", "frr", "zxr-os"), ("no",))}


def running_config(node: Node, vendor: str | None = None) -> RunningConfig:
    """The node's running-config view for its console: config-gen's own render."""
    vendor = vendor_for(node, vendor)
    return RunningConfig(
        render(node, vendor),
        console_shapes(vendor),
        comment=targets()[vendor]["comment"],
        trailer=_TRAILER.get(vendor),
        negations=_NEGATIONS.get(vendor, ()),
        flat_delete="delete" if vendor in ("junos", "sros", "srl", "vyos") else None,
    )


def config_diff(old: str, new: str, name: str = "config") -> str:
    """Unified diff between a stored config and a freshly rendered one
    (NG-CFG-03). Empty string means no change."""
    return "".join(
        difflib.unified_diff(
            old.splitlines(keepends=True),
            new.splitlines(keepends=True),
            fromfile=f"{name} (stored)",
            tofile=f"{name} (regenerated)",
        )
    )


def export_project(nodes: list[Node], vendor: str | None) -> dict[str, str]:
    """Render every node's live config for a whole-project export (NG-CFG-01).

    ``vendor`` renders all nodes to that one dialect (cross-vendor compile);
    ``None`` renders each node to its native NOS. Nodes with no template for the
    resolved vendor (e.g. plain hosts/clouds) are skipped, not fatal — the same
    intent the sim runs on (VLANs/OSPF/BGP/VRF/FHRP, see ``_context``) is what
    gets rendered, so the export reflects the live model, not stale design text.
    """
    out: dict[str, str] = {}
    for node in sorted(nodes, key=lambda n: n.name):
        try:
            out[node.name] = live_config(node, vendor)
        except ConfigGenError:
            continue
    return out


def config_extension(vendor: str) -> str:
    """Extension accepted by the target NOS configuration tool."""
    return _EXTENSIONS.get(vendor.lower(), ".cfg")


def filename_part(text: str, fallback: str) -> str:
    """Cross-platform-safe filename component without changing readable vendor names."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "-", text.strip())
    clean = re.sub(r"\s+", "-", clean).strip(" .-")
    return (clean[:96].rstrip(" .-") or fallback)


def config_filename(hostname: str, vendor: str, when: datetime | None = None) -> str:
    """``<hostname>-<nos>-<YYYYMMDD-HHMM>.<vendor-extension>``."""
    stamp = (when or datetime.now().astimezone()).strftime("%Y%m%d-%H%M")
    nos = filename_part(vendor.lower(), "device")
    return f"{filename_part(hostname, 'device')}-{nos}-{stamp}{config_extension(nos)}"


def live_config(node: Node, vendor: str | None = None, version: str | None = None) -> str:
    """The node's config in ``vendor``: the console's running-config (cliwriteback) is the truth for the node's own
    dialect, config-gen renders the rest. One source for Config Center, Export and the dock Config tab (R01)."""
    v = vendor_for(node, vendor)
    stored = (node.intent or {}).get("console_config")
    if v == str(node.nos).lower() and version is None and not stored:
        from app.services.netlab import (
            native_console_text,  # local import: netlab imports configgen
        )

        stored = native_console_text(node)  # a FortiGate/PA exports FortiOS/PAN-OS syntax, not ForgeOS intent (N-55)
    return stored if stored and v == str(node.nos).lower() and version is None else render(node, v, version)


def build_artifact(
    node: Node, requested_vendor: str | None, version: str | None = None
) -> ConfigArtifact:
    vendor = vendor_for(node, requested_vendor)
    content = live_config(node, vendor, version)
    return ConfigArtifact(
        id=new_id(),
        node_id=node.id,
        vendor=vendor,
        format=ConfigFormat.cli,
        content=content,
    )
