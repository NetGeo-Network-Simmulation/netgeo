"""Multilayer switch: 802.1Q bridging on switchports plus routed SVIs (``interface VlanN``).

A port holding an IP address is a routed port (``no switchport``); every other physical port is a
switchport that bridges its VLAN. An :class:`SviInterface` is the router's leg into one VLAN: it receives
the frames the bridge delivers to the SVI MAC / broadcast and transmits back into the bridge.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from engine.netstack.frames import BpduFrame, EthernetFrame
from engine.netstack.iface import Interface, SubInterface
from engine.netstack.routing import Router
from engine.netstack.switching import Switch

if TYPE_CHECKING:
    from engine.netstack.network import Network

_SVI = re.compile(r"(?i)(?:vlan(?:if)?|irb\.)(\d+)")  # IOS/EOS/NX-OS, Huawei Vlanif, Junos irb.N (its VLAN: `l3-interface`)


def _mcast(mac: str) -> bool:
    """I/G bit; protocol frames (OSPF/VRRP hellos) carry plain ``str`` MACs, not :class:`MacAddr`."""
    return bool(int(mac[:2], 16) & 1)


def svi_vlan(name: str) -> int | None:
    m = _SVI.fullmatch(name)
    return int(m[1]) if m else None


class SviInterface(Interface):
    """Switched virtual interface: up while a switchport of its VLAN is up."""

    broadcast = True
    vlan_id: int | None = None  # Junos: the VLAN whose `l3-interface` names this unit, 0 = none; elsewhere the name says it

    @property
    def vlan(self) -> int:
        return self.vlan_id if self.vlan_id is not None else svi_vlan(self.name) or 1

    @property
    def is_up(self) -> bool:
        return self.enabled and self.vlan != 0 and self.vlan not in self.device.suspended_vlans and any(
            not isinstance(p, SviInterface) and p.is_up and p.vlan_allows(self.vlan) and not self.device.is_routed(p)
            for p in self.device.interfaces.values()
        )

    def transmit(self, net: Network, frame: EthernetFrame) -> None:
        if not self.is_up or isinstance(frame.payload, BpduFrame):
            return
        self.device.svi_tx(net, self, frame)


class L3Switch(Router, Switch):
    kind = "switch"

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.routed_ports: set[str] = set()  # `no switchport` ports: routed even before they get an address (N-02)

    @property
    def bridge_mac(self) -> str:
        macs = sorted(str(i.mac) for i in self.interfaces.values() if not isinstance(i, SviInterface))
        return macs[0] if macs else "00:00:00:00:00:00"

    def is_routed(self, iface: Interface) -> bool:
        return not isinstance(iface, SviInterface) and (bool(iface.ips or iface.ips6 or iface.subs) or iface.name in self.routed_ports or isinstance(iface, SubInterface))

    def bridges(self, iface: Interface) -> bool:
        return not self.is_routed(iface) or iface.name in self.vxlan_ports

    def ensure_svi(self, net: Network, vlan: int, name: str | None = None) -> SviInterface:
        name = name or f"Vlan{vlan}"
        cur = self.interfaces.get(name)
        if isinstance(cur, SviInterface):
            return cur
        svi = SviInterface(name=name, device=self, mac=net.new_mac())
        return self.add_interface(svi)  # type: ignore[return-value]

    def on_frame(self, net: Network, iface: Interface, frame: EthernetFrame) -> None:
        if isinstance(iface, (SviInterface, SubInterface)) or self.is_routed(iface) or iface.name in self.vxlan_ports:
            Router.on_frame(self, net, iface, frame)
        else:
            Switch.on_frame(self, net, iface, frame)

    def _svi_rx(self, net: Network, frame: EthernetFrame, vlan: int) -> bool:
        svi = next((i for n, i in self.interfaces.items() if isinstance(i, SviInterface) and i.vlan == vlan and i.enabled), None)
        if svi is None:
            return False
        if frame.dst_mac == svi.mac or frame.dst_mac in self.mac_aliases:
            Router.on_frame(self, net, svi, frame)
            return True
        if frame.is_broadcast or _mcast(frame.dst_mac):
            Router.on_frame(self, net, svi, frame.clone())
        return False

    def svi_tx(self, net: Network, svi: SviInterface, frame: EthernetFrame) -> None:
        vlan = svi.vlan
        frame.vlan = None
        out = None
        if not frame.is_broadcast and not _mcast(frame.dst_mac):
            out = self.interfaces.get(self.mac_table.get((vlan, str(frame.dst_mac)), ""))
        if out is not None and out.is_up and out.stp_state == "forwarding" and out.vlan_allows(vlan):
            self._egress(net, out, frame, vlan)
            return
        for p in self.interfaces.values():  # unknown unicast / broadcast: flood the VLAN's switchports
            if (isinstance(p, SviInterface) or self.is_routed(p) or p.lag_parent is not None or not p.is_up
                    or p.stp_state != "forwarding" or not p.vlan_allows(vlan)):
                continue
            self._egress(net, p, frame.clone(), vlan)


class BridgeRouter(L3Switch):
    """A router whose ports route, except the ones in a bridge (RouterOS ``/interface bridge port``): those switch L2 between
    them, with STP and (``vlan-filtering=yes``) 802.1Q, and the bridge interface is the router's leg into it (N-73).
    shortcut: one bridge per device (its VLANs are the device's VLANs); a second bridge shares them, upgrade with
    per-bridge VLAN tables."""

    kind = "router"
