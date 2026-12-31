"""Console edits -> stored node (T2/T3).

The console changes the living lab's devices (addresses, static routes, host gateway, OSPF). The lab is rebuilt
from the stored topology, so the same state must land in ``Node.interfaces[].ip`` and ``Node.intent`` — the two
things :func:`app.services.netlab.build_network` reads and config-gen renders. ``node_patch`` is the diff.
"""
from __future__ import annotations

import re
from ipaddress import ip_interface

from app.models import Node
from app.services.netlab import is_internet
from engine.netstack.device import Device, Host
from engine.netstack.iface import SubInterface
from engine.netstack.l3switch import SviInterface
from engine.netstack.lag import LagInterface
from engine.netstack.routing import Router
from engine.netstack.switching import Switch

# `hostname X`, VRP `sysname`, Junos / SR Linux `host-name`, RouterOS `/system identity set name=X`,
# FortiOS `set hostname`, PAN-OS `set deviceconfig system hostname` in a config text
_HOSTNAME = re.compile(r'^(?:hostname|sysname|set system host-name|set / system name host-name|/system identity set name=|/configure system name |[ \t]*set hostname |set deviceconfig system hostname )[ \t]*'
                       r'"?([A-Za-z0-9][A-Za-z0-9._-]*)"?[ \t\r]*$', re.MULTILINE)


def _hostname(text: str | None) -> str | None:
    found = _HOSTNAME.findall(text or "")
    return found[-1] if found else None


def renamed(intent: dict | None, name: str) -> dict | None:
    """``intent`` with the hostname line of its stored console text set to ``name`` (a rename or a copy made on the canvas)."""
    text = (intent or {}).get("console_config")
    if not text or _hostname(text) in (None, name):
        return intent
    return {**intent, "console_config": _HOSTNAME.sub(lambda m: m[0][:m.start(1) - m.start()] + name + m[0][m.end(1) - m.start():], text)}


def _ospf(dev: Router, old: dict) -> dict | None:
    proc = next((p for p in dev.processes if p.proto == "ospf"), None)
    if proc is None:
        return None
    ifaces = proc._enabled_ifaces()
    areas = {i.name: proc.iface_area(i.name) for i in ifaces}
    # only the RouterOS console records area names; a lab rebuilt from the stored node keeps the old ones
    names = {n["area"]: n["area_name"] for n in old.get("networks", []) if n.get("area_name")} | getattr(proc, "area_names", {})
    nets = [{"prefix": str(ip_interface(str(i.ips[0])).network), "area": areas[i.name],
             **({"area_name": names[areas[i.name]]} if areas[i.name] in names else {})} for i in ifaces]
    out = {**old, "enabled": True, "router_id": proc.router_id, "ifaces": list(areas), "areas": areas, "networks": nets,
           "hello": proc.hello_interval, "dead": proc.dead_interval}
    if (name := getattr(proc, "instance_name", None)) is not None:
        out["name"] = name
    if (passive := proc.passive) or "passive" in old:
        out["passive"] = sorted(passive)
    if (redist := {k: {"metric": m, "metric_type": t} for k, (m, t) in proc.redistribute.items()}) or "redistribute" in old:
        out["redistribute"] = redist
    return out


def _bgp(dev: Router, old: dict) -> dict | None:
    """A console-built BGP speaker (cfgsim.apply_bgp) as ``intent.bgp``; UI-only keys (route-maps, ...) are kept."""
    proc = next((p for p in dev.processes if p.proto == "bgp"), None)
    if proc is None or not getattr(proc, "from_cli", False):
        return None
    prev = {str(n.get("ip")): n for n in old.get("neighbors") or [] if isinstance(n, dict)}
    return {**old, "console": True, "asn": proc.asn, "router_id": proc.router_id,  # console-owned across a rebuild (R02)
            "neighbors": [{**{k: v for k, v in prev.get(str(ip), {}).items() if k != "send_community"}, "ip": str(ip),
                           "asn": p.remote_asn, "rr_client": p.rr_client, "next_hop_self": p.next_hop_self,
                           "next_hop_self_all": p.next_hop_self_all, "shutdown": p.admin_down, "update_source": p.update_source, **({} if p.send_community else {"send_community": False})}
                          for ip, p in proc.peers.items()],
            "networks": [str(n) for n, _c, _o in proc.networks], "network_needs_route": proc.network_needs_route, "strict_source": proc.strict_source, "cluster_id": proc.cluster_id}


def _vlan(i) -> dict | None:
    """``intent.vlans`` entry for a switchport (None = default access VLAN 1)."""
    if isinstance(i, (SviInterface, SubInterface)) or i.virtual:
        return None
    if i.name in getattr(i.device, "routed_ports", ()):
        return {"mode": "routed"}  # `no switchport` without an address yet
    # a port keeps the settings of the mode it is not in: a native VLAN typed before `switchport mode trunk` counts afterwards
    kept = {**({"vlan": i.access_vlan} if i.access_vlan != 1 else {}), **({"allowed": sorted(i.trunk_vlans)} if i.trunk_vlans is not None else {}),
            **({"native": i.native_vlan} if i.native_vlan != 1 else {})}
    if i.vlan_mode == "trunk":
        return {"mode": "trunk", **kept}
    return {"mode": "access", **kept} if kept else None


def node_patch(node: Node, dev: Device, session=None) -> dict | None:
    """``{"interfaces": [...], "intent": {...}}`` when the device differs from the stored node, else None.

    ``session``: its running-config text (committed text on Junos) is stored too (``intent["console_config"]``), so
    statements the sim does not model (policies, filters, ...) survive a restart in ``show running-config``."""
    if is_internet(node):  # its addresses and sites are built from ``intent.internet``, never typed into the node
        return None
    patch: dict = {}
    ifaces, changed = [], False
    alias = getattr(dev, "iface_alias", {})  # pack `X-sfp` ports run as `X` in the lab (N-01)
    for i in node.interfaces:
        live = dev.interfaces.get(alias.get(i.name, i.name))
        ips = [str(x) for x in (*live.ips, *getattr(live, "ips6", ()))] if live is not None else i.ip
        upd = {"ip": ips} if ips != list(i.ip) else {}
        errdis = {n for _t, n in getattr(dev, "err_disabled", ())}  # BPDU guard err-disable is not config (N-41)
        if live is not None and live.enabled != i.admin_enabled and live.name not in errdis:  # console `shutdown` survives a rebuild (N-30)
            upd["admin_enabled"] = live.enabled
        changed |= bool(upd)
        ifaces.append(i.model_copy(update=upd) if upd else i)
    if changed:
        patch["interfaces"] = ifaces
    intent = dict(node.intent or {})
    stored = {alias.get(i.name, i.name) for i in node.interfaces}
    virt = [{"name": n, "ip": [str(x) for x in (*i.ips, *getattr(i, "ips6", ()))], **({} if i.enabled else {"shutdown": True}),
             **({"parent": i.parent.name, "vlan": i.vlan, "native": i.native} if isinstance(i, SubInterface) else {})}
            for n, i in dev.interfaces.items() if n not in stored and i.attachment is None and not isinstance(i, LagInterface)]
    if virt != (intent.get("virtual_ifaces") or []):
        intent["virtual_ifaces"] = virt  # console loopbacks/bridges are rebuilt from here after a restart (N04)
        if not virt:
            del intent["virtual_ifaces"]
    lags = [{"name": i.name, "members": [m.name for m in i.members], "mode": i.mode, "rate": i.rate,
             **({"ip": ips} if (ips := [str(x) for x in (*i.ips, *getattr(i, "ips6", ()))]) else {})}
            for i in dev.interfaces.values() if isinstance(i, LagInterface)]
    if [(x["name"], x["members"], x["mode"], x.get("ip") or []) for x in lags] != [(x.get("name"), x.get("members"), x.get("mode", "lacp"), x.get("ip") or []) for x in intent.get("lag") or []]:
        intent["lag"] = lags  # a console-built port-channel is rebuilt from here after a restart
        if not lags:
            del intent["lag"]
    if isinstance(dev, Switch) and dev.nos != "routeros":  # a RouterOS bridge is rebuilt from its console config (N-73)
        vlans = {n: v for n, i in dev.interfaces.items() if (v := _vlan(i)) is not None}
        if vlans != (intent.get("vlans") or {}):
            intent["vlans"] = vlans  # access/trunk/native are rebuilt from here after Stop/Play or a restart (N-30)
            if not vlans:
                del intent["vlans"]
        stp = {"priority": dev.priority, "enabled": dev.stp_enabled}
        if stp != (intent.get("stp") or {"priority": 32768, "enabled": True}):
            intent["stp"] = stp  # bridge priority / STP off survive a rebuild (N-19)
        for key, val in (("shutdown_vlans", sorted(dev.suspended_vlans)), ("no_ip_routing", not dev.ip_forwarding if hasattr(dev, "ip_forwarding") else False)):
            if val != (intent.get(key) or ([] if key == "shutdown_vlans" else False)):  # `vlan N / shutdown`, `no ip routing` (N-67)
                intent[key] = val
            if not val:
                intent.pop(key, None)
    if isinstance(dev, Router):
        routes6 = [{"prefix": str(r.prefix), "next_hop": str(r.next_hop)} for r in getattr(dev, "routes6", ()) if r.source == "static" and r.next_hop is not None]
        if routes6 != [{"prefix": x.get("prefix"), "next_hop": x.get("next_hop")} for x in intent.get("static_routes6") or []]:
            intent["static_routes6"] = routes6  # console `ipv6 route` survives a rebuild
            if not routes6:
                del intent["static_routes6"]
        routes = [{"prefix": str(r.prefix), "next_hop": str(r.next_hop), **({"distance": r.distance} if r.distance is not None else {})} for r in dev.routes
                  if r.source == "static" and r.next_hop is not None]
        if routes != (intent.get("static_routes") or []):
            intent["static_routes"] = routes
        ifr = [{"prefix": str(r.prefix), "iface": r.iface_name, **({"distance": r.distance} if r.distance is not None else {})} for r in dev.routes
               if r.source == "static" and r.next_hop is None and r.iface_name and not r.blackhole]
        if ifr != (intent.get("iface_routes") or []):
            intent["iface_routes"] = ifr  # `ip route P Tunnel0` (no next hop) survives a rebuild
            if not ifr:
                del intent["iface_routes"]
        holes = sorted(str(r.prefix) for r in dev.routes if r.blackhole)
        if holes != (intent.get("blackhole_routes") or []):
            intent["blackhole_routes"] = holes  # RouterOS `blackhole` routes (kept apart: config-gen reads static_routes)
            if not holes:
                del intent["blackhole_routes"]
        if (ospf := _ospf(dev, intent.get("ospf") or {})) is not None:
            intent["ospf"] = ospf
        elif (intent.get("ospf") or {}).get("enabled"):
            del intent["ospf"]
        nat = {"inside": sorted(dev.nat_inside), "outside": dev.nat_outside} if dev.nat_outside else None
        if nat and dev.nat_outside_also:
            nat["also"] = sorted(dev.nat_outside_also)
            nat["own"] = sorted(dev.nat_own_ip)
        if nat and dev.nat_sources is not None:
            nat["sources"] = [str(n) for n in dev.nat_sources]  # only what the ACL/rule names is translated
        if nat and dev.nat_pool:
            nat["pool"] = {"first": str(dev.nat_pool[0]), "last": str(dev.nat_pool[1]), "overload": dev.nat_overload}
        if nat and dev.nat_static:
            nat["static"] = [{"inside": str(i), "outside": str(o)} for i, o in dev.nat_static.items()]
        saved = (intent.get("nat") or {}).get("port_forwards") or []
        typed = [{"proto": b.proto, "outside_port": b.outside_key, "inside_ip": str(b.inside_ip), "inside_port": b.inside_key,
                  "cli": True} for b in dev._nat_bindings if b.from_cli]
        if nat and (typed or any(pf.get("cli") for pf in saved)):
            nat["port_forwards"] = [pf for pf in saved if not pf.get("cli")] + typed
        if nat and {k: v for k, v in (intent.get("nat") or {}).items() if k in nat} != nat:
            intent["nat"] = {**(intent.get("nat") or {}), **nat}  # console PAT survives a rebuild (F-05); port_forwards kept
        for k in ("also", "own", "sources", "pool", "static") if nat else ():
            if k not in nat and k in (intent.get("nat") or {}):  # `sources: []` too: it means "translate nobody"
                del intent["nat"][k]
        if not nat and intent.get("nat"):
            del intent["nat"]
        pools = [{"network": str(p.network), "gateway": str(p.gateway), **({"dns": str(p.dns)} if p.dns else {}),
                  "lease_s": p.lease_s, "range_start": p.range_start, "range_end": p.range_end,
                  **({"excluded": [list(x) for x in p.excluded]} if p.excluded else {})} for p in dev.dhcp_pools]
        if pools != ((intent.get("dhcp_server") or {}).get("pools") or []):
            intent["dhcp_server"] = {**(intent.get("dhcp_server") or {}), "pools": pools}
            if not pools:
                del intent["dhcp_server"]
        fhrp = [v for v in intent.get("vrrp") or [] if not v.get("console")] + [
            {"iface": p.iface_name, "vrid": p.vrid, "vip": str(p.vip), "priority": p.configured_priority, "preempt": p.preempt,
             "adv_interval": p.adv_interval, "kind": p.kind, "hsrp_version": p.hsrp_version, "console": True}
            for p in dev.processes if p.proto == "vrrp" and getattr(p, "from_cli", False)]
        if fhrp != (intent.get("vrrp") or []):
            intent["vrrp"] = fhrp  # console HSRP/VRRP groups are rebuilt from here (N-26)
            if not fhrp:
                del intent["vrrp"]
        helpers = {k: [str(x) for x in v] for k, v in dev.dhcp_helpers.items()}
        if helpers != (intent.get("dhcp_relay") or {}):
            intent["dhcp_relay"] = helpers  # ip helper-address survives a rebuild (N-27)
            if not helpers:
                del intent["dhcp_relay"]
        isis = next((p for p in dev.processes if p.proto == "isis" and getattr(p, "from_cli", False)), None)
        if isis is not None:  # a console IS-IS instance is rebuilt from here (N-33)
            intent["isis"] = {"enabled": True, "console": True, "system_id": isis.system_id, "area_id": isis.area_id,
                              "level": isis.level, "interfaces": list(isis.iface_names or ()), "metrics": dict(isis.metrics)}
        elif (intent.get("isis") or {}).get("console"):
            del intent["isis"]
        if (bgp := _bgp(dev, intent.get("bgp") or {})) is not None:
            intent["bgp"] = bgp
        elif (intent.get("bgp") or {}).get("asn") and not any(p.proto == "bgp" for p in dev.processes):
            del intent["bgp"]
    elif isinstance(dev, Host):
        gw = str(dev.default_gateway) if dev.default_gateway else None
        if gw != intent.get("gateway"):
            intent["gateway"] = gw
            if gw is None:
                del intent["gateway"]
    rc = getattr(session, "runcfg", None)
    if rc is not None and rc.text() != session.cfg_base:
        named = _hostname(rc.text())  # a hostname typed now renames the node; persist() checks it is free
        if named and named != _hostname(session.cfg_base) and named != node.name:
            patch["name"] = named
        intent["console_config"] = session.cfg_base = rc.text()
    host = getattr(session, "fw_host", None)  # FortiOS / PAN-OS / VyOS keep their configuration outside `runcfg`
    if host and host not in (node.name, getattr(session, "host_seen", None)) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", host):
        patch["name"] = host
    if session is not None:
        session.host_seen = host
    if intent != (node.intent or {}):
        patch["intent"] = intent
    return patch or None


async def persist(r, project_id: str, lab, stored: Node | None, patch: dict | None) -> str:
    """Store a :func:`node_patch` (state.json), keep the live lab's session, tell the UI. Shared by REST and WS consoles.
    Returns a note for the console when the typed hostname belongs to another node."""
    if not patch or stored is None:
        return ""
    note = ""
    name = patch.get("name")
    if name and any(n.id != stored.id and n.name.lower() == name.lower() for n in (await r.topology(project_id)).nodes):
        del patch["name"]
        note = f"% NetGeo: another node is already named {name}; this node keeps the name {stored.name} on the canvas\n"
        if not patch:
            return note
    from app.services import netlab  # local import: avoid a cycle at module load
    from app.services.events import get_bus

    node = await r.update_node(stored.id, patch)
    if "name" in patch:
        lab.rename(stored.id, node.name)
    # a multilayer switch gaining its first address becomes a router, a RouterOS bridge port makes it switch: rebuild
    if netlab.lab_shape(node) == netlab.lab_shape(stored):
        lab.fingerprint = netlab._fingerprint(await r.topology(project_id))
    get_bus().publish({"type": "node.updated", "node": node.model_dump(mode="json")}, project_id)
    return note
