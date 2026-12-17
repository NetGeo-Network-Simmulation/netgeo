"""#15: the shipped systemd unit and WinSW config start the launcher headless, loopback only."""
from __future__ import annotations

import configparser
import shlex
import xml.etree.ElementTree as ET
from pathlib import Path

HEADLESS = Path(__file__).resolve().parents[2] / "packaging" / "headless"


def _flags(argv: list[str]) -> dict[str, str]:
    return {argv[i]: argv[i + 1] for i in range(len(argv) - 1) if argv[i].startswith("--")}


def test_systemd_unit_runs_headless_on_loopback():
    unit = configparser.ConfigParser(strict=False, interpolation=None)
    unit.optionxform = str
    unit.read_string((HEADLESS / "netgeo.service").read_text(encoding="utf-8"))
    svc = unit["Service"]
    argv = shlex.split(svc["ExecStart"])
    assert argv[0] == "/opt/netgeo/netgeo"  # where build-deb.sh / netgeo.spec install the bundle
    assert _flags(argv) == {"--engine-host": "127.0.0.1", "--engine-port": "8765"}
    env = (HEADLESS / "netgeo.service").read_text(encoding="utf-8")
    assert "Environment=NETGEO_NO_BROWSER=1" in env and "StateDirectory=netgeo" in env
    assert unit["Install"]["WantedBy"] == "multi-user.target"


def test_winsw_config_runs_headless_on_loopback():
    root = ET.parse(HEADLESS / "netgeo-service.xml").getroot()
    assert root.findtext("id") == "netgeo"
    assert root.findtext("executable") == r"%BASE%\netgeo.exe"
    assert _flags(shlex.split(root.findtext("arguments"))) == {"--engine-host": "127.0.0.1", "--engine-port": "8765"}
    env = {e.get("name"): e.get("value") for e in root.iter("env")}
    assert env["NETGEO_NO_BROWSER"] == "1" and env["NETGEO_TRUSTED_PROXIES"] == "127.0.0.1,::1"


def test_packages_ship_the_unit():
    pkg = Path(__file__).resolve().parents[2] / "packaging" / "linux"
    assert "packaging/headless/netgeo.service" in (pkg / "build-deb.sh").read_text(encoding="utf-8")
    assert "/usr/lib/systemd/system/netgeo.service" in (pkg / "rpm" / "netgeo.spec").read_text(encoding="utf-8")
