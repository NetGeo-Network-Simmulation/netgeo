"""Vendor-neutral interface identity -> native interface name per NOS (Slice 1.6).

Pure and deterministic. The intent carries Cisco-style names (``GigabitEthernet0/0``,
``Loopback0``) into every vendor; ``native_name`` rewrites them to what the target
NOS accepts. Identity = (loopback index) or (0-based port ordinal [, speed]):

  * a name already native for the target is left alone;
  * a recognised foreign physical name yields its ordinal (last integer, minus 1 for
    the 1-based dialects EOS/NX-OS/RouterOS/SR OS), then the target's speed-tiered
    template builds the name;
  * if the node is a pack device whose ``nos`` list includes the target, the pack's
    own port names (``ports[].pattern``) win over the template;
  * anything else (Vlan10, Port-channel1, mgmt0 ...) passes through untouched.

ponytail: slot/subslot numbers are not part of the identity, so a foreign multi-slot
name collapses to its last integer (Gi1/0/5 and Gi0/0/5 both ordinal 5). Add a slot
field to the intent if multi-slot chassis matter.
"""
from __future__ import annotations

import re

# --- loopback: Loopback0 / loopback1 / lo / lo0 / system  -> index ---------------
_LOOPBACK = re.compile(r"(?i)(?:loopback|lo|system)(\d*)")

# nos -> (name for index 0, name for index N>0).  Sources (read 2026-10-11):
#   IOS-XE/XR/EOS `Loopback<N>`, VRP `LoopBack<N>` (Huawei config examples), NX-OS
#   `loopback <0-1023>` (Cisco Nexus 9000 interfaces guide), VyOS `lo` + `dummy dumN`
#   (docs.vyos.io loopback/dummy pages), SR OS `system` interface (Base router).
#   UNVERIFIED: Junos `lo0` + `lo0.<unit>` (13.x docs read in slice 1.4, not re-read for
#   26.2); RouterOS has no loopback type, the MikroTik wiki says to use an empty bridge
#   (name `lobridge` from the wiki; a built-in `lo` may exist, so it is avoided);
#   FRR/BIRD extra loopbacks `dummy<N>` (Linux dummy module, not an FRR doc); SR OS
#   extra loopbacks `lo<N>` are free-text interface labels. SR Linux (26.7 interfaces guide,
#   read 2026-10-11): one `system0` interface (subinterface 0 only) plus `lo<N>`, N 0..255;
#   index 0 maps to `system0` (the router identity), so a native `lo0` is read as index 0.
_LOOPBACKS: dict[str, tuple[str, str]] = {
    "ios": ("Loopback0", "Loopback{n}"),
    "iosxr": ("Loopback0", "Loopback{n}"),
    "nxos": ("loopback0", "loopback{n}"),
    "junos": ("lo0", "lo0.{n}"),
    "eos": ("Loopback0", "Loopback{n}"),
    "routeros": ("lobridge", "lobridge{n}"),
    "vrp": ("LoopBack0", "LoopBack{n}"),
    "sros": ("system", "lo{n}"),
    "srl": ("system0", "lo{n}"),
    "vyos": ("lo", "dum{n}"),
    "frr": ("lo", "dummy{n}"),
    "bird": ("lo", "dummy{n}"),
}

# --- physical: nos -> (first port number, [(min speed Mbps, template)]) ----------
# {n} = ordinal + first. Highest tier whose floor <= the interface speed wins.
# Verified from vendor pages (2026-10-11): IOS-XE type names TenGigabitEthernet /
# TwentyFiveGigE / FortyGigabitEthernet / HundredGigE (Cisco Catalyst 9000 command
# refs); IOS-XR TenGigE / TwentyFiveGigE / HundredGigE as <rack>/<slot>/<inst>/<port>;
# NX-OS `Ethernet slot/port`; Junos ge-/xe-/et- as type-fpc/pic/port (xe 10G, et 25G+);
# EOS `EthernetN`; VRP GigabitEthernet / 10GE / 25GE / 100GE; SR OS direct ports
# slot/mda/port, cage ports slot/mda/cN/port (Nokia interface guide 23.3, and the 26.3
# peering guide binding `interface "x" port 1/1/c1/1`); VyOS/Linux `ethN`.
# SR Linux: `ethernet-<linecard>/<port>` (1-based ports on linecard 1; containerlab 'kinds/srl'
# page, read 2026-10-11). The in-container Linux names (`e1-N`) are not CLI names.
# UNVERIFIED: the 0/0/ slot prefix is a fixed-form default; IOS-XR FortyGigE; VRP 40GE
#   and its first-port number (AR routers start at 0, S-series at 1); which 7750 cards
#   use cN cages for >=40G on 26.x; RouterOS keeps `etherN` for every speed (SFP+ cages
#   are `sfp-sfpplusN`, numbered separately, so no ordinal rule exists).
_PHYSICAL: dict[str, tuple[int, list[tuple[int, str]]]] = {
    "ios": (0, [(0, "GigabitEthernet0/0/{n}"), (10000, "TenGigabitEthernet0/0/{n}"),
                (25000, "TwentyFiveGigE0/0/{n}"), (40000, "FortyGigabitEthernet0/0/{n}"),
                (100000, "HundredGigE0/0/{n}")]),
    "iosxr": (0, [(0, "GigabitEthernet0/0/0/{n}"), (10000, "TenGigE0/0/0/{n}"),
                  (25000, "TwentyFiveGigE0/0/0/{n}"), (40000, "FortyGigE0/0/0/{n}"),
                  (100000, "HundredGigE0/0/0/{n}")]),
    "nxos": (1, [(0, "Ethernet1/{n}")]),
    "junos": (0, [(0, "ge-0/0/{n}"), (10000, "xe-0/0/{n}"), (25000, "et-0/0/{n}")]),
    "eos": (1, [(0, "Ethernet{n}")]),
    "routeros": (1, [(0, "ether{n}")]),
    # ZXROS: 4-field <type>-<shelf>/<slot>/<subslot>/<port>, ports 1-based; gei GE, xgei 10GE, xxvgei 25GE, cgei 100GE.
    # Source (research/zte-nos-products-2026-10-18 §1.1, V(2nd)): ntc-templates zte_zxros fixture
    # `show interface brief` (xgei-1/1/0/1, xxvgei-1/1/0/11, cgei-1/1/0/33; the xxvgei type is read from
    # the fixture itself, the research note missed it) and a ZTE support-forum paste (gei-0/1/x/x).
    # UNVERIFIED: the 1/1/0 shelf/slot/subslot prefix is a fixed-form default; no 40G type name is
    # sourced, so that speed takes the xxvgei tier; loopback names are not sourced (see _LOOPBACKS).
    "zxr-os": (1, [(0, "gei-1/1/0/{n}"), (10000, "xgei-1/1/0/{n}"), (25000, "xxvgei-1/1/0/{n}"), (100000, "cgei-1/1/0/{n}")]),
    "vrp": (0, [(0, "GigabitEthernet0/0/{n}"), (10000, "10GE0/0/{n}"), (25000, "25GE0/0/{n}"),
                (40000, "40GE0/0/{n}"), (100000, "100GE0/0/{n}")]),
    "sros": (1, [(0, "1/1/{n}"), (40000, "1/1/c{n}/1")]),
    "srl": (1, [(0, "ethernet-1/{n}")]),
    "vyos": (0, [(0, "eth{n}")]),
    "frr": (0, [(0, "eth{n}")]),
    "bird": (0, [(0, "eth{n}")]),
}

# Names that are already native for a NOS (kept as-is).
_NATIVE: dict[str, re.Pattern] = {k: re.compile(v) for k, v in {
    # IOS-XE ports are Gi<n> (CSR/Cat8000V) or <slot>/<sub>/<port>; the 2-component `Gi0/0` is classic IOS
    "ios": r"(?:Fast|Gigabit|TenGigabit|FortyGigabit)Ethernet\d+(?:/\d+/\d+)?|(?:TwentyFiveGigE|HundredGigE)\d+(?:/\d+/\d+)?",
    "iosxr": r"(?:GigabitEthernet|TenGigE|TwentyFiveGigE|FortyGigE|HundredGigE|FourHundredGigE)\d+(?:/\d+){3}",
    "nxos": r"Ethernet\d+/\d+(?:/\d+)?",
    "junos": r"(?:ge|xe|et)-\d+/\d+/\d+",
    "eos": r"Ethernet\d+(?:/\d+){0,2}",
    "routeros": r"ether\d+|sfp(?:-sfpplus|28-)?\d+|qsfpplus\d+-\d+",
    "vrp": r"(?:GigabitEthernet|\d+GE)\d+(?:/\d+){2}",
    "zxr-os": r"(?:xxv|x|c)?gei-\d+(?:/\d+){3}",
    "sros": r"\d+/\d+/(?:c\d+/)?\d+",
    "srl": r"ethernet-\d+/\d+(?:/\d+)?",
    "vyos": r"eth\d+",
    "frr": r"eth\d+",
    "bird": r"eth\d+",
}.items()}

# Foreign physical names we know how to read an ordinal from (any dialect above).
_PHYSICAL_SRC = re.compile(
    r"(?i)(?:ethernet|ether|eth)\d+(?:/\d+)*"
    r"|(?:fast|gigabit|ten|twentyfive|forty|hundred)\w*?\d+(?:/\d+)*"
    r"|\d+ge\d+(?:/\d+)*"
    r"|(?:xxv|x|c)?gei-\d+(?:/\d+){3}"
    r"|(?:ge|xe|et)-\d+/\d+/\d+"
    r"|\d+/\d+/c?\d+(?:/\d+)?"
    r"|ethernet-\d+/\d+(?:/\d+)?"
)
_SROS_SRC = re.compile(r"\d+/\d+/c?(\d+)(?:/\d+)?")
_ONE_BASED = re.compile(r"(?i)ethernet\d+(?:/\d+)?|ether\d+|ethernet-\d+/\d+(?:/\d+)?|(?:xxv|x|c)?gei-\d+(?:/\d+){3}")


def _ordinal(name: str) -> int:
    """0-based port ordinal of a foreign physical name (see module docstring)."""
    if m := _SROS_SRC.fullmatch(name):
        return max(int(m[1]) - 1, 0)
    last = int(re.findall(r"\d+", name)[-1])
    return max(last - 1, 0) if _ONE_BASED.fullmatch(name) else last


def pattern_base(pat: str, explicit: object = None) -> int:
    """First ``{n}`` of a pack port pattern that declares no ``base``: 0 for slot-0 paths and Linux ``eth``, else 1."""
    if explicit is not None:
        return int(explicit)
    return 0 if re.match(r"[A-Za-z0-9-]*?0/|eth\{n\}", pat) else 1


def pack_port_names(ports: list[dict] | None, nos: str) -> list[tuple[str, int]]:
    """Flatten a pack device's ``ports[]`` into ``(native name, Mbps)``, in declared order.

    ``{n}`` runs 0.. when the pattern starts with the slot ``0/`` (or is Linux ``eth``),
    else 1.. (UNVERIFIED: the pack schema does not define the base; this follows the
    shipped patterns, e.g. ``TenGigE0/0/0/{n}``, ``et-0/0/{n}`` vs ``ether{n}``,
    ``GigabitEthernet1/0/{n}``). Names that are not native for ``nos`` (combo-port
    ``-sfp`` suffixes, console, ranges like ``P1-P2``) are skipped.
    """
    native = _NATIVE.get(nos)
    if native is None:
        return []
    names: list[tuple[str, int]] = []
    for p in ports or []:
        pat, count = p.get("pattern", ""), int(p.get("count") or 1)
        if "{n}" in pat:
            base = pattern_base(pat, p.get("base"))
            cand = [pat.format(n=base + i) for i in range(count)]
        else:
            cand = [pat] * (count == 1)
        names += [(c, int(p.get("speed_mbps") or 0)) for c in cand if native.fullmatch(c)]
    return names


def sim_name(name: str, nos: str, siblings: set[str]) -> str:
    """The NOS name a stored port runs under in the lab: a pack ``X-sfp`` label is ``X`` unless a copper ``X``
    exists too (a real combo pair; the console hides the unused twin). One name everywhere the console, the
    running-config and the exported config meet (RC23 N-01/N-32)."""
    if name.endswith("-sfp") and name[:-4] not in siblings and nos in _NATIVE and _NATIVE[nos].fullmatch(name[:-4]):
        return name[:-4]
    return name


def native_name(name: str, nos: str, speed: int = 1000,
                pack_ports: list[tuple[str, int]] | None = None) -> str:
    """Native interface name for ``nos`` given a vendor-neutral/foreign ``name``.

    ``pack_ports`` (from :func:`pack_port_names`): the ordinal indexes the pack ports of
    the interface's speed, or all pack ports when none has that speed."""
    if nos not in _PHYSICAL:  # forgeos (and unknown NOS) keep the intent verbatim
        return name
    if nos in _LOOPBACKS and (m := _LOOPBACK.fullmatch(name)):  # ZXROS loopback name unsourced: kept verbatim
        zero, more = _LOOPBACKS[nos]
        n = int(m[1] or 0)
        return zero if n == 0 else more.format(n=n)
    if name.endswith("-sfp") and _NATIVE[nos].fullmatch(name[:-4]):  # pack combo-port label, not a NOS name
        return name[:-4]
    if _NATIVE[nos].fullmatch(name) or not _PHYSICAL_SRC.fullmatch(name):
        return name
    n = _ordinal(name)
    same = [p for p, mbps in pack_ports or [] if mbps == speed] or [p for p, _ in pack_ports or []]
    if n < len(same):
        return same[n]
    first, tiers = _PHYSICAL[nos]
    return [t for floor, t in tiers if speed >= floor][-1].format(n=n + first)
