"""Real vendor statements the console keeps in the config but the engine does not simulate (RC23 N-21, N-29, N-34).

Founder rule: a command behaves like the vendor's, or it is refused or clearly marked; never accepted silently with no
effect. A dialect that accepts one of these lines (empty output) gets a one-line ``NetGeo`` note after it, once per session."""
from __future__ import annotations

import re

_OSPF3 = "OSPFv3 (IPv6 OSPF) is not simulated; IPv6 runs on static routes only"
_BGP6 = "the BGP/VRF IPv6 address family is not simulated; BGP carries IPv4 unicast (and VPNv4) only"
_GRE = "GRE/IP tunnels are simulated from the IOS and EOS consoles only; here the tunnel carries no traffic"
_POL = ("this policy condition or action is not simulated; a term with an unknown condition matches no route")
_SRL = "on SR Linux only OSPFv2 and BGP IPv4 unicast of network-instance default are simulated"
_SROS = ("a real SR OS refuses eBGP routes until `ebgp-default-reject-policy` is false or a policy is set; "
         "the simulation accepts them")
_ISIS = "IS-IS is simulated from the IOS, EOS, NX-OS, VRP and Junos consoles only; on this NOS it forms no adjacency"

_MTU6 = "`ipv6 mtu` is not simulated; `mtu` / `ip mtu` bound the link for IPv4 and IPv6 alike"
_DISCARD = "a static discard/reject route only serves as a BGP origin; it is not installed in the forwarding table and drops no traffic"
_QOS = "QoS class-maps and policy-maps are not simulated; no traffic is classified, shaped or policed"
_SPEED = "interface speed/duplex do not change the simulated link, which always runs at its native rate and never mismatches"
_SUBIF = "tagged sub-interfaces are not simulated; route between VLANs with an SVI / irb / bridge VLAN interface instead"
_OSPF_OPT = "this OSPF option is not simulated; areas behave as normal areas, distances and reference bandwidth keep their defaults"
_REDIST_MAP = "redistribution filters are not simulated; with a route-map or policy that selects routes nothing is redistributed"
_REDIST = "redistribution into OSPF is not simulated on this NOS; no route is injected"
_CISCO = [
    (r"encapsulation dot1q\b", _SUBIF),
    (r"(area \S+ (stub|nssa|range|virtual-link)|auto-cost|distance)\b", _OSPF_OPT),
    (r"redistribute \S+ .*route-map\b", _REDIST_MAP),
    (r"(speed (10|100|1000|10000|nonegotiate|forced \S+)|duplex (half|full))$", _SPEED),
    (r"(ipv6 router ospf|router ospfv3|ipv6 ospf \S+ area|ospfv3 \S+ ipv6 area)\b", _OSPF3),
    (r"address-family ipv6\b", _BGP6),
    (r"(class-map|policy-map)\b", _QOS),
    (r"ipv6 mtu \d+", _MTU6),
    (r"match (?!ip address|as-path|community|access-group|protocol|dscp|ip dscp|precedence|cos|any)\S+", _POL),
    (r"set (?!local-preference|metric \d|as-path prepend|community|dscp|ip dscp|precedence|cos)\S+ \S+", _POL),
]
_CISCO_GRE = (r"(tunnel mode gre|interface tunnel\S*)\b", _GRE)  # IOS and EOS run GRE (cfgsim._sync_gre)
_RULES: dict[str, list[tuple[str, str]]] = {
    "ios": _CISCO, "eos": _CISCO,
    "nxos": [*_CISCO, _CISCO_GRE],
    "iosxr": [*_CISCO, _CISCO_GRE, (r"(router isis|ip router isis)\b", _ISIS)],
    "frr": [(r"(router ospf6|ipv6 ospf6)\b", _OSPF3), (r"address-family ipv6\b", _BGP6), (r"(router isis|ip router isis)\b", _ISIS)],
    "junos": [(r"set interfaces \S+ (unit [1-9]\d* |vlan-tagging|flexible-vlan-tagging)", _SUBIF),
              (r"set protocols ospf (export|area \S+ (stub|nssa|area-range)|reference-bandwidth)\b", _REDIST),
              (r"set routing-options (rib \S+ )?static route \S+ (discard|reject)\b", _DISCARD), (r"set protocols ospf3\b", _OSPF3), (r"set protocols bgp .*family inet6\b", _BGP6),
              (r"set interfaces (gr|ip)-\S+", _GRE), 
              (r"set policy-options policy-statement .* from (?!protocol|route-filter|prefix-list|community)\S+", _POL),
              (r"set policy-options policy-statement .* then (?!accept|reject|next term|default-action (accept|reject)|local-preference \d|metric \d|as-path-prepend|community (add|set))\S+", _POL)],
    "vrp": [(r"if-match (?!ip-prefix)\S+", _POL), (r"apply (?!local-preference|cost \d|as-path .* additive|community)\S+", _POL),
            (r"(ospfv3|ospfv3 \S+ area)\b", _OSPF3), (r"ipv6-family\b", _BGP6), (r"(tunnel-protocol gre|interface tunnel\S*)\b", _GRE)],
    "routeros": [(r"/?ip firewall \S+ add .*place-before=", "place-before is not simulated; the rule goes last, use `move` to put it in place"),
                 (r"/?routing ospf instance (add|set) .*redistribute=", _REDIST),
                 (r"/?routing ospf interface-template (add|set) .*(cost|auth(-key|-id)?)=", "OSPF cost and authentication are not simulated on RouterOS; every interface costs 1 and is open"),
                 (r"/?interface vlan add .*interface=(?!bridge)", _SUBIF), (r"/?(routing ospf instance) (add|set) .*version=3\b", _OSPF3)],
}
_COMPILED = {nos: [(re.compile(rx, re.IGNORECASE), msg) for rx, msg in rules] for nos, rules in _RULES.items()}


def note(s, line: str, out: str) -> str:
    """The note for ``line`` when the dialect accepted it (no output) and the engine has no model for it, else ''."""
    if out.strip():
        return ""
    low = line.strip().lower()
    if low.startswith(("no ", "delete ", "undo ")):
        return ""
    for rx, msg in _COMPILED.get(s.device.nos, ()):
        if rx.match(low):
            seen = s.__dict__.setdefault("nosim_seen", set())  # once per console session, like a vendor banner
            if msg in seen:
                return ""
            seen.add(msg)
            return ("! " if s.device.nos == "eos" else "% ") + f"NetGeo: {msg}; the line is kept in the configuration\n"
    return ""


def commit_note(s, added) -> str:
    """SR Linux: the note comes with the commit that adds routing the engine has no model for, once a session."""
    seen = s.__dict__.setdefault("nosim_seen", set())
    if _SRL in seen or not any(re.search(r"\bospf-v3\b|\bprotocols (isis|ldp|bgp-vpn|bgp-ipvpn|bgp-evpn)\b|\bipv6-unicast\b|\bevpn\b", ln) for ln in added):
        return ""
    seen.add(_SRL)
    return f"% NetGeo: {_SRL}; the configuration is kept\n"
