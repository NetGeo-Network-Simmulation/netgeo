"""IPv4 ACLs typed in a console, enforced on ``Router.acl_in`` / ``acl_out`` (RC23 N-20).

IOS-XE (``ip access-list standard|extended NAME``, numbered ``access-list N``), EOS / NX-OS (``ip access-list NAME``
with CIDR or wildcard operands) bound by ``ip access-group NAME in|out`` under an interface (routed port or SVI).
Every list ends in an implicit deny; an ``ip access-group`` naming a list that does not exist filters nothing
(IOS behaviour). Match counters live on the rules (``AclRule.hits``) and survive re-derivation while the ACE text
is unchanged, so ``show access-lists`` keeps counting across later config edits.

shortcut: ports match ``eq`` only and ICMP by type; an ACE with ``range``/``gt``/``lt``/``neq``/``established``,
``dscp``/``tos``/``precedence``, ``fragments`` or object-groups is not applied (never matches) and the console says so
when it is typed. Upgrade when a lab needs them.
"""
from __future__ import annotations

from ipaddress import IPv4Network

from engine.netstack.cli.acl6 import _PORTS
from engine.netstack.routing import AclRule

_PROTO = {"ip": None, "icmp": "icmp", "tcp": "tcp", "udp": "udp", "ospf": "ospf", "gre": "47", "esp": "50",
          "ahp": "51", "pim": "103", "igmp": "2", "eigrp": "88"}
_ICMP = {"echo": 8, "echo-reply": 0, "unreachable": 3, "destination-unreachable": 3, "time-exceeded": 11,
         "ttl-exceeded": 11, "redirect": 5, "parameter-problem": 12}
_IGNORE = {"log", "log-input"}


def _net(w: list[str], i: int) -> tuple[IPv4Network | None, int]:
    """``any`` | ``host A`` | ``A/len`` | ``A wildcard`` -> (network, next index)."""
    if w[i] == "any":
        return None, i + 1
    if w[i] == "host":
        return IPv4Network(w[i + 1]), i + 2
    if "/" in w[i]:
        return IPv4Network(w[i], strict=False), i + 1
    if i + 1 < len(w) and w[i + 1].count(".") == 3:
        return IPv4Network(f"{w[i]}/{w[i + 1]}", strict=False), i + 2  # Python reads the hostmask form
    return IPv4Network(w[i]), i + 1  # a bare address in a standard ACL is a host


def parse_ace(words: list[str], standard: bool = False) -> AclRule | None:
    """``[seq] permit|deny ...`` -> rule; None for a remark, an IPv6 line or an ACE the sim cannot apply."""
    w = [t.lower() for t in words]
    if w and w[0].isdigit():
        w = w[1:]
    w = [t for t in w if t not in _IGNORE]
    if len(w) < 2 or w[0] not in ("permit", "deny"):
        return None
    try:
        if standard or (w[1] not in _PROTO and not w[1].isdigit()):
            src, i = _net(w, 1)
            return AclRule(w[0], None, src=src or IPv4Network("0.0.0.0/0")) if i == len(w) else None
        rule = AclRule(w[0], _PROTO.get(w[1], w[1]))
        i = 2
        for side in ("src", "dst"):
            net, i = _net(w, i)
            setattr(rule, side, net)
            if i < len(w) and w[i] == "eq" and rule.proto in ("tcp", "udp"):
                port = int(w[i + 1]) if w[i + 1].isdigit() else _PORTS.get(w[i + 1])
                if port is None:
                    return None
                setattr(rule, side + "_port", port)
                i += 2
        if i < len(w) and rule.proto == "icmp":
            rule.icmp_type = int(w[i]) if w[i].isdigit() else _ICMP.get(w[i])
            if rule.icmp_type is None:
                return None
            i += 1
    except (IndexError, ValueError):
        return None
    if i != len(w):
        return None
    if rule.src is None and rule.dst is None:
        rule.src = IPv4Network("0.0.0.0/0")  # keep the rule IPv4-scoped (AclRule.matches)
    return rule


def junos_term(frm: dict[str, list[str]], action: str) -> list[AclRule]:
    """One JunOS ``family inet`` term -> rules (cartesian product of its ``from`` lists), like acl6.junos_term."""
    from itertools import product

    known = {"source-address", "destination-address", "protocol", "source-port", "destination-port", "icmp-type"}
    if set(frm) - known:
        return []  # a match condition the sim does not model: never matches
    try:
        src = [IPv4Network(a, strict=False) for a in frm.get("source-address", [])] or [IPv4Network("0.0.0.0/0")]
        dst = [IPv4Network(a, strict=False) for a in frm.get("destination-address", [])] or [None]
        protos = [_PROTO.get(p, p) for p in frm.get("protocol", [])] or [None]
        port = lambda p: int(p) if p.isdigit() else _PORTS[p]
        sports = [port(p) for p in frm.get("source-port", [])] or [None]
        dports = [port(p) for p in frm.get("destination-port", [])] or [None]
        icmps = [int(t) if t.isdigit() else {**_ICMP, "echo-request": 8}[t] for t in frm.get("icmp-type", [])] or [None]
    except (KeyError, ValueError):
        return []
    return [AclRule(action, p, src=a, dst=b, src_port=sp, dst_port=dp, icmp_type=it)
            for a, b, p, sp, dp, it in product(src, dst, protos, sports, dports, icmps)]


def _std(name: str, kind: str | None) -> bool:
    if kind:
        return kind == "standard"
    return name.isdigit() and (int(name) < 100 or 1300 <= int(name) < 2000)


def acls(lines: list[str]) -> tuple[dict[str, list[tuple[str, AclRule | None]]], list[tuple[str, str, str]]]:
    """``({acl name: [(ace text, rule|None)]}, [(iface, acl, in|out)])`` from block-style running-config text."""
    lists: dict[str, list[tuple[str, AclRule | None]]] = {}
    binds: list[tuple[str, str, str]] = []
    head: list[str] = []
    for raw in lines:
        st = " ".join(raw.split())
        if not st or st.startswith("!"):
            continue
        w = st.split()
        if not raw.startswith(" "):
            head = w
            if w[:2] == ["ip", "access-list"] and len(w) >= 3:
                lists.setdefault(w[-1], [])
            elif w[0] == "access-list" and len(w) >= 3 and w[1].isdigit():
                ace = " ".join(w[2:])
                lists.setdefault(w[1], []).append((ace, parse_ace(w[2:], _std(w[1], None))))
            continue
        if head[:2] == ["ip", "access-list"] and len(head) >= 3:
            kind = head[2] if head[2] in ("standard", "extended") else None
            lists[head[-1]].append((st, parse_ace(w, _std(head[-1], kind))))
        elif head[:1] == ["interface"] and len(head) == 2 and w[:2] == ["ip", "access-group"] and len(w) == 4 \
                and w[3] in ("in", "out"):
            binds.append((head[1], w[2], w[3]))
    return lists, binds


def _vrp_words(rule: list[str], basic: bool) -> list[str] | None:
    """``rule [N] permit|deny [proto] [source A W|any] [destination B W|any] [source-port|destination-port eq P]
    [icmp-type T]`` -> the IOS ACE words parse_ace reads; None for anything else (never matches)."""
    w = rule[2:] if len(rule) > 1 and rule[1].isdigit() else rule[1:]
    if not w or w[0] not in ("permit", "deny"):
        return None
    act, rest = w[0], w[1:]
    proto = "ip" if basic or not rest or rest[0] in ("source", "destination") else rest.pop(0)
    part = {"source": ["any"], "destination": ["any"], "source-port": [], "destination-port": [], "icmp-type": []}
    i = 0
    while i < len(rest):
        k = rest[i]
        if k in ("source", "destination") and i + 1 < len(rest):
            if rest[i + 1] == "any":
                part[k], i = ["any"], i + 2
            elif i + 2 < len(rest) and (rest[i + 2] == "0" or rest[i + 2].count(".") == 3):
                part[k] = ["host", rest[i + 1]] if rest[i + 2] in ("0", "0.0.0.0") else rest[i + 1:i + 3]
                i += 3
            else:
                part[k], i = ["host", rest[i + 1]], i + 2
        elif k in ("source-port", "destination-port") and rest[i + 1:i + 2] == ["eq"] and i + 2 < len(rest):
            part[k], i = ["eq", rest[i + 2]], i + 3
        elif k == "icmp-type" and i + 1 < len(rest):
            part[k], i = [rest[i + 1]], i + 2
        else:
            return None
    if basic:
        return [act, *part["source"]]
    return [act, proto, *part["source"], *part["source-port"], *part["destination"], *part["destination-port"],
            *part["icmp-type"]]


def vrp_acls(lines: list[str]) -> tuple[dict[str, list[tuple[str, AclRule | None]]], list[tuple[str, str, str]]]:
    """Huawei VRP: ``acl number N`` (2000-2999 basic, 3000-3999 advanced) bound by ``traffic-filter inbound|outbound
    acl N`` under an interface; same shape as :func:`acls`."""
    lists: dict[str, list[tuple[str, AclRule | None]]] = {}
    binds: list[tuple[str, str, str]] = []
    head: list[str] = []
    for raw in lines:
        w = raw.split()
        if not w or w[0].startswith("#"):
            continue
        if not raw.startswith(" "):
            head = w
            if w[:2] == ["acl", "number"] and len(w) >= 3:
                lists.setdefault(w[2], [])
            continue
        if head[:2] == ["acl", "number"] and len(head) >= 3 and w[0] == "rule":
            basic = head[2].isdigit() and int(head[2]) < 3000
            words = _vrp_words(w, basic)
            lists[head[2]].append((" ".join(w), words and parse_ace(words, basic)))
        elif head[:1] == ["interface"] and len(head) == 2 and w[:1] == ["traffic-filter"] and len(w) == 4 \
                and w[2] == "acl" and w[1] in ("inbound", "outbound"):
            binds.append((head[1], w[3], "in" if w[1] == "inbound" else "out"))
    return lists, binds


def unsupported(lines: list[str]) -> set[str]:
    """ACE lines the sim does not enforce (``remark`` lines excluded)."""
    lists, _ = acls(lines)
    return {f"{n}: {t}" for n, ents in lists.items() for t, r in ents
            if r is None and "remark" not in t.split()[:2]}


def apply(dev, lists, binds) -> None:
    """Install the console-bound ACLs; ACLs set from the node intent on other ports are left alone."""
    old = getattr(dev, "acl4_named", {})
    keep = {(n, t): r for n, ents in old.items() for t, r in ents if r is not None}
    # counters survive, but only of a rule that is still the same one (Junos names rules by position)
    named = {n: [(t, k if (k := keep.get((n, t))) is not None and k == r else r) for t, r in ents] for n, ents in lists.items()}
    dev.acl4_named = named
    for d, ifname in getattr(dev, "acl4_bound", {}):
        (dev.acl_in if d == "in" else dev.acl_out).pop(ifname, None)
    dev.acl4_bound = {}
    for ifname, name, d in binds:
        if ifname in dev.interfaces:
            dev.acl4_bound[(d, ifname)] = name
            if name in named:  # a missing list filters nothing
                (dev.acl_in if d == "in" else dev.acl_out)[ifname] = [r for _t, r in named[name] if r is not None]
                # an IPv4 list never filters IPv6: without an IPv6 filter the v6 path would fall back to this one
                (dev.acl6_in if d == "in" else dev.acl6_out).setdefault(ifname, [])


def order(lines: list[str], nos: str) -> str:
    """Entries of every IPv4 list in the order of their sequence numbers, in the text itself: what runs, what ``show`` prints and what a rebuild
    reads are then the same. An entry typed without a number goes last. IOS and EOS refuse a number that is taken; NX-OS and VRP edit that entry."""
    step, note, i = 5 if nos == "vrp" else 10, "", 0
    while i < len(lines):
        w = lines[i].split()
        i += 1
        if lines[i - 1].startswith(" ") or not (w[:2] == ["ip", "access-list"] or w[:2] == ["acl", "number"]):
            continue
        j = i
        while j < len(lines) and lines[j].startswith(" "):
            j += 1
        seen, rest, tail = {}, [], []
        for ln in lines[i:j]:
            t = ln.split()
            if nos == "vrp" and t[:1] == ["rule"]:
                t = t[1:]
            if t[1:2] and t[0].isdigit() and t[1] in ("permit", "deny", "remark"):
                n = int(t[0])
                if n in seen and nos in ("ios", "eos"):
                    note = "% Duplicate sequence number\n"
                    continue
            elif t[:1] and t[0] in ("permit", "deny", "remark"):
                n = (max(seen, default=0) // step + 1) * step
            else:
                (tail if seen else rest).append(ln)
                continue
            seen[n] = ln
        if seen:
            lines[i:j] = [*rest, *(seen[n] for n in sorted(seen)), *tail]
        i = j
    return note


def sync(s) -> str:
    """Re-derive the device's IPv4 ACLs from its running config; a note for ACEs typed but not simulated."""
    dev = s.device
    if s.runcfg is None or not hasattr(dev, "acl_in"):
        return ""
    dup = order(s.runcfg.lines, dev.nos)
    if dev.nos == "vrp":
        apply(dev, *vrp_acls(s.runcfg.lines))
        return ""
    lists, binds = acls(s.runcfg.lines)
    apply(dev, lists, binds)
    bad = unsupported(s.runcfg.lines)
    new, s.acl4_warned = bad - getattr(s, "acl4_warned", set()), bad
    return dup + "".join(f"% NetGeo: ACE not simulated (never matches) - {b}\n" for b in sorted(new))


def matches(dev, name: str, ace: str) -> int:
    """Hit counter of one ACE (``show access-lists``)."""
    return next((r.hits for t, r in getattr(dev, "acl4_named", {}).get(name, ()) if t == ace and r is not None), 0)


def bound(dev, ifname: str) -> tuple[str | None, str | None]:
    """(inbound, outbound) ACL names applied to ``ifname`` from the console."""
    b = getattr(dev, "acl4_bound", {})
    return b.get(("in", ifname)), b.get(("out", ifname))
