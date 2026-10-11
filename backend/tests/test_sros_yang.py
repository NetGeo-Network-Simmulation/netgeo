"""Offline oracle for the SR OS MD-CLI flat config: every ``/configure ...`` line must be a real,
writable path in Nokia's own SR OS YANG models (nokia/7x50_YangModels), with list keys and
enum / boolean values from the model. No image, no router.

Same idea and same limits as ``test_srl_yang.py``: SHAPE only (names, list keys, config-vs-state,
enum values), no `must` constraints, no ranges or patterns. Green means "no invented syntax", not
"the box will commit it". MD-CLI specifics handled here: several ``leaf value`` pairs may follow
one context on one line (``address A prefix-length 30``); a list's first key is positional and
further keys are named (``route 10.0.0.0/8 route-type unicast``); leaf-lists are ``[a b]`` or one bare value.

LICENSE of the models: NOT BSD. Nokia's SROS-YANG-LICENSE grants "all interested parties a
non-exclusive license to use and distribute an unmodified copy ... in connection with the
management of Nokia's products, without a fee". So the clone below is used read-only at test time
and is never vendored into this repo.

Needs two optional things, otherwise the whole module SKIPs with the reason:
  pip install -r backend/requirements-yang.txt          # pyang
  git clone --depth 1 --branch sros_26.7.r1 https://github.com/nokia/7x50_YangModels <dir>
  NETGEO_SROS_YANG_DIR=<dir> pytest tests/test_sros_yang.py
Set NETGEO_SROS_YANG_REQUIRED=1 (CI) to turn a missing oracle into a failure. The clone is the
target release in config-gen/targets.yaml (sros.version 26.7.R1); bump both together. Loading the
22 MB combined module takes ~15 s.
"""
from __future__ import annotations

import os
import shlex
from pathlib import Path

import pytest

from app.services import configgen
from tests.test_configgen_golden import _GOLDEN, _rich_node
from tests.test_srl_yang import Schema as _SrlSchema
from tests.test_srl_yang import _kids


def _skip(reason: str):
    if os.environ.get("NETGEO_SROS_YANG_REQUIRED"):
        pytest.fail(f"SR OS YANG oracle required but unavailable: {reason}")
    pytest.skip(reason)


def _tokens(line: str) -> list[str]:
    lex = shlex.shlex(line, posix=True, punctuation_chars="[]")  # `[49.0001]` -> `[`, `49.0001`, `]`
    lex.whitespace_split = True
    return list(lex)


class Schema(_SrlSchema):  # reuses _allowed() (enum / boolean / identityref / union / typedef)
    def __init__(self, combined: Path):
        from pyang import context, repository

        yang = combined.parent.parent  # <clone>/YANG
        ctx = context.Context(repository.FileRepository(os.pathsep.join(map(str, (yang, yang / "ietf", combined.parent))), use_env=False))
        ctx.strict = False
        ctx.add_module(str(combined), combined.read_text(encoding="utf-8"))
        ctx.validate()
        mods = [m for m in ctx.modules.values() if m.keyword == "module"]
        self.top = [c for m in mods for c in _kids(m)]
        self.identities = {i.arg for m in mods for i in m.search("identity")}

    def check(self, line: str) -> str | None:
        """None if ``line`` is a valid ``/configure ...`` statement, else why not."""
        toks = _tokens(line)
        if not toks or toks[0] != "/configure":
            return "not a `/configure` line"
        toks, i, path = toks[1:], 0, ["configure"]
        nodes = _kids(next(c for c in self.top if c.arg == "configure"))
        while i < len(toks):
            child = next((c for c in nodes if c.arg == toks[i]), None)
            if child is None or child.keyword not in ("container", "list", "leaf", "leaf-list"):
                return f"unknown node {toks[i]!r} under /{'/'.join(path)}"
            if getattr(child, "i_config", True) is False:
                return f"{toks[i]!r} is operational state, not configuration"
            i += 1
            if child.keyword == "container":
                path.append(child.arg)
                nodes = _kids(child)
            elif child.keyword == "list":
                path.append(child.arg)
                keys = child.search_one("key").arg.split()
                if i >= len(toks):
                    return f"list {child.arg!r} needs its key {keys}"
                i += 1  # MD-CLI: the first key is positional, every further key is written `key-name value`
                for k in keys[1:]:
                    if toks[i:i + 1] != [k] or i + 1 >= len(toks):
                        return f"list {child.arg!r} needs its key {k!r}"
                    i += 2
                nodes = _kids(child)
            else:  # leaf / leaf-list: value(s), then more `leaf value` pairs of the same context may follow
                t = child.search_one("type")
                if t.arg == "empty":
                    continue
                if i >= len(toks):
                    return f"leaf {child.arg!r} has no value"
                if child.keyword == "leaf-list" and toks[i] == "[":
                    end = toks.index("]", i) if "]" in toks[i:] else None
                    if end is None:
                        return "unterminated [ ] list"
                    values, i = toks[i + 1:end], end + 1
                else:
                    values, i = [toks[i]], i + 1
                allowed = self._allowed(t)
                bad = [v for v in values if allowed is not None and v not in allowed]
                if bad:
                    return f"{child.arg!r}: {bad[0]!r} is not one of the model's values"
        return None


@pytest.fixture(scope="module")
def schema() -> Schema:
    try:
        import pyang  # noqa: F401
    except ImportError:
        _skip("pyang is not installed (pip install -r backend/requirements-yang.txt)")
    raw = os.environ.get("NETGEO_SROS_YANG_DIR")
    if not raw:
        _skip("NETGEO_SROS_YANG_DIR not set (clone nokia/7x50_YangModels at the tag in targets.yaml)")
    found = next(Path(raw).rglob("nokia-combined/nokia-conf.yang"), None)
    if found is None:
        _skip(f"{raw} holds no nokia-combined/nokia-conf.yang")
    return Schema(found)


def test_golden_passes_the_yang_models(schema):
    assert schema.errors((_GOLDEN / "sros" / "pe1.cfg").read_text(encoding="utf-8")) == []


def test_rich_intent_passes_the_yang_models(schema):
    assert schema.errors(configgen.render(_rich_node("sros"), "sros")) == []


def test_the_validator_accepts_the_docs_examples(schema):
    for good in (
        "/configure router \"Base\" static-routes route 192.0.2.3/32 route-type unicast next-hop \"192.168.23.2\" admin-state enable",  # 23.10 eBGP/static MD-CLI guide
        "/configure router \"Base\" isis 5 area-address [49.0180.0001 49.0180.0002 49.0180.0003]",  # 26.7 IS-IS guide
    ):
        assert schema.check(good) is None, good


@pytest.mark.parametrize("bad", [
    '/configure router "Base" ospf 0 admin-state on',  # not an enum value
    '/configure router "Base" autonomous_system 65000',  # misspelt leaf
    '/configure router "Base" interface "x" ipv4 primary address',  # leaf without value
    '/configure router "Base" interface',  # list without its key
    "/configure system name",  # leaf without value
    "/configure hostname PE1",  # an IOS-ism
    '/configure router "Base" bgp group "G" peer-as 65000 bogus 1',  # trailing unknown leaf
    "/configure state router",  # operational state is not under configure
])
def test_the_validator_rejects_invented_syntax(schema, bad):
    assert schema.check(bad), bad


def test_the_validator_accepts_multi_leaf_lines_and_lists(schema):
    for good in (
        '/configure router "Base" interface "x" ipv4 primary address 10.0.0.1 prefix-length 30',
        '/configure router "Base" isis 0 area-address [49.0001 49.0002]',
        '/configure router "Base" isis 0 area-address [49.0001]',
    ):
        assert schema.check(good) is None, good
