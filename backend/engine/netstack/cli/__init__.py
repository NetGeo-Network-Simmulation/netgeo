"""Per-device CLI emulation over live netstack state.

The device's NOS picks a dialect object (:mod:`engine.netstack.cli.dialects`):
Cisco IOS-XE (``ios``), Cisco-like (iosxr/nxos/frr/vyos/forgeos/..., the default), EOS,
Junos, Huawei VRP, Nokia SR OS MD-CLI and MikroTik RouterOS. Each owns its prompt, mode graph
and error style; ``show`` commands render from the actual tables and ``ping``/
``traceroute`` run the simulator.

A :class:`CliSession` is stateful (mode, context stack, candidate) so the console
window behaves like a real terminal session. When the device carries a
``config_source`` (the app layer hands it config-gen's render), the dialect's
running-config command prints that text and config-mode lines are merged into it
(:mod:`engine.netstack.cli.runcfg`).
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_address, ip_network
from typing import TYPE_CHECKING

from engine.netstack.addr import parse_ip_interface6
from engine.netstack.cli import acl4, cfgsim, nosim, vshow
from engine.netstack.cli import completion as completion_mod
from engine.netstack.cli.dialects import Dialect, for_device
from engine.netstack.device import Device, Host
from engine.netstack.protocols.bgp import uptime_text
from engine.netstack.routing import Router
from engine.netstack.switching import Switch

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.iface import Interface
    from engine.netstack.network import Network

_SOURCE_CODE = {
    "connected": "C",
    "static": "S",
    "ospf": "O",
    "isis": "i",
    "ebgp": "B",
    "ibgp": "B",
    "rip": "R",
    "vpnv4": "V",
}


def _is_clear_bgp(words: list[str]) -> bool:
    """``clear ip bgp (*|A.B.C.D) [soft [in|out]]``."""
    return words[:3] == ["clear", "ip", "bgp"] and len(words) in (4, 5, 6) and (words[3] == "*" or words[3][0].isdigit()) and (
        len(words) == 4 or words[4] == "soft" and (len(words) == 5 or words[5] in ("in", "out")))


class CliSession:
    """One interactive console session bound to a device."""

    def __init__(self, net: Network, device: Device) -> None:
        self.net = net
        self.device = device
        self.dialect: Dialect = for_device(device)
        # cisco: exec | priv | config | config-if | config-sub; junos: oper | config;
        # vrp: user | system; sros: oper | candidate; srl: running | candidate; routeros: (menu path instead)
        # vtysh (FRR) starts in the privileged context, so `configure terminal` works without `enable` (RC20 N-03)
        self.mode = {"junos": "oper", "vrp": "user", "sros": "oper", "srl": "running"}.get(self.dialect.name, "exec")
        if device.nos == "frr":
            self.mode = "priv"
        self.current_iface: str | None = None
        self.stack: list[tuple[int, str]] = []   # open config blocks (indent, header)
        self.menu = ""                            # RouterOS current menu path
        source = getattr(device, "config_source", None)
        self.runcfg = source() if callable(source) else None
        self.candidate = None                     # junos/sros uncommitted copy
        self.pasting = False                      # inside a multi-line paste (VRP may jump views)
        self.dialect.start(self)
        self.cfg_base = self.sim_text = self.runcfg.text() if self.runcfg is not None else None  # text as stored; a diff means console edits

    # ----- prompt ---------------------------------------------------------
    @property
    def prompt(self) -> str:
        return self.dialect.prompt(self)

    @property
    def display_now(self) -> float:
        return self.net.now + getattr(self.net, "display_offset", 0.0)

    def complete(self, line: str, cursor: int, trigger: str = "tab") -> dict:
        """Return context candidates without executing or mutating the CLI."""
        return completion_mod.complete(self, line, cursor, trigger).as_dict()

    # ----- entry point ---------------------------------------------------------
    def execute(self, line: str) -> str:
        if "\n" in line.strip():     # a pasted block runs line by line
            self.pasting = True
            try:
                return "".join(self.execute(part) for part in line.splitlines())
            finally:
                self.pasting = False
        line = line.strip()
        if not line:
            return ""
        try:
            if line.endswith("?") and self.dialect.name in ("mikrotik", "junos"):  # help key: never executes (F-04, N-04)
                return self.complete(line[:-1], len(line) - 1, "question")["help_text"]
            res = self.dialect.run(self, line)
            out = vshow.macflap_notices(self) + res + nosim.note(self, line, res)
            if isinstance(self.device, Router):
                out += vshow.dupaddr_notices(self)
            cfgsim.sync(self)
            if self.device.nos in ("ios", "eos", "nxos", "vrp"):
                out += acl4.sync(self)  # every line, after acl6.sync_cisco rewrote the IPv6 tables
            vshow.sync_plists(self)
            return out
        except Exception as exc:  # noqa: BLE001 - never crash the console REPL
            return f"% error: {exc}\n"

    # =========================== Cisco-like ==================================
    def _cisco(self, line: str) -> str:
        if " | " in line and self.device.nos == "frr":  # vtysh output modifiers (N-68): include/exclude/begin/count
            from engine.netstack.cli import fwcli

            head, *pipes = re.split(r"\s\|\s*", line)
            return fwcli.fw_pipe(self._cisco(head), pipes, "frr")
        low = line.lower()
        words = low.split()

        # Mode navigation first.
        if low in ("?", "help"):
            return self._cisco_help()
        if low == "enable":
            self.mode = "priv" if self.mode == "exec" else self.mode
            return ""
        if low in ("disable",):
            self.mode = "exec"
            return ""
        if low in ("configure terminal", "conf t", "configure"):
            if self.mode == "exec":
                return "% Command authorization failed: use 'enable' first\n"
            self.mode = "config"
            return ""
        if low == "end":
            if self.mode in ("config", "config-if", "config-sub"):
                self.mode = "priv"
                self.current_iface = None
                self.stack.clear()
            return ""
        if low == "exit" and self.stack:     # leave one block (runcfg-aware dialects)
            self.stack.pop()
            self.dialect.sync(self)
            return ""
        if low == "exit":
            if self.mode == "config-if":
                self.mode, self.current_iface = "config", None
            elif self.mode == "config":
                self.mode = "priv"
            elif self.mode == "priv":
                self.mode = "exec"
            return ""

        if self.mode in ("config", "config-if", "config-sub"):
            return self.dialect.config_line(self, line, words)

        # Exec/priv commands.
        if self.runcfg is not None and low.startswith(self.dialect.running_cmds):
            return self.runcfg.text()
        if low in ("write", "write memory", "write file", "copy running-config startup-config") and self.runcfg is not None:
            self.device.startup_config = self.runcfg.text()   # vtysh: the integrated config is the running text
            return "Building Configuration...\nIntegrated configuration saved to /etc/frr/frr.conf\n[OK]\n"
        if words[0] == "show":
            return self._cisco_show(low)
        if words[0] == "ping" and len(words) >= 2:
            n = words[words.index("repeat") + 1] if "repeat" in words[2:-1] else words[2] if len(words) == 3 else "4"
            if not n.isdigit():
                return f"% Invalid input detected: {line}\n"
            return self._do_ping(words[1], count=int(n))
        if words[0] == "nslookup" and len(words) >= 2:
            return self._do_nslookup(words[1], words[2] if len(words) > 2 else "A")
        if words[0] in ("traceroute", "tracert") and len(words) >= 2:
            return self._do_traceroute(words[1])
        if words[0] == "tcp" and len(words) >= 4 and words[1] == "connect":
            return self._do_tcp_connect(words[2], words[3])
        if words[0] == "tcp" and len(words) >= 3 and words[1] == "close":
            return self._do_tcp_close(words[2], words[3] if len(words) >= 4 else None)
        if _is_clear_bgp(words):
            return vshow.clear_bgp(self, soft="soft" in words)  # `clear ip bgp * [soft [in|out]]` (N-72)
        return f"% Invalid input: {line}\n"

    def _cisco_config(self, line: str, words: list[str]) -> str:
        dev = self.device
        if words[0] == "interface" and len(words) >= 2:
            name = line.split(None, 1)[1]
            port, _, vlan = name.rpartition(".")
            if name not in dev.interfaces and vlan.isdigit() and isinstance(dev, Router):  # the kernel's VLAN port, `eth0.10`
                self.net.add_subif(dev, name, port, int(vlan))
            if name not in dev.interfaces:
                return f"% Interface {name} not found\n"
            self.current_iface = name
            self.mode = "config-if"
            return ""
        if self.mode == "config-if" and self.current_iface:
            iface = dev.interfaces[self.current_iface]
            if words[0] == "no" and words[2:3] == ["address"] and words[1] in ("ip", "ipv6") and len(words) <= 5:
                at = "ips6" if words[1] == "ipv6" else "ips"
                try:
                    one = None if len(words) == 3 else parse_ip_interface6(words[3]) if at == "ips6" else IPv4Interface("/".join(words[3:]))
                except ValueError as exc:
                    return f"% {exc}\n"
                if (one is None and dev.nos == "frr") or (one is not None and one not in getattr(iface, at)):
                    return "% No such address on this interface\n"
                setattr(iface, at, [i for i in getattr(iface, at) if one is not None and i != one])
                if isinstance(dev, Router):
                    dev.sync_connected_routes()
                return ""
            if words[0] == "ip" and len(words) >= 3 and words[1] == "address":
                try:
                    if len(words) == 4:  # ip address A.B.C.D M.M.M.M
                        iface.ips = [IPv4Interface(f"{words[2]}/{words[3]}")]
                    else:                # ip address A.B.C.D/nn
                        new = IPv4Interface(words[2])   # FRR adds an address, the others replace the primary one
                        iface.ips = [*(i for i in iface.ips if i != new), new] if dev.nos == "frr" else [new]
                except ValueError as exc:
                    return f"% {exc}\n"
                if isinstance(dev, Router):
                    dev.sync_connected_routes()
                return ""
            if words[0] == "ipv6" and len(words) == 3 and words[1] == "address":
                try:
                    iface.ips6 = [parse_ip_interface6(words[2])]
                except ValueError as exc:
                    return f"% {exc}\n"
                if isinstance(dev, Router):
                    dev.sync_connected_routes()
                return ""
            if words[0] == "shutdown":
                iface.enabled = False
                return ""
            if line.lower() == "no shutdown":
                iface.enabled = True
                return ""
            if words[0] == "switchport" and len(words) >= 3:
                if words[1] == "mode":
                    iface.vlan_mode = words[2]
                    return ""
                if words[1] == "access" and words[2] == "vlan" and len(words) == 4:
                    iface.access_vlan = int(words[3])
                    return ""
            if words[0] == "shape" and len(words) >= 3 and words[1] == "average":
                if iface.attachment is None:
                    return "% Interface has no link attached\n"
                try:
                    bps = float(words[2])
                    burst = int(words[3]) if len(words) > 3 else iface.attachment.qos.shaper_burst_bytes
                except ValueError as exc:
                    return f"% {exc}\n"
                iface.attachment.qos.shaper_bps = bps
                iface.attachment.qos.shaper_burst_bytes = burst
                return ""
            if line.lower() == "no shape average":
                if iface.attachment is not None:
                    iface.attachment.qos.shaper_bps = None
                return ""
        if words[0] == "tcp" and len(words) >= 3 and words[1] == "listen":
            try:
                dev.tcp_listen(int(words[2]))
            except ValueError as exc:
                return f"% {exc}\n"
            return ""
        if isinstance(dev, Host) and words[0] == "ip" and (words[1:2] == ["default-gateway"] or words[1:2] == ["route"]):
            # a host has one default gateway: `ip default-gateway GW` or `ip route 0.0.0.0 0.0.0.0 GW` (also 0.0.0.0/0 GW)
            gw = words[-1] if len(words) >= 3 else ""
            default = words[1] == "default-gateway" or (len(words) in (4, 5) and words[2] in ("0.0.0.0", "0.0.0.0/0"))
            if not default:
                return "% A host only takes a default route: ip route 0.0.0.0 0.0.0.0 <gateway>\n"
            try:
                dev.default_gateway = IPv4Address(gw)
            except ValueError as exc:
                return f"% {exc}\n"
            return ""
        if words[0] == "no" and words[2:3] == ["route"] and words[1] in ("ip", "ipv6") and len(words) >= 5 and isinstance(dev, Router):
            table = "routes6" if words[1] == "ipv6" else "routes"
            pfx, rest = (f"{words[3]}/{words[4]}", words[5:]) if words[1] == "ip" and "/" not in words[3] else (words[3], words[4:])
            try:
                net = ip_network(pfx, strict=False)
            except ValueError as exc:
                return f"% {exc}\n"
            keep = [r for r in getattr(dev, table) if r.source != "static" or r.prefix != net
                    or (rest and rest[0] not in (str(r.next_hop), r.iface_name))]
            if len(keep) == len(getattr(dev, table)):
                return "% Refusing to remove a non-existent route\n"
            setattr(dev, table, keep)
            return ""
        if words[0] == "ip" and len(words) >= 4 and words[1] == "route":
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            try:
                if len(words) >= 5 and "/" not in words[2]:  # ip route NET MASK NEXTHOP [distance]
                    prefix = IPv4Network(f"{words[2]}/{words[3]}")
                    dev.add_static_route(prefix, words[4]).distance = next((int(x) for x in words[5:6] if x.isdigit()), None)
                else:                # ip route NET/nn NEXTHOP [distance]
                    dev.add_static_route(words[2], words[3]).distance = next((int(x) for x in words[4:5] if x.isdigit()), None)
            except ValueError as exc:
                return f"% {exc}\n"
            return ""
        if words[0] == "ipv6" and len(words) >= 4 and words[1] == "route":
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            try:               # ipv6 route PREFIX/nn NEXTHOP [IFACE]
                dev.add_static_route6(
                    words[2], words[3], iface_name=words[4] if len(words) > 4 else None
                )
            except ValueError as exc:
                return f"% {exc}\n"
            return ""
        if line.lower() == "ipv6 nd ra enable":
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            dev.enable_ra()
            return ""
        return f"% Invalid config command: {line}\n"

    # ----- show family ------------------------------------------------------------
    def _cisco_show(self, low: str) -> str:
        dev = self.device
        if low.startswith("show version"):
            if dev.nos in ("frr", "cumulus", "sonic"):
                return (
                    f"FRRouting 10.0.1 ({dev.name}) on NetGeo simulated Linux\n"
                    "Copyright 1996-2005 Kunihiro Ishiguro, et al.\n"
                    "configured with: --enable-user=frr --enable-group=frr --enable-vty-group=frr\n"
                )
            return (
                f"NetGeo ForgeOS Software, {dev.kind.upper()} platform "
                f"(nos={dev.nos})\nDevice {dev.name}, uptime {self.net.now:.1f}s sim-time\n"
            )
        if low.startswith(("show ip interface brief", "show ip int br")):
            rows = ["Interface        IP-Address         OK? Status"]
            for i in dev.interfaces.values():
                ip = str(i.ips[0]) if i.ips else "unassigned"
                status = "up" if i.is_up else ("admin-down" if not i.enabled else "down")
                rows.append(f"{i.name:<16} {ip:<18} YES {status}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show interfaces", "show interface")):
            out = []
            for i in dev.interfaces.values():
                c = i.counters
                out.append(
                    f"{i.name} is {'up' if i.is_up else 'down'}, address {i.mac}\n"
                    f"  ips: {', '.join(str(x) for x in i.ips) or '-'}\n"
                    f"  rx {c.rx_frames} frames/{c.rx_bytes} bytes, "
                    f"tx {c.tx_frames} frames/{c.tx_bytes} bytes\n"
                    f"  drops: queue={c.drops_queue} loss={c.drops_loss} "
                    f"mtu={c.drops_mtu} down={c.drops_down}"
                )
            return "\n".join(out) + "\n"
        if low.startswith("show ipv6 route"):
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            rows = ["IPv6 Routing Table - Codes: C - connected, S - static\n"]
            for r in dev.route_table_rows6():
                code = _SOURCE_CODE.get(r["source"], "?")
                via = f"via {r['next_hop']}" if r["next_hop"] else "directly connected"
                dev_part = f", {r['iface']}" if r["iface"] else ""
                rows.append(f"{code}    {r['prefix']} [{r['ad']}/{r['metric']}] {via}{dev_part}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show ipv6 neighbors", "show ipv6 neighbor")):
            if not isinstance(dev, (Host, Router)):
                return "% No neighbor table on this device\n"
            rows = ["IPv6 Address                             Link-layer Addr      Interface"]
            for ip, (mac, ifname) in sorted(dev.nd_cache.items(), key=lambda kv: str(kv[0])):
                rows.append(f"{ip!s:<40} {mac:<20} {ifname}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show ipv6 interface brief", "show ipv6 int br")):
            rows = ["Interface        Status  IPv6 Address(es)"]
            for i in dev.interfaces.values():
                status = "up" if i.is_up else ("admin-down" if not i.enabled else "down")
                addrs = [str(i.link_local)] + [str(x) for x in i.ips6]
                rows.append(f"{i.name:<16} {status:<7} {', '.join(addrs)}")
            return "\n".join(rows) + "\n"
        if low.startswith("show ip route vrf"):
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            name = low.split("show ip route vrf", 1)[1].strip()
            if name not in dev.vrfs:
                return f"% VRF {name} not configured\n"
            rows = [f"Routing Table: VRF {name}",
                    "Codes: C - connected, V - VPNv4 (MP-BGP)\n"]
            for r in dev.vrf_route_rows(name):
                code = _SOURCE_CODE.get(r["source"], "?")
                via = f"via {r['next_hop']}" if r["next_hop"] else "directly connected"
                dev_part = f", {r['iface']}" if r["iface"] else ""
                lbl = f" label {r['vpn_label']}" if r.get("vpn_label") is not None else ""
                rows.append(f"{code}    {r['prefix']} [{r['ad']}/{r['metric']}] {via}{dev_part}{lbl}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show mpls forwarding-table", "show mpls forwarding")):
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            rows = ["Local  Outgoing   Prefix              Next Hop         Interface"]
            for e in dev.mpls_forwarding_rows():
                out_label = str(e["out_label"]) if e["action"] == "swap" else "Pop Label"
                rows.append(
                    f"{e['local_label']:<6} {out_label:<10} {e['prefix']:<19} "
                    f"{(e['next_hop'] or '-'):<16} {e['out_iface'] or '-'}"
                )
            return "\n".join(rows) + "\n"
        if low.startswith(("show segment-routing sid-database", "show sr sid-database")):
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            sr = self._proc("sr")
            if sr is None:
                return "% Segment routing not enabled\n"
            rows = ["Router ID        Prefix              SID    Label"]
            for r in sr.sid_rows():
                rows.append(f"{r['router_id']:<16} {r['prefix']:<19} {r['sid']:<6} {r['label']}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show segment-routing adjacency-sid", "show sr adjacency-sid")):
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            rows = ["Label   Peer             Interface"]
            for r in dev.sr_adj_rows():
                rows.append(f"{r['label']:<7} {r['peer']:<16} {r['out_iface']}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show bgp evpn", "show bgp l2vpn evpn")):
            vx = self._proc("vxlan")
            if vx is None:
                return "% EVPN/VXLAN is not enabled\n"
            rows = ["Type  VNI     MAC                  VTEP             Origin   ESI"]
            for r in vx.evpn_rows():
                rows.append(
                    f"T{r['type']:<4} {r['vni']!s:<7} {r['mac']:<20} "
                    f"{r['vtep']:<16} {r['origin']:<8} {r['esi']}"
                )
            return "\n".join(rows) + "\n"
        if low.startswith(("show vxlan vtep", "show nve peers")):
            vx = self._proc("vxlan")
            if vx is None:
                return "% EVPN/VXLAN is not enabled\n"
            rows = ["VNI     Remote VTEP"]
            for r in vx.vtep_rows():
                rows.append(f"{r['vni']:<7} {r['remote_vtep']}")
            return "\n".join(rows) + "\n"
        if low in ("show ip bgp", "show bgp ipv4 unicast", "show bgp ipv4", "show bgp"):  # RC24 N-09 (FRR vtysh)
            return vshow.ios_bgp_table(self, flavor="frr").replace("% BGP not active", "% BGP instance not found")
        if low.startswith(("show ip bgp neighbors ", "show bgp ipv4 unicast neighbors ")) and low.endswith(("advertised-routes", "received-routes", "routes")):
            if self._proc("bgp") is None:
                return "% BGP instance not found\n"
            adj = vshow.bgp_adj(self, low.split()[-2], out=low.endswith("advertised-routes"))
            return "% No such neighbor or address family\n" if adj is None else (vshow.ios_bgp_table(self, adj, flavor="frr") if adj else "")
        if dev.nos == "frr" and low.startswith("show ip bgp ") and len(low.split()) == 4 and low.split()[3][0].isdigit():
            return vshow.ios_bgp_prefix(self, low.split()[3]).replace("% BGP not active", "% BGP instance not found")  # (N-72)
        if low.startswith("show ip route"):
            if not isinstance(dev, Router):
                return "% This device does not route\n"
            only = low.split()[3] if len(low.split()) == 4 else None   # show ip route bgp|ospf|connected|static (N-09)
            want = {"bgp": ("ebgp", "ibgp"), "connected": ("connected",), "static": ("static",), "ospf": ("ospf",),
                    "isis": ("isis",), "rip": ("rip",), "kernel": ()}.get(only or "", None)
            rows = ["Codes: C - connected, S - static, O - OSPF, i - IS-IS, B - BGP\n"]
            for r in dev.route_table_rows():
                if want is not None and r["source"] not in want:
                    continue
                code = _SOURCE_CODE.get(r["source"], "?")
                via = f"via {r['next_hop']}" if r["next_hop"] else "directly connected"
                dev_part = f", {r['iface']}" if r["iface"] else ""
                rows.append(f"{code}    {r['prefix']} [{r['ad']}/{r['metric']}] {via}{dev_part}")
            return "\n".join(rows) + "\n"
        if low.startswith("show arp"):
            if not isinstance(dev, (Host, Router)):
                return "% No ARP table on this device\n"
            rows = ["Address          Hardware Addr        Interface"]
            for ip, (mac, ifname) in sorted(dev.arp_table.items()):
                rows.append(f"{ip!s:<16} {mac:<20} {ifname}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show mac address-table", "show mac-address-table")):
            if not isinstance(dev, Switch):
                return "% Not a switch\n"
            rows = ["Vlan  Mac Address         Port"]
            for row in dev.mac_table_rows():
                rows.append(f"{row['vlan']:<5} {row['mac']:<19} {row['port']}")
            return "\n".join(rows) + "\n"
        if low.startswith("show vlan"):
            if not isinstance(dev, Switch):
                return "% Not a switch\n"
            rows = ["Port     Mode    VLAN(s)"]
            for i in dev.interfaces.values():
                vlans = (
                    str(i.access_vlan)
                    if i.vlan_mode == "access"
                    else (
                        ",".join(map(str, sorted(i.trunk_vlans)))
                        if i.trunk_vlans
                        else "all"
                    )
                )
                rows.append(f"{i.name:<8} {i.vlan_mode:<7} {vlans}")
            return "\n".join(rows) + "\n"
        if low.startswith("show spanning-tree"):
            if not isinstance(dev, Switch):
                return "% Not a switch\n"
            rows = [f"Bridge ID {dev.bridge_id} (STP {'on' if dev.stp_enabled else 'off'})",
                    "Port     Role        State"]
            for i in dev.interfaces.values():
                rows.append(f"{i.name:<8} {i.stp_role:<11} {i.stp_state}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show ip prefix-list", "show route-map")) and self.runcfg is not None:
            return cfgsim.show_policy(self.runcfg.lines, low.split())
        if low == "show ip ospf":
            proc = self._proc("ospf")
            return cfgsim.ospf_summary(proc, False) if proc else "% OSPF is not running\n"
        if low == "show ip ospf interface":
            proc = self._proc("ospf")
            return cfgsim.ospf_interfaces(proc, False) if proc else "% OSPF is not running\n"
        if low.startswith("show ip ospf neighbor"):
            proc = self._proc("ospf")
            if proc is None:
                return "% OSPF is not running\n"
            rows = ["Neighbor ID     State   Area  Address          Interface"]
            for n in proc.neighbor_rows():
                rows.append(
                    f"{n['router_id']:<15} {n['state']:<7} {n.get('area', 0):<5} "
                    f"{n['ip']:<16} {n['iface']}"
                )
            return "\n".join(rows) + "\n"
        if low.startswith("show ip ospf database opaque-area"):
            proc = self._proc("ospf")
            if proc is None:
                return "% OSPF is not running\n"
            rows = ["Opaque Type  Opaque ID  Advertising Router  Seq  TLVs"]
            for o in proc.opaque_rows():
                rows.append(
                    f"{o['opaque_type']:<12} {o['opaque_id']:<10} {o['router_id']:<19} "
                    f"{o['seq']:<4} {o['tlvs']}"
                )
            return "\n".join(rows) + "\n"
        if low.startswith(("show isis neighbors", "show clns neighbors")):
            proc = self._proc("isis")
            if proc is None:
                return "% IS-IS is not running\n"
            rows = ["System Id       Interface  State  IP Address"]
            for n in proc.neighbor_rows():
                rows.append(
                    f"{n['system_id']:<15} {n['iface']:<10} {n['state']:<6} {n['ip']}"
                )
            return "\n".join(rows) + "\n"
        if low.startswith("show isis database"):
            proc = self._proc("isis")
            if proc is None:
                return "% IS-IS is not running\n"
            rows = ["LSPID                 Seq  Links"]
            for l in proc.lsdb_rows():
                rows.append(f"{l['system_id']:<21} {l['seq']:<4} {l['links']}")
            return "\n".join(rows) + "\n"
        if low.startswith(("show ip bgp summary", "show bgp summary")):
            proc = self._proc("bgp")
            if proc is None:
                return "% BGP is not running\n"
            rows = [f"BGP router identifier {proc.router_id}, local AS {proc.asn}",
                    "Neighbor         AS      MsgRcvd MsgSent Up/Down  State         PfxRcd"]
            for p in proc.summary_rows():
                rows.append(
                    f"{p['neighbor']:<16} {p['remote_as']:<7} {p['msgs_in']:>7} {p['msgs_out']:>7} "
                    f"{uptime_text(p['up_since'], self.display_now):<8} {p['state']:<13} {p['prefixes_received']}"
                )
            return "\n".join(rows) + "\n"
        if dev.nos == "frr" and low.startswith("show ip bgp neighbors "):
            proc = self._proc("bgp")
            if proc is None:
                return "% BGP is not running\n"
            words = low.split()
            try:
                peer_ip = IPv4Address(words[4])
            except (IndexError, ValueError):
                return "% No such neighbor\n"
            summary = next((r for r in proc.summary_rows() if r["neighbor"] == str(peer_ip)), None)
            if summary is None:
                return "% No such neighbor\n"
            peer = proc.peers[peer_ip]
            link = "external" if peer.remote_asn != proc.asn else "internal"
            up = uptime_text(summary["up_since"], self.display_now)
            return (
                f"BGP neighbor is {peer_ip}, remote AS {peer.remote_asn}, local AS {proc.asn}, {link} link\n"
                f"  BGP version 4, remote router ID {peer.router_id or 'unknown'}\n"
                f"  BGP state = {summary['state'].capitalize()}, up for {up}\n"
                f"  Last read 00:00:00, Last write 00:00:00\n"
                "  Neighbor capabilities:\n"
                "    4 Byte AS: advertised and received\n"
                "    Route refresh: advertised and received\n"
                "  Message statistics:\n"
                "                         Inq outq  Up/Down State       PfxRcd PfxAcc\n"
                f"    {peer_ip!s:<20} {0:>3} {0:>4} {up:>7} {summary['state'].capitalize():<11} "
                f"{summary['prefixes_received']:<6} {summary['prefixes_received']}\n"
                "  For address family: IPv4 Unicast\n"
                f"  {summary['prefixes_received']} accepted prefixes\n"
                f"  Message received: {summary['msgs_in']}, sent: {summary['msgs_out']}\n"
            )
        if low.startswith(("show etherchannel", "show lacp")):
            from engine.netstack.lag import LagInterface

            lags = [i for i in dev.interfaces.values() if isinstance(i, LagInterface)]
            if not lags:
                return "% No port-channels configured\n"
            rows = ["Group  Mode    Ports"]
            for lag in lags:
                r = lag.status_row(self.net.now)
                ports = " ".join(
                    f"{m['name']}({'P' if m['bundled'] else 'H' if m.get('selected') == 'STANDBY' else 'D' if m['up'] else 's'})"
                    for m in r["members"]
                )
                rows.append(f"{r['name']:<6} {r['mode']:<7} {ports}")
            rows.append("(P) bundled  (H) hot-standby  (D) up, not bundled  (s) link down")
            return "\n".join(rows) + "\n"
        if low.startswith(("show vrrp", "show standby")):
            procs = [
                p for p in getattr(dev, "processes", [])
                if getattr(p, "proto", "") == "vrrp"
            ]
            if not procs:
                return "% VRRP is not running\n"
            # ios-like operators expect HSRP's "standby" vocabulary.
            title = "Standby" if low.startswith("show standby") else "VRRP"
            rows = [f"{title} brief",
                    "Interface  Grp  Prio  State    Virtual IP       Virtual MAC"]
            for p in procs:
                r = p.status_row()
                rows.append(
                    f"{r['iface']:<10} {r['vrid']:<4} {r['priority']:<5} "
                    f"{r['state']:<8} {r['vip']:<16} {r['vmac']}"
                )
            return "\n".join(rows) + "\n"
        if low.startswith("show ip nat translations"):
            if not isinstance(dev, Router):
                return "% Not a router\n"
            rows = ["Proto  Inside               Outside"]
            for b in dev.nat_rows():
                rows.append(f"{b['proto']:<6} {b['inside']:<20} {b['outside']}")
            return "\n".join(rows) + "\n"
        if low.startswith("show access-lists"):
            if not isinstance(dev, Router):
                return "% Not a router\n"
            rows = []
            for ifname, rules in {**dev.acl_in}.items():
                rows.append(f"interface {ifname} in:")
                rows += [f"  {r.as_dict()}" for r in rules]
            for ifname, rules in {**dev.acl_out}.items():
                rows.append(f"interface {ifname} out:")
                rows += [f"  {r.as_dict()}" for r in rules]
            return ("\n".join(rows) or "no access lists configured") + "\n"
        if low.startswith(("show dhcp", "show ip dhcp binding")):
            if not isinstance(dev, Router) or not dev.dhcp_pools:
                return "% No DHCP service\n"
            rows = ["IP address       MAC address          Pool"]
            for pool in dev.dhcp_pools:
                for mac, ip in pool.leases.items():
                    rows.append(f"{ip!s:<16} {mac:<20} {pool.network}")
            return "\n".join(rows) + "\n"
        if low.startswith("show qos interface"):
            return self._show_qos_iface(low.split())
        if low.startswith(("show dns64", "show ip dns64")):
            if not isinstance(dev, Router):
                return "% Not a router\n"
            if dev.dns64_prefix is None:
                return "DNS64: disabled\n"
            return f"DNS64: enabled, prefix {dev.dns64_prefix}\n"
        if low.startswith("show tcp brief") or low == "show tcp":
            if not isinstance(dev, (Host, Router)):
                return "% No TCP on this device\n"
            rows = ["Local Address:Port      Remote Address:Port     State"]
            for c in dev.tcp_conns.values():
                retx = f" retx={c.retx_total}({c.retx_kind})" if c.retx_total else ""
                rows.append(
                    f"{c.local_ip!s}:{c.local_port:<10} "
                    f"{c.remote_ip!s}:{c.remote_port:<10} {c.state}{retx}"
                )
            return "\n".join(rows) + "\n"
        return "% Invalid show command\n"

    def _show_qos_iface(self, words: list[str]) -> str:
        """show qos interface [<name>] — per-class tx/drops table (§2.6)."""
        dev = self.device
        iface_name = words[3] if len(words) >= 4 else None
        ifaces = (
            [dev.interfaces[iface_name]]
            if iface_name and iface_name in dev.interfaces
            else list(dev.interfaces.values())
        )
        if not ifaces:
            return "% No interfaces\n"
        rows = ["Interface        QoS  Class  Tx-Frames  Drops"]
        _names = ("EF", "AF", "BE")
        for i in ifaces:
            enabled = i.attachment is not None and i.attachment.qos.enabled
            state = "on " if enabled else "off"
            for ci, cname in enumerate(_names):
                tx = i.counters.tx_by_class[ci]
                dr = i.counters.drops_queue_by_class[ci]
                rows.append(f"{i.name:<16} {state}  {cname}    {tx:<10} {dr}")
            rows.append(f"  shaper: {self._shaper_row(i)}")
        return "\n".join(rows) + "\n"

    def _shaper_row(self, i: Interface) -> str:
        """One summary line: rate, current tokens, frames still queued, and
        how many times this interface has had to delay a frame for tokens."""
        qos = i.attachment.qos if i.attachment is not None else None
        if qos is None or not qos.shaper_bps:
            return "off"
        tokens = i._shaper_tokens
        tok_str = f"{int(tokens)}B" if tokens is not None else f"{qos.shaper_burst_bytes}B (full)"
        queued = sum(len(q) for q in i._queues)
        return (
            f"{qos.shaper_bps:.0f}bps burst={qos.shaper_burst_bytes}B "
            f"tokens={tok_str} queued={queued} delayed={i.counters.shaper_delays}"
        )

    def _cisco_help(self) -> str:
        return (
            "exec: enable | ping <ip|ipv6> [count] | traceroute <ip|ipv6> |\n"
            "      tcp connect <ip> <port> | tcp close <ip> [port]\n"
            "show: version | ip interface brief | interfaces | ip route | arp |\n"
            "      ipv6 route | ipv6 neighbors | ipv6 interface brief |\n"
            "      mac address-table | vlan | spanning-tree | ip ospf neighbor |\n"
            "      isis neighbors | isis database | ip bgp summary |\n"
            "      ip nat translations | access-lists | dhcp binding | tcp brief\n"
            "config: enable; conf t; interface <name>; ip address <cidr>;\n"
            "        ipv6 address <cidr>; [no] shutdown; switchport mode access|trunk;\n"
            "        switchport access vlan <n>; shape average <bps> [burst-bytes];\n"
            "        ip route <prefix> <next-hop>;\n"
            "        ipv6 route <prefix> <next-hop> [iface]; ipv6 nd ra enable;\n"
            "        tcp listen <port>; end\n"
        )

    # =========================== MikroTik-like ==================================
    def _mikrotik(self, line: str) -> str:
        low = " ".join(line.lower().split())
        dev = self.device
        if low in ("?", "help"):
            return (
                "/ip address print | /ip route print | /ip arp print |\n"
                "/ipv6 address print | /ipv6 route print | /ipv6 neighbor print |\n"
                "/interface print | /system resource print | /ping <ip|ipv6> [count=N]\n"
            )
        if low == "/ipv6 address print":
            rows = ["#  ADDRESS                                  INTERFACE"]
            n = 0
            for i in dev.interfaces.values():
                for ip in [i.link_local, *i.ips6]:
                    rows.append(f"{n}  {ip!s:<40} {i.name}")
                    n += 1
            return "\n".join(rows) + "\n"
        if low == "/ipv6 route print":
            if not isinstance(dev, Router):
                return "no routes\n"
            rows = ["#  DST-ADDRESS              GATEWAY                  DISTANCE"]
            for n, r in enumerate(dev.route_table_rows6()):
                gw = r["next_hop"] or r["iface"] or "-"
                rows.append(f"{n}  {r['prefix']:<24} {gw:<24} {r['ad']}")
            return "\n".join(rows) + "\n"
        if low == "/ipv6 neighbor print":
            rows = ["#  ADDRESS                                  MAC-ADDRESS          INTERFACE"]
            nd = getattr(dev, "nd_cache", {})
            for n, (ip, (mac, ifname)) in enumerate(
                sorted(nd.items(), key=lambda kv: str(kv[0]))
            ):
                rows.append(f"{n}  {ip!s:<40} {mac:<20} {ifname}")
            return "\n".join(rows) + "\n"
        if low == "/routing bgp session print":
            proc = self._proc("bgp")
            rows = ["#  REMOTE-ADDRESS  REMOTE-AS  STATE        PREFIX-COUNT  UPTIME"]
            for n, p in enumerate(proc.summary_rows() if proc else []):
                rows.append(f"{n}{' E' if p['state'] == 'established' else '  '} {p['neighbor']:<15} {p['remote_as']:<10} "
                            f"{p['state']:<12} {p['prefixes_received']:<13} {uptime_text(p['up_since'], self.display_now, '')}".rstrip())
            return "\n".join(rows) + "\n" if len(rows) > 1 else ""
        if low == "/routing ospf neighbor print":
            proc = self._proc("ospf")
            neighbors = proc.neighbor_rows() if proc else []
            heading = (
                f"{'#':<2} {'INSTANCE':<8} {'AREA':<4}   "
                f"{'ADDRESS':<14} {'ROUTER-ID':<14} STATE"
            )
            rows = [heading]
            for n, nb in enumerate(neighbors):
                instance = getattr(proc, "instance_name", None) or "default"
                rows.append(
                    f"{n:<2} {instance:<8} {nb['area']!s:<4}   "
                    f"{nb['ip']:<14} {nb['router_id']:<14} {nb['state']}"
                )
            return "\n".join(rows) + "\n" if len(rows) > 1 else ""
        if low == "/ip arp print":
            rows = ["#  ADDRESS         MAC-ADDRESS          INTERFACE"]
            arp = getattr(dev, "arp_table", {})
            for n, (ip, (mac, ifname)) in enumerate(sorted(arp.items())):
                rows.append(f"{n}  {ip!s:<15} {mac:<20} {ifname}")
            return "\n".join(rows) + "\n"
        if low == "/interface vrrp print":
            procs = [
                p for p in getattr(dev, "processes", [])
                if getattr(p, "proto", "") == "vrrp"
            ]
            rows = ["#  INTERFACE  VRID  PRIORITY  STATE    V-IP"]
            for n, p in enumerate(procs):
                r = p.status_row()
                rows.append(
                    f"{n}  {r['iface']:<10} {r['vrid']:<5} {r['priority']:<9} "
                    f"{r['state']:<8} {r['vip']}"
                )
            return "\n".join(rows) + "\n"
        if low in ("/interface vxlan print", "/interface bridge vxlan print"):
            vx = next(
                (p for p in getattr(dev, "processes", []) if getattr(p, "proto", "") == "vxlan"),
                None,
            )
            if vx is None:
                return "no vxlan interfaces\n"
            rows = ["#  VNI     MAC                  LOCATION"]
            for n, r in enumerate(vx.mac_vni_rows()):
                rows.append(f"{n}  {r['vni']:<7} {r['mac']:<20} {r['location']}")
            return "\n".join(rows) + "\n"
        if low.startswith(("/queue print", "/queue simple print")):
            rows = ["#  INTERFACE        QOS  CLASS  TX-FRAMES  DROPS"]
            _names = ("EF", "AF", "BE")
            for n, i in enumerate(dev.interfaces.values()):
                enabled = i.attachment is not None and i.attachment.qos.enabled
                state = "on " if enabled else "off"
                for ci, cname in enumerate(_names):
                    tx = i.counters.tx_by_class[ci]
                    dr = i.counters.drops_queue_by_class[ci]
                    rows.append(f"{n}  {i.name:<16} {state}  {cname}    {tx:<10} {dr}")
            return "\n".join(rows) + "\n"
        if low == "/system resource print":
            return (
                f"uptime: {self.net.now:.1f}s (simulated)\n"
                f"board-name: {getattr(dev, 'model', '').removeprefix('MikroTik ') or 'NetGeo ' + dev.kind}\nversion: 7.16 (stable)\nplatform: MikroTik\n"
            )
        return f"bad command name {line}\n"

    # =========================== shared apps ==================================
    def _do_ping(self, target: str, count: int = 4) -> str:
        try:
            dst = ip_address(target)
        except ValueError:
            # try DNS via device cache
            cached = getattr(self.device, "dns_cache", {}).get(target)
            if cached is None:
                return f"% cannot resolve {target}\n"
            dst = cached
        try:
            rep = self.net.ping(self.device.name, dst, count=count)
        except ValueError as exc:
            return f"% {exc}\n"
        d = rep.as_dict()
        lines = [f"Sending {count} ICMP echos to {dst}:"]
        for seq, rtt in enumerate(d["rtts_ms"], start=1):
            lines.append(f"  reply seq={seq} time={rtt} ms")
        for err in d["errors"]:
            lines.append(f"  {err}")
        lines.append(
            f"Success rate {100.0 - d['loss_pct']:.0f}% ({d['received']}/{d['sent']})"
            + (
                f", rtt min/avg/max = {d['min_ms']}/{d['avg_ms']}/{d['max_ms']} ms"
                if d["min_ms"] is not None
                else ""
            )
        )
        return "\n".join(lines) + "\n"

    def _do_nslookup(self, qname: str, qtype: str = "A") -> str:
        qtype = qtype.upper()
        if qtype not in ("A", "AAAA"):
            return f"% unsupported query type {qtype}\n"
        if not isinstance(self.device, Host):
            return "% nslookup requires a host\n"
        if self.device.dns_server is None and self.device.dns_server6 is None:
            return "% no DNS server configured\n"
        result: list = [None]
        self.net.start()
        self.device.resolve(self.net, qname, qtype=qtype, callback=result.append)
        self.net.run_for(5.0)
        answer = result[-1]
        if answer is None:
            return f"** server can't find {qname}: NXDOMAIN\n"
        return f"Name:    {qname}\nAddress: {answer}\n"

    def _do_traceroute(self, target: str) -> str:
        try:
            dst = ip_address(target)
        except ValueError:
            return f"% cannot resolve {target}\n"
        try:
            tr = self.net.traceroute(self.device.name, dst)
        except ValueError as exc:
            return f"% {exc}\n"
        lines = [f"Tracing route to {dst}:"]
        for hop in tr.as_dict()["hops"]:
            addr = hop["address"] or "*"
            rtt = f"{hop['rtt_ms']} ms" if hop["rtt_ms"] is not None else "timeout"
            lines.append(f"  {hop['hop']:<3} {addr:<16} {rtt}")
        lines.append("Trace complete." if tr.reached else "Destination not reached.")
        return "\n".join(lines) + "\n"

    def _do_tcp_connect(self, target: str, port: str) -> str:
        try:
            dst = ip_address(target)
            dport = int(port)
        except ValueError:
            return f"% cannot resolve {target}:{port}\n"
        try:
            conn = self.net.tcp_connect(self.device.name, dst, dport)
        except ValueError as exc:
            return f"% {exc}\n"
        reason = f" ({conn.close_reason})" if conn.close_reason else ""
        return (
            f"Trying {dst}:{dport} ...\n"
            f"  state={conn.state}{reason} seq={conn.iss} ack={conn.irs}\n"
        )

    def _do_tcp_close(self, target: str, port: str | None) -> str:
        try:
            dst = ip_address(target)
        except ValueError:
            return f"% cannot resolve {target}\n"
        try:
            n = self.net.tcp_close(self.device.name, dst, int(port) if port else None)
        except ValueError as exc:
            return f"% {exc}\n"
        suffix = f":{port}" if port else ""
        return f"Closed {n} connection(s) to {dst}{suffix}\n"

    # ----- helpers -----------------------------------------------------------------
    def _proc(self, proto: str):
        for p in getattr(self.device, "processes", []):
            if getattr(p, "proto", "") == proto:
                return p
        return None
