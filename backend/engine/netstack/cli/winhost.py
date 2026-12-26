"""Simulated Windows 11 cmd shell for host nodes whose ``os`` is ``windows`` (dialect ``windows-host``).

Prompt ``C:\\Users\\user>``. Commands are case-insensitive; adapters are named ``Ethernet``, ``Ethernet 2``, ... in the
node's port order. The prompt behaves as an elevated one (``netsh``/``route`` need no UAC step). Output wording is
our own, shaped like Windows 11 (ipconfig, ping, tracert, route, arp, netsh, netstat, systeminfo, tasklist).

shortcut: IPv4 only for routes and names (ping/tracert also take an IPv6 address); only a default route can be added; ping ``-t`` sends 4; ``dir`` ignores sort/attribute switches;
no batch files, ``%VAR%`` beyond a few built-ins and ``set``. Upgrade when students need them.
"""
from __future__ import annotations

import zlib
from collections.abc import Callable
from ipaddress import IPv4Address, IPv4Interface, ip_address
from typing import TYPE_CHECKING

from engine.netstack.cli import hostsh
from engine.netstack.cli.hostsh import clock, tokenize

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

HOSTS = "C:\\Windows\\System32\\drivers\\etc\\hosts"
CMDS: dict[str, Callable[[CliSession, list[str], str | None], str]] = {}
NOCMD = "'{}' is not recognized as an internal or external command,\noperable program or batch file.\n"
HELP = {
    "ipconfig": "\nUSAGE:\n    ipconfig [/allcompartments] [/? | /all |\n                                 /renew [adapter] | /release [adapter] |\n                                 /flushdns | /displaydns]\n",
    "ping": "\nUsage: ping [-t] [-a] [-n count] [-l size] [-w timeout] [-S srcaddr] [-f] [-i TTL] [-4] [-6] target_name\n\nOptions:\n    -t   Ping the specified host until stopped (the simulated console sends 4).\n    -n count   Number of echo requests to send.\n    -l size    Send buffer size.\n    -w timeout Timeout in milliseconds to wait for each reply.\n    -S srcaddr Source address to use.\n    -f         Set Don't Fragment flag in packet (IPv4-only).\n    -i TTL     Time To Live.\n    -4         Force using IPv4.\n    -6         Force using IPv6.\n",
    "tracert": "\nUsage: tracert [-d] [-h maximum_hops] [-w timeout] target_name\n",
    "route": "\nManipulates network routing tables.\n\nROUTE [-f] [-p] [-4|-6] command [destination] [MASK netmask] [gateway] [METRIC metric] [IF interface]\n\n    PRINT    Prints a route\n    ADD      Adds a route\n    DELETE   Deletes a route\n",
    "netsh": "\nUsage: netsh [-r remotecomputer] [-c context] [command | -f scriptfile]\n\nThe following commands are available:\n\ninterface  - Changes to the `netsh interface' context.\n",
    "arp": "\nDisplays and modifies the IP-to-Physical address translation tables.\n\nARP -a [inet_addr] [-N if_addr] [-v]\nARP -d inet_addr [if_addr]\n",
}


PS_VERBS = {"tnc", "iwr", "irm", "curl"}


def cmd(*names: str):
    def deco(fn):
        for n in names:
            CMDS[n] = fn
        return fn
    return deco


# =============================== session ==========================================
def start(s: CliSession) -> None:
    dev = s.device
    hs = s.hs = hostsh.HostState(True, "C:\\Users\\user")
    hs.env = {}
    fs = hs.fs
    for d in ("C:\\Windows\\System32\\drivers\\etc", "C:\\Windows\\System32\\config", "C:\\Program Files", "C:\\Program Files (x86)",
              "C:\\Users\\user\\Desktop", "C:\\Users\\user\\Documents", "C:\\Users\\user\\Downloads", "C:\\Users\\Public", "C:\\Temp"):
        fs.mkdirs(d)
    fs.mkfile(HOSTS, "# Copyright (c) 1993-2009 Microsoft Corp.\n#\n# This is a sample HOSTS file used by Microsoft TCP/IP for Windows.\n#\n"
              "# localhost name resolution is handled within DNS itself.\n#\t127.0.0.1       localhost\n#\t::1             localhost\n")
    fs.mkfile("C:\\Windows\\System32\\drivers\\etc\\networks", "# Copyright (c) 1993-1999 Microsoft Corp.\nloopback       127\n")
    fs.mkfile("C:\\Users\\user\\Documents\\readme.txt", f"Welcome to {dev.name}.\n")


def prompt(s: CliSession) -> str:
    return ("PS " if getattr(s.hs, "ps", False) else "") + s.hs.cwd + ">"


def _cname(s: CliSession) -> str:
    return s.device.name.upper()


def run(s: CliSession, line: str) -> str:
    hs = s.hs
    hs.history.append(line)
    first = line.split()[0].lower().removesuffix(".exe") if line.split() else ""
    if getattr(hs, "ps", False):  # inside `powershell`: cmdlets, and the console programs both shells start
        if first == "exit":
            hs.ps = False
            return ""
        if first in PS_VERBS or "-" in first or first not in CMDS:
            return c_powershell(s, ["-c", line], None)
    stages, redir = hostsh.split_pipeline(tokenize(line, True))
    out: str | None = None
    for st in stages:
        if not st:
            return "The syntax of the command is incorrect.\n"
        out = _one(s, st, out)
    out = out or ""
    if redir:
        if not redir[1]:
            return "The syntax of the command is incorrect.\n"
        err = hs.fs.put(hs.fs.norm(hs.cwd, redir[1]), out, clock(s), append=redir[0] == ">>")
        return {"noent": "The system cannot find the path specified.\n", "isdir": "Access is denied.\n", None: ""}[err]
    return out


def _one(s: CliSession, argv: list[str], inp: str | None) -> str:
    name = argv[0].lower()
    name = name.removesuffix(".exe")
    fn = CMDS.get(name)
    if fn is None:
        if name in ("show", "tcp"):     # generic console verbs older projects use
            return s._cisco(" ".join(argv))
        return NOCMD.format(argv[0])
    if argv[1:2] == ["/?"]:
        return HELP.get(name) or f"\n{name.upper()} - see HELP for the options this simulated console supports.\n"
    return fn(s, argv[1:], inp)


def _path(s: CliSession, p: str) -> str:
    return s.hs.fs.norm(s.hs.cwd, p)


def _env(s: CliSession, text: str) -> str:
    vals = {"USERNAME": "user", "COMPUTERNAME": _cname(s), "CD": s.hs.cwd, "USERPROFILE": s.hs.home, "OS": "Windows_NT",
            "SYSTEMROOT": "C:\\Windows", "HOMEDRIVE": "C:", **s.hs.env}
    for k, v in vals.items():
        text = text.replace(f"%{k}%", v).replace(f"%{k.lower()}%", v)
    return text


# =============================== adapters =========================================
def _adapters(s: CliSession) -> list[tuple[str, object]]:
    return [("Ethernet" if n == 0 else f"Ethernet {n + 1}", i) for n, i in enumerate(hostsh.phys_ifaces(s))]


def _adapter(s: CliSession, name: str):
    return next((i for n, i in _adapters(s) if n.casefold() == name.casefold()), None)


def _connected(i) -> bool:
    return i.enabled and i.attachment is not None and i.attachment.up


def _gw_for(s: CliSession, i) -> IPv4Address | None:
    gw = s.device.default_gateway
    return gw if gw is not None and any(gw in ip.network for ip in i.ips) else None


def _row(label: str, value: str = "") -> str:
    text = f"   {label}"
    while len(text) < 37:
        text += "." if len(text) % 2 else " "
    return f"{text}: {value}".rstrip() + "\n"


def _idx(s: CliSession, i) -> int:
    return 10 + hostsh.phys_ifaces(s).index(i)


def _adapter_block(s: CliSession, name: str, i, full: bool) -> str:
    dev = s.device
    out = f"Ethernet adapter {name}:\n\n"
    if not _connected(i):
        out += _row("Media State", "Media disconnected") + _row("Connection-specific DNS Suffix")
        if full:
            out += _full_head(s, i, name)
        return out + "\n"
    out += _row("Connection-specific DNS Suffix")
    if full:
        out += _full_head(s, i, name)
    for a6 in i.ips6:
        out += _row("IPv6 Address", str(a6.ip))
    out += _row("Link-local IPv6 Address", f"{i.link_local.ip}%{_idx(s, i)}")
    dhcp = i.name in getattr(dev, "_dhcp_server_ip", {})
    for n, ip in enumerate(i.ips):
        out += _row("IPv4 Address", f"{ip.ip}(Preferred)" if full else str(ip.ip)) + _row("Subnet Mask", str(ip.netmask))
        if full and dhcp and n == 0:
            out += _row("Lease Obtained", f"{clock(s):%A, %B %d, %Y %I:%M:%S %p}")
    gw = _gw_for(s, i)
    out += _row("Default Gateway", str(gw) if gw else "")
    if full:
        if dhcp:
            out += _row("DHCP Server", dev._dhcp_server_ip[i.name])
        out += _row("DHCPv6 IAID", str(0x1000000 + _idx(s, i))) + _row("NetBIOS over Tcpip", "Enabled")
        if dev.dns_server is not None:
            out += _row("DNS Servers", str(dev.dns_server))
    return out + "\n"


def _full_head(s: CliSession, i, name: str) -> str:
    dhcp = i.name in getattr(s.device, "_dhcp_server_ip", {})
    n = _adapters(s).index((name, i))
    return (_row("Description", "Intel(R) 82574L Gigabit Network Connection" + (f" #{n + 1}" if n else ""))
            + _row("Physical Address", hostsh.fmt_mac(i.mac, "-").upper())
            + _row("DHCP Enabled", "Yes" if dhcp or not i.ips else "No") + _row("Autoconfiguration Enabled", "Yes"))


@cmd("ipconfig")
def c_ipconfig(s, a, inp):
    dev = s.device
    flags = [x.lower() for x in a]
    if "/flushdns" in flags:
        dev.dns_cache.clear()
        return "\nWindows IP Configuration\n\nSuccessfully flushed the DNS Resolver Cache.\n"
    pick = [x for x in a if not x.startswith("/")]
    adapters = _adapters(s)
    if "/release" in flags or "/renew" in flags:
        wanted = [(n, i) for n, i in adapters if not pick or any(p.casefold().strip("*") in n.casefold() for p in pick)]
        if "/release" in flags:
            dhcp = [(n, i) for n, i in wanted if i.name in dev._dhcp_server_ip]
            if not dhcp:
                return "\nThe operation failed as no adapter is in the state permissible for this operation.\n"
            for _n, i in dhcp:
                i.ips = []
                dev._dhcp_server_ip.pop(i.name, None)
            if dev.default_gateway is not None and not any(dev.default_gateway in ip.network for _n, i in adapters for ip in i.ips):
                dev.default_gateway = None
            return "\nWindows IP Configuration\n\n" + "".join(_adapter_block(s, n, i, False) for n, i in dhcp)
        renew = [(n, i) for n, i in wanted if i.name in dev._dhcp_server_ip or not i.ips]
        if not renew:
            return "\nThe operation failed as no adapter is in the state permissible for this operation.\n"
        s.net.start()
        for _n, i in renew:
            dev.dhcp_discover(s.net, i.name)
        s.net.run_for(5.0)
        out = "\nWindows IP Configuration\n\n"
        for n, i in renew:
            out += (f"An error occurred while renewing interface {n} : unable to contact your DHCP server. Request has timed out.\n"
                    if not i.ips else _adapter_block(s, n, i, False))
        return out
    full = "/all" in flags
    head = "\nWindows IP Configuration\n\n"
    if full:
        head += (_row("Host Name", dev.name.upper()) + _row("Primary Dns Suffix") + _row("Node Type", "Hybrid")
                 + _row("IP Routing Enabled", "No") + _row("WINS Proxy Enabled", "No") + "\n")
    else:
        head += "\n"
    return head + "".join(_adapter_block(s, n, i, full) for n, i in adapters)


# =============================== ping / tracert ===================================
def _resolve(s: CliSession, who: str, family: int = 0):
    """IPv4/IPv6 literal or a hosts/DNS name (IPv4 only: shortcut, no AAAA lookup yet)."""
    try:
        ip = ip_address(who)
        return ip if family in (0, ip.version) else None
    except ValueError:
        return hostsh.resolve_name(s, who, HOSTS) if family != 6 else None


@cmd("ping")
def c_ping(s, a, inp):
    count, size, dest, i, ttl, family = 4, 32, None, 0, 128, 0
    while i < len(a):
        o = a[i].lower().replace("/", "-", 1)
        if o in ("-4", "-6"):
            family = int(o[1])
        if o in ("-n", "-l", "-w", "-s", "-i", "-v", "-h") and i + 1 < len(a):
            val = a[i + 1]
            if o == "-i":
                if not val.isdigit() or not 1 <= int(val) <= 255:
                    return "Bad value for option -i, valid range is from 1 to 255.\n"
                ttl = int(val)
            elif o == "-n":
                if not val.isdigit() or int(val) < 1:
                    return "Bad value for option -n, valid range is from 1 to 4294967295.\n"
                count = min(int(val), 100)
            elif o == "-l" and val.isdigit():
                size = int(val)
            i += 2
            continue
        if o.startswith(("-", "/")):
            i += 1
            continue
        dest = a[i]
        i += 1
    if dest is None:
        return HELP["ping"]
    ip = _resolve(s, dest, family)
    if ip is None:
        return f"Ping request could not find host {dest}. Please check the name and try again.\n"
    label = f"{dest} [{ip}]" if dest != str(ip) else str(ip)
    out = f"\nPinging {label} with {size} bytes of data:\n"
    rep = None if ip.is_loopback else hostsh.probe_ping(s, ip, count, size=size, ttl=ttl,
                                                                df=any(x.lower() in ("-f", "/f") for x in a))
    if rep is None and ip.is_loopback:   # the host's own stack answers 127/8 (RC20 N-02)
        rep = {"sent": count, "received": count, "rtts_ms": [0.0] * count, "reply_ttls": [128] * count, "errors": []}
    if rep is None:
        return out + "PING: transmit failed. General failure.\n" * count + f"\nPing statistics for {ip}:\n    Packets: Sent = {count}, Received = 0, Lost = {count} (100% loss),\n"
    for rtt, rttl in zip(rep["rtts_ms"], rep["reply_ttls"]):
        out += (f"Reply from {ip}: time{'<1ms' if rtt < 1 else f'={int(rtt)}ms'}\n" if ip.version == 6 else  # no TTL shown
                f"Reply from {ip}: bytes={size} time{'<1ms' if rtt < 1 else f'={int(rtt)}ms'} TTL={rttl}\n")
    for e in rep["errors"]:
        frm = e.rsplit(" from ", 1)[-1]
        what = "TTL expired in transit." if e.startswith("time-exceeded") else "Packet needs to be fragmented but DF set." if "code=4" in e else "Destination net unreachable." if "code=0" in e else "Destination host unreachable."
        out += f"Reply from {frm}: {what}\n"
    lost_n = rep["sent"] - rep["received"] - len(rep["errors"])
    out += "Request timed out.\n" * lost_n
    recv = rep["received"] + len(rep["errors"])
    out += (f"\nPing statistics for {ip}:\n    Packets: Sent = {rep['sent']}, Received = {recv}, Lost = {rep['sent'] - recv} "
            f"({round(100 * (rep['sent'] - recv) / rep['sent'])}% loss),\n")
    if rep["rtts_ms"]:
        r = rep["rtts_ms"]
        out += (f"Approximate round trip times in milli-seconds:\n    Minimum = {int(min(r))}ms, Maximum = {int(max(r))}ms, "
                f"Average = {int(sum(r) / len(r))}ms\n")
    return out


@cmd("tracert")
def c_tracert(s, a, inp):
    maxh = 30
    if "-h" in a[:-1] and a[a.index("-h") + 1].isdigit():
        maxh = int(a[a.index("-h") + 1])
    dest = next((x for x in a if not x.startswith("-") and not x.isdigit()), None)
    if dest is None:
        return HELP["tracert"]
    ip = _resolve(s, dest, 6 if "-6" in a else 4 if "-4" in a else 0)
    if ip is None:
        return f"Unable to resolve target system name {dest}.\n"
    label = f"{dest} [{ip}]" if dest != str(ip) else str(ip)
    out = f"\nTracing route to {label}\nover a maximum of {maxh} hops:\n\n"
    if not hostsh.routable(s, ip):
        return out + "  1  General failure.\n\nTrace complete.\n"
    hops, reached = hostsh.probe_trace(s, ip, maxh)
    last = max(hops) if hops else 0
    cell = lambda ms: f"{('<1' if ms < 1 else str(round(ms))) + ' ms':>9}"
    for h in range(1, (last if reached else maxh) + 1):
        probes = hops.get(h, [None] * 3)
        addr = next((p[0] for p in probes if p), None)
        out += f"{h:>3}" + "".join(cell(p[1]) if p else f"{'*':>9}" for p in probes) + f"  {addr or 'Request timed out.'}\n"
    return out + "\nTrace complete.\n"


# =============================== route / arp / netsh ==============================
@cmd("route")
def c_route(s, a, inp):
    dev = s.device
    verb = a[0].lower() if a else ""
    if verb in ("add", "delete"):
        if len(a) < 2 or a[1] != "0.0.0.0":
            return "The route addition failed: Not supported by this simulated host (only the default route).\n" if verb == "add" else "The route deletion failed: The specified route was not found.\n"
        if verb == "delete":
            dev.default_gateway = None
            return " OK!\n"
        gw = a[a.index("0.0.0.0", 2) + 1] if "mask" in [x.lower() for x in a] and len(a) >= 5 else a[-1]
        try:
            g = IPv4Address(gw)
        except ValueError:
            return "The route addition failed: The parameter is incorrect.\n"
        dev.default_gateway = g
        return " OK!\n"
    if verb != "print":
        return HELP["route"]
    sep = "=" * 75
    out = f"{sep}\nInterface List\n"
    for n, i in _adapters(s):
        out += f"{_idx(s, i):>3}...{hostsh.fmt_mac(i.mac, ' ')} ......Intel(R) 82574L Gigabit Network Connection\n"
    out += f"  1...........................Software Loopback Interface 1\n{sep}\n\nIPv4 Route Table\n{sep}\nActive Routes:\n"
    out += f"{'Network Destination':>19}{'Netmask':>17}{'Gateway':>15}{'Interface':>14}{'Metric':>8}\n"
    gw = dev.default_gateway
    for _n, i in _adapters(s):
        if not (_connected(i) and i.ips):
            continue
        if gw is not None and _gw_for(s, i):
            out += f"{'0.0.0.0':>19}{'0.0.0.0':>17}{gw!s:>15}{i.ips[0].ip!s:>14}{25:>8}\n"
    out += f"{'127.0.0.0':>19}{'255.0.0.0':>17}{'On-link':>15}{'127.0.0.1':>14}{331:>8}\n"
    for _n, i in _adapters(s):
        if _connected(i):
            for ip in i.ips:
                out += (f"{ip.network.network_address!s:>19}{ip.netmask!s:>17}{'On-link':>15}{ip.ip!s:>14}{281:>8}\n"
                        f"{ip.ip!s:>19}{'255.255.255.255':>17}{'On-link':>15}{ip.ip!s:>14}{281:>8}\n"
                        f"{ip.network.broadcast_address!s:>19}{'255.255.255.255':>17}{'On-link':>15}{ip.ip!s:>14}{281:>8}\n")
    out += f"{sep}\nPersistent Routes:\n  None\n\nIPv6 Route Table\n{sep}\nActive Routes:\n If Metric Network Destination      Gateway\n"
    out += "  1    331 ::1/128                  On-link\n"
    for _n, i in _adapters(s):
        if _connected(i):
            out += f"{_idx(s, i):>3}    281 fe80::/64                On-link\n"
    return out + f"{sep}\nPersistent Routes:\n  None\n"


@cmd("arp")
def c_arp(s, a, inp):
    if a and a[0].lower() == "-d":  # the prompt is elevated (see the module doc)
        table = s.device.arp_table
        if len(a) < 2 or a[1] == "*":
            table.clear()
            return ""
        try:
            key = IPv4Address(a[1])
        except ValueError:
            return "The ARP entry deletion failed: The parameter is incorrect.\n"
        return "" if table.pop(key, None) else "The ARP entry deletion failed: Element not found.\n"
    if not a or a[0].lower() not in ("-a", "-g"):
        return HELP["arp"]
    out = ""
    for _n, i in _adapters(s):
        if not i.ips:
            continue
        out += f"\nInterface: {i.ips[0].ip} --- 0x{_idx(s, i):x}\n  {'Internet Address':<22}{'Physical Address':<22}Type\n"
        for ip, (mac, ifn) in s.device.arp_table.items():
            if ifn == i.name:
                out += f"  {ip!s:<22}{hostsh.fmt_mac(mac, '-'):<22}dynamic\n"
    return out or "No ARP Entries Found.\n"


def _show_config(s: CliSession, name: str, i) -> str:
    dev = s.device
    dhcp = i.name in dev._dhcp_server_ip or not i.ips
    out = f'\nConfiguration for interface "{name}"\n' + f"    {'DHCP enabled:':<38}{'Yes' if dhcp else 'No'}\n"
    for n, ip in enumerate(i.ips):
        out += f"    {'IP Address:' if n == 0 else '':<38}{ip.ip}\n    {'Subnet Prefix:' if n == 0 else '':<38}{ip.network} (mask {ip.netmask})\n"
    gw = _gw_for(s, i)
    if gw:
        out += f"    {'Default Gateway:':<38}{gw}\n    {'Gateway Metric:':<38}0\n"
    out += (f"    {'InterfaceMetric:':<38}25\n    {'Statically Configured DNS Servers:':<38}{dev.dns_server if dev.dns_server and not dhcp else 'None'}\n"
            f"    {'Register with which suffix:':<38}Primary only\n    {'Statically Configured WINS Servers:':<38}None\n")
    return out


@cmd("netsh")
def c_netsh(s, a, inp):
    dev = s.device
    w: list[str] = []
    for x in (x for x in a if x):  # the tokenizer splits name="Ethernet" into `name=` + `Ethernet`: join them again
        if w and w[-1].endswith("="):
            w[-1] += x
        else:
            w.append(x)
    low = [x.lower() for x in w]
    if low[:1] not in (["interface"],) or len(low) < 2:
        return HELP["netsh"]
    ctx = low[1]
    if ctx not in ("ip", "ipv4"):
        if ctx in ("show",) and low[2:3] == ["interface"]:
            rows = "".join(f"{'Enabled' if i.enabled else 'Disabled':<15}{'Connected' if _connected(i) else 'Disconnected':<15}{'Dedicated':<17}{n}\n" for n, i in _adapters(s))
            return f"\nAdmin State    State          Type             Interface Name\n{'-' * 69}\n{rows}"
        if ctx == "set" and low[2:3] == ["interface"] and len(w) >= 5:
            nic = _adapter(s, w[3].split("=")[-1] if "=" in w[3] else w[3])
            if nic is None:
                return "The filename, directory name, or volume label syntax is incorrect.\n"
            nic.enabled = low[4].split("=")[-1] in ("enable", "enabled")
            return ""
        return "The following command was not found: " + " ".join(w) + ".\n"
    rest = w[2:]
    lrest = low[2:]
    if lrest[:1] == ["show"] and lrest[1:2] in (["config"], ["addresses"]):
        want = rest[2].split("=")[-1] if len(rest) > 2 else None
        pick = [(n, i) for n, i in _adapters(s) if want is None or n.casefold() == want.casefold()]
        if not pick:
            return f'The interface "{want}" was not found.\n' if False else "The filename, directory name, or volume label syntax is incorrect.\n"
        return "".join(_show_config(s, n, i) + "\n" for n, i in pick)
    if lrest[:1] == ["set"] and lrest[1:2] in (["address"], ["dns"]):
        args = [x.split("=", 1)[-1] if "=" in x and x.split("=")[0].lower() in ("name", "source", "address", "mask", "gateway", "gwmetric", "addr") else x for x in rest[2:]]
        if not args:
            return "The syntax supplied for this command is not valid. Check help for the correct syntax.\n"
        nic = _adapter(s, args[0])
        if nic is None:
            return "The filename, directory name, or volume label syntax is incorrect.\n"
        mode = args[1].lower() if len(args) > 1 else ""
        if lrest[1] == "dns":
            try:
                dev.dns_server = IPv4Address(args[2]) if mode == "static" and len(args) > 2 else None
            except ValueError:
                return "The parameter is incorrect.\n"
            return ""
        if mode == "dhcp":
            nic.ips = []
            s.net.start()
            dev.dhcp_discover(s.net, nic.name)
            s.net.run_for(5.0)
            return ""
        if mode != "static" or len(args) < 4:
            return "The syntax supplied for this command is not valid. Check help for the correct syntax.\n"
        try:
            nic.ips = [IPv4Interface(f"{args[2]}/{args[3]}")]
            if len(args) > 4:
                dev.default_gateway = IPv4Address(args[4])
        except ValueError:
            return "The parameter is incorrect.\n"
        return ""
    return "The following command was not found: " + " ".join(w) + ".\n"


@cmd("nslookup")
def c_nslookup(s, a, inp):
    dev = s.device
    if not a:
        return "Default Server:  UnKnown\nAddress:  " + str(dev.dns_server or "127.0.0.1") + "\n\n> "
    dns = dev.dns_server or dev.dns_server6
    if dns is None:
        return ("DNS request timed out.\n    timeout was 2 seconds.\nServer:  UnKnown\nAddress:  127.0.0.1\n\n"
                "DNS request timed out.\n    timeout was 2 seconds.\n*** Request to UnKnown timed-out\n")
    ans, _ms = hostsh.dns_lookup(s, a[0])
    head = f"Server:  UnKnown\nAddress:  {dns}\n\n"
    if ans is None:
        return head + f"*** UnKnown can't find {a[0]}: Non-existent domain\n"
    return head + f"Name:    {a[0]}\nAddress:  {ans}\n\n"


@cmd("hostname")
def c_hostname(s, a, inp):
    return _cname(s) + "\n"   # the same computer name ipconfig /all and systeminfo print (N-59)


_NOT_SIM = "NetGeo: {} is not simulated on this host console; use ping, tracert or (PowerShell) Test-NetConnection\n"


@cmd("curl", "pathping")
def c_not_simulated(s, a, inp):
    return _NOT_SIM.format("this command")


@cmd("getmac")
def c_getmac(s, a, inp):
    def transport(i) -> str:
        return (f"\\Device\\Tcpip_{{{zlib.crc32(i.name.encode()):08X}-0000-4000-8000-000000000000}}" if _connected(i)
                else "Media disconnected")

    rows = "".join(f"{hostsh.fmt_mac(i.mac, '-').upper():<20}{transport(i)}\n" for _n, i in _adapters(s))
    return f"\nPhysical Address    Transport Name\n{'=' * 19} {'=' * 58}\n{rows}"


@cmd("netstat")
def c_netstat(s, a, inp):
    flags = "".join(x.lstrip("-/").lower() for x in a)
    dev = s.device
    rows = []
    if "a" in flags:
        rows += [f"  TCP    {'0.0.0.0:' + str(p):<23}{'0.0.0.0:0':<23}LISTENING\n" for p in sorted(dev.tcp_listen_ports)]
    rows += [f"  TCP    {f'{c.local_ip}:{c.local_port}':<23}{f'{c.remote_ip}:{c.remote_port}':<23}{c.state}\n" for c in dev.tcp_conns.values()
             if c.state != "LISTEN"]
    return f"\nActive Connections\n\n  {'Proto':<7}{'Local Address':<23}{'Foreign Address':<23}State\n" + "".join(rows)


# =============================== shell / files ====================================
@cmd("cls")
def c_cls(s, a, inp):
    return "\x1b[H\x1b[2J"


@cmd("exit")
def c_exit(s, a, inp):
    return ""


@cmd("help")
def c_help(s, a, inp):
    return "For more information on a specific command, type HELP command-name\n" + "".join(f"{c.upper():<16}\n" for c in sorted(CMDS))


@cmd("ver")
def c_ver(s, a, inp):
    return "\nMicrosoft Windows [Version 10.0.22631.2861]\n"


@cmd("whoami")
def c_whoami(s, a, inp):
    return f"{s.device.name.lower()}\\user\n"


@cmd("date")
def c_date(s, a, inp):
    return f"{clock(s):%a %m/%d/%Y}\n" if a[:1] == ["/t"] else f"The current date is: {clock(s):%a %m/%d/%Y}\n"


@cmd("time")
def c_time(s, a, inp):
    return f"{clock(s):%I:%M %p}\n" if a[:1] == ["/t"] else f"The current time is: {clock(s):%H:%M:%S}.00\n"


@cmd("echo")
def c_echo(s, a, inp):
    if not a:
        return "ECHO is on.\n"
    if a[0].lower() in ("off", "on") and len(a) == 1:
        return ""
    text = " ".join(a)
    return _env(s, text.removeprefix(".")) + "\n"


@cmd("set")
def c_set(s, a, inp):
    if a and "=" in " ".join(a):
        k, v = " ".join(a).split("=", 1)
        s.hs.env[k.strip().upper()] = v
        return ""
    base = {"COMPUTERNAME": _cname(s), "OS": "Windows_NT", "USERNAME": "user", "USERPROFILE": s.hs.home, **s.hs.env}
    return "".join(f"{k}={v}\n" for k, v in sorted(base.items()) if not a or k.startswith(a[0].upper()))


@cmd("cd", "chdir")
def c_cd(s, a, inp):
    hs = s.hs
    a = [x for x in a if x.lower() != "/d"]
    if not a:
        return hs.cwd + "\n"
    p = _path(s, " ".join(a))
    e = hs.fs.get(p)
    if e is None or e[1] is not None:
        return "The system cannot find the path specified.\n" if e is None else "The directory name is invalid.\n"
    hs.cwd = e[0]
    return ""


def _serial(s: CliSession) -> str:
    c = zlib.crc32(s.device.name.encode())
    return f"{c >> 16:04X}-{c & 0xFFFF:04X}"


@cmd("dir")
def c_dir(s, a, inp):
    hs = s.hs
    bare = "/b" in [x.lower() for x in a]
    targets = [x for x in a if not x.startswith("/")] or ["."]
    out = "" if bare else f" Volume in drive C has no label.\n Volume Serial Number is {_serial(s)}\n"
    for raw in targets:
        p = _path(s, raw)
        e = hs.fs.get(p)
        if e is None:
            return out + ("" if bare else f"\n Directory of {hs.fs.parent(p) if raw != '.' else p}\n\n") + "File Not Found\n"
        ents = hs.fs.children(e[0]) if e[1] is None else [(e[0].rsplit("\\", 1)[-1], False, len(e[1]), e[2])]
        shown = e[0] if e[1] is None else hs.fs.parent(p)
        if bare:
            out += "".join(n + "\n" for n, _d, _z, _t in ents)
            continue
        dots = [(".", True, 0, e[2]), ("..", True, 0, e[2])] if e[1] is None and e[0] != hs.fs.root else []
        out += f"\n Directory of {shown}\n\n"
        for n, d, z, t in dots + ents:
            out += f"{t:%m/%d/%Y  %I:%M %p}    " + ("<DIR>          " if d else f"{z:>14,} ") + f"{n}\n"
        files = [x for x in ents if not x[1]]
        out += f"{len(files):>16} File(s) {sum(x[2] for x in files):>14,} bytes\n{len(ents) - len(files) + len(dots):>16} Dir(s)  {51_200_000_000 - sum(len(v[1] or '') for v in hs.fs.n.values()):>16,} bytes free\n"
    return out


@cmd("type")
def c_type(s, a, inp):
    out = ""
    for f in a:
        p = _path(s, f)
        e = s.hs.fs.get(p)
        out += ("The system cannot find the file specified.\n" if e is None else "Access is denied.\n" if e[1] is None else s.hs.fs.read(p))
    return out if a else "The syntax of the command is incorrect.\n"


@cmd("mkdir", "md")
def c_mkdir(s, a, inp):
    out = ""
    for f in a:
        p = _path(s, f)
        if s.hs.fs.get(p) is not None:
            out += f"A subdirectory or file {f} already exists.\n"
        else:
            s.hs.fs.mkdirs(p)    # cmd's mkdir creates intermediate directories
    return out


@cmd("rmdir", "rd")
def c_rmdir(s, a, inp):
    out = ""
    recurse = "/s" in [x.lower() for x in a]
    for f in [x for x in a if not x.startswith("/")]:
        p = _path(s, f)
        if not s.hs.fs.isdir(p):
            out += "The system cannot find the path specified.\n"
        elif s.hs.fs.children(p) and not recurse:
            out += "The directory is not empty.\n"
        else:
            s.hs.fs.remove(p)
    return out


@cmd("del", "erase")
def c_del(s, a, inp):
    out = ""
    for f in [x for x in a if not x.startswith("/")]:
        p = _path(s, f)
        e = s.hs.fs.get(p)
        if e is None:
            out += f"Could Not Find {p}\n"
        elif e[1] is None:
            for n, d, _z, _t in s.hs.fs.children(p):
                if not d:
                    s.hs.fs.remove(e[0] + "\\" + n)
        else:
            s.hs.fs.remove(p)
    return out


def _transfer(s: CliSession, a: list[str], move: bool) -> str:
    args = [x for x in a if not x.startswith("/")]
    fs = s.hs.fs
    if not args:
        return "The syntax of the command is incorrect.\n"
    src = _path(s, args[0])
    e = fs.get(src)
    if e is None or e[1] is None:
        return "The system cannot find the file specified.\n"
    dst = _path(s, args[1]) if len(args) > 1 else s.hs.cwd
    if fs.isdir(dst):
        dst = fs.get(dst)[0].rstrip("\\") + "\\" + e[0].rsplit("\\", 1)[-1]
    if fs.put(dst, fs.read(src) or "", clock(s)):
        return "The system cannot find the path specified.\n"
    if move:
        fs.remove(src)
    return f"        1 file(s) {'moved' if move else 'copied'}.\n"


@cmd("copy")
def c_copy(s, a, inp):
    return _transfer(s, a, False)


@cmd("move")
def c_move(s, a, inp):
    return _transfer(s, a, True)


@cmd("ren", "rename")
def c_ren(s, a, inp):
    if len(a) < 2:
        return "The syntax of the command is incorrect.\n"
    fs = s.hs.fs
    src = _path(s, a[0])
    e = fs.get(src)
    if e is None:
        return "The system cannot find the file specified.\n"
    return _transfer(s, [a[0], fs.parent(src) + "\\" + a[1]], True).replace("        1 file(s) moved.\n", "")


def _lines(s: CliSession, files: list[str], inp: str | None) -> str:
    if not files:
        return inp or ""
    return "".join(s.hs.fs.read(_path(s, f)) or "" for f in files)


@cmd("findstr")
def c_findstr(s, a, inp):
    ci = "/i" in [x.lower() for x in a]
    args = [x for x in a if not x.startswith("/")]
    if not args:
        return "FINDSTR: Bad command line\n"
    pat = args[0].lower() if ci else args[0]
    return "".join(ln + "\n" for ln in _lines(s, args[1:], inp).splitlines() if pat in (ln.lower() if ci else ln))


@cmd("find")
def c_find(s, a, inp):
    args = [x for x in a if not x.startswith("/")]
    if not args:
        return "FIND: Parameter format not correct\n"
    ci = "/i" in [x.lower() for x in a]
    pat = args[0].lower() if ci else args[0]
    return "".join(ln + "\n" for ln in _lines(s, args[1:], inp).splitlines() if pat in (ln.lower() if ci else ln))


@cmd("more")
def c_more(s, a, inp):
    return _lines(s, [x for x in a if not x.startswith("/")], inp)


@cmd("sort")
def c_sort(s, a, inp):
    return "".join(ln + "\n" for ln in sorted(_lines(s, [x for x in a if not x.startswith("/")], inp).splitlines(), key=str.casefold, reverse="/r" in [x.lower() for x in a]))


@cmd("where")
def c_where(s, a, inp):
    return "".join(f"C:\\Windows\\System32\\{x.lower()}.exe\n" for x in a if x.lower() in CMDS) or "INFO: Could not find files for the given pattern(s).\n"


# =============================== system ===========================================
@cmd("systeminfo")
def c_systeminfo(s, a, inp):
    dev = s.device
    boot = hostsh.BOOT
    out = [("Host Name", _cname(s)), ("OS Name", "Microsoft Windows 11 Pro"), ("OS Version", "10.0.22631 N/A Build 22631"),
           ("OS Manufacturer", "Microsoft Corporation"), ("OS Configuration", "Standalone Workstation"),
           ("OS Build Type", "Multiprocessor Free"), ("Registered Owner", "user"), ("Product ID", f"00330-80000-{zlib.crc32(dev.name.encode()) % 100000:05d}-AA123"),
           ("Original Install Date", "11/1/2026, 8:00:00 AM"), ("System Boot Time", f"{boot:%m/%d/%Y}, {boot:%I:%M:%S %p}"),
           ("System Manufacturer", "NetGeo"), ("System Model", "Simulated Workstation"), ("System Type", "x64-based PC"),
           ("Processor(s)", "1 Processor(s) Installed."), ("BIOS Version", "NetGeo Sim 1.0, 11/1/2026"),
           ("Windows Directory", "C:\\Windows"), ("System Directory", "C:\\Windows\\system32"), ("System Locale", "en-us;English (United States)"),
           ("Time Zone", "(UTC+00:00) Coordinated Universal Time"), ("Total Physical Memory", "4,096 MB"),
           ("Available Physical Memory", f"{3100 - len(dev.tcp_listen_ports) * 8:,} MB"), ("Domain", "WORKGROUP"), ("Logon Server", f"\\\\{_cname(s)}"),
           ("Hotfix(s)", "N/A")]
    text = "".join(f"{k + ':':<27}{v}\n" for k, v in out)
    nics = _adapters(s)
    text += f"{'Network Card(s):':<27}{len(nics)} NIC(s) Installed.\n"
    for n, i in nics:
        text += f"{'':<27}[{nics.index((n, i)) + 1:02d}]: Intel(R) 82574L Gigabit Network Connection\n{'':<31}Connection Name: {n}\n"
        if not _connected(i):
            text += f"{'':<31}Status:          Media disconnected\n"
        elif i.ips:
            text += f"{'':<31}DHCP Enabled:    {'Yes' if i.name in dev._dhcp_server_ip else 'No'}\n{'':<31}IP address(es)\n{'':<31}[01]: {i.ips[0].ip}\n"
    return text


@cmd("tasklist")
def c_tasklist(s, a, inp):
    rows = [("System Idle Process", 0, "Services", 0, 8), ("System", 4, "Services", 0, 148), ("smss.exe", 372, "Services", 0, 1052),
            ("csrss.exe", 540, "Services", 0, 5440), ("wininit.exe", 620, "Services", 0, 6120), ("services.exe", 692, "Services", 0, 8940),
            ("svchost.exe", 820, "Services", 0, 22380), ("explorer.exe", 4120, "Console", 1, 98240), ("cmd.exe", 5012, "Console", 1, 4380)]
    head = f"\n{'Image Name':<25}{'PID':>8} {'Session Name':<16}{'Session#':>9}{'Mem Usage':>12}\n{'=' * 25} {'=' * 8} {'=' * 16} {'=' * 8} {'=' * 12}\n"
    return head + "".join(f"{n:<25}{p:>8} {sn:<16}{sid:>9}{m:>9,} K\n" for n, p, sn, sid, m in rows)


@cmd("powershell", "pwsh")
def c_powershell(s, a, inp):
    low = [x.lower() for x in a]
    k = next((n for n, x in enumerate(low) if x in ("-c", "-command")), None)
    if k is None or k + 1 >= len(a):
        s.hs.ps = True
        return "Windows PowerShell\nCopyright (C) Microsoft Corporation. All rights reserved.\n\n"
    text = " ".join(a[k + 1:]).strip()
    verb = text.split()[0].lower() if text else ""
    if verb == "get-date":
        return f"\n{clock(s):%A, %B %d, %Y %I:%M:%S %p}\n\n"
    if verb == "get-netipaddress":
        out = ""
        for n, i in _adapters(s):
            for ip in i.ips:
                out += (f"\nIPAddress         : {ip.ip}\nInterfaceIndex    : {_idx(s, i)}\nInterfaceAlias    : {n}\nAddressFamily     : IPv4\n"
                        f"Type              : Unicast\nPrefixLength      : {ip.network.prefixlen}\nPrefixOrigin      : Manual\nSuffixOrigin      : Manual\nAddressState      : Preferred\n")
        return out + "\n"
    if verb == "hostname":
        return _cname(s) + "\n"
    if verb == "get-netadapter":
        rows = "".join(f"{n:<25} {'NetGeo Virtual Ethernet Adapter':<39} {_idx(s, i):>7} {'Up' if _connected(i) else 'Disconnected':<12} "
                       f"{hostsh.fmt_mac(i.mac, '-').upper():<22} {'1 Gbps' if _connected(i) else '0 bps'}\n" for n, i in _adapters(s))
        return (f"\nName                      InterfaceDescription                    ifIndex Status       MacAddress             LinkSpeed\n"
                f"----                      --------------------                    ------- ------       ----------             ---------\n{rows}\n")
    if verb in ("test-netconnection", "tnc"):
        words = text.split()[1:]
        opt = {words[n].lower().lstrip("-"): words[n + 1] for n in range(len(words) - 1) if words[n].startswith("-")}
        target = opt.get("computername") or next((x for x in words if not x.startswith("-")), None)
        ip = _resolve(s, target, 4) if target else None
        if ip is None:
            return f"WARNING: Name resolution of {target} failed\n"
        src = next((i.ips[0].ip for _n, i in _adapters(s) if i.ips), "")
        out = f"\nComputerName     : {target}\nRemoteAddress    : {ip}\n"
        if "port" in opt and opt["port"].isdigit():
            try:
                ok = s.net.tcp_connect(s.device.name, ip, int(opt["port"])).state == "ESTABLISHED"
            except ValueError:
                ok = False
            return out + f"RemotePort       : {opt['port']}\nInterfaceAlias   : Ethernet\nSourceAddress    : {src}\nTcpTestSucceeded : {ok}\n\n"
        rep = hostsh.probe_ping(s, ip, 1)
        ok = bool(rep and rep["received"])
        return (out + f"InterfaceAlias   : Ethernet\nSourceAddress    : {src}\nPingSucceeded    : {ok}\n"
                + (f"PingReplyDetails (RTT) : {int(rep['rtts_ms'][0])} ms\n" if ok else "") + "\n")
    if verb in ("curl", "pathping", "invoke-webrequest", "iwr", "invoke-restmethod", "irm"):
        return _NOT_SIM.format(verb)
    return (f"{verb} : The term '{verb}' is not recognized as the name of a cmdlet, function, script file, or operable program. "
            f"Check the spelling of the name, or if a path was included, verify that the path is correct and try again.\n")
