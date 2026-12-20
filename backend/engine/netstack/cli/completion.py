"""Non-mutating command completion over the live CLI dialect trees.

The line editors in the web console and Telnet bridge both call this module
through :meth:`engine.netstack.cli.CliSession.complete`. Candidates come from
the same tables and schema walkers that dispatch commands; this module only
projects the next token and never executes a line.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from engine.netstack.cli import iosxe, junos, refdata, routeros
from engine.netstack.cli.iosxe import Err, _pats, _slot, _walk

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession


@dataclass(frozen=True)
class Completion:
    replace_start: int
    replace_end: int
    insert_text: str
    items: tuple[str, ...]
    help_text: str = ""

    def as_dict(self) -> dict:
        return {
            "replace_start": self.replace_start,
            "replace_end": self.replace_end,
            "insert_text": self.insert_text,
            "items": list(self.items),
            "help_text": self.help_text,
        }


# The generic Cisco/FRR path does not maintain a Pattern table, so this small
# tree mirrors the branches implemented by CliSession._cisco / _cisco_config.
_FRR_EXEC = _pats([
    ("enable", "enable", "user"),
    ("disable", "disable", "priv"),
    ("configure terminal", "conf", "priv"),
    ("show version", "show", "user"),
    ("show running-config", "show", "priv"),
    ("show ip interface brief", "show", "user"),
    ("show interfaces", "show", "user"),
    ("show ip route", "show", "user"),
    ("show ip ospf neighbor", "show", "user"),
    ("show ip bgp summary", "show", "user"),
    ("show arp", "show", "user"),
    ("ping <dst> <rest...>", "ping", "user"),
    ("traceroute <dst> <rest...>", "trace", "user"),
    ("write memory", "write", "priv"),
    ("copy running-config startup-config", "write", "priv"),
])
_FRR_CFG = _pats([
    ("interface <if>", "iface", "g"),
    ("ip address <rest...>", "addr", "if"),
    ("ip route <rest...>", "route", "g"),
    ("ipv6 route <rest...>", "route6", "g"),
    ("ip default-gateway <rest...>", "gw", "g"),
    ("hostname <name>", "hostname", "g"),
    ("router ospf <rest...>", "ospf", "g"),
    ("router bgp <rest...>", "bgp", "g"),
    ("route-map <rest...>", "route-map", "g"),
    ("vrf <rest...>", "vrf", "g"),
    ("description <rest...>", "description", "if"),
    ("shutdown", "shutdown", "if"),
    ("no shutdown", "no-shutdown", "if"),
    ("exit", "exit", "g if"),
    ("end", "end", "g if"),
])


def _word_span(line: str, cursor: int) -> tuple[int, int, list[str], str]:
    cursor = max(0, min(cursor, len(line)))
    start = cursor
    while start and not line[start - 1].isspace():
        start -= 1
    end = cursor
    while end < len(line) and not line[end].isspace():
        end += 1
    return start, end, line[:start].split(), line[start:cursor]


def _matches(items: list[str] | tuple[str, ...], prefix: str) -> list[str]:
    low = prefix.lower()
    return sorted({item for item in items if item.lower().startswith(low)})


def _lcp(items: list[str]) -> str:
    prefix = items[0] if items else ""
    for item in items[1:]:
        while prefix and not item.lower().startswith(prefix.lower()):
            prefix = prefix[:-1]
    return prefix


def _result(
    line: str,
    cursor: int,
    candidates: list[str] | tuple[str, ...],
    *,
    trigger: str,
    help_text: str = "",
    append_space: bool = True,
) -> Completion:
    start, end, _words, prefix = _word_span(line, cursor)
    items = _matches(candidates, prefix)
    help_text = _help(help_text, items, trigger)
    if trigger == "question":
        return Completion(start, end, "", tuple(items), help_text)
    if not items:
        return Completion(start, end, "", (), help_text)
    if len(items) == 1:
        completion = items[0]
        if len(completion) < len(prefix):
            completion = ""
        elif append_space:
            completion += " "
        elif len(completion) == len(prefix):
            completion = ""
    else:
        completion = _lcp(items)
        if len(completion) <= len(prefix):
            completion = ""
    return Completion(start, end, completion, tuple(items), help_text)


def _help(text: str, items: list[str], trigger: str) -> str:
    if trigger != "question":
        return ""
    if text:
        return text if text.endswith("\n") else text + "\n"
    return "Possible completions:\n" + "".join(f"  {item}\n" for item in items)


def _patterns(
    s: CliSession,
    line: str,
    cursor: int,
    pats,
    *,
    trigger: str,
    help_text: str = "",
    interface_slots: bool = False,
) -> Completion:
    start, _end, context, _prefix = _word_span(line, cursor)
    negated = bool(context and s.mode.startswith("config") and context[0].lower() == "no")
    if negated:
        context = context[1:]
    try:
        cands, _canon = _walk(pats, context)
    except Err:
        return Completion(start, cursor, "", (), "")
    items: set[str] = set()
    for p in cands:
        token = _slot(p, len(context))
        if token is None:
            continue
        if token in ("<if>", "<ifraw>") and interface_slots:
            items.update(s.device.interfaces)
        elif token[0] != "<":
            items.add(token)
    if not negated and not context and s.mode.startswith("config"):
        items.add("no")
    # A unique option whose pattern has no further token is complete as typed.
    has_more = any(
        _slot(p, len(context) + 1) is not None
        for p in cands
        if (tok := _slot(p, len(context))) is not None and tok[0] != "<"
    )
    return _result(
        line,
        cursor,
        sorted(items),
        trigger=trigger,
        help_text=help_text,
        append_space=has_more,
    )


def _frr_mode(s: CliSession) -> str:
    """refdata mode of an FRR session: router sub-blocks are ``config-router-<proto>``."""
    head = s.stack[0][1].split() if s.mode == "config-sub" and s.stack else []
    return f"config-router-{head[1]}" if head[:1] == ["router"] and len(head) > 1 else s.mode


def _frr(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    mode = _frr_mode(s)
    if mode.startswith("config-router-"):
        _start, _end, context, _prefix = _word_span(line, cursor)
        if context and context[0].lower() == "no":
            context = context[1:]
        names = [n["name"] for n in refdata.children("frr", mode, context) or [] if n["kind"] == "keyword"]
        return _result(line, cursor, names + ([] if context else ["exit", "end", "no"]), trigger=trigger)
    if s.mode in ("exec", "priv"):
        pats = [p for p in _FRR_EXEC if s.mode != "exec" or "user" in p.ctxs]
        return _patterns(s, line, cursor, pats, trigger=trigger, interface_slots=True)
    pats = [p for p in _FRR_CFG if "g" in p.ctxs or s.mode == "config-if" and "if" in p.ctxs]
    return _patterns(s, line, cursor, pats, trigger=trigger, interface_slots=True)


def _ios(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    pats = iosxe._pats_for(s, s.mode != "exec", listing=True)
    _start, _end, _context, _prefix = _word_span(line, cursor)
    help_text = ""
    if trigger == "question":
        try:
            help_text = iosxe._help(s, line[:cursor])
        except iosxe.CliErr:
            help_text = ""
    result = _patterns(
        s, line, cursor, pats, trigger=trigger, help_text=help_text, interface_slots=True
    )
    return result


def _junos_schema(
    schema: dict | None,
    context: list[str],
    prefix: str,
    interface_names: list[str],
) -> tuple[list[str], bool]:
    """Walk keyword/argument counts through a Junos schema."""
    if schema is None:
        return [], False
    arg_left = 0
    pending: dict | None = None
    last_kw = ""
    for i, token in enumerate(context):
        if arg_left:
            arg_left -= 1
            if arg_left == 0:
                schema, pending = pending, None
            continue
        try:
            kw, ent = junos._lookup(schema, token, i)
        except junos.JErr:
            return [], False
        if ent is None:
            if "*" not in schema:
                return [], False
            return [], True
        last_kw = kw
        count, children = ent
        if count > 0:
            pending, arg_left = children, count
        else:
            schema = children
    if arg_left:
        values = {
            "family": ["ethernet-switching", "inet", "inet6"],
            "interface-mode": ["access", "trunk"],
        }.get(last_kw, [])
        return _matches(values, prefix), False
    names = [k for k in schema if k not in ("*", "<name>")]
    if "<name>" in schema:
        names += [name for name in interface_names if name.lower().startswith(prefix.lower())]
    return _matches(names, prefix), bool(schema.get("*"))


def _junos(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    start, _end, context, prefix = _word_span(line, cursor)
    pipe_at = None
    quoted = False
    for i, char in enumerate(line[:start]):
        if char == '"':
            quoted = not quoted
        elif char == "|" and not quoted:
            pipe_at = i
    if pipe_at is not None and not line[pipe_at + 1 : start].split():
        return _result(line, cursor, list(junos._PIPES), trigger=trigger)
    if s.mode != "config":
        return _patterns(
            s, line, cursor, junos.OP, trigger=trigger, interface_slots=True
        )
    verbs = [v for v in junos._CFG_VERBS if v.startswith(prefix.lower())] if not context else []
    if not context:
        return _result(line, cursor, verbs, trigger=trigger)
    verb = next((v for v in junos._CFG_VERBS if v.startswith(context[0].lower())), "")
    if not verb:
        return Completion(start, cursor, "", (), "")
    if len(context) == 1 and trigger == "question":
        return _result(line, cursor, verbs or [verb], trigger=trigger)
    if verb not in junos.VERBS:
        return Completion(start, cursor, "", (), "")
    schema = junos._sch_after(s.j.edit)
    names, _open = _junos_schema(schema, context[1:], prefix, list(s.device.interfaces))
    return _result(line, cursor, names, trigger=trigger)


def _routeros(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    start, end, context, prefix = _word_span(line, cursor)
    key, sep, value = prefix.partition("=")
    interface_args = {
        "bridge", "default-name", "in-interface", "interface", "interfaces",
        "out-interface", "vrf-interface",
    }
    yes_no_args = {
        "always-compare-med", "arp-inspection", "dhcp-snooping", "disabled",
        "fast-forward", "igmp-snooping", "ignore-as-path-len", "ip-source-guard",
        "mrvp", "multicast-querier", "multicast-router", "multipath",
        "no-summaries", "passive", "ra-guard", "suppress-hw-offload", "use-bfd",
        "vlan-filtering",
    }
    if sep and key.lower() in interface_args:
        virtual = routeros._virtual_names(s) if s.runcfg is not None else set()
        names = sorted({*s.device.interfaces, *virtual})
        answer = _result(value, len(value), names, trigger=trigger)
        value_at = start + len(key) + 1
        return Completion(
            value_at + answer.replace_start,
            end,
            answer.insert_text,
            answer.items,
            answer.help_text,
        )
    if sep and key.lower() in yes_no_args:
        answer = _result(value, len(value), ["no", "yes"], trigger=trigger)
        value_at = start + len(key) + 1
        return Completion(
            value_at + answer.replace_start,
            end,
            answer.insert_text,
            answer.items,
            answer.help_text,
        )
    path = () if context and context[0].startswith("/") else tuple(
        s.menu.lstrip("/").split() if s.menu else ()
    )
    verb_at: int | None = None
    for i, token in enumerate(context):
        chunks = [c for c in token.split("/") if c]
        for chunk in chunks:
            menus, commands = routeros._children(path)
            hit = routeros._pick(chunk, menus + commands)
            if len(hit) != 1:
                return Completion(start, cursor, "", (), "")
            if hit[0] in commands:
                verb_at = i
                break
            path += (hit[0],)
        if verb_at is not None:
            break
    if verb_at is not None:
        verb_tokens = context[verb_at].split("/")
        verb = routeros._pick(verb_tokens[-1], routeros._ALL_VERBS)
        if len(verb) != 1:
            return Completion(start, cursor, "", (), "")
        menu = routeros.MENUS.get(path)
        candidates = list(menu.props or ()) if menu and verb[0] in ("add", "set") else []
        if verb[0] == "print":
            candidates = ["count-only", "detail", "where"]
        if verb[0] == "export":
            candidates = ["terse", "verbose"]
        if verb[0] in ("add", "set"):
            candidates = [f"{prop}=" for prop in candidates]
            return _result(line, cursor, candidates, trigger=trigger, append_space=False)
        return _result(line, cursor, candidates, trigger=trigger)
    menus, commands = routeros._children(path)
    return _result(line, cursor, menus + commands, trigger=trigger)


def _describe(s: CliSession, line: str, cursor: int, answer: Completion) -> Completion:
    """Add reference help to a ``?`` answer and list real-NOS commands the simulator lacks."""
    name = s.dialect.name
    dialect = {"iosxe": "iosxe", "junos": "junos", "mikrotik": "routeros"}.get(name) or (
        "frr" if s.device.nos == "frr" else "")
    if not dialect:
        return answer
    _start, _end, context, prefix = _word_span(line, cursor)
    if name == "mikrotik":
        if "=" in prefix or "|" in context:
            return answer
        if not (context and context[0].startswith("/")) and s.menu:
            context = s.menu.lstrip("/").split() + context
        context = [c for chunk in context for c in chunk.split("/") if c and "=" not in c]
        mode = "root"
    elif name == "junos":
        if "|" in context or (s.mode == "config" and s.j.edit):
            return answer
        mode = s.mode
    else:
        mode = _frr_mode(s) if dialect == "frr" else s.mode
        if mode.startswith("config") and context and context[0].lower() == "no":
            context = context[1:]
    nodes = refdata.children(dialect, mode, context)
    if not nodes:
        return answer
    ref = {}
    for n in nodes:
        if n["kind"] == "keyword":
            ref[n["name"]] = n.get("help", "")
        elif name == "mikrotik" and n["name"] != "numbers":
            ref[n["name"] + "="] = n.get("help", "")
    ref = {k: v for k, v in ref.items() if k.lower().startswith(prefix.lower())}
    have = {item.lower() for item in answer.items}
    lines = answer.help_text.splitlines()
    rows = [ln.strip() for ln in lines if ln.startswith("  ")]
    extra = [k for k in sorted(ref) if k.lower() not in have]
    if not rows and not extra:
        return answer
    width = min(24, max([len(k) for k in ref] + [len(r) for r in rows], default=0))
    out = [ln for ln in lines if not ln.startswith("  ")] or ["Possible completions:"]
    ros = name == "mikrotik"   # RouterOS prints `name -- description`; an argument we have no text for gets its own words
    sep = " -- " if ros else "  "
    from engine.netstack.cli.rosext import (
        NOT_SIMULATED,  # refused menus stay marked (RC24)
    )
    for key in rows:
        text = ref.get(key, "") or (key.rstrip("=").replace(".", " ").replace("-", " ") if ros and key.endswith("=") else "")
        if ros and (*context, key) in NOT_SIMULATED:
            text = f"{text} (not simulated)".strip()
        out.append(f"  {key:<{width}}{sep}{text}".rstrip() if text else f"  {key}")
    for key in extra:
        out.append(f"  {key:<{width}}{sep}{ref[key]} (not simulated)".rstrip())
    return Completion(answer.replace_start, answer.replace_end, answer.insert_text, answer.items,
                      "\n".join(out) + "\n")


def complete(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    """Complete ``line`` at ``cursor`` without changing console state."""
    answer = _complete(s, line, cursor, trigger)
    if trigger != "question":
        return answer
    answer = _describe(s, line, cursor, answer)
    name = s.dialect.name
    if name in ("junos", "linux-host", "windows-host"):
        return answer
    text = answer.help_text.removeprefix("Possible completions:\n")     # a Junos heading; the others print bare rows
    if not text.strip():
        text = "Error: Unrecognized command\n" if name == "vrp" else "% Unrecognized command\n"
    return replace(answer, help_text=text)


# Dialects that answer ``<command> ?`` themselves; the console keys just have to ask them.
_SELF_HELP = frozenset({"eos", "nxos", "iosxr", "vrp", "fortios", "panos", "vyos"})


def _ask(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    """Tab and ``?`` from the dialect's own help, which lists the next words and never executes."""
    start, _end, context, _prefix = _word_span(line, cursor)
    words = [row.split()[0] for row in s.dialect.run(s, line[:start] + "?").splitlines() if row.startswith("  ") and row.strip()]
    items = [w for w in words if w[0] != "<" and not w.isupper() and not w.startswith("A.B.")]  # not WORD, <1-4094>, A.B.C.D
    if context and context[-1].lower() in ("interface", "interfaces") and len(items) < len(words):
        items += s.device.interfaces
    help_text = s.dialect.run(s, line[:cursor] + "?") if trigger == "question" else ""
    return _result(line, cursor, items, trigger=trigger, help_text=help_text)


def _table(rows, context: list[str]) -> list[str]:
    n = len(context)
    return [r[n] for r in rows if len(r) > n and list(r[:n]) == context]


_SROS_OPER = [("edit-config", m) for m in ("exclusive", "global", "private", "read-only")] + [
    ("configure", m) for m in ("exclusive", "global", "private", "read-only")] + [
    ("admin", "save"), ("admin", "show", "configuration"), ("info", "flat"), ("ping",), ("traceroute",), ("logout",)]
_SROS_CAND = [("commit",), ("validate",), ("compare",), ("discard",), ("rollback",), ("info", "flat"), ("delete",), ("top",),
              ("back",), ("exit", "all"), ("quit-config",), ("pwc",)]
_SRL_RUN = [("enter", "candidate", k) for k in ("exclusive", "private", "shared")] + [
    ("enter", "running"), ("info", "from", "running"), ("info", "from", "state"), ("info", "flat"), ("ping",), ("traceroute",), ("save", "startup"),
    ("quit",)]
_SRL_CAND = [("commit", "now"), ("commit", "stay"), ("commit", "validate"), ("discard", "now"), ("discard", "stay"), ("diff", "flat"),
             ("set",), ("delete",)]


def _nokia(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    """SR OS MD-CLI / SR Linux: their verbs, the show tables, and in a candidate the schema below the working context."""
    from engine.netstack.cli import pathcfg, srl, sros

    cli, sr_os = (sros, True) if s.dialect.name == "sros" else (srl, False)
    _start, _end, context, _prefix = _word_span(line, cursor)
    cand = s.mode == "candidate"
    if sr_os:
        rows = _SROS_CAND if cand else _SROS_OPER
    else:
        rows = _SRL_RUN + (_SRL_CAND if cand else [])
    if not (sr_os and cand and s.impl):     # implicit `configure` mode refuses the operational region
        rows = [*rows, *cli._SHOW]
    items = _table(rows, context)
    verbs = ("delete", "discard", "info") if sr_os else ("set", "delete", "info")
    path = context[1:] if context[:1] and context[0] in verbs else context
    if cand and (sr_os or not context or path is not context or not items):
        absolute = path[:1] == ["/"]
        toks = pathcfg.tokens(" ".join(path[1:] if absolute else path))
        node = cli.CFG.root if absolute else cli._node(s, s.sctx) if sr_os else cli._node(s.sctx)
        items += cli.CFG.next_words(toks, node)
    return _result(line, cursor, items, trigger=trigger)


def _complete(s: CliSession, line: str, cursor: int, trigger: str) -> Completion:
    if trigger not in ("tab", "question", "double_tab"):
        raise ValueError("invalid completion trigger")
    if "\n" in line or "\r" in line:
        raise ValueError("completion accepts one line")
    name = s.dialect.name
    if name in ("linux-host", "windows-host"):    # simulated host shells: tables in hostcomp
        from engine.netstack.cli import hostcomp

        return hostcomp.complete(s, line, cursor, trigger)
    if name == "iosxe":
        return _ios(s, line, cursor, trigger)
    if name == "junos":
        return _junos(s, line, cursor, trigger)
    if name == "mikrotik":
        return _routeros(s, line, cursor, trigger)
    if name in _SELF_HELP:
        return _ask(s, line, cursor, trigger)
    if name in ("sros", "srl"):
        return _nokia(s, line, cursor, trigger)
    return _frr(s, line, cursor, trigger)     # FRR and the generic command set (NetGeo OS, ZXR)
