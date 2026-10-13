"""Offline oracle for the SR Linux flat config: every ``set / ...`` line must be a real, writable
path in Nokia's own YANG models (nokia/srlinux-yang-models, BSD-3-Clause), with enum, boolean
and identityref values from the model. No image, no podman.

This checks SHAPE only: names, list keys, config-vs-state, enum values. It does not run the
models' `must` constraints (those need a device) and does not check number ranges or patterns.
A green run therefore means "no invented syntax", not "the box will commit it".

Needs two optional things, otherwise the whole module SKIPs with the reason:
  pip install -r backend/requirements-yang.txt          # pyang
  git clone --depth 1 --branch v26.7.2 https://github.com/nokia/srlinux-yang-models <dir>
  NETGEO_SRL_YANG_DIR=<dir> pytest tests/test_srl_yang.py
Set NETGEO_SRL_YANG_REQUIRED=1 (CI) to turn a missing oracle into a failure. The clone is the
target release in config-gen/targets.yaml (srl.version); bump both together.
"""
from __future__ import annotations

import os
import shlex
from pathlib import Path

import pytest

from app.services import configgen
from tests.test_configgen_golden import _GOLDEN, _node, _rich_node


def _skip(reason: str):
    if os.environ.get("NETGEO_SRL_YANG_REQUIRED"):
        pytest.fail(f"SR Linux YANG oracle required but unavailable: {reason}")
    pytest.skip(reason)


def _kids(node):
    """Data children, with choice/case flattened."""
    out = []
    for c in getattr(node, "i_children", None) or []:
        out += _kids(c) if c.keyword in ("choice", "case") else [c]
    return out


class Schema:
    def __init__(self, root: Path):
        from pyang import context, repository

        dirs = [str(d) for d in (*root.rglob("*"), root) if d.is_dir() and ".git" not in d.parts]
        ctx = context.Context(repository.FileRepository(os.pathsep.join(dirs), use_env=False))
        ctx.strict = False
        for f in sorted(root.rglob("srl_nokia*.yang")):
            ctx.add_module(str(f), f.read_text(encoding="utf-8"))
        ctx.validate()  # leaves XPATH_* warnings in ctx.errors; the tree is still built
        self.mods = [m for m in ctx.modules.values() if m.keyword == "module"]
        self.top = [c for m in self.mods for c in _kids(m)]
        self.identities = {i.arg for m in self.mods for i in m.search("identity")}

    def _allowed(self, t):
        """Allowed values for a type statement, or None when the check does not constrain it."""
        if t.arg == "enumeration":
            return {e.arg for e in t.search("enum")}
        if t.arg == "boolean":
            return {"true", "false"}
        if t.arg == "identityref":
            return self.identities
        if t.arg == "union":
            parts = [self._allowed(m) for m in t.search("type")]
            return None if None in parts else set().union(*parts)
        td = getattr(t, "i_typedef", None)
        return self._allowed(td.search_one("type")) if td is not None else None

    def check(self, line: str) -> str | None:
        """None if ``line`` is a valid ``set /`` statement, else why not."""
        toks = shlex.split(line)
        if toks[:2] != ["set", "/"]:
            return "not a `set /` line"
        toks, nodes, i, path = toks[2:], self.top, 0, []
        while i < len(toks):
            child = next((c for c in nodes if c.arg == toks[i]), None)
            if child is None or child.keyword not in ("container", "list", "leaf", "leaf-list"):
                return f"unknown node {toks[i]!r} under /{'/'.join(path)}"
            if getattr(child, "i_config", True) is False:
                return f"{toks[i]!r} is operational state, not configuration"
            path.append(child.arg)
            i += 1
            if child.keyword == "container":
                nodes = _kids(child)
            elif child.keyword == "list":
                keys = child.search_one("key").arg.split()
                if i + len(keys) > len(toks):
                    return f"list {child.arg!r} needs its key {keys}"
                i += len(keys)
                nodes = _kids(child)
            else:  # leaf / leaf-list end the statement
                if i >= len(toks):
                    return f"leaf {child.arg!r} has no value"
                values = toks[i:]
                if child.keyword == "leaf-list" and values[0] == "[":
                    if values[-1] != "]":
                        return "unterminated [ ] list"
                    values = values[1:-1]
                elif child.keyword == "leaf" and len(values) != 1:
                    return f"leaf {child.arg!r} takes one value, got {values}"
                allowed = self._allowed(child.search_one("type"))
                bad = [v for v in values if allowed is not None and v not in allowed]
                return f"{child.arg!r}: {bad[0]!r} is not one of the model's values" if bad else None
        return None

    def errors(self, text: str) -> list[str]:
        return [f"{ln}  <- {e}" for ln in text.splitlines()
                if ln.strip() and not ln.startswith("#") and (e := self.check(ln))]


@pytest.fixture(scope="module")
def schema() -> Schema:
    try:
        import pyang  # noqa: F401
    except ImportError:
        _skip("pyang is not installed (pip install -r backend/requirements-yang.txt)")
    raw = os.environ.get("NETGEO_SRL_YANG_DIR")
    if not raw:
        _skip("NETGEO_SRL_YANG_DIR not set (clone nokia/srlinux-yang-models at the tag in targets.yaml)")
    root = Path(raw)
    if not (root / "srlinux-yang-models" / "srl_nokia").is_dir() and not (root / "srl_nokia").is_dir():
        _skip(f"{root} holds no srl_nokia/ models")
    return Schema(root)


def _ipvpn(node):
    node.nos_type = "ixr-6e"  # a chassis with the ipvpn feature, so the bgp-ipvpn / bgp-vpn lines are rendered
    return node


@pytest.mark.parametrize("golden", ["pe1.cfg", "pe1-ixr-6e.cfg"])  # the second one carries the L3VPN lines
def test_golden_passes_the_yang_models(schema, golden):
    assert schema.errors((_GOLDEN / "srl" / golden).read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("make", [lambda: _rich_node("srl"), lambda: _ipvpn(_rich_node("srl")),
                                  lambda: _node("leaf-evpn-vxlan", "x")])
def test_other_intents_pass_the_yang_models(schema, make):
    assert schema.errors(configgen.render(make(), "srl")) == []


@pytest.mark.parametrize("bad", [
    "set / network-instance default protocols ospf instance X admin-state enabled",  # not an enum value
    "set / network-instance default protocols bgp autonomous_system 65000",  # misspelt leaf
    "set / network-instance default protocols ospf instance X version ospf-v9",  # not an identity
    "set / interface ethernet-1/1 subinterface 0 ipv4 address",  # list without its key
    "set / interface ethernet-1/1 oper-state up",  # state, not config
    "set / system name hostname R1",  # an IOS-ism
    "set / interface ethernet-1/1 admin-state",  # leaf without value
])
def test_the_validator_rejects_invented_syntax(schema, bad):
    assert schema.check(bad), bad


def test_the_validator_accepts_the_docs_examples(schema):
    for good in (
        "set / network-instance default protocols bgp neighbor 192.168.11.1 peer-group headquarters1",  # BGP guide 26.7
        "set / network-instance default protocols bgp import-policy [ policy01 ]",  # route-policies guide 26.7
        "set / network-instance black type ip-vrf",  # network-instances guide 26.7
        "set / interface ethernet-1/2 mtu 1500",  # interfaces guide 26.7
    ):
        assert schema.check(good) is None, good
