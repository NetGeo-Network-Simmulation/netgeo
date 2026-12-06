"""RC25 fixes for QA rc24 (memory-vault research/qa/netgeo-qa-2026-12-06-release-1.3.0rc24.md). Every check drives the UI
console path (``POST /api/lab/{pid}/cli``) or the REST API, and rebuilds the lab the way Stop/Play does where the finding
is about lab state."""
from __future__ import annotations

import re

from tests.test_rc24_l2l3 import _fresh_labs, _lab  # noqa: F401  (autouse fixture)

FG = "firewalls:fortinet-fortigate-120g-utm"
PA = "firewalls:paloalto-pa560-ngfw"


# --- N-54 / N-55: FortiOS, PAN-OS, VyOS configuration survives Stop/Play and exports as vendor syntax -------------

async def test_n54_fortios_panos_vyos_config_survives_stop_play(client):
    lab = await _lab(client)
    await lab.node("f", FG)
    await lab.node("pa", PA)
    await lab.node("vy", kind="router", nos="vyos")
    f_if = lab.nodes["f"]["interfaces"][1]["name"]
    pa_if = lab.nodes["pa"]["interfaces"][0]["name"]
    await lab.cli("f", "config system interface", f"edit {f_if}", "set ip 10.51.0.1 255.255.255.0", "set allowaccess ping",
                  "set alias WAN", "next", "end", "config router static", "edit 3", "set dst 10.99.0.0 255.255.0.0",
                  "set gateway 10.51.0.2", f"set device {f_if}", "next", "end", "config system global", "set hostname FGX", "end")
    await lab.cli("f", "config firewall policy", "edit 7", "set action accept", "next", "end", ok=False)
    await lab.cli("pa", "configure", "set deviceconfig system hostname PA-X",
                  f"set network interface ethernet {pa_if} layer3 ip 10.52.0.1/24")
    await lab.cli("pa", "set zone dmz network layer3 " + pa_if, ok=False)
    await lab.cli("pa", "commit", "exit")
    await lab.cli("vy", "configure", "set system host-name vyx", "set protocols static route 10.88.0.0/16 next-hop 10.0.0.9",
                  "set nat source rule 10 outbound-interface name eth0", "commit", "save", "exit")

    async def check():
        out = await lab.cli("f", f"show system interface {f_if}")
        assert "set allowaccess ping" in out and "set alias WAN" in out and "set ip 10.51.0.1 255.255.255.0" in out, out
        assert "edit 7" in await lab.cli("f", "show firewall policy")
        assert "set dst 10.99.0.0 255.255.0.0" in await lab.cli("f", "show router static")
        assert (await lab.cli("f", "get system status")).count("Hostname: FGX") == 1
        rt = await lab.cli("f", "get router info routing-table all")
        assert len(re.findall(r"10\.99\.0\.0/16", rt)) == 1, rt  # one row, not the stored copy plus the console's
        assert "hostname: PA-X" in await lab.cli("pa", "show system info")
        assert "dmz" in await lab.cli("pa", "show config running")
        cmds = await lab.cli("vy", "show configuration commands")
        assert "set system host-name vyx" in cmds and "set protocols static route 10.88.0.0/16 next-hop 10.0.0.9" in cmds, cmds
        assert "set nat source rule 10" in cmds

    await check()
    await lab.restart()
    await check()
    await lab.restart()
    await check()  # twice: replaying the stored text must not grow it

    cfg = (await lab.c.get(f"/api/projects/{lab.pid}/configs/export")).json()["configs"]
    assert cfg["f"].startswith("config system global") and "set alias WAN" in cfg["f"] and "config firewall policy" in cfg["f"]
    assert "set deviceconfig system hostname PA-X" in cfg["pa"] and "ForgeOS" not in cfg["pa"]
    assert "set system host-name vyx" in cfg["vy"]


async def test_n55_unedited_fortigate_exports_fortios_syntax(client):
    lab = await _lab(client)
    await lab.node("f", FG)
    await lab.node("pa", PA)
    cfg = (await lab.c.get(f"/api/projects/{lab.pid}/configs/export")).json()["configs"]
    assert cfg["f"].startswith('config system global\n    set hostname "f"\nend\nconfig system interface\n'), cfg["f"]
    assert cfg["pa"].startswith("set deviceconfig system hostname pa\n"), cfg["pa"]
