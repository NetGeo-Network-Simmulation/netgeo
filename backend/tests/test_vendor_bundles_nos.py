"""Vendor bundle NOS harness (VB-A check f, slice VB-3).

Parametrised over every (vendor, target) pair found in network/devices/bundles/*.json at collection
time, so a vendor that gains a NOS is picked up with no edit here. Per target: golden config-gen,
the oracle its ``oracle_level`` declares, the sim console's show-running-config, and BYOI.
An oracle that needs an outside tool SKIPS with the reason when the tool is missing; it never
passes without having run (and `NETGEO_*_REQUIRED` turns the skip into a failure, as in the oracle modules).
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import socket
from pathlib import Path

import pytest

from app.models import Interface, Node
from app.services import byoi, configgen
from engine.emulation.kinds import KINDS
from engine.netstack import Network
from engine.netstack.cli import CliSession
from engine.netstack.cli.dialects import for_nos
from engine.netstack.routing import Router
from tests.test_configgen_golden import _GOLDEN, CASES, _node, _ros_lint

ROOT = Path(__file__).resolve().parents[2]
BUNDLES = ROOT / "network/devices/bundles"
PACKS = ROOT / "network/devices/packs"
TESTS = Path(__file__).parent
NOT_BUNDLES = {"schema.json", "nos_registry.json"}
BUNDLE = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(BUNDLES.glob("*.json")) if p.name not in NOT_BUNDLES}
PAIRS = [(v, t) for v, b in BUNDLE.items() if b["nos_profile"] != "hardware-only" for t in b["nos_profile"]["targets"]]
IDS = [f"{v}-{t['nos_id']}" for v, t in PAIRS]
per_target = pytest.mark.parametrize(("vid", "target"), PAIRS, ids=IDS)

TARGET_KEYS = {"byoi_kind", "dialect_id", "dialect_level", "nos_id", "oracle_level", "template_id"}
OPTIONAL_TARGET_KEYS = {"devices"}  # per-target device scope (zte/zxr-os: only the ZTE switches run ZXROS)
ORACLE_LEVELS = {"batfish", "yang", "lint", "none", "vtysh", "birdp"}
# oracle_level -> test module that runs it (the level's own check for lint/none is below)
YANG_MODULES = {"sros": "test_sros_yang", "srl": "test_srl_yang"}
# dialects with their own show-running-config word; every other dialect uses its `running_cmds`
SHOW_RUN = {"junos": "show configuration", "mikrotik": "/export", "vrp": "display current-configuration", "sros": "info", "srl": "info flat", "vyos": "show configuration"}
# (vendor, nos) whose bundle lists no device that declares the NOS: bundle data gap, reported not hidden.
# test_known_no_device_entries_are_current forces removal once a device declares it.
KNOWN_NO_DEVICE: set[tuple[str, str]] = set()


def _device_nos(ref: str) -> set[str]:
    pack, dev_id = ref.split(":", 1)
    for f in sorted((PACKS / pack / "devices").glob("*.json")):
        for d in json.loads(f.read_text(encoding="utf-8"))["devices"]:
            if d["id"] == dev_id:
                return set(d.get("nos") or [])
    raise AssertionError(f"{ref} is not in pack {pack}")


def _declaring_devices(vid: str, nos: str) -> list[str]:
    return [r for r in BUNDLE[vid]["devices"] if nos in _device_nos(r)]


def _skip(env: str, reason: str):
    if os.environ.get(env):
        pytest.fail(f"oracle required ({env}) but unavailable: {reason}")
    pytest.skip(reason)


def test_pairs_were_discovered():
    assert PAIRS, "no vendor declares a NOS target"


@pytest.mark.parametrize("vid", sorted(BUNDLE))
def test_vendors_without_targets_are_exactly_hardware_only(vid):
    p = BUNDLE[vid]["nos_profile"]
    if isinstance(p, dict):
        assert p.get("targets"), f"{vid}: an empty targets list must be written as 'hardware-only'"
    else:
        assert p == "hardware-only", f"{vid}: nos_profile must be exactly 'hardware-only', got {p!r}"


# a. golden config-gen --------------------------------------------------------------------------

def _two_nodes(nos: str) -> list[Node]:
    out = []
    for name, ip in (("R1", "10.0.0.1/30"), ("R2", "10.0.0.2/30")):
        out.append(Node(
            id=f"n-{name}", project_id="p-vb3", name=name, kind="router", nos=nos,
            interfaces=[Interface(id=f"i-{name}", node_id=f"n-{name}", name="eth0", type="eth", ip=[ip], mtu=1500)],
        ))
    return out


@per_target
def test_golden_exists_and_matches(vid, target):
    nos = target["nos_id"]
    assert nos in CASES, f"{vid}: no golden case registered for {nos} in test_configgen_golden.CASES"
    golden = _GOLDEN / nos / f"{CASES[nos][1]}.cfg"
    assert golden.is_file(), f"{golden} missing"
    assert golden.with_name(golden.name + ".src").is_file()
    assert configgen._TEMPLATE_MAP[nos] == target["template_id"]
    assert (configgen._TEMPLATE_DIR / target["template_id"]).is_file()
    assert configgen.render(_node(*CASES[nos]), nos) == golden.read_text(encoding="utf-8")


@per_target
def test_minimal_two_node_topology_renders_deterministically(vid, target):
    nos = target["nos_id"]
    a, b = _two_nodes(nos), _two_nodes(nos)
    for n1, n2 in zip(a, b, strict=True):
        out = configgen.render(n1, nos)
        assert out == configgen.render(n2, nos)
        assert n1.name in out
        assert n1.interfaces[0].ip[0].split("/")[0] in out
    assert configgen.render(a[0], nos) != configgen.render(a[1], nos)


@per_target
def test_a_bundle_device_declares_the_nos(vid, target):
    nos = target["nos_id"]
    has = bool(_declaring_devices(vid, nos))
    assert has or (vid, nos) in KNOWN_NO_DEVICE, f"{vid}: no bundle device declares nos {nos!r}"
    scoped = target.get("devices")
    if scoped is not None:  # a per-target scope must be a non-empty subset of the bundle's devices, each declaring the NOS
        assert scoped and set(scoped) <= set(BUNDLE[vid]["devices"]), f"{vid}/{nos}: target devices not in the bundle"
        assert all(nos in _device_nos(r) for r in scoped), f"{vid}/{nos}: a scoped device does not declare the NOS"


@pytest.mark.parametrize(("vid", "nos"), sorted(KNOWN_NO_DEVICE))
def test_known_no_device_entries_are_current(vid, nos):
    assert nos in [t["nos_id"] for t in BUNDLE[vid]["nos_profile"]["targets"]], "target gone: drop the entry"
    assert not _declaring_devices(vid, nos), f"{vid} now has a device declaring {nos}: drop it from KNOWN_NO_DEVICE"


# b. oracle -------------------------------------------------------------------------------------

@per_target
def test_oracle_level_is_known_and_matches_the_registry(vid, target):
    nos, level = target["nos_id"], target["oracle_level"]
    assert level in ORACLE_LEVELS, f"{vid}/{nos}: unknown oracle_level {level!r}"
    declared = configgen.targets()[nos]["oracle"]
    assert declared == ("none" if level == "lint" else level)  # lint = RouterOS: targets.yaml says none, a property lint exists


@per_target
def test_oracle_module_is_registered(vid, target):
    """The oracle test that backs the declared level exists and covers this NOS."""
    nos, level = target["nos_id"], target["oracle_level"]
    if level == "batfish":
        mod = importlib.import_module("tests.test_batfish_oracle")
        assert nos in mod.VENDORS and any(v == nos for v, _ in mod.ALL_CASES)
    elif level == "yang":
        assert nos in YANG_MODULES, f"{vid}/{nos}: no YANG oracle module registered in this harness"
        src = (TESTS / f"{YANG_MODULES[nos]}.py").read_text(encoding="utf-8")
        assert "def test_golden_passes_the_yang_models" in src
    elif level == "lint":  # needs no outside tool: run it on the golden
        assert (configgen._CONFIGGEN_DIR / "oracles" / "routeros-7.json").is_file()
        assert _ros_lint((_GOLDEN / nos / f"{CASES[nos][1]}.cfg").read_text(encoding="utf-8")) == []
    elif level == "none":  # no oracle declared: assert exactly that (registry says none, no batfish/yang module claims it)
        assert configgen.targets()[nos]["oracle"] == "none"
        assert nos not in importlib.import_module("tests.test_batfish_oracle").VENDORS and nos not in YANG_MODULES
    else:
        pytest.fail(f"{vid}/{nos}: oracle level {level!r} has no check in this harness")


def _batfish_reachable() -> str | None:
    """None when a Batfish can be had (pybatfish + a listening service or a container runtime), else why not."""
    try:
        importlib.import_module("pybatfish")
    except ImportError:
        return "pybatfish is not installed (pip install -r backend/requirements-batfish.txt)"
    host = os.environ.get("NETGEO_BATFISH_HOST", "localhost")
    try:
        socket.create_connection((host, 9996), timeout=1).close()
        return None
    except OSError:
        pass
    if not (shutil.which("podman") or shutil.which("docker")):
        return f"no Batfish on {host}:9996 and no podman/docker to start one"
    return None


def _yang_reachable(nos: str) -> str | None:
    try:
        importlib.import_module("pyang")
    except ImportError:
        return "pyang is not installed (pip install -r backend/requirements-yang.txt)"
    var = {"sros": "NETGEO_SROS_YANG_DIR", "srl": "NETGEO_SRL_YANG_DIR"}[nos]
    if not os.environ.get(var):
        return f"{var} not set (clone the vendor YANG models at the tag in config-gen/targets.yaml)"
    return None


@per_target
def test_oracle_tool_available_or_skipped(vid, target):
    """The oracle's own cases (test_batfish_oracle / test_*_yang) carry the real assertions; this skips with the
    reason when their tool is missing so the gap shows up in the report instead of as a green dot."""
    nos, level = target["nos_id"], target["oracle_level"]
    if level == "batfish":
        why, env = _batfish_reachable(), "NETGEO_BATFISH_REQUIRED"
    elif level == "yang":
        why, env = _yang_reachable(nos), f"NETGEO_{nos.upper()}_YANG_REQUIRED"
    else:
        return  # lint ran in test_oracle_module_is_registered; none has no oracle
    if why:
        _skip(env, f"{vid}/{nos} oracle '{level}' cannot run here: {why}")


# c. smoke console ------------------------------------------------------------------------------

@per_target
def test_console_shows_running_config_with_hostname(vid, target):
    nos = target["nos_id"]
    node = _node(*CASES[nos])
    net = Network(seed=1)
    dev = net.add_device(Router(node.name, nos=nos))
    net.add_iface(dev, "lo0", ["10.0.0.1/32"])
    rc = configgen.running_config(node, nos)
    dev.config_source = lambda: rc
    net.start()
    s = CliSession(net, dev)
    assert s.dialect.name == target["dialect_id"] == for_nos(nos).name
    if s.mode == "exec" and hasattr(s.dialect, "running_cmds") and for_nos(nos).name not in SHOW_RUN:
        s.execute("enable")
    cmd = SHOW_RUN.get(s.dialect.name) or s.dialect.running_cmds[0]
    out = s.execute(cmd)
    assert out.strip(), f"{vid}/{nos}: '{cmd}' printed nothing"
    assert node.name in out, f"{vid}/{nos}: hostname {node.name!r} not in '{cmd}'"


# d. BYOI ---------------------------------------------------------------------------------------

@per_target
def test_byoi_kind_is_known_and_null_means_no_eula_emulation(vid, target):
    nos, kind = target["nos_id"], target["byoi_kind"]
    assert TARGET_KEYS <= set(target) <= TARGET_KEYS | OPTIONAL_TARGET_KEYS
    assert hasattr(byoi, "ImageRegistry") and callable(byoi.get_registry)
    if kind is not None:
        assert kind in KINDS, f"{vid}/{nos}: byoi_kind {kind!r} is not a kind in engine/emulation/kinds.py"
        assert KINDS[kind].requires_ack, f"{vid}/{nos}: {kind!r} takes no user image (ImageRegistry.register refuses it)"
    else:  # a vendor image that needs a user-supplied EULA image must say so
        assert not (nos in KINDS and KINDS[nos].requires_ack), f"{vid}/{nos}: emulated via a BYOI kind but byoi_kind is null"
