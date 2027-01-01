"""NetLab service — live packet-level labs built from stored topologies.

The :class:`LabManager` keeps at most one built :class:`engine.netstack.Network`
per project, fingerprinted against the topology, so consoles, ping/traceroute
and capture inspection all operate on the *same* living lab. Any topology
change (node/link/intent edit) invalidates the lab; the next request rebuilds
and re-converges it.

Node ``intent`` fields understood by the builder (all optional):

    gateway: "192.168.1.1"                 # hosts: default gateway
    gateway6: "2001:db8::1"                # hosts: IPv6 default gateway
    slaac: true                            # hosts: autoconfigure v6 from RA
    dns: "192.168.1.1"                     # hosts: resolver address (IPv4 transport)
    dns6: "2001:db8::1"                    # hosts: resolver address (IPv6 transport);
                                            # tried instead of "dns" when both are set
    vlans: {"<iface-name>": {"mode": "access"|"trunk", "vlan": 10,
                              "allowed": [10, 20], "native": 99}}
    arp: {"ttl": 1200}                     # ARP cache entry lifetime, seconds
    static_routes: [{"prefix": "0.0.0.0/0", "next_hop": "10.0.0.1"}]
    static_routes6: [{"prefix": "::/0", "next_hop": "2001:db8::1",
                      "iface": null}]
    ipv6_ra: {"enabled": true, "interval": 30}   # routers: advertise /64s
    vrrp: [{"iface": "eth0", "vrid": 10, "vip": "192.168.1.254",
            "priority": 120, "adv_interval": 1.0, "preempt": true}]
    lag: [{"name": "po1", "members": ["eth1", "eth2"], "mode": "lacp"|"passive"|"static",
           "rate": "fast"|"slow", "max_bundle": N}]
    ospf: {"enabled": true, "router_id": "1.1.1.1", "hello": 10,
           "areas": {"eth0": 0, "eth1": 1}, "default_originate": false,
           "redistribute": {"static": {"metric": 20, "metric_type": 2}}}
           # redistribute: source ("static"|"connected") -> Type-5 metric +
           # metric_type (1=E1 adds internal cost to the ASBR, 2=E2 default)
    isis: {"enabled": true, "system_id": "1921.6800.1001", "level": 2,
           "hello": 10, "interfaces": ["eth0", "eth1"]}
           # "interfaces" may instead be {"eth0": 20, "eth1": 10} for per-iface
           # metrics; a bare list uses the default metric (10). L2 single-area.
    bgp: {"asn": 65001, "router_id": "1.1.1.1",
          "neighbors": [{"ip": "10.0.0.2", "asn": 65002}],
          "networks": ["198.51.100.0/24"]}
          # optional: "ebgp_requires_policy": true (RFC 8212; default off),
          # "prefix_lists": {"PL": [{"action", "prefix", "ge", "le"}]},
          # "route_maps": {"RM": [{"seq", "action", "match": {...}, "set": {...}}]}
          # (see bgp.RouteMap.parse), neighbor "route_map_in"/"route_map_out": "RM",
          # "next_hop_self": true
    mpls: true                             # routers: run LDP-lite label dist.
          # or {"enabled": true, "label_base": 100} for a distinct label space
    vrf: {"<iface-name>": {"name": "red", "rd": "65000:1",
                           "rt_import": ["100:1"], "rt_export": ["100:1"]}}
          # routers: L3VPN VRFs bound to interfaces; VPNv4 rides the iBGP peers
    vxlan: {"access": {"<iface-name>": 10}}       # routers: VTEP; access port
          # -> VNI bindings. EVPN Type-2/Type-3 ride the iBGP peers (TCP:179);
          # loopback = VTEP IP; underlay reachability via OSPF/IS-IS/BGP.
    dhcp_server: {"pools": [{"network": "192.168.88.0/24", "gateway": "192.168.88.1",
                             "dns": "...", "lease_s": 86400}]}
    dns_zone: {"nas.lab": "192.168.1.40"}
    dns_zone6: {"nas.lab": "2001:db8::40"}   # AAAA records (optional, same zone)
    dns64: {"enabled": true}                 # RFC 6147 resolver role on this router;
            # synthesizes AAAA from dns_zone's A via the well-known 64:ff9b::/96
            # (matches nat64's prefix below) when no real AAAA exists
    nat: {"inside": ["eth0"], "outside": "eth1"}
    nptv6: {"internal": "fd01:203:405::/48", "external": "2001:db8:1::/48",
            "inside": ["eth0"], "outside": "eth1"}   # RFC 6296, stateless 1:1
    nat64: {"inside": ["eth0"], "outside": "eth1"}   # RFC 6146, well-known
            # prefix 64:ff9b::/96 (RFC 6052) — stateful, PAT-style like "nat"
    acl: {"<iface-name>": {"in": [{"action": "deny", "proto": "icmp",
                                   "src": "10.0.0.0/8", "dst": null,
                                   "dst_port": null}], "out": [...]}}
          # IPv6 rules use "src6"/"dst6" (IPv6Network strings) instead of
          # "src"/"dst", and proto "icmpv6"; "icmp_type" matches
          # IcmpMessage/Icmpv6Message.type (e.g. 135/136 = NDP NS/NA).
          # "src_port" matches the L4 source port; "proto" may also be a
          # protocol / IPv6 Next Header number as a string ("58").
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache, partial
from ipaddress import IPv4Address, IPv4Network, IPv6Address, IPv6Network

from fastapi.concurrency import run_in_threadpool

from app.exceptions.base import SeekUnavailable
from app.models import Topology, project_capabilities
from app.models.schemas import NODE_UI_ONLY_FIELDS
from app.services.events import get_bus
from app.services.ifnames import sim_name
from engine.netstack import Network
from engine.netstack.addr import cidr_error, parse_ip_interface, parse_ip_interface6
from engine.netstack.cli import CliSession
from engine.netstack.device import Device, Host, L3Device
from engine.netstack.l3switch import BridgeRouter, L3Switch, svi_vlan
from engine.netstack.protocols.bgp import BgpProcess, RouteMap
from engine.netstack.protocols.isis import IsisProcess
from engine.netstack.protocols.mpls import L3vpnProcess, LdpProcess
from engine.netstack.protocols.ospf import OspfProcess
from engine.netstack.protocols.sr import SrProcess
from engine.netstack.protocols.vrrp import VrrpProcess
from engine.netstack.protocols.vxlan import VxlanProcess
from engine.netstack.qos import QosConfig
from engine.netstack.routing import (
    NAT64_WELLKNOWN_PREFIX,
    AclRule,
    DhcpPool,
    Firewall,
    Route,
    Router,
)
from engine.netstack.switching import Switch

logger = logging.getLogger("netgeo.netlab")

_MBPS = 1_000_000
_LAB_IDLE_TTL_S = 1800.0  # labs untouched this long are evicted on the next lab build

# Node kinds that behave as an L2 bridge in the lab.
_L2_KINDS = {"switch", "ap", "olt", "cloud"}
_HOST_KINDS = {"host", "server"}


# NOS whose console shows config-gen's render as its running-config (Slice 3.2).
_CONSOLE_CONFIG_NOS = {"ios", "iosxr", "nxos", "frr", "eos", "junos", "vrp", "sros", "srl", "routeros", "zxr-os"}


def _console_config(node):
    """Lazy: rendered when a console session first opens, not at every lab build."""
    from app.services import configgen

    try:
        rc = configgen.running_config(node)
    except configgen.ConfigGenError:
        return None
    if stored := (node.intent or {}).get("console_config"):  # console edits persisted by cliwriteback.node_patch
        rc.lines = stored.rstrip("\n").split("\n")
    return rc


def _vendor_cli_nos(device_type_id: str) -> str | None:
    """The pack's first vendor NOS outside the API enum that has a console dialect (fortios, panos)."""
    from app.api.device_types import device_index
    from engine.netstack.cli.dialects import canonical_nos

    dt = device_index().get(device_type_id)
    return next((canonical_nos(str(x)) for x in ((dt.nos or []) if dt else []) if canonical_nos(str(x)) in ("fortios", "panos")), None)


def _ros_bridge_plan(node) -> dict | None:
    """The RouterOS bridge the stored console config declares, when it has ports (N-73); else None."""
    if str(node.nos) != "routeros" or str(node.kind) in _L2_KINDS | _HOST_KINDS:
        return None
    if "bridge port" not in ((node.intent or {}).get("console_config") or ""):
        return None
    from engine.netstack.cli import routeros

    rc = _console_config(node)
    plan = routeros.bridge_plan(rc) if rc is not None else None
    return plan if plan and plan["ports"] else None


def lab_shape(node) -> tuple:
    """What decides a node's device class in the lab: a change needs a rebuild, not an in-place write-back."""
    return _routes_ip(node), _ros_bridge_plan(node)


def native_console_text(node) -> str | None:
    """FortiOS/PAN-OS text of a node whose console was never used (Export, N-55): that console's own render."""
    if str(node.nos) != "forgeos" or not node.device_type_id or _vendor_cli_nos(node.device_type_id) is None:
        return None
    from app.models import Project

    net = build_network(Topology(project=Project(id=node.project_id, name="export"), nodes=[node]))
    return CliSession(net, net.find_device(node.id)).runcfg.text()


def _fingerprint(topo: Topology) -> str:
    # canvas annotations are decoration: moving one must not rebuild the lab
    blob = topo.model_dump_json(exclude={"nodes": {"__all__": NODE_UI_ONLY_FIELDS}, "annotations": True, "project": {"annotations"}})
    return hashlib.sha256(blob.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

# The simulated internet of a Cloud in ``internet`` mode: RFC 5737 documentation blocks plus the two public resolvers
# everybody pings first. It lives inside the simulator only, so none of it can clash with (or reach) the real ones.
INTERNET_SITES = {"example.com": "203.0.113.10", "web.example.net": "203.0.113.20", "dns.example.org": "192.0.2.53",
                  "dns.google": "8.8.8.8", "one.one.one.one": "1.1.1.1"}
_INTERNET_WAN = IPv4Network("198.51.100.0/24")  # one /30 per cable
_INTERNET_MAX_SITES = 64


def is_internet(n) -> bool:
    uplink = (n.intent or {}).get("uplink")
    return str(n.kind) == "cloud" and isinstance(uplink, dict) and uplink.get("mode") == "internet"


def _internet_cfg(n) -> dict:
    cfg = (n.intent or {}).get("internet")
    return cfg if isinstance(cfg, dict) else {}


def _wan_port(k: int) -> IPv4Address | None:
    """Network address of cable ``k``'s /30; None once the /24 is used up (64 cables)."""
    return _INTERNET_WAN[4 * k] if 0 <= k < 64 else None


def _sites(cfg: dict) -> dict[str, IPv4Address]:
    """The built-in sites plus the user's own. A stored entry may be a typo or junk: it is skipped, the lab still builds."""
    own = cfg.get("sites")
    out: dict[str, IPv4Address] = {}
    for name, ip in [*INTERNET_SITES.items(), *(own.items() if isinstance(own, dict) else ())][:_INTERNET_MAX_SITES]:
        try:
            addr = IPv4Address(str(ip).strip())
        except ValueError:
            continue
        if addr in _INTERNET_WAN or addr.is_multicast or addr.is_loopback or addr.is_unspecified or not str(name).strip():
            continue
        out[str(name).strip().lower()] = addr
    return out


def _build_internet(net: Network, isp: Router, cfg: dict) -> None:
    """Port k is the /30 198.51.100.(4k+0..3): the ISP takes .(4k+1), the lab router or PC on that cable .(4k+2), by hand
    or by DHCP. No NAT and no route back to private space: a lab behind private addresses has to bring its own NAT."""
    for k, iface in enumerate(i for i in isp.interfaces.values() if not i.virtual):
        base = _wan_port(k)
        if not iface.ips and base is not None:
            iface.ips = [parse_ip_interface(f"{base + 1}/30")]
        if iface.ips:
            isp.add_dhcp_pool(DhcpPool(network=iface.ips[0].network, gateway=iface.ips[0].ip,
                                       dns=IPv4Address(INTERNET_SITES["dns.example.org"]), range_start=2, range_end=2))
    seen: set[IPv4Address] = set()
    for name, ip in _sites(cfg).items():
        if ip not in seen:
            net.add_iface(isp, f"site{len(seen)}", [f"{ip}/32"]).virtual = True
            seen.add(ip)
        isp.dns_zone[name] = ip
    isp.tcp_listen(80)
    isp.tcp_listen(443)


def _num(v, lo: float, hi: float) -> float:
    """A stored uplink setting may be missing or junk (old state file, import): clamp it, never fail the build."""
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return 0.0


def _routes_ip(n) -> bool:
    """A multilayer switch (catalog l3_capable) with an address on a port forwards IP: the sim models it as a router."""
    from app.api.device_types import device_index

    dt = device_index().get(n.device_type_id or "")
    return str(n.kind) == "switch" and bool(dt and dt.l3_capable)


def _good_ips(net: Network, node: str, iface: str, ips) -> list[str]:
    """The addresses the lab can run; a bad stored one (an old state file, an import) is left out and reported (T-27)."""
    out = []
    for ip in ips or []:
        if why := cidr_error(str(ip), need_prefix=False):
            net.bad_ips.append({"node": node, "iface": iface, "ip": str(ip), "message": f"{node} {iface}: {why}"})
        else:
            out.append(str(ip))
    return out


def bad_ip_error(net: Network) -> str | None:
    """Play refuses a lab with a bad stored address and says which one (T-27)."""
    bad = getattr(net, "bad_ips", None)
    return (f"Cannot run the lab: {bad[0]['message']}. Fix the address in the Inspector." if bad else None)


def build_network(topo: Topology, seed: int = 0) -> Network:
    """Construct a runnable lab from a stored topology."""
    from app.api.device_types import device_index as _device_index

    net = Network(seed=seed)
    net.bad_ips = []
    iface_owner: dict[str, tuple[str, str]] = {}  # iface id -> (node id, iface name)

    for n in topo.nodes:
        kind = str(n.kind)
        mode = str(n.mode)
        ros_bridge = None
        if kind == "switch" and _routes_ip(n):
            dev: Device = L3Switch(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
        elif is_internet(n):  # a Cloud in "internet" mode is the simulated ISP: one router with public sites behind it
            dev = Router(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
        elif kind in _L2_KINDS:
            dev = Switch(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
        elif kind == "firewall":
            dev = Firewall(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
        elif kind in _HOST_KINDS:
            dev = Host(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
            dev.os = n.os   # picks the simulated Linux/Windows shell for the console
        elif (ros_bridge := _ros_bridge_plan(n)) is not None:  # a RouterOS bridge switches L2 between its ports (N-73)
            dev = BridgeRouter(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
        else:  # router and anything router-like
            dev = Router(n.name, node_id=n.id, nos=str(n.nos), mode=mode)
        net.add_device(dev)
        if dt := _device_index().get(n.device_type_id or ""):  # the catalog's model name, as the NOS shows it (N-43, N-51)
            dev.model = re.sub(r"\s*\(.*\)\s*$", "", dt.name)
        if str(n.nos) == "forgeos" and n.device_type_id:   # a FortiGate/PA stored as forgeos still gets its vendor CLI (RC24 N-05)
            dev.cli_nos = _vendor_cli_nos(n.device_type_id)
        if str(n.nos) in _CONSOLE_CONFIG_NOS:
            dev.config_source = partial(_console_config, n)
        else:  # FortiOS/PAN-OS/VyOS keep their own config model and replay this text (N-54)
            dev.console_text = (n.intent or {}).get("console_config")

        intent = n.intent or {}
        if isinstance(dev, Switch) and (stp := intent.get("stp")):
            dev.priority, dev.stp_enabled = int(stp.get("priority", 32768)), bool(stp.get("enabled", True))
        if isinstance(dev, Switch):
            dev.suspended_vlans = {int(v) for v in intent.get("shutdown_vlans") or []}
            if intent.get("no_ip_routing"):
                dev.ip_forwarding = False
        vlans = intent.get("vlans") or {}
        siblings = {i.name for i in n.interfaces}
        dev.iface_alias = {}  # stored pack name -> lab name, where they differ (N-01)
        for i in n.interfaces:
            name = sim_name(i.name, str(n.nos), siblings)
            if name != i.name:
                dev.iface_alias[i.name] = name
            iface = net.add_iface(dev, name, _good_ips(net, n.name, i.name, i.ip))
            iface.wants_cable = True
            if i.mac:
                try:
                    from engine.netstack.addr import MacAddr

                    iface.mac = MacAddr(i.mac)
                except ValueError:
                    pass
            iface.enabled = i.admin_enabled  # console `shutdown` is stored here (cliwriteback, N-30)
            _apply_vlan(iface, vlans.get(name, vlans.get(i.name)))
            iface_owner[i.id] = (n.id, name)
        for v in intent.get("virtual_ifaces") or []:  # console-made loopbacks/bridges (cliwriteback, N04)
            if isinstance(v, dict) and v.get("name") and v["name"] not in dev.interfaces:
                if v.get("parent"):  # an 802.1Q sub-interface; one of a port-channel waits until that is built
                    _add_subif(net, dev, v)
                    continue
                if isinstance(dev, L3Switch) and (svi_vlan(str(v["name"])) or v["name"] in (ros_bridge or {}).get("bridges", {})):
                    vif = dev.ensure_svi(net, svi_vlan(str(v["name"])), str(v["name"]))
                    vif.ips = [parse_ip_interface(x) for x in _good_ips(net, n.name, v["name"], v.get("ip")) if ":" not in x]
                else:
                    vif = net.add_iface(dev, str(v["name"]), _good_ips(net, n.name, v["name"], v.get("ip")))
                    vif.virtual = True
                vif.enabled = not v.get("shutdown")

        _apply_intent(net, dev, intent)
        if is_internet(n):
            _build_internet(net, dev, _internet_cfg(n))
        if ros_bridge is not None:
            from engine.netstack.cli import routeros

            for br in ros_bridge["bridges"]:
                dev.ensure_svi(net, 1, br)
            routeros.apply_bridge(dev, ros_bridge)
        stored = {dev.iface_alias.get(i.name, i.name) for i in n.interfaces}
        for name, vcfg in vlans.items():  # port-channels exist only after _apply_intent built them
            if name not in stored and name in dev.interfaces:
                _apply_vlan(dev.interfaces[name], vcfg)

    isp = {n.id: _internet_cfg(n) for n in topo.nodes if is_internet(n)}  # per-cloud uplink quality
    unpowered = {n.id for n in topo.nodes if n.power_state == "off"}  # a dead chassis carries nothing
    for l in topo.links:
        a = _resolve_iface(net, iface_owner, l.a_iface)
        b = _resolve_iface(net, iface_owner, l.b_iface)
        if a is None or b is None:
            logger.warning("link %s references unresolvable endpoint(s); skipped", l.id)
            continue
        ends = {iface_owner[l.a_iface][0], iface_owner[l.b_iface][0]}
        q = next((isp[e] for e in ends if e in isp), {})
        net.connect(
            l.id,
            a,
            b,
            bandwidth_bps=float(l.bandwidth) * _MBPS,
            delay=(l.delay + _num(q.get("latency_ms"), 0, 10_000)) / 1000.0,
            loss=min(1.0, l.loss + _num(q.get("loss_pct"), 0, 100) / 100.0),
            mtu=l.mtu,
            up=str(l.status) == "up" and not ends & unpowered and not q.get("down"),
            kind=str(l.type),
        )
    return net


def _apply_vlan(iface, vcfg) -> None:
    if not isinstance(vcfg, dict):
        return
    if vcfg.get("mode") == "routed":
        if isinstance(iface.device, L3Switch):
            iface.device.routed_ports.add(iface.name)
        return
    iface.vlan_mode = str(vcfg.get("mode", "access"))
    if "vlan" in vcfg:
        iface.access_vlan = int(vcfg["vlan"])
    if isinstance(vcfg.get("allowed"), list):
        iface.trunk_vlans = {int(v) for v in vcfg["allowed"]}
    if "native" in vcfg:
        iface.native_vlan = int(vcfg["native"])


def _resolve_iface(net: Network, owner: dict, ref: str):
    """A link endpoint may be an interface id or (frontend fallback) a node
    id/name — in that case auto-provision the next ethN port."""
    hit = owner.get(ref)
    if hit is not None:
        node_id, iface_name = hit
        dev = net.devices_by_id.get(node_id)
        return dev.interfaces.get(iface_name) if dev else None
    dev = net.find_device(ref)
    if dev is None:
        return None
    n = 0
    while f"eth{n}" in dev.interfaces:
        n += 1
    return net.add_iface(dev, f"eth{n}")


def _add_subif(net: Network, dev: Device, v: dict) -> None:
    sub = net.add_subif(dev, str(v["name"]), str(v["parent"]), v.get("vlan"), bool(v.get("native")))
    if sub is not None:
        good = _good_ips(net, dev.name, v["name"], v.get("ip"))
        sub.ips, sub.ips6 = [parse_ip_interface(x) for x in good if ":" not in x], [parse_ip_interface6(x) for x in good if ":" in x]
        sub.enabled = not v.get("shutdown")


def _apply_intent(net: Network, dev: Device, intent: dict) -> None:
    # Link aggregation first — any device kind can bundle ports (NG-SIM-04).
    for lag in intent.get("lag") or []:
        try:
            port = dev.create_lag(
                str(lag["name"]),
                [str(m) for m in lag.get("members") or []],
                mode=str(lag.get("mode", "lacp")),
                rate=str(lag.get("rate", "fast")),
                max_bundle=int(lag["max_bundle"]) if lag.get("max_bundle") is not None else None,
            )
            good = _good_ips(net, dev.name, port.name, lag.get("ip"))  # a routed port-channel
            port.ips = [parse_ip_interface(x) for x in good if ":" not in x]
            port.ips6 = [parse_ip_interface6(x) for x in good if ":" in x]
        except (KeyError, ValueError, TypeError) as exc:
            logger.warning("%s: bad lag config %r: %s", dev.name, lag, exc)

    for v in intent.get("virtual_ifaces") or []:
        if isinstance(v, dict) and v.get("parent") and v.get("name") not in dev.interfaces:
            _add_subif(net, dev, v)

    arp_cfg = intent.get("arp") or {}
    if isinstance(dev, L3Device) and arp_cfg.get("ttl") is not None:
        try:
            dev.arp_ttl = float(arp_cfg["ttl"])
        except (TypeError, ValueError) as exc:
            logger.warning("%s: bad arp config %r: %s", dev.name, arp_cfg, exc)

    if isinstance(dev, Host):
        gw = intent.get("gateway")
        if gw:
            dev.default_gateway = IPv4Address(gw)
        gw6 = intent.get("gateway6")
        if gw6:
            dev.default_gateway6 = IPv6Address(gw6)
        if intent.get("slaac"):
            for iface in dev.interfaces.values():
                iface.slaac = True
        dns = intent.get("dns")
        if dns:
            dev.dns_server = IPv4Address(dns)
        dns6 = intent.get("dns6")
        if dns6:
            dev.dns_server6 = IPv6Address(dns6)
        return

    if not isinstance(dev, Router):
        return

    for sr in intent.get("static_routes") or []:
        try:
            dev.add_static_route(sr["prefix"], sr["next_hop"]).distance = sr.get("distance")
        except (KeyError, ValueError) as exc:
            logger.warning("%s: bad static route %r: %s", dev.name, sr, exc)

    for sr in intent.get("iface_routes") or []:
        dev.routes.append(Route(prefix=IPv4Network(sr["prefix"]), next_hop=None, iface_name=sr["iface"], source="static", distance=sr.get("distance")))
    for prefix in intent.get("blackhole_routes") or []:
        dev.routes.append(Route(prefix=IPv4Network(prefix), next_hop=None, iface_name=None, source="static", blackhole=True))
    for sr in intent.get("static_routes6") or []:
        try:
            dev.add_static_route6(sr["prefix"], sr["next_hop"], sr.get("iface"))
        except (KeyError, ValueError) as exc:
            logger.warning("%s: bad static v6 route %r: %s", dev.name, sr, exc)

    ra_cfg = intent.get("ipv6_ra") or {}
    if ra_cfg.get("enabled"):
        dev.enable_ra(interval=float(ra_cfg.get("interval", 30.0)))

    if isinstance(dev, Router):
        dev.dhcp_helpers = {str(k): [IPv4Address(x) for x in v] for k, v in (intent.get("dhcp_relay") or {}).items()}

    for v in intent.get("vrrp") or []:
        try:
            VrrpProcess(
                dev,
                iface_name=str(v["iface"]),
                vrid=int(v["vrid"]),
                vip=IPv4Address(v["vip"]),
                priority=int(v.get("priority", 100)),
                adv_interval=float(v.get("adv_interval", 1.0)),
                preempt=bool(v.get("preempt", True)),
                kind=str(v.get("kind", "vrrp")),
                hsrp_version=int(v.get("hsrp_version", 1)),
            ).from_cli = bool(v.get("console"))
        except (KeyError, ValueError) as exc:
            logger.warning("%s: bad vrrp config %r: %s", dev.name, v, exc)

    ospf_cfg = intent.get("ospf") or {}
    if ospf_cfg.get("enabled"):
        proc = OspfProcess(
            dev,
            router_id=ospf_cfg.get("router_id"),
            hello_interval=float(ospf_cfg.get("hello", 10.0)),
            dead_interval=float(ospf_cfg["dead"]) if ospf_cfg.get("dead") is not None else None,
            ifaces=ospf_cfg.get("ifaces"),
            areas={
                str(k): int(v) for k, v in (ospf_cfg.get("areas") or {}).items()
            },
            default_originate=bool(ospf_cfg.get("default_originate", False)),
            redistribute=ospf_cfg.get("redistribute"),
        )
        if ospf_cfg.get("name") is not None:
            proc.instance_name = str(ospf_cfg["name"])
        if ospf_cfg.get("passive") is not None:
            proc.passive = set(map(str, ospf_cfg["passive"]))
        proc.area_names = {
            int(n["area"]): str(n["area_name"])
            for n in ospf_cfg.get("networks") or []
            if n.get("area_name")
        }

    isis_cfg = intent.get("isis") or {}
    if isis_cfg.get("enabled"):
        ifaces_cfg = isis_cfg.get("interfaces")
        ifaces: list[str] | None = None
        metrics: dict[str, int] = {}
        if isinstance(ifaces_cfg, dict):
            ifaces = [str(k) for k in ifaces_cfg]
            metrics = {str(k): int(v) for k, v in ifaces_cfg.items()}
        elif isinstance(ifaces_cfg, list):
            ifaces = [str(i) for i in ifaces_cfg]
            metrics = {str(k): int(v) for k, v in (isis_cfg.get("metrics") or {}).items()}
        proc = IsisProcess(
            dev,
            system_id=isis_cfg.get("system_id"),
            level=int(isis_cfg.get("level", 2)),
            hello_interval=float(isis_cfg.get("hello", 10.0)),
            ifaces=ifaces,
            metrics=metrics,
            area_id=str(isis_cfg.get("area_id", "49.0001")),
        )
        proc.from_cli = bool(isis_cfg.get("console"))  # console-owned: removing `router isis` stops it

    # Segment Routing (SR-MPLS, NG-SIM-09): rides the node's OSPF process; node_sid is an SRGB index.
    sr_cfg = intent.get("sr") or {}
    if sr_cfg.get("enabled"):
        try:
            ospf = next((p for p in dev.processes if p.proto == "ospf"), None)
            if ospf is None:
                raise ValueError("sr needs ospf enabled on the same node")
            base = int(sr_cfg.get("srgb_base", 16000))
            size = int(sr_cfg.get("srgb_range", 8000))
            sid = int(sr_cfg["node_sid"])
            if base < 16 or size < 1 or base + size - 1 > 0xFFFFF:  # labels 0-15 reserved, 20-bit space
                raise ValueError(f"SRGB {base}+{size} outside the MPLS label space (16..1048575)")
            if not 0 <= sid < size:
                raise ValueError(f"node_sid index {sid} outside SRGB range 0..{size - 1}")
            for other in net.devices_by_id.values():
                for p in other.processes:
                    if p.proto == "sr" and other is not dev:
                        if p.node_sid == sid:
                            raise ValueError(f"node_sid {sid} already used by {other.name}")
                        if (p.srgb_base, p.srgb_range) != (base, size):  # engine assumes a uniform SRGB
                            raise ValueError(f"SRGB differs from {other.name} ({p.srgb_base}+{p.srgb_range})")
            SrProcess(dev, ospf, node_sid=sid, srgb_base=base, srgb_range=size,
                      adj_sid_base=int(sr_cfg.get("adj_sid_base", 15000)),
                      no_php=bool(sr_cfg.get("no_php", False)))
        except (KeyError, ValueError) as exc:
            logger.warning("%s: bad sr config %r: %s", dev.name, sr_cfg, exc)

    bgp_cfg = intent.get("bgp") or {}
    if bgp_cfg.get("asn"):
        proc = BgpProcess(
            dev,
            asn=int(bgp_cfg["asn"]),
            router_id=bgp_cfg.get("router_id"),
            keepalive_interval=float(bgp_cfg.get("keepalive", 30.0)),
            ebgp_requires_policy=bool(bgp_cfg.get("ebgp_requires_policy", False)),
        )
        proc.cluster_id = bgp_cfg.get("cluster_id") or None
        proc.network_needs_route = bool(bgp_cfg.get("network_needs_route"))
        proc.strict_source = bool(bgp_cfg.get("strict_source"))
        proc.from_cli = bool(bgp_cfg.get("console"))  # the console edits/removes its peers after a rebuild (R02)
        rmaps: dict[str, RouteMap] = {}
        for name, entries in (bgp_cfg.get("route_maps") or {}).items():
            try:
                rmaps[str(name)] = RouteMap.parse(entries, bgp_cfg.get("prefix_lists") or {})
            except (KeyError, ValueError, TypeError, re.error) as exc:
                logger.warning("%s: bad route-map %r: %s", dev.name, name, exc)
                rmaps[str(name)] = RouteMap()   # a broken policy denies rather than permits
        for nb in bgp_cfg.get("neighbors") or []:
            try:
                rm_in, rm_out = nb.get("route_map_in"), nb.get("route_map_out")
                proc.add_neighbor(
                    nb["ip"],
                    int(nb["asn"] if "asn" in nb else nb["remote_as"]),  # templates/UI write remote_as
                    rr_client=bool(nb.get("rr_client", False)),
                    prefix_list_in=nb.get("prefix_list_in"),
                    prefix_list_out=nb.get("prefix_list_out"),
                    next_hop_self=bool(nb.get("next_hop_self", False)),
                    # an unknown route-map name denies everything (empty map = implicit deny)
                    route_map_in=rmaps.get(rm_in, RouteMap()) if rm_in else None,
                    route_map_out=rmaps.get(rm_out, RouteMap()) if rm_out else None,
                )
                proc.peers[IPv4Address(nb["ip"])].next_hop_self_all = bool(nb.get("next_hop_self_all", False))
                peer = proc.peers[IPv4Address(nb["ip"])]
                peer.send_community = bool(nb.get("send_community", True))
                peer.admin_down = bool(nb.get("shutdown", False))
                peer.update_source = nb.get("update_source") or None
            except (KeyError, ValueError) as exc:
                logger.warning("%s: bad bgp neighbor %r: %s", dev.name, nb, exc)
        # networks: "10.0.0.0/24" or {"prefix": ..., "communities": [...]}
        for entry in bgp_cfg.get("networks") or []:
            try:
                if isinstance(entry, dict):
                    proc.advertise_network(
                        entry["prefix"], entry.get("communities") or ()
                    )
                else:
                    proc.advertise_network(entry)
            except (KeyError, ValueError) as exc:
                logger.warning("%s: bad bgp network %r: %s", dev.name, entry, exc)

    # MPLS LDP-lite + L3VPN (NG-SIM-08).
    mpls_cfg = intent.get("mpls")
    if mpls_cfg:
        cfg = mpls_cfg if isinstance(mpls_cfg, dict) else {}
        if cfg.get("enabled", True):
            LdpProcess(dev, label_base=int(cfg.get("label_base", 16)))

    vrf_cfg = intent.get("vrf") or {}
    if vrf_cfg:
        l3vpn = L3vpnProcess(dev, vpn_label_base=int(intent.get("vpn_label_base", 1000)))
        seen: dict[str, None] = {}
        # Deterministic VPN-label order: VRFs added sorted by name.
        for iface_name, vc in sorted(vrf_cfg.items(), key=lambda kv: str(kv[1].get("name", kv[0]))):
            try:
                name = str(vc["name"])
                if name not in seen:
                    l3vpn.add_vrf(
                        name,
                        rd=str(vc.get("rd", "")),
                        rt_import=vc.get("rt_import") or [],
                        rt_export=vc.get("rt_export") or [],
                    )
                    seen[name] = None
                l3vpn.bind_iface(str(iface_name), name)
            except (KeyError, ValueError) as exc:
                logger.warning("%s: bad vrf config %r: %s", dev.name, vc, exc)

    # EVPN/VXLAN VTEP (NG-SIM-10): one VTEP per node; EVPN rides the iBGP peers.
    vxlan_cfg = intent.get("vxlan") or {}
    access = vxlan_cfg.get("access") or {}
    if access:
        vx = VxlanProcess(dev)
        for iface_name, vni in sorted(access.items()):
            try:
                vx.bind_access(str(iface_name), int(vni))
            except (KeyError, ValueError) as exc:
                logger.warning("%s: bad vxlan access %r: %s", dev.name, iface_name, exc)

    dhcp_cfg = intent.get("dhcp_server") or {}
    for pool in dhcp_cfg.get("pools") or []:
        try:
            dev.add_dhcp_pool(
                DhcpPool(
                    network=IPv4Network(pool["network"]),
                    gateway=IPv4Address(pool["gateway"]),
                    dns=IPv4Address(pool["dns"]) if pool.get("dns") else None,
                    lease_s=int(pool.get("lease_s", 86400)),
                    range_start=int(pool.get("range_start", 10)),
                    range_end=int(pool.get("range_end", 250)),
                    excluded=tuple((int(lo), int(hi)) for lo, hi in pool.get("excluded") or ()),
                )
            )
        except (KeyError, ValueError) as exc:
            logger.warning("%s: bad dhcp pool %r: %s", dev.name, pool, exc)

    for qname, addr in (intent.get("dns_zone") or {}).items():
        try:
            dev.dns_zone[str(qname).lower()] = IPv4Address(addr)
        except ValueError:
            pass

    for qname, addr in (intent.get("dns_zone6") or {}).items():
        try:
            dev.dns_zone6[str(qname).lower()] = IPv6Address(addr)
        except ValueError:
            pass

    dns64_cfg = intent.get("dns64") or {}
    if dns64_cfg.get("enabled"):
        try:
            prefix = dns64_cfg.get("prefix")
            dev.enable_dns64(IPv6Network(prefix) if prefix else NAT64_WELLKNOWN_PREFIX)
        except ValueError as exc:
            logger.warning("%s: bad dns64 config %r: %s", dev.name, dns64_cfg, exc)

    nat_cfg = intent.get("nat") or {}
    if nat_cfg.get("outside"):
        port_forwards, typed = [], []  # typed: from the console, whose config may later remove them
        for pf in nat_cfg.get("port_forwards") or []:
            try:
                (typed if pf.get("cli") else port_forwards).append((
                    str(pf["proto"]),
                    int(pf["outside_port"]),
                    str(pf["inside_ip"]),
                    int(pf["inside_port"]),
                ))
            except (KeyError, ValueError) as exc:
                logger.warning("%s: bad nat port_forward %r: %s", dev.name, pf, exc)
        dev.enable_nat(
            list(nat_cfg.get("inside") or []), str(nat_cfg["outside"]), port_forwards
        )
        if typed:
            dev.enable_nat(list(nat_cfg.get("inside") or []), str(nat_cfg["outside"]), typed, from_cli=True)
        dev.nat_outside_also = set(nat_cfg.get("also") or [])
        dev.nat_own_ip = set(nat_cfg.get("own") or [])
        if nat_cfg.get("sources") is not None:
            dev.nat_sources = [IPv4Network(n) for n in nat_cfg["sources"]]
        try:
            pool = nat_cfg.get("pool") or {}
            dev.set_nat_globals(
                (IPv4Address(pool["first"]), IPv4Address(pool["last"])) if pool else None, bool(pool.get("overload", True)),
                {IPv4Address(m["inside"]): IPv4Address(m["outside"]) for m in nat_cfg.get("static") or []})
        except (KeyError, TypeError, ValueError) as exc:
            logger.warning("%s: bad nat pool/static %r: %s", dev.name, nat_cfg, exc)

    nptv6_cfg = intent.get("nptv6") or {}
    if nptv6_cfg.get("internal") and nptv6_cfg.get("external") and nptv6_cfg.get("outside"):
        try:
            dev.enable_nptv6(
                IPv6Network(nptv6_cfg["internal"]),
                IPv6Network(nptv6_cfg["external"]),
                list(nptv6_cfg.get("inside") or []),
                str(nptv6_cfg["outside"]),
            )
        except (KeyError, ValueError) as exc:
            logger.warning("%s: bad nptv6 config %r: %s", dev.name, nptv6_cfg, exc)

    nat64_cfg = intent.get("nat64") or {}
    if nat64_cfg.get("outside"):
        dev.enable_nat64(list(nat64_cfg.get("inside") or []), str(nat64_cfg["outside"]))

    for iface_name, directions in (intent.get("acl") or {}).items():
        for direction in ("in", "out"):
            rules = []
            for r in (directions or {}).get(direction) or []:
                rules.append(
                    AclRule(
                        action=str(r.get("action", "permit")),
                        proto=r.get("proto"),
                        src=IPv4Network(r["src"]) if r.get("src") else None,
                        dst=IPv4Network(r["dst"]) if r.get("dst") else None,
                        src6=IPv6Network(r["src6"]) if r.get("src6") else None,
                        dst6=IPv6Network(r["dst6"]) if r.get("dst6") else None,
                        dst_port=int(r["dst_port"]) if r.get("dst_port") else None,
                        src_port=int(r["src_port"]) if r.get("src_port") else None,
                        icmp_type=(
                            int(r["icmp_type"]) if r.get("icmp_type") is not None else None
                        ),
                    )
                )
            if rules:
                target = dev.acl_in if direction == "in" else dev.acl_out
                target[iface_name] = rules

    # QoS marking rules (NG-SIM-11 §2.3): stored on the router for the forward path.
    qos_marking = intent.get("qos_marking")
    if qos_marking and isinstance(dev, Router):
        dev.qos_marking = list(qos_marking)


def _replay_console_filters(lab: Lab, topo: Topology) -> None:
    """ACLs live only in the stored console text (``intent.console_config``): re-derive them on the rebuilt lab, or a
    Stop/Play or restart would forward what the running-config denies (N-20)."""
    from engine.netstack.cli import acl4, acl6

    for n in topo.nodes:
        nos = str(n.nos)
        if getattr(lab.net.find_device(n.id), "console_text", None):
            lab.session_for(n.id)  # FortiOS/PAN-OS/VyOS replay their stored text into the sim at session start (N-54)
            continue
        if nos not in ("ios", "eos", "nxos", "junos", "routeros", "vrp", "frr", "iosxr") or not (n.intent or {}).get("console_config"):
            continue
        s = lab.session_for(n.id)
        if s is None or s.runcfg is None:
            continue
        if nos in ("routeros", "junos"):
            from engine.netstack.cli import cfgsim

            cfgsim.sync_mtu(s)  # console MTU bounds the cable again (N-48)
        if nos == "routeros":
            from engine.netstack.cli import routeros

            routeros._sync_filter(s)  # `/ip firewall filter` (N-17 item 10)
            routeros._sync_ospf(s)  # per-interface cost, timers and authentication, redistribution
            continue
        if nos == "junos":
            from engine.netstack.cli import junos

            junos.sim_filters(s.device, s.j.active)
            cfgsim._sync_stp(s)
            cfgsim.replay_ospf_iface(s)
            cfgsim.sync_junos_policy(s)
            continue
        if nos == "ios":
            from engine.netstack.cli import cfgsim

            cfgsim.sync_mtu(s)  # console `mtu`/`ip mtu` bound the cable again (N-29)
        if nos in ("ios", "eos", "nxos", "vrp"):
            from engine.netstack.cli import cfgsim

            cfgsim._sync_stp(s)  # per-port STP cost / port-priority / BPDU guard (N-41)
        if nos in ("ios", "eos", "nxos", "vrp", "frr", "iosxr"):
            from engine.netstack.cli import cfgsim

            cfgsim.replay_ospf_iface(s)  # per-interface OSPF hello/dead/cost/auth (N-65), default-information
        if nos in ("ios", "eos"):
            cfgsim._sync_gre(s)  # GRE source/destination live only in the console text
        if nos in ("ios", "eos", "nxos", "vrp"):
            from engine.netstack.cli import vshow

            vshow.sync_plists(s)  # BGP prefix-lists / route-maps bound to neighbors (N-71)
        if nos not in ("nxos", "vrp"):
            acl6.sync_cisco(s, "traffic-filter" if nos == "ios" else "access-group", nd_permit=nos == "ios")
        acl4.sync(s)


def _settle_time(net: Network) -> float:
    """Sim-seconds to run at build so protocols converge before first use."""
    has_bgp = has_ospf = has_vrrp = has_isis = has_mpls = has_evpn = False
    for dev in net.devices.values():
        for proc in getattr(dev, "processes", []):
            proto = getattr(proc, "proto", "")
            has_bgp |= proto == "bgp"
            has_ospf |= proto == "ospf"
            has_vrrp |= proto == "vrrp"
            has_isis |= proto == "isis"
            has_mpls |= proto in ("ldp", "l3vpn")
            has_evpn |= proto == "vxlan"
    if has_bgp or has_ospf or has_isis or has_mpls or has_evpn:
        return 65.0
    if any(isinstance(d, Switch) for d in net.devices.values()):
        return 12.0
    if has_vrrp:
        return 6.0  # master-down interval (~4s) + first adverts
    return 1.0


# ---------------------------------------------------------------------------
# Lab manager
# ---------------------------------------------------------------------------

@dataclass
class Lab:
    """A living lab plus its **stimulus journal** (NG-SIM-01).

    Every operation that can advance or perturb the simulation goes through a
    ``do_*`` method, which appends a journal entry *before* executing it. The
    journal + the deterministic engine make time travel cheap: seeking to
    event N = rebuild the network and re-apply the journal with the
    scheduler's dispatch cap set to N (topology edits invalidate the lab
    entirely, so the journal only ever describes one topology).

    ``mode`` is Packet Tracer parity: ``realtime`` auto-runs the scheduler
    after each stimulus; ``simulation`` leaves events queued for step/seek.
    """

    project_id: str
    fingerprint: str
    net: Network
    seed: int = 0
    mode: str = "realtime"          # realtime | simulation
    journal: list[dict] = field(default_factory=list)
    sessions: dict[str, CliSession] = field(default_factory=dict)
    _recording: bool = True

    def session_for(self, node_ref: str) -> CliSession | None:
        dev = self.net.find_device(node_ref)
        if dev is None:
            return None
        sess = self.sessions.get(dev.node_id)
        if sess is None:
            sess = CliSession(self.net, dev)
            self.sessions[dev.node_id] = sess
        return sess

    def rename(self, node_id: str, name: str) -> None:
        """A console ``hostname``: the live device takes the new name, sessions stay; the journal refers to it by id."""
        dev = self.net.devices_by_id[node_id]
        old, dev.name = dev.name, name
        self.net.devices = {d.name: d for d in self.net.devices.values()}  # a new dict: a running iteration is not disturbed
        for entry in self.journal:
            args = entry["args"]
            args.update({k: node_id for k in ("node", "src", "dst") if args.get(k) == old})

    # ----- journal -----------------------------------------------------------
    def _record(self, kind: str, **args) -> None:
        if self._recording:
            self.journal.append(
                {"kind": kind, "seq_before": self.net.kernel.dispatched, "args": args}
            )

    # ----- journaled operations ----------------------------------------------
    def do_run(self, until: float | None = None, max_events: int | None = 500_000) -> int:
        self._record("run", until=until, max_events=max_events)
        return self.net.run(until=until, max_events=max_events)

    def do_mode(self, mode: str) -> None:
        self._record("mode", mode=mode)
        self.mode = mode
        self.net.auto_run = mode == "realtime"

    def do_ping(self, src: str, dst: str, count: int):
        self._record("ping", src=src, dst=dst, count=count)
        report = self.net.ping(src, dst, count=count, run_after=False)
        if self.mode == "realtime":
            self.do_run(until=self.net.now + count * 1.0 + 5.0)
        return report

    def do_traceroute(self, src: str, dst: str, max_hops: int):
        self._record("traceroute", src=src, dst=dst, max_hops=max_hops)
        report = self.net.traceroute(src, dst, max_hops=max_hops, run_after=False)
        if self.mode == "realtime":
            self.do_run(until=self.net.now + max_hops * 0.2 + 5.0)
            self._trim_traceroute(report)
        return report

    def _trim_traceroute(self, tr) -> None:
        reached_at = min(
            (ttl for ttl, (addr, _r) in tr.hops.items() if addr == tr.dst),
            default=None,
        )
        if reached_at is not None:
            tr.reached = True
            tr.hops = {t: h for t, h in tr.hops.items() if t <= reached_at}

    def do_cli(self, node_ref: str, command: str) -> str | None:
        session = self.session_for(node_ref)
        if session is None:
            return None
        self._record("cli", node=node_ref, command=command)
        before = self.net.now
        output = session.execute(command)
        if self.net.now > before:
            # Console apps such as ping can auto-run the shared network. Keep
            # the Play driver's wall-clock baseline aligned with that advance.
            get_lab_run_manager().clock_advanced(self)
        return output

    def do_set_link_qos(self, link_id: str, qos: dict) -> bool:
        """Journaled QoS config change on a link attachment (NG-SIM-11 §2.2).

        qos dict: {"enabled": bool, "ef_min_dscp": int, "af_min_dscp": int,
                   "depth_per_class": int, "shaper_bps": float|None,
                   "shaper_burst_bytes": int, "police_bps": [EF, AF, BE],
                   "police_burst_bytes": int}
        Returns True if the attachment was found and updated.
        """
        self._record("set_link_qos", link_id=link_id, qos=qos)
        return self._set_link_qos(link_id, qos)

    def _set_link_qos(self, link_id: str, qos: dict) -> bool:
        att = self.net.attachments.get(link_id)
        if att is None:
            return False
        shaper_bps = qos.get("shaper_bps")
        att.qos = QosConfig(
            enabled=bool(qos.get("enabled", False)),
            ef_min_dscp=None if qos.get("ef_min_dscp") is None else int(qos["ef_min_dscp"]),
            af_min_dscp=None if qos.get("af_min_dscp") is None else int(qos["af_min_dscp"]),
            depth_per_class=int(qos.get("depth_per_class", 32)),
            police_bps=tuple(qos.get("police_bps", (None, None, None))),
            police_burst_bytes=int(qos.get("police_burst_bytes", 8192)),
            shaper_bps=float(shaper_bps) if shaper_bps is not None else None,
            shaper_burst_bytes=int(qos.get("shaper_burst_bytes", 8192)),
        )
        return True

    def _apply(self, entry: dict) -> None:
        """Re-execute one journal entry during replay (no re-recording)."""
        kind, args = entry["kind"], entry["args"]
        if kind == "run":
            self.net.run(until=args["until"], max_events=args["max_events"])
        elif kind == "mode":
            self.mode = args["mode"]
            self.net.auto_run = args["mode"] == "realtime"
        elif kind == "ping":
            self.net.ping(args["src"], args["dst"], count=args["count"], run_after=False)
        elif kind == "traceroute":
            self.net.traceroute(
                args["src"], args["dst"], max_hops=args["max_hops"], run_after=False
            )
        elif kind == "cli":
            session = self.session_for(args["node"])
            if session is not None:
                session.execute(args["command"])
        elif kind == "set_link_qos":
            self._set_link_qos(args["link_id"], args["qos"])


def _carry_bgp_runtime(old_lab: Lab, new_lab: Lab) -> None:
    """Keep BGP message counters and session age across a mid-run rebuild.

    The rebuilt lab necessarily replays OPEN/KEEPALIVE, but those packets are
    recovery traffic from NetGeo's topology edit rather than a user-visible
    BGP flap.  Preserve the last displayed counters and shift the new
    Established timestamp onto the old session's timeline.
    """
    old_devices = {
        device.node_id or device.name: device
        for device in old_lab.net.devices.values()
    }
    for new_device in new_lab.net.devices.values():
        old_device = old_devices.get(new_device.node_id or new_device.name)
        if old_device is None:
            continue
        old_procs = [
            proc for proc in getattr(old_device, "processes", [])
            if getattr(proc, "proto", "") == "bgp"
        ]
        for new_proc in getattr(new_device, "processes", []):
            if getattr(new_proc, "proto", "") != "bgp":
                continue
            old_proc = next(
                (proc for proc in old_procs if proc.asn == new_proc.asn),
                None,
            )
            if old_proc is None:
                continue
            for peer_ip, new_peer in new_proc.peers.items():
                old_peer = old_proc.peers.get(peer_ip)
                if old_peer is None or old_peer.remote_asn != new_peer.remote_asn:
                    continue
                new_peer.msgs_in += max(0, old_peer.msgs_in - new_peer.msgs_in)
                new_peer.msgs_out += max(0, old_peer.msgs_out - new_peer.msgs_out)
                old_up = (
                    old_peer.transitions[-1][0]
                    if old_peer.state == "established" and old_peer.transitions
                    else None
                )
                new_up = (
                    new_peer.transitions[-1][0]
                    if new_peer.state == "established" and new_peer.transitions
                    else None
                )
                if old_up is not None and new_up is not None:
                    shift = old_up - new_up
                    new_peer.transitions = [
                        (when + shift, state)
                        for when, state in new_peer.transitions
                    ]


class LabManager:
    """At most one live lab per project, invalidated by topology fingerprint.

    ``Lab``/``Network`` mutation is synchronous, non-thread-safe Python state
    (event scheduler heap, ledger seq counter, journal). The API layer runs
    every lab endpoint via ``run_in_threadpool`` — real OS worker threads, not
    coroutines — so two concurrent requests against the *same* project can
    otherwise interleave inside the engine and corrupt it (F62). ``lock()``
    hands out one :class:`threading.Lock` per project id (not a single global
    lock, so unrelated projects never block each other) for callers to hold
    for the duration of any Lab/Network access.
    """

    def __init__(self) -> None:
        self._labs: dict[str, Lab] = {}
        self._last_used: dict[str, float] = {}
        self._locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
        self._close_listeners: list[Callable[[str], None]] = []

    def lock(self, project_id: str) -> threading.Lock:
        """Per-project lock guarding Lab/Network mutation (F62).

        ``defaultdict.__getitem__`` creates-or-fetches the lock in one atomic
        C call, so this needs no extra guard lock under the GIL.
        """
        return self._locks[project_id]

    def call_locked(self, project_id: str, fn):
        """Run synchronous ``fn()`` while holding ``project_id``'s lock.

        Callers run this via ``run_in_threadpool`` (it does blocking engine
        work); the lock is a plain ``threading.Lock`` for that reason — it
        must be visible to whichever OS worker thread gets the call, not just
        the event loop, so ``asyncio.Lock`` would not do here.
        """
        with self.lock(project_id):
            return fn()

    def get(self, topo: Topology, seed: int = 0) -> Lab:
        pid = topo.project.id
        fp = _fingerprint(topo)
        self._evict_idle(pid)
        lab = self._labs.get(pid)
        if lab is not None and lab.fingerprint == fp:
            return lab
        net = build_network(topo, seed=seed)
        net.start()
        lab = Lab(project_id=pid, fingerprint=fp, net=net, seed=seed)
        _replay_console_filters(lab, topo)
        lab.do_run(until=net.now + _settle_time(net))
        self._labs[pid] = lab
        self._last_used[pid] = time.monotonic()
        logger.info(
            "lab built for %s: %s devices, %s links, settled to t=%.1fs",
            pid,
            len(net.devices),
            len(net.attachments),
            net.now,
        )
        return lab

    def seek(self, topo: Topology, target_seq: int) -> Lab:
        """Move the lab's cursor to event ``target_seq`` (step-back included):
        rebuild, cap the scheduler at the target, replay the journal. Journal
        entries recorded after the cursor are discarded — new stimuli rewrite
        the future, exactly like stepping back in Packet Tracer.

        NG-N6: only valid for "pure-sim" projects — there is no single DES
        kernel / journal to replay once any node is emulated (see
        ``project_capabilities``, the one place this gate is decided)."""
        if not project_capabilities(topo.project.mode)["seek"]:
            mode = topo.project.mode
            raise SeekUnavailable(
                f"mode={mode}: emulated nodes have no single DES kernel or "
                "simulation-time subgraph, so journal replay is unavailable."
            )
        lab = self.get(topo)
        target_seq = max(0, min(target_seq, lab.net.kernel.dispatched))
        net = build_network(topo, seed=lab.seed)
        net.start()
        net.kernel.set_dispatch_cap(target_seq)
        replayed = Lab(
            project_id=lab.project_id,
            fingerprint=lab.fingerprint,
            net=net,
            seed=lab.seed,
            _recording=False,
        )
        _replay_console_filters(replayed, topo)
        kept: list[dict] = []
        for entry in lab.journal:
            if entry["seq_before"] >= target_seq:
                break
            replayed._apply(entry)
            kept.append(entry)
        net.kernel.set_dispatch_cap(None)
        replayed.journal = kept
        replayed.mode = "simulation"     # stepping implies simulation mode
        replayed.net.auto_run = False
        replayed._recording = True
        self._labs[lab.project_id] = replayed
        return replayed

    def invalidate(self, project_id: str) -> None:
        self._labs.pop(project_id, None)
        self._last_used.pop(project_id, None)  # a running Play rebuilds from the store (M02); Stop/delete discard it
        self._notify_closed(project_id)

    def on_close(self, callback: Callable[[str], None]) -> None:
        """Register a synchronous hook; async owners should schedule their cleanup."""
        if callback not in self._close_listeners:
            self._close_listeners.append(callback)

    def _notify_closed(self, project_id: str) -> None:
        for callback in self._close_listeners:
            try:
                callback(project_id)
            except Exception:
                logger.exception("lab close listener failed for %s", project_id)

    def _evict_idle(self, keep: str) -> None:
        """Drop labs nobody touched for _LAB_IDLE_TTL_S (a settled 10-router lab is ~70 MB)."""
        now = time.monotonic()
        self._last_used[keep] = now
        for pid, ts in list(self._last_used.items()):
            run = get_lab_run_manager()._runs.get(pid)
            if pid != keep and now - ts > _LAB_IDLE_TTL_S and not (run and run.state == "running"):
                self._labs.pop(pid, None)
                self._last_used.pop(pid, None)
                self._notify_closed(pid)

    def peek(self, project_id: str) -> Lab | None:
        return self._labs.get(project_id)


@lru_cache(maxsize=1)
def get_lab_manager() -> LabManager:
    return LabManager()


# ---------------------------------------------------------------------------
# Continuous lab runner (S3-a) — the netstack (Jalur B) equivalent of
# ``app.services.sim.SimManager``. Jalur A's realtime run drives an
# in-process ``Simulation`` scheduler; this drives the same living ``Lab``
# used by ping/traceroute/CLI, so continuous "play" and one-shot diagnostics
# never diverge. Pattern (gate for pause, batched dispatch, best-effort
# sim.tick publish) is copied from SimManager on purpose — do not invent a
# second concurrency style.
# ---------------------------------------------------------------------------

_LAB_TICK_BATCH = 128  # same batch size as SimManager._TICK_BATCH
_LAB_PACE_S = 0.25  # wall-clock quantum of the Play driver (one journal entry per quantum)


def _lab_metrics(net: Network) -> dict[str, float]:
    """Metrics shaped like ``app.services.sim._metrics`` but sourced from real
    netstack counters (no invented numbers):

    - ``delivered``/``injected``: summed across every :class:`PingReport` the
      Lab has run (``net.pings``), i.e. real ICMP echo replies/requests
      accounted by ``Network.ping_reply_received``/``Network.ping``. This is
      netstack's only global per-packet delivery counter today — traffic that
      never rides a tracked ping (raw protocol chatter, CLI-only frames) is
      not reflected here.
    - ``dropped``: sum of ``Network.drops`` (populated by
      ``Network.record_drop``, e.g. ``mtu_exceeded`` — real, not guessed).
    - ``avg_latency_s``: mean of every ping's ``rtts_ms`` in seconds; ``0.0``
      when no ping has completed yet (absence of data, not a fabricated
      value).
    - ``pending_events``/``events_dispatched``: direct netstack scheduler
      counters, same meaning as Jalur A's.
    """
    reports = list(net.pings.values())
    rtts = [r for rep in reports for r in rep.rtts_ms]
    return {
        "delivered": sum(rep.received for rep in reports),
        "dropped": sum(net.drops.values()),
        "injected": sum(rep.sent for rep in reports),
        "pending_events": net.kernel.pending,
        "events_dispatched": net.kernel.dispatched,
        "avg_latency_s": round(sum(rtts) / len(rtts) / 1000.0, 6) if rtts else 0.0,
    }


@dataclass
class _LabRun:
    project_id: str
    lab: Lab
    state: str = "running"          # running|paused|stopped|completed|error
    stopped: bool = False
    task: asyncio.Task | None = None
    speed: float = 1.0              # sim-seconds per wall-second
    base: tuple[float, float] | None = None  # (sim now, monotonic) the pacing is measured from
    offset: float = 0.0             # footer clock = lab clock + offset, so a mid-run rebuild keeps counting up (M02)
    error: str | None = None        # why the run stopped in state "error" (shown by the UI, T-27)
    # gate is *set* while running, *cleared* while paused; the driver awaits it.
    gate: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def now(self) -> float:
        return self.lab.net.now + self.offset

    def follow(self, lab: Lab) -> None:
        """Move onto a rebuilt lab; the reported clock carries on from where it was."""
        if lab is not self.lab:
            reported = self.now
            _carry_bgp_runtime(self.lab, lab)
            self.offset, self.lab, self.base = reported - lab.net.now, lab, None
            lab.net.display_offset = self.offset

    def reanchor(self) -> None:
        """Measure pacing from an externally advanced shared clock."""
        if self.state == "running":
            self.base = (self.lab.net.now, time.monotonic())

    def status(self) -> dict:
        return {
            "project_id": self.project_id,
            "state": self.state,
            "sim_time": round(self.now, 6),
            "metrics": _lab_metrics(self.lab.net),
            **({"message": self.error} if self.error else {}),
        }


class LabRunManager:
    """Owns the at-most-one live background run per project's Lab."""

    def __init__(self) -> None:
        self._runs: dict[str, _LabRun] = {}
        self._locks: dict[str, asyncio.Lock] = {}  # Play/Stop of one project run in request order (F-03)

    def _lock(self, project_id: str) -> asyncio.Lock:
        return self._locks.setdefault(project_id, asyncio.Lock())

    def _publish(self, run: _LabRun) -> None:
        try:
            get_bus().publish(
                {
                    "type": "sim.tick",
                    "t": round(run.now, 6),
                    "metrics": _lab_metrics(run.lab.net),
                    "state": run.state,
                    **({"message": run.error} if run.error else {}),
                },
                run.project_id,
            )
        except Exception:  # pragma: no cover - telemetry is best-effort
            logger.exception("sim.tick publish failed for %s", run.project_id)

    def offset_for(self, project_id: str, lab: Lab) -> float:
        """Reported-clock offset for API/console views, following a rebuilt lab once."""
        run = self._runs.get(project_id)
        if run is None:
            return float(getattr(lab.net, "display_offset", 0.0))
        if run.lab is not lab:
            run.follow(lab)
        return run.offset

    def clock_advanced(self, lab: Lab) -> None:
        """Re-anchor Play after a console command auto-ran the shared lab."""
        run = self._runs.get(lab.project_id)
        if run is not None and run.lab is lab:
            run.reanchor()

    def _batch(self, run: _LabRun, until: float | None = None) -> int:
        """Dispatch one batch of events. Runs under the project's Lab lock
        (F62): the Lab is mutated by other ``/lab/*`` requests on worker
        threads too, so this must never touch it unlocked."""

        def work() -> int:
            mgr = get_lab_manager()
            cur = mgr.peek(run.project_id)
            if cur is None:  # invalidated by a topology edit: _drive rebuilds it from the store
                return -1
            if cur is not run.lab:  # topology edit rebuilt the lab mid-run: carry on with the new lab, clock re-paced
                run.follow(cur)
                return 0
            mgr._last_used[run.project_id] = time.monotonic()
            horizon = until
            if horizon is not None:
                # A console command may have advanced the clock after _drive
                # computed this horizon but before this batch acquired the lock.
                horizon = max(horizon, cur.net.now)
            return cur.do_run(until=horizon, max_events=_LAB_TICK_BATCH)

        return get_lab_manager().call_locked(run.project_id, work)

    async def start(self, topo: Topology, speed: float = 1.0) -> dict:
        async with self._lock(topo.project.id):
            return await self._start(topo, speed)

    async def _start(self, topo: Topology, speed: float) -> dict:
        pid = topo.project.id
        await self._cancel(pid)
        lab = await run_in_threadpool(get_lab_manager().get, topo)
        if err := bad_ip_error(lab.net):
            raise ValueError(err)
        run = _LabRun(project_id=pid, lab=lab, state="running", speed=max(0.1, min(speed, 100.0)))
        run.gate.set()
        self._runs[pid] = run
        # Publish the "running" tick synchronously, before the background
        # driver starts: the frontend transport bar needs an immediate
        # confirmation on Play, not a wait for the first batch to dispatch
        # (mirrors Jalur A's SimManager, which ticks before its first await).
        self._publish(run)
        run.task = asyncio.create_task(self._drive(run))
        return run.status()

    async def _drive(self, run: _LabRun) -> None:
        try:
            while not run.stopped:
                await run.gate.wait()           # parks here while paused
                if run.stopped:
                    break
                if run.base is None:                 # (re)start the pacing clock after Play/Resume
                    run.base = (run.lab.net.now, time.monotonic())
                sim0, wall0 = run.base
                until = sim0 + (time.monotonic() - wall0) * run.speed  # never run ahead of wall time
                n = await run_in_threadpool(self._batch, run, until)
                if n < 0 and not await self._rebuild(run):
                    run.stopped = True
                self._publish(run)
                if run.stopped:  # an empty queue is not the end: Play keeps the lab alive until Stop (N-70)
                    break
                await asyncio.sleep(0 if n >= _LAB_TICK_BATCH else _LAB_PACE_S)  # caught up -> wait
            run.state = "stopped" if run.stopped else "completed"
            self._publish(run)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            run.state = "error"
            run.error = run.error or f"The simulation stopped: {exc}"
            self._publish(run)
            logger.exception("lab driver crashed for %s", run.project_id)

    async def _rebuild(self, run: _LabRun) -> bool:
        """Re-attach a running Play to a lab rebuilt from the stored topology (M02); False if the project is gone."""
        from app.store import NotFound, get_repo
        try:
            topo = await get_repo().topology(run.project_id)
        except NotFound:
            return False
        lab = await run_in_threadpool(get_lab_manager().get, topo)
        if err := bad_ip_error(lab.net):  # an edit stored a bad address mid-run: stop and say so, never "running" (T-27)
            run.error = err
            raise ValueError(err)
        run.follow(lab)
        return True

    def pause(self, project_id: str) -> dict:
        run = self._runs.get(project_id)
        if run and run.state == "running":
            run.gate.clear()
            run.state = "paused"
            run.base = None
            self._publish(run)
        return self.status(project_id)

    def resume(self, project_id: str) -> dict:
        run = self._runs.get(project_id)
        if run and run.state == "paused":
            run.state = "running"
            run.gate.set()
            self._publish(run)
        return self.status(project_id)

    async def step(self, topo: Topology) -> dict:
        """Advance one batch of events, leaving the run paused. Bootstraps a
        fresh paused run if none exists — mirrors ``SimManager.step``."""
        pid = topo.project.id
        run = self._runs.get(pid)
        if run is None or run.state in ("completed", "stopped", "error"):
            lab = await run_in_threadpool(get_lab_manager().get, topo)
            if err := bad_ip_error(lab.net):
                raise ValueError(err)
            run = _LabRun(project_id=pid, lab=lab, state="paused")
            run.gate.clear()
            self._runs[pid] = run
            run.task = asyncio.create_task(self._drive(run))
        else:
            run.state = "paused"
            run.gate.clear()
            run.follow(await run_in_threadpool(get_lab_manager().get, topo))  # follow a mid-run topology edit

        n = await run_in_threadpool(self._batch, run)
        if n == 0:
            run.state = "completed"
        self._publish(run)
        return run.status()

    async def stop(self, project_id: str, before=None) -> dict:
        """``before``: async teardown (emulation, telnet) that must finish inside the same Stop, ahead of a later Play."""
        async with self._lock(project_id):
            if before is not None:
                await before()
            await self._cancel(project_id)
            get_lab_manager().invalidate(project_id)  # the next Play rebuilds from the stored config with the clock at 0
        return {"project_id": project_id, "state": "idle", "sim_time": 0.0, "metrics": {}}

    def discard(self, project_id: str) -> asyncio.Task | None:
        """Stop and forget a project's run without awaiting; safe from any thread."""
        run = self._runs.pop(project_id, None)
        if run is None:
            return None
        run.stopped = True
        if run.task is not None:
            with contextlib.suppress(RuntimeError):  # its event loop already closed
                run.task.get_loop().call_soon_threadsafe(run.task.cancel)
        return run.task

    async def _cancel(self, project_id: str) -> None:
        task = self.discard(project_id)
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def status(self, project_id: str) -> dict:
        run = self._runs.get(project_id)
        if run is None:
            return {"project_id": project_id, "state": "idle", "sim_time": 0.0, "metrics": {}}
        return run.status()


@lru_cache(maxsize=1)
def get_lab_run_manager() -> LabRunManager:
    """Process-wide singleton, mirrors ``app.services.sim.get_manager``."""
    return LabRunManager()


# ---------------------------------------------------------------------------
# Auto-addressing (UISP-style wizard backend)
# ---------------------------------------------------------------------------

def plan_auto_addressing(topo: Topology) -> dict:
    """Compute an IPv4 plan for every broadcast domain in the topology.

    - Point-to-point links between L3 devices get /30s from 10.255.0.0/16.
    - L2 domains (hosts/routers bridged by switches) get /24s from 10.<n>.0.0.
      Routers get the low addresses (.1, .2, ...), hosts get .10 upward and a
      default gateway pointing at the first router in the domain.

    Returns {node_id: {iface_id: "cidr"}, ...} plus per-host gateway hints —
    the API layer persists it back to the repository.
    """
    node_by_id = {n.id: n for n in topo.nodes}
    iface_node: dict[str, str] = {}
    for n in topo.nodes:
        for i in n.interfaces:
            iface_node[i.id] = n.id

    def node_of(ref: str) -> str | None:
        if ref in iface_node:
            return iface_node[ref]
        return ref if ref in node_by_id else None

    def is_l2(nid: str) -> bool:
        return str(node_by_id[nid].kind) in _L2_KINDS

    def is_l3(nid: str) -> bool:
        return not is_l2(nid)

    # Union endpoints into broadcast domains: links whose both ends are L3
    # devices are their own p2p domain; anything touching a switch merges into
    # that switch's domain.
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    def key(nid: str, ref: str) -> str:  # a switch is one domain; a router port is its own, or two LANs merge (QA 18 Dec)
        return f"n:{nid}" if is_l2(nid) else f"i:{ref}"

    p2p: list[tuple[str, str, str, str]] = []  # (link id, a_iface, b_iface, kind)
    wan: list[tuple[str, str, str]] = []       # (node, its iface, iface of the internet Cloud)
    wired = []                                 # links this plan addresses itself
    for l in topo.links:
        na, nb = node_of(l.a_iface), node_of(l.b_iface)
        if na is None or nb is None:
            continue
        ends = [(na, l.a_iface, nb, l.b_iface), (nb, l.b_iface, na, l.a_iface)]
        if any(is_internet(node_by_id[x]) for x in (na, nb)):
            wan += [(far, fref, cref) for cloud, cref, far, fref in ends
                    if is_internet(node_by_id[cloud]) and is_l3(far) and cref in iface_node]
            continue
        wired.append(l)
        if is_l3(na) and is_l3(nb):
            p2p.append((l.id, l.a_iface, l.b_iface, "p2p"))
        else:
            union(key(na, l.a_iface), key(nb, l.b_iface))

    assignments: dict[str, dict[str, str]] = {}
    gateways: dict[str, str] = {}
    for nid, ref, cloud_ref in wan:  # the far end of a simulated-internet cable: the /30 its ISP port serves
        ports = node_by_id[iface_node[cloud_ref]].interfaces
        k = next(i for i, p in enumerate(ports) if p.id == cloud_ref)
        if (base := _wan_port(k)) is not None and not ports[k].ip:
            assignments.setdefault(nid, {})[ref] = f"{base + 2}/30"
            if str(node_by_id[nid].kind) in ("host", "server"):
                gateways[nid] = str(base + 1)
    assignments6: dict[str, dict[str, str]] = {}
    gateways6: dict[str, str] = {}

    def assign(node_id: str, iface_ref: str, cidr: str) -> None:
        assignments.setdefault(node_id, {})[iface_ref] = cidr

    def assign6(node_id: str, iface_ref: str, cidr: str) -> None:
        assignments6.setdefault(node_id, {})[iface_ref] = cidr

    # 1) Point-to-point links: /30 (v4) + ULA /64 (v6) per link.
    for p2p_pool, (link_id, a_ref, b_ref, _) in enumerate(p2p):
        na, nb = node_of(a_ref), node_of(b_ref)
        base = IPv4Address("10.255.0.0") + p2p_pool * 4
        assign(na, a_ref, f"{base + 1}/30")
        assign(nb, b_ref, f"{base + 2}/30")
        base6 = IPv6Address("fd00:255::") + p2p_pool * 2**64  # fd00:255:0:<n>::/64
        assign6(na, a_ref, f"{base6 + 1}/64")
        assign6(nb, b_ref, f"{base6 + 2}/64")
        # A host/server cabled straight to a router: the router is its default gateway (T-32).
        for host, router, offset in ((nb, na, 1), (na, nb, 2)):
            if str(node_by_id[host].kind) in ("host", "server") and str(node_by_id[router].kind) in ("router", "firewall"):
                gateways[host], gateways6[host] = str(base + offset), str(base6 + offset)

    # 2) LAN domains: /24 (v4) + ULA /64 (v6) per switch broadcast domain.
    domains: dict[str, list[tuple[str, str]]] = {}  # root -> [(node id, iface ref)]
    for l in wired:
        na, nb = node_of(l.a_iface), node_of(l.b_iface)
        if na is None or nb is None or (is_l3(na) and is_l3(nb)):
            continue
        for nid, ref in ((na, l.a_iface), (nb, l.b_iface)):
            if is_l3(nid):
                domains.setdefault(find(key(nid, ref)), []).append((nid, ref))

    for lan_index, members in enumerate(domains.values(), start=1):
        base = IPv4Address("10.0.0.0") + lan_index * 65536  # 10.<n>.0.0/24
        base6 = IPv6Address("fd00::") + lan_index * 2**64   # fd00:0:0:<n>::/64
        routers = [m for m in members if str(node_by_id[m[0]].kind) in ("router", "firewall")]
        hosts = [m for m in members if m not in routers]
        addr = 0
        gw_ip: str | None = None
        gw6: str | None = None
        for nid, ref in routers:
            addr += 1
            assign(nid, ref, f"{base + addr}/24")
            assign6(nid, ref, f"{base6 + addr}/64")
            if gw_ip is None:
                gw_ip, gw6 = str(base + addr), str(base6 + addr)
        addr = max(addr, 9)
        for nid, ref in hosts:
            addr += 1
            assign(nid, ref, f"{base + addr}/24")
            assign6(nid, ref, f"{base6 + addr}/64")
            if gw_ip is not None:
                gateways[nid] = gw_ip
                gateways6[nid] = gw6

    return {
        "assignments": assignments,
        "gateways": gateways,
        "assignments6": assignments6,
        "gateways6": gateways6,
    }


def summarize_plan(plan: dict) -> dict:
    """Roll a raw auto-addressing plan into the wizard's preview tables.

    Groups the assigned CIDRs by network so the dry-run wizard can show one row
    per subnet (segment / subnet / gateway / usable hosts for v4; segment /
    prefix / gateway for v6). Everything here is derived from the numbers the
    planner already produced — no new addressing logic, no fabricated values.
    """
    # v4: group interface CIDRs by their /prefix network.
    v4_nets: dict[str, list[IPv4Address]] = {}
    for ifaces in plan.get("assignments", {}).values():
        for cidr in ifaces.values():
            net = IPv4Network(cidr, strict=False)
            v4_nets.setdefault(str(net), []).append(IPv4Address(cidr.split("/")[0]))

    ipv4 = []
    for net_str, addrs in sorted(v4_nets.items(), key=lambda kv: int(IPv4Network(kv[0]).network_address)):
        net = IPv4Network(net_str)
        gw = min(addrs)  # lowest assigned address = the domain's first router / gateway
        p2p = net.prefixlen >= 30
        ipv4.append(
            {
                "segment": f"{'P2P' if p2p else 'LAN'} {net_str}",
                "subnet": net_str,
                "gateway": str(gw),
                "hosts": net.num_addresses - 2 if net.prefixlen <= 30 else net.num_addresses,
            }
        )

    # v6: group by /64.
    v6_nets: dict[str, list[IPv6Address]] = {}
    for ifaces in plan.get("assignments6", {}).values():
        for cidr in ifaces.values():
            net = IPv6Network(cidr, strict=False)
            v6_nets.setdefault(str(net), []).append(IPv6Address(cidr.split("/")[0]))

    ipv6 = []
    for net_str, addrs in sorted(v6_nets.items(), key=lambda kv: int(IPv6Network(kv[0]).network_address)):
        gw = min(addrs)
        ipv6.append({"segment": f"ULA {net_str}", "prefix": net_str, "gateway": str(gw)})

    p2p_count = sum(1 for r in ipv4 if r["subnet"].endswith("/30"))
    return {
        "interfaces": sum(len(i) for i in plan.get("assignments", {}).values()),
        "lan_domains": len(ipv4) - p2p_count,
        "p2p_links": p2p_count,
        "ipv4": ipv4,
        "ipv6": ipv6,
    }
