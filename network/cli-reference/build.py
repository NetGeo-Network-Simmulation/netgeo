#!/usr/bin/env python3
"""Compile src/<dialect>.txt (indented outline) into <dialect>.json (schema in README.md).

Outline grammar, one node per line, two spaces per level:
  keyword | help                      kind=keyword
  <name:type> | help                  kind=arg   (type may be `enum:a,b,c`, `int:1-4094`)
  name=type | help                    kind=arg, RouterOS key=value argument (type as above)
  {list}                              RouterOS menu: add/set/remove/enable/disable/comment/print/export verbs;
                                      child nodes starting with `=` (=address=ipv4-prefix) become add/set arguments
Directives: @dialect NAME, @mode NAME [extends OTHER], @src URL (for following top-level nodes),
            @alias SRC -> A,B (clone children of top-level node SRC under new top-level nodes)
"""
import json, re, sys
from pathlib import Path

HERE = Path(__file__).parent
VERBS = [("add", "create an entry"), ("set", "change an entry"), ("remove", "delete an entry"),
         ("enable", "enable an entry"), ("disable", "disable an entry"), ("comment", "set an entry comment"),
         ("print", "show entries"), ("export", "dump the menu as commands")]
PRINT_OPTS = [("detail", "full property listing"), ("count-only", "only the entry count"),
              ("terse", "one line per entry"), ("where", "filter by property"), ("as-value", "machine-readable output")]


def node(name, kind="keyword", help="", typ=None, src=None):
    n = {"name": name, "kind": kind}
    if typ:
        n["type"] = typ
        if typ.startswith("enum:"):
            n["type"], n["enum"] = "enum", typ[5:].split(",")
    if help:
        n["help"] = help
    if src:
        n["source_url"] = src
    return n


def parse_tok(tok, help, src):
    m = re.fullmatch(r"<([^:>]+):(.+)>", tok)
    if m:
        return node(m[1], "arg", help, m[2], src)
    m = re.fullmatch(r"=?([^=\s]+)=(\S+)", tok)
    if m:
        return node(m[1], "arg", help, m[2], src)
    return node(tok, "keyword", help, None, src)


def verbs(args):
    out = []
    for v, h in VERBS:
        n = node(v, help=h)
        ch = []
        if v in ("set", "remove", "enable", "disable", "comment"):
            ch.append(node("numbers", "arg", "entry numbers, ids or [ find ... ]", "item-ref"))
        if v in ("add", "set"):
            ch += [dict(a) for a in args]
        if v == "print":
            ch += [node(o, help=oh) for o, oh in PRINT_OPTS]
        if ch:
            n["children"] = ch
        out.append(n)
    return out


def build(path):
    doc = {"schema": 1, "dialect": None, "modes": {}}
    mode = stack = None
    src = None
    extends = {}
    for raw in path.read_text().splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        if raw.startswith("@"):
            d, _, rest = raw[1:].partition(" ")
            if d == "dialect":
                doc["dialect"] = rest.strip()
            elif d == "mode":
                parts = rest.split()
                mode = {"children": []}
                doc["modes"][parts[0]] = mode
                if len(parts) == 3:
                    extends[parts[0]] = parts[2]
                stack, src = [(-1, mode)], None
            elif d == "src":
                src = rest.strip()
            elif d == "alias":
                a, _, bs = rest.partition("->")
                a = a.strip()
                base = next(c for c in mode["children"] if c["name"] == a)
                for b in bs.split(","):
                    c = json.loads(json.dumps(base))
                    c["name"] = b.strip()
                    c["help"] = {"delete": "remove a statement", "activate": "re-enable a statement",
                                 "deactivate": "disable a statement"}.get(c["name"], c.get("help", ""))
                    mode["children"].append(c)
            continue
        depth = (len(raw) - len(raw.lstrip(" "))) // 2
        line = raw.strip()
        macro = line.endswith("{list}")
        text, _, help = line.removesuffix("{list}").strip().partition(" | ")
        n = parse_tok(text, help.strip(), src if depth == 0 else None)
        while stack[-1][0] >= depth:
            stack.pop()
        stack[-1][1].setdefault("children", []).append(n)
        stack.append((depth, n))
        if macro:
            n["_list"] = True
    def finish(n):
        for c in n.get("children", []):
            finish(c)
        if n.pop("_list", None):
            kids = n.pop("children", [])
            args = [c for c in kids if c["kind"] == "arg"]
            n["children"] = [c for c in kids if c["kind"] != "arg"] + verbs(args)
    for m in doc["modes"].values():
        finish(m)
    for name, base in extends.items():
        doc["modes"][name]["extends"] = base
    return doc


if __name__ == "__main__":
    for f in sorted((HERE / "src").glob("*.txt")):
        d = build(f)
        (HERE / (f.stem + ".json")).write_text(json.dumps(d, indent=1, ensure_ascii=False) + "\n")
        print(f.stem, sum(1 for _ in re.finditer(r'"name"', json.dumps(d))), "nodes")
