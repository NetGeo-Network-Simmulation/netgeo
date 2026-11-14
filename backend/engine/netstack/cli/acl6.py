"""IPv6 ACLs typed in a console, pushed into ``Router.acl6_in`` / ``acl6_out``.

Matching follows RFC 8200 (§3 Next Header carries the upper-layer protocol;
NetGeo's ``Ipv6Packet.proto`` is already the resolved upper layer, so a
Next Header / ``payload-protocol`` match reads that) and RFC 4443 / RFC 4861
for ICMPv6 type numbers. Every list ends in an implicit deny.

Per-dialect defaults (vendor behaviour, not RFC):
- IOS-XE (``ipv6 access-list`` + ``ipv6 traffic-filter NAME in|out``): the
  implicit tail is ``permit icmp any any nd-na``, ``permit icmp any any nd-ns``,
  ``deny ipv6 any any`` (Cisco IPv6 ACL implicit rules), so ND survives unless
  an explicit ``deny ipv6 any any`` comes first. ``icmp`` in an IPv6 ACL means
  ICMPv6. A filter naming an ACL that does not exist filters nothing.
- EOS (``ipv6 access-list`` + ``ipv6 access-group NAME in|out``): implicit
  ``deny ipv6 any any`` only. UNVERIFIED (no primary page read): whether EOS
  hardware adds an implicit ND permit.
- JunOS (``firewall family inet6 filter`` + ``family inet6 filter input|
  output``): terms in order, a term without ``then`` accepts, ``discard`` and
  ``reject`` both deny, implicit discard at the end, no ND exception.

shortcut: ports match ``eq``/single values only; an ACE with another operator
(``range``/``gt``/``lt``/``neq``), ``dscp``, ``fragments`` or extension-header
keywords is not applied (never matches). Upgrade when a lab needs them.
"""
from __future__ import annotations

from ipaddress import IPv6Network
from itertools import product

from engine.netstack.routing import AclRule

_PORTS = {"ftp": 21, "ssh": 22, "telnet": 23, "smtp": 25, "domain": 53, "www": 80, "http": 80,
          "ntp": 123, "snmp": 161, "bgp": 179, "https": 443}
_ICMP6 = {  # RFC 4443 §2.1 / RFC 4861 §4 type numbers, IOS / EOS / JunOS spellings
    "echo-request": 128, "echo-reply": 129, "router-solicitation": 133, "router-advertisement": 134,
    "nd-ns": 135, "neighbor-solicitation": 135, "neighbor-solicit": 135,
    "nd-na": 136, "neighbor-advertisement": 136, "redirect": 137,
    "unreachable": 1, "destination-unreachable": 1, "packet-too-big": 2, "time-exceeded": 3,
    "time-exceed": 3, "parameter-problem": 4,
}
_PROTO = {"ipv6": None, "icmp": "icmpv6", "icmpv6": "icmpv6", "icmp6": "icmpv6", "tcp": "tcp",
          "udp": "udp", "ospf": "ospf"}
_IGNORE = {"log", "log-input"}


def _port(tok: str) -> int | None:
    return int(tok) if tok.isdigit() else _PORTS.get(tok)


def _icmp(tok: str) -> int | None:
    return int(tok) if tok.isdigit() else _ICMP6.get(tok)


def _proto(tok: str) -> str | None:
    return tok if tok.isdigit() else _PROTO[tok]


def parse_ace(words: list[str]) -> AclRule | None:
    """``[seq] permit|deny <proto> <src> [eq p] <dst> [eq p] [icmp-type] [log] [sequence n]``
    (IOS-XE and EOS share this shape). None for a remark or an ACE the sim cannot apply."""
    w = [t.lower() for t in words]
    if w and w[0].isdigit():
        w = w[1:]
    if "sequence" in w:
        i = w.index("sequence")
        w = w[:i] + w[i + 2:]
    w = [t for t in w if t not in _IGNORE]
    if len(w) < 4 or w[0] not in ("permit", "deny") or not (w[1] in _PROTO or w[1].isdigit()):
        return None
    rule = AclRule(action=w[0], proto=_proto(w[1]))
    i = 2
    try:
        for side in ("src", "dst"):
            if w[i] == "any":
                net, i = None, i + 1
            elif w[i] == "host":
                net, i = IPv6Network(w[i + 1]), i + 2
            else:
                net, i = IPv6Network(w[i], strict=False), i + 1
            setattr(rule, side + "6", net)
            if i < len(w) and w[i] == "eq":
                port = _port(w[i + 1])
                if port is None:
                    return None
                setattr(rule, side + "_port", port)
                i += 2
        if i < len(w) and rule.proto == "icmpv6":
            rule.icmp_type = _icmp(w[i])
            if rule.icmp_type is None:
                return None
            i += 1
    except (IndexError, ValueError):
        return None
    if i != len(w):
        return None        # an operator / keyword this sim does not model
    # A host-less rule still needs to be IPv6-scoped so it never matches IPv4 (AclRule.matches).
    if rule.src6 is None and rule.dst6 is None:
        rule.src6 = IPv6Network("::/0")
    return rule


def _blocks(lines: list[str]) -> list[tuple[str, list[str]]]:
    out: list[tuple[str, list[str]]] = []
    for ln in lines:
        if not ln.strip() or ln.lstrip().startswith("!"):
            continue
        if not ln.startswith(" "):
            out.append((" ".join(ln.split()), []))
        elif out:
            out[-1][1].append(" ".join(ln.split()))
    return out


def cisco_acls(lines: list[str], apply_kw: str, nd_permit: bool) -> tuple[dict, dict]:
    """``(acl6_in, acl6_out)`` from IOS-XE / EOS running-config text."""
    acls: dict[str, list[AclRule]] = {}
    binds: list[tuple[str, str, str]] = []
    for head, body in _blocks(lines):
        h = head.split()
        if h[:2] == ["ipv6", "access-list"] and len(h) >= 3:
            rules = [r for r in (parse_ace(b.split()) for b in body) if r is not None]
            if nd_permit:
                any6 = IPv6Network("::/0")
                rules += [AclRule("permit", "icmpv6", src6=any6, icmp_type=136),
                          AclRule("permit", "icmpv6", src6=any6, icmp_type=135)]
            acls[h[-1]] = rules
        elif h[0] == "interface" and len(h) >= 2:
            for b in body:
                t = b.split()
                if t[:2] == ["ipv6", apply_kw] and len(t) == 4 and t[3] in ("in", "out"):
                    binds.append((h[1], t[2], t[3]))
    acl_in: dict[str, list[AclRule]] = {}
    acl_out: dict[str, list[AclRule]] = {}
    for ifname, name, d in binds:
        if name in acls:
            (acl_in if d == "in" else acl_out)[ifname] = acls[name]
    return acl_in, acl_out


def sync_cisco(s, apply_kw: str, nd_permit: bool) -> None:
    """Re-derive the device's IPv6 ACLs from its running config (idempotent)."""
    dev = s.device
    if getattr(s, "dry", False) or s.runcfg is None or not hasattr(dev, "acl6_in"):
        return
    dev.acl6_in, dev.acl6_out = cisco_acls(s.runcfg.lines, apply_kw, nd_permit)


def junos_term(frm: dict[str, list[str]], action: str) -> list[AclRule]:
    """One JunOS term -> rules (the cartesian product of its multi-valued ``from`` lists)."""
    known = {"source-address", "destination-address", "next-header", "payload-protocol",
             "source-port", "destination-port", "icmp-type"}
    if set(frm) - known:
        return []          # a match condition the sim does not model: never matches
    try:
        src = [IPv6Network(a, strict=False) for a in frm.get("source-address", [])] or [IPv6Network("::/0")]
        dst = [IPv6Network(a, strict=False) for a in frm.get("destination-address", [])] or [None]
        protos = [_proto(p) for p in frm.get("next-header", []) + frm.get("payload-protocol", [])] or [None]
        sports = [_port(p) for p in frm.get("source-port", [])] or [None]
        dports = [_port(p) for p in frm.get("destination-port", [])] or [None]
        icmps = [_icmp(t) for t in frm.get("icmp-type", [])] or [None]
    except (KeyError, ValueError):
        return []
    if None in sports and frm.get("source-port") or None in dports and frm.get("destination-port") \
            or None in icmps and frm.get("icmp-type"):
        return []
    return [AclRule(action, p, src6=a, dst6=b, src_port=sp, dst_port=dp, icmp_type=it)
            for a, b, p, sp, dp, it in product(src, dst, protos, sports, dports, icmps)]
