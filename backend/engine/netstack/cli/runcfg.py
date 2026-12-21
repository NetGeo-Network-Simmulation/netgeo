"""Running-config text store shared by every console dialect (Slice 3.2).

The console's running-config view is the text config-gen rendered for the node;
statements typed or pasted in config mode are checked against the *shapes* of the
statements config-gen emits (derived from the template source, see
``configgen.console_shapes``) and merged into that text:

- a statement already present in its context is a no-op (render -> paste -> render
  is identical),
- a new one is inserted at the end of its block (or the end of the file),
- an unknown line is refused by the dialect with its own error style.

Context (block nesting) comes from the shape's template indentation, not from the
whitespace the user typed, so a paste that lost its indentation still lands right.
Block-style dialects (IOS, EOS, VRP, FRR, ...) push/pop a context stack; flat
dialects (Junos ``set``, SR OS ``/configure``, RouterOS ``/menu add``) never push.

ponytail: statement-level only, no semantic validation of arguments (an address
that is not an address is accepted if the keywords match) and no sim-state effect.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Shape:
    indent: int      # leading spaces of the statement in the template (= nesting depth)
    pattern: str     # regex over the stripped statement; arguments are ``.*?``
    header: bool     # the template nests deeper lines under it (opens a block)
    lit: int         # literal characters in the pattern (most specific shape wins)
    parent: str = ""  # regex of the header this statement sits under ("" = top level)


@lru_cache(maxsize=64)
def _compiled(shapes: tuple[Shape, ...]) -> tuple[tuple[Shape, re.Pattern, re.Pattern | None], ...]:
    return tuple((s, re.compile(s.pattern), re.compile(s.parent) if s.parent else None) for s in shapes)


class RunningConfig:
    def __init__(
        self,
        text: str,
        shapes: tuple[Shape, ...],
        comment: str = "!",
        trailer: str | None = None,
        negations: tuple[str, ...] = (),
        flat_delete: str | None = None,
    ) -> None:
        self.lines = text.rstrip("\n").split("\n") if text.strip() else []
        self.shapes = shapes
        self.comment = comment
        self.trailer = trailer
        self.negations = negations      # "no" / "undo": remove a stored statement
        self.flat_delete = flat_delete  # "delete": remove every statement under a path

    # ----- reading -----------------------------------------------------------
    def text(self) -> str:
        return "\n".join(self.lines) + "\n" if self.lines else ""

    def is_comment(self, stmt: str) -> bool:
        return not stmt or stmt.startswith(self.comment)

    def match(self, stmt: str, stack: list[tuple[int, str]] | None = None) -> Shape | None:
        """Most specific shape ``stmt`` fits where ``stack`` currently is: a nested
        statement is only valid directly under the header its template nests it in."""
        hits = []
        for s, rx, parent in _compiled(self.shapes):
            if not rx.fullmatch(stmt):
                continue
            imm = False
            if parent is not None:
                above = [t for i, t in (stack or []) if i < s.indent]
                if not above or not parent.fullmatch(above[-1]):
                    continue
                imm = bool(stack) and stack[-1][0] < s.indent    # its parent is the innermost open block
            hits.append((s, imm))
        # a nested statement whose parent is open beats a same-text top-level one; of two nested shapes the one directly
        # under the innermost open block wins, then the shallower (NX-OS ``address-family`` under ``router bgp`` and again
        # under its ``neighbor``; IOS-XR under ``vrf`` and under ``router static`` / ``vrf``)
        best = max(hits, key=lambda h: (h[0].lit, bool(h[0].parent), h[1], -h[0].indent, h[0].header), default=None)
        return best[0] if best else None

    def _parse(self) -> list[tuple[int, tuple[str, ...], str]]:
        """[(line index, context, statement)] for every non-comment line."""
        out, stack = [], []
        for i, raw in enumerate(self.lines):
            stmt = raw.strip()
            if self.is_comment(stmt):
                continue
            shape = self.match(stmt, stack)
            indent = shape.indent if shape else len(raw) - len(raw.lstrip(" "))
            while stack and stack[-1][0] >= indent:
                stack.pop()
            out.append((i, tuple(s for _, s in stack), stmt))
            if shape and shape.header:
                stack.append((indent, stmt))
        return out

    def statements(self) -> set[tuple[tuple[str, ...], str]]:
        return {(ctx, stmt) for _, ctx, stmt in self._parse()}

    # ----- writing -----------------------------------------------------------
    def feed(self, stack: list[tuple[int, str]], stmt: str) -> Shape | None:
        """Accept one typed/pasted statement into ``stack`` (the caller's context).
        Returns its shape, or None when config-gen never emits such a statement."""
        shape = self.match(stmt, stack)
        if shape is None:
            return None
        while stack and stack[-1][0] >= shape.indent:
            stack.pop()
        ctx = tuple(s for _, s in stack)
        if (ctx, stmt) not in self.statements():
            self._insert(ctx, stmt, shape)
        if shape.header:
            stack.append((shape.indent, stmt))
        return shape

    def _insert(self, ctx: tuple[str, ...], stmt: str, shape: Shape) -> None:
        line = " " * shape.indent + stmt
        if not ctx:
            pos = len(self.lines)
            if self.trailer and self.lines and self.lines[-1].strip() == self.trailer:
                pos -= 1
            if stmt.startswith("interface "):
                pos = min(
                    (
                        i for i, c, s in self._parse()
                        if c == () and s.startswith(("router ", "line "))
                    ),
                    default=pos,
                )
            if pos and self.lines[pos - 1].strip() != self.comment:
                self.lines.insert(pos, self.comment)
                pos += 1
        else:
            last = max(
                (i for i, c, s in self._parse()
                 if c[: len(ctx)] == ctx or (c == ctx[:-1] and s == ctx[-1])),
                default=len(self.lines) - 1,
            )
            pos = last + 1
        self.lines.insert(pos, line)
        if (
            not ctx
            and shape.header
            and stmt.startswith("interface ")
            and pos + 1 < len(self.lines)
            and self.lines[pos + 1].strip() != self.comment
        ):
            self.lines.insert(pos + 1, self.comment)

    def negate(self, stack: list[tuple[int, str]], stmt: str) -> bool:
        """``no <stmt>`` / ``undo <stmt>``: drop the stored statement in the current
        context. False when it is not there."""
        shape = self.match(stmt, stack)
        ctx = tuple(t for i, t in stack if shape is None or i < shape.indent)
        rows = self._parse()
        at = next((i for i, c, s in rows if c == ctx and s == stmt), None)
        if at is None:
            return False
        for i in reversed([i for i, c, _ in rows if i > at and c[: len(ctx) + 1] == (*ctx, stmt)]):  # a block goes with its body
            del self.lines[i]
        del self.lines[at]
        return True

    def drop(self, stack: list[tuple[int, str]], head: str) -> bool:
        """Drop every statement of the current context that starts with ``head`` (a single-valued one being replaced)."""
        ctx = tuple(t for _, t in stack)
        gone = [i for i, c, s in self._parse() if c == ctx and s.startswith(head + " ")]
        for i in reversed(gone):
            del self.lines[i]
        return bool(gone)

    def delete_path(self, path: str) -> int:
        """Flat dialects: ``delete <path>`` drops every statement under ``path``
        (compared after the leading ``set`` / ``/configure`` keyword)."""
        gone = [i for i, _, s in self._parse() if _tail(s) == path or _tail(s).startswith(path + " ")]
        for i in reversed(gone):
            del self.lines[i]
        return len(gone)


def _tail(stmt: str) -> str:
    return stmt.split(None, 1)[1] if stmt.startswith("set ") else stmt
