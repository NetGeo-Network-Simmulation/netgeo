"""S4 (7 Nov 2026): AP and power devices with hooks + evidence; all stay `preview` (official image/order not confirmed)."""
from __future__ import annotations

from tests.test_flagship_3d import EVIDENCE, _nodes, _pack_device, _pack_ifnames

S4 = {
    "wireless-ap:ubiquiti-u7-pro-wifi7": "ubiquiti/u7-pro.glb",
    "wireless-ap:ruckus-r770": "ruckus/r770.glb",
    "power:apc-smt3000rmi2uc": "apc/smt3000rmi2uc.glb",
    "power:cyberpower-pdu81105": "cyberpower/pdu81105.glb",
}


def test_s4_hooks_evidence_and_preview():
    for key, glb in S4.items():
        dev, nodes = _pack_device(key), _nodes(glb)
        assert dev.get("fidelity", "preview") == "preview"
        text = (EVIDENCE / f"{key.split(':')[1]}.md").read_text(encoding="utf-8")
        for h in ("## Chassis", "## Ports", "## PSU, fans and slots", "## Hooks", "## Open items", "## Measurement attempt"):
            assert h in text
        assert "UNMEASURED" in text and "`fidelity: preview`" in text
        ports = sorted((e for n, e in nodes.items() if n.startswith("port_")), key=lambda e: e["ordinal"])
        assert [p["ifname"] for p in ports] == _pack_ifnames(dev)
        outs = [e["type"] for n, e in sorted(nodes.items()) if n.startswith("outlet_")]
        want = [f"iec-{o['type'].split('-')[1]}" for o in (dev.get("power_source") or {}).get("outlets", []) for _ in range(o["count"])]
        assert outs == want
