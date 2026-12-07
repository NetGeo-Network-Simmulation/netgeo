"""Simulated Debian/Ubuntu shell for host nodes whose ``os`` is ``linux`` (dialect ``linux-host``).

Prompt ``user@host:~$`` (``#`` after ``sudo -i``). Network commands read and write the live sim (interfaces, default
gateway, ARP table, TCP listeners, DNS, DHCP); everything else works on the small in-memory filesystem from
:mod:`.hostsh`. Wording follows Ubuntu 22.04 (iproute2, iputils, net-tools, coreutils, systemd, apt) but is our own.

shortcut: IPv4 only for ping/traceroute; ``ping`` without ``-c`` sends 4 (there is no Ctrl+C in the sim console);
only the default route can be added; no job control, globbing, variables or ``&&``. Upgrade when students need them.
"""
from __future__ import annotations

import re
from ipaddress import IPv4Address, IPv4Interface, IPv4Network, ip_address
from typing import TYPE_CHECKING, Callable

from engine.netstack.cli import hostsh
from engine.netstack.cli.hostsh import clock, tokenize, uptime_s
from engine.netstack.device import Host

if TYPE_CHECKING:  # pragma: no cover
    from engine.netstack.cli import CliSession

HOSTS = "/etc/hosts"
CMDS: dict[str, Callable[[CliSession, list[str], str | None], str]] = {}

# package -> (version, size kB, description, systemd unit, tcp port)
CATALOG = {
    "nginx": ("1.18.0-6ubuntu14.4", 600, "small, powerful, scalable web/proxy server", "nginx", 80),
    "apache2": ("2.4.52-1ubuntu4.7", 1350, "Apache HTTP Server", "apache2", 80),
    "openssh-server": ("1:8.9p1-3ubuntu0.6", 450, "secure shell (SSH) server", "ssh", 22),
    "vsftpd": ("3.0.5-0ubuntu1", 142, "lightweight, efficient FTP server", "vsftpd", 21),
    "bind9": ("1:9.18.18-0ubuntu0.22.04.1", 410, "Internet Domain Name Server", "bind9", 53),
    "mariadb-server": ("1:10.6.16-0ubuntu0.22.04.1", 9800, "MariaDB database server", "mariadb", 3306),
    "postgresql": ("14+238", 70, "object-relational SQL database", "postgresql", 5432),
    "curl": ("7.81.0-1ubuntu1.15", 194, "command line tool for transferring data with URL syntax", None, None),
    "wget": ("1.21.2-2ubuntu1", 339, "retrieves files from the web", None, None),
    "vim": ("2:8.2.3995-1ubuntu2.15", 1730, "Vi IMproved - enhanced vi editor", None, None),
    "nano": ("6.2-1", 280, "small, friendly text editor", None, None),
    "htop": ("3.0.5-7build2", 128, "interactive processes viewer", None, None),
    "tcpdump": ("4.99.1-3ubuntu0.1", 480, "command-line network traffic analyzer", None, None),
    "nmap": ("7.91+dfsg1+really7.80+dfsg1-2ubuntu0.1", 5300, "The Network Mapper", None, None),
    "telnet": ("0.17-44build1", 38, "basic telnet client", None, None),
    "git": ("1:2.34.1-1ubuntu1.10", 3200, "fast, scalable, distributed revision control system", None, None),
    "net-tools": ("1.60+git20181103.0eebece-1ubuntu5", 204, "NET-3 networking toolkit", None, None),
    "dnsutils": ("1:9.18.18-0ubuntu0.22.04.1", 270, "Transitional package for bind9-dnsutils", None, None),
    "traceroute": ("1:2.1.0-2", 47, "Traces the route taken by packets over an IPv4/IPv6 network", None, None),
    "iproute2": ("5.15.0-1ubuntu2", 1050, "networking and traffic control tools", None, None),
    "iputils-ping": ("3:20211215-1", 42, "Tools to test the reachability of network hosts", None, None),
    "cron": ("3.0pl1-137ubuntu3", 78, "process scheduling daemon", "cron", None),
    "rsyslog": ("8.2112.0-2ubuntu2.2", 480, "reliable system and kernel logging daemon", "rsyslog", None),
}
BASE_PKGS = {"net-tools", "dnsutils", "traceroute", "iproute2", "iputils-ping", "cron", "rsyslog"}
UNITS = {"ssh": "OpenBSD Secure Shell server", "nginx": "A high performance web server and a reverse proxy server",
         "apache2": "The Apache HTTP Server", "vsftpd": "vsftpd FTP server", "bind9": "BIND Domain Name Server",
         "mariadb": "MariaDB 10.6.16 database server", "postgresql": "PostgreSQL RDBMS", "cron": "Regular background program processing daemon",
         "rsyslog": "System Logging Service"}
UNIT_PROC = {"ssh": "sshd", "nginx": "nginx", "apache2": "apache2", "vsftpd": "vsftpd", "bind9": "named", "mariadb": "mariadbd",
             "postgresql": "postgres", "cron": "cron", "rsyslog": "rsyslogd"}
GATE = {"ifconfig": "net-tools", "arp": "net-tools", "route": "net-tools", "dig": "dnsutils", "nslookup": "dnsutils",
        "traceroute": "traceroute", "traceroute6": "traceroute", "ping": "iputils-ping", "ping6": "iputils-ping", "ip": "iproute2", "curl": "curl", "wget": "wget", "vim": "vim",
        "nano": "nano", "htop": "htop", "tcpdump": "tcpdump", "nmap": "nmap", "telnet": "telnet", "git": "git"}
HELP = {
    "ip": "Usage: ip [ OPTIONS ] OBJECT { COMMAND | help }\nwhere  OBJECT := { address | link | neighbor | route }\n       OPTIONS := { -4 | -6 | -br[ief] }\n",
    "ping": "Usage: ping [options] <destination>\n\nOptions:\n  -c <count>         stop after <count> replies\n  -I <interface>     source interface or address\n  -i <interval>      seconds between packets\n  -W <timeout>       time to wait for a response\n",
    "traceroute": "Usage: traceroute [options] host\n  -m max_ttl   set the maximal number of hops\n  -n           do not resolve addresses\n",
    "ifconfig": "Usage:\n  ifconfig [-a] [-s] [<interface>]\n  ifconfig <interface> <address> [netmask <mask>] [up|down]\n",
    "systemctl": "systemctl [OPTIONS...] COMMAND [UNIT...]\n\nCommands:\n  status, start, stop, restart, enable, disable, is-active\n",
    "apt": "Usage: apt [options] command\n\nCommands:\n  update, install, remove, upgrade, list, search\n",
}


def cmd(*names: str):
    def deco(fn):
        for n in names:
            CMDS[n] = fn
        return fn
    return deco


# =============================== session ==========================================
def start(s: CliSession) -> None:
    dev = s.device
    hs = s.hs = hostsh.HostState(False, "/home/user")
    hs.installed = set(BASE_PKGS)
    hs.active = {"cron", "rsyslog"}
    hs.enabled = {"cron", "rsyslog"}
    hs.since = {}
    fs = hs.fs
    for d in ("/bin", "/boot", "/dev", "/etc/network", "/etc/netplan", "/home/user", "/root", "/tmp", "/usr/bin", "/usr/sbin",
              "/var/log", "/opt", "/srv", "/mnt", "/proc", "/sys"):
        fs.mkdirs(d)
    fs.mkfile("/etc/hostname", f"{dev.name}\n", lambda: f"{dev.name}\n")
    fs.mkfile(HOSTS, f"127.0.0.1 localhost\n127.0.1.1 {dev.name}\n\n# The following lines are desirable for IPv6 capable hosts\n::1     ip6-localhost ip6-loopback\n")
    fs.mkfile("/etc/resolv.conf", "", lambda: "# This is /run/systemd/resolve/stub-resolv.conf managed by NetGeo\n"
              + "".join(f"nameserver {d}\n" for d in (dev.dns_server6, dev.dns_server) if d is not None) + "options edns0 trust-ad\n")
    fs.mkfile("/etc/os-release", 'PRETTY_NAME="Ubuntu 22.04.3 LTS"\nNAME="Ubuntu"\nVERSION_ID="22.04"\nVERSION="22.04.3 LTS (Jammy Jellyfish)"\n'
              'VERSION_CODENAME=jammy\nID=ubuntu\nID_LIKE=debian\n')
    fs.mkfile("/etc/issue", "Ubuntu 22.04.3 LTS \\n \\l\n\n")
    fs.mkfile("/etc/passwd", "root:x:0:0:root:/root:/bin/bash\nuser:x:1000:1000:user,,,:/home/user:/bin/bash\n")
    fs.mkfile("/etc/network/interfaces", "", lambda: _interfaces_file(s))
    fs.mkfile("/etc/netplan/01-netcfg.yaml", "", lambda: _netplan_file(s))
    fs.mkfile("/home/user/.bashrc", "# ~/.bashrc: executed by bash(1) for non-login shells.\nalias ll='ls -l'\n")
    fs.mkfile("/var/log/syslog", "")


def legacy_mode_line(line: str) -> bool:
    """``enable`` / ``configure terminal``: the generic console's way into host config (ip default-gateway, tcp listen, ...)."""
    w = line.lower().split()
    return w == ["enable"] or (w[:1] in (["configure"], ["conf"]) and w[1:] in ([], ["terminal"], ["t"]))


def prompt(s: CliSession) -> str:
    hs = s.hs
    cwd = "~" if hs.cwd == hs.home else "~" + hs.cwd[len(hs.home):] if hs.cwd.startswith(hs.home + "/") else hs.cwd
    return f"{'root' if hs.root else 'user'}@{s.device.name}:{cwd}{'#' if hs.root else '$'}"


def _interfaces_file(s: CliSession) -> str:
    out = ["auto lo", "iface lo inet loopback", ""]
    for i in s.device.interfaces.values():
        if i.virtual:
            continue
        out += [f"auto {i.name}"]
        if i.ips:
            ip = i.ips[0]
            out += [f"iface {i.name} inet static", f"    address {ip.ip}", f"    netmask {ip.netmask}"]
            if s.device.default_gateway in ip.network:
                out.append(f"    gateway {s.device.default_gateway}")
        else:
            out.append(f"iface {i.name} inet dhcp")
        out.append("")
    return "\n".join(out)


def _netplan_file(s: CliSession) -> str:
    out = ["network:", "  version: 2", "  ethernets:"]
    for i in s.device.interfaces.values():
        if i.virtual:
            continue
        out.append(f"    {i.name}:")
        if i.ips:
            out.append("      addresses: [" + ", ".join(str(x) for x in i.ips) + "]")
            if s.device.default_gateway in i.ips[0].network:
                out.append(f"      routes:\n        - to: default\n          via: {s.device.default_gateway}")
        else:
            out.append("      dhcp4: true")
    return "\n".join(out) + "\n"


# =============================== dispatch =========================================
def run(s: CliSession, line: str) -> str:
    hs = s.hs
    hs.history.append(line)
    try:
        tokens = tokenize(line, False)
    except ValueError:
        return "bash: unexpected EOF while looking for matching quote\n"
    stages, redir = hostsh.split_pipeline(tokens)
    out: str | None = None
    for st in stages:
        if not st:
            return "bash: syntax error near unexpected token `|'\n"
        out = _one(s, st, out)
    out = out or ""
    if redir:
        if not redir[1]:
            return "bash: syntax error near unexpected token `newline'\n"
        err = hs.fs.put(_path(s, redir[1]), out, clock(s), append=redir[0] == ">>")
        if err:
            return f"bash: {redir[1]}: {'Is a directory' if err == 'isdir' else 'No such file or directory'}\n"
        return ""
    return out


def _one(s: CliSession, argv: list[str], inp: str | None) -> str:
    hs = s.hs
    name = argv[0]
    if name == "sudo":
        return _sudo(s, argv[1:], inp)
    base = name.rsplit("/", 1)[-1] if name.startswith(("/usr/bin/", "/bin/", "/usr/sbin/", "/sbin/")) else name
    fn = CMDS.get(base)
    if fn is None:
        if name in ("show", "tcp"):    # generic console verbs older projects still use
            return s._cisco(" ".join(argv))
        if name.startswith("./") or "/" in name:
            return f"bash: {name}: No such file or directory\n"
        return f"bash: {name}: command not found\n"
    pkg = GATE.get(base)
    if pkg and pkg not in hs.installed:
        return f"Command '{base}' not found, but can be installed with:\n\nsudo apt install {pkg}\n"
    if "--help" in argv[1:] and base != "echo":
        return HELP.get(base) or f"Usage: {base} [OPTION]... [FILE]...\n"
    return fn(s, argv[1:], inp)


def _sudo(s: CliSession, a: list[str], inp: str | None) -> str:
    hs = s.hs
    if not a:
        return "usage: sudo -h | -K | -k | -V\n"
    if a[0] in ("-i", "-s") or a[:1] == ["su"] and len(a) == 1:
        hs.root, hs.home, hs.cwd = True, "/root", "/root"
        return ""
    if a[0].startswith("-"):
        a = a[1:]
    was, hs.root = hs.root, True
    try:
        return _one(s, a, inp) if a else ""
    finally:
        hs.root = was


@cmd("exit", "logout")
def c_exit(s, a, inp):
    hs = s.hs
    if hs.root:
        hs.root, hs.home, hs.cwd = False, "/home/user", "/home/user"
        return "logout\n"
    return "logout\n"


@cmd("clear")
def c_clear(s, a, inp):
    return "\x1b[H\x1b[2J"


@cmd("history")
def c_history(s, a, inp):
    return "".join(f"{n:>5}  {c}\n" for n, c in enumerate(s.hs.history, 1))


@cmd("help")
def c_help(s, a, inp):
    return "GNU bash, version 5.1.16(1)-release (x86_64-pc-linux-gnu)\nCommands: " + " ".join(sorted(CMDS)) + "\n"


# =============================== network ==========================================
def _flags(i) -> tuple[str, str]:
    carrier = i.attachment is not None and i.attachment.up
    if not i.enabled:
        return "BROADCAST,MULTICAST", "DOWN"
    return ("BROADCAST,MULTICAST,UP,LOWER_UP", "UP") if carrier or i.virtual and i.is_up else ("NO-CARRIER,BROADCAST,MULTICAST,UP", "DOWN")


def _mtu(i) -> int:
    return i.attachment.mtu if i.attachment is not None else 1500


def _ifaces(s):
    return list(s.device.interfaces.values())


def _addr_text(s: CliSession, only: str | None, brief: bool, fam: int) -> str:
    out = []
    items = [(1, None)] + [(n, i) for n, i in enumerate(_ifaces(s), 2)]
    for idx, i in items:
        name = "lo" if i is None else i.name
        if only and only != name:
            continue
        if i is None:
            v4 = ["127.0.0.1/8"]
            v6 = ["::1/128"]
            flags, state = "LOOPBACK,UP,LOWER_UP", "UNKNOWN"
        else:
            flags, state = _flags(i)
            v4 = [str(x) for x in i.ips]
            v6 = [str(x) for x in i.all_ips6()]
        if brief:
            addrs = ([] if fam == 6 else v4) + ([] if fam == 4 else v6)
            out.append(f"{name:<16} {state:<14} {' '.join(addrs)}".rstrip() + "\n")
            continue
        if i is None:
            out.append(f"{idx}: lo: <{flags}> mtu 65536 qdisc noqueue state {state} group default qlen 1000\n    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00\n")
        else:
            out.append(f"{idx}: {name}: <{flags}> mtu {_mtu(i)} qdisc fq_codel state {state} group default qlen 1000\n"
                       f"    link/ether {i.mac} brd ff:ff:ff:ff:ff:ff\n")
        if fam != 6:
            for a in v4:
                ip = IPv4Interface(a)
                scope = "host" if i is None else "global"
                brd = f" brd {ip.network.broadcast_address}" if i is not None and ip.network.prefixlen < 31 else ""
                out.append(f"    inet {a}{brd} scope {scope} {name}\n       valid_lft forever preferred_lft forever\n")
        if fam != 4:
            for a in v6:
                scope = "host" if i is None else "link" if a.startswith("fe80") else "global"
                out.append(f"    inet6 {a} scope {scope} \n       valid_lft forever preferred_lft forever\n")
    if only and not out:
        return f'Device "{only}" does not exist.\n'
    return "".join(out)


def _link_text(s: CliSession, only: str | None, brief: bool) -> str:
    out = _addr_text(s, only, brief, 0)
    return out if brief else "".join(ln + "\n" for ln in out.splitlines() if not ln.startswith(("    inet", "       valid")))


def _route_text(s: CliSession, fam: int = 0) -> str:
    dev = s.device
    out = []
    if fam == 6:  # `ip -6 route`: the IPv6 table only (N-77)
        for i in dev.interfaces.values():
            if i.uncabled:
                continue
            out += [f"{ip.network} dev {i.name} proto kernel metric 256 pref medium\n" for ip in i.ips6]
            out.append(f"fe80::/64 dev {i.name} proto kernel metric 256 pref medium\n")
        if (gw6 := getattr(dev, "default_gateway6", None)) is not None:
            out.append(f"default via {gw6} dev {next(iter(dev.interfaces))} metric 1024 pref medium\n")
        return "".join(out)
    gw = dev.default_gateway
    if gw is not None:
        nic = next((i for i in dev.interfaces.values() for ip in i.ips if gw in ip.network), None)
        if nic is not None:
            out.append(f"default via {gw} dev {nic.name}\n")
    for i in dev.interfaces.values():
        if i.uncabled:
            continue
        for ip in i.ips:
            out.append(f"{ip.network} dev {i.name} proto kernel scope link src {ip.ip}\n")
    return "".join(out)


def _bad_if(name: str) -> str:
    return f'Cannot find device "{name}"\n'


def _need_root(s: CliSession) -> str | None:
    return None if s.hs.root else "RTNETLINK answers: Operation not permitted\n"


@cmd("ip")
def c_ip(s, a, inp):
    fam, brief = 0, False
    while a and a[0].startswith("-"):
        o = a.pop(0)
        fam = 4 if o == "-4" else 6 if o == "-6" else fam
        brief = brief or o in ("-br", "-brief", "-o")
    if not a:
        return HELP["ip"]
    obj = next((k for k, v in {"address": ("a", "addr", "address"), "link": ("l", "link"), "route": ("r", "route"),
                              "neigh": ("n", "neigh", "neighbor", "neighbour")}.items() if a[0] in v), None)
    rest = a[1:]
    dev = s.device
    if obj is None:
        if a[0] == "default-gateway" and len(a) == 2 and isinstance(dev, Host):   # generic-console spelling older projects use
            return _set_gw(s, a[1])
        return f'Object "{a[0]}" is unknown, try "ip help".\n'
    if obj == "address":
        sub = rest[0] if rest else "show"
        if sub in ("show", "list", "ls", "s"):
            only = rest[rest.index("dev") + 1] if "dev" in rest[:-1] else rest[1] if len(rest) > 1 else None
            return _addr_text(s, only, brief, fam)
        if sub in ("add", "del", "delete"):
            if (err := _need_root(s)):
                return err
            if len(rest) < 4 or "dev" not in rest:
                return "Usage: ip address {add|del} PREFIX dev IFNAME\n"
            name = rest[rest.index("dev") + 1]
            i = dev.interfaces.get(name)
            if i is None:
                return _bad_if(name)
            try:
                ip = IPv4Interface(rest[1] if "/" in rest[1] else rest[1] + "/32")
            except ValueError:
                return f'Error: any valid prefix is expected rather than "{rest[1]}".\n'
            if sub == "add":
                if ip in i.ips:
                    return "RTNETLINK answers: File exists\n"
                i.ips.append(ip)
            elif ip in i.ips:
                i.ips.remove(ip)
            else:
                return "RTNETLINK answers: Cannot assign requested address\n"
            return ""
        return f'Command "{sub}" is unknown, try "ip address help".\n'
    if obj == "link":
        sub = rest[0] if rest else "show"
        if sub in ("show", "list", "ls", "s"):
            return _link_text(s, rest[rest.index("dev") + 1] if "dev" in rest[:-1] else rest[1] if len(rest) > 1 else None, brief)
        if sub == "set":
            if (err := _need_root(s)):
                return err
            words = [w for w in rest[1:] if w != "dev"]
            if len(words) < 2 or words[1] not in ("up", "down"):
                return "Usage: ip link set DEVICE { up | down }\n"
            i = dev.interfaces.get(words[0])
            if i is None:
                return _bad_if(words[0])
            i.enabled = words[1] == "up"
            return ""
        return f'Command "{sub}" is unknown, try "ip link help".\n'
    if obj == "route":
        sub = rest[0] if rest else "show"
        if sub in ("show", "list", "ls", "s"):
            return _route_text(s, fam)
        if sub == "get" and len(rest) > 1:
            try:
                dst = IPv4Address(rest[1])
            except ValueError:
                return f'Error: inet address is expected rather than "{rest[1]}".\n'
            r = dev.egress_for(dst)
            if r is None:
                return "RTNETLINK answers: Network is unreachable\n"
            nic, nh = r
            via = f" via {nh}" if nh != dst else ""
            return f"{dst}{via} dev {nic.name} src {nic.ips[0].ip} uid 1000 \n    cache \n"
        if sub in ("add", "del", "delete", "replace"):
            if (err := _need_root(s)):
                return err
            if not isinstance(dev, Host) or rest[1:2] != ["default"]:
                return "RTNETLINK answers: Operation not supported\n"    # a host here only keeps a default route
            if sub in ("del", "delete"):
                dev.default_gateway = None
                return ""
            if "via" not in rest[:-1]:
                return "Error: Nexthop has invalid gateway.\n"
            return _set_gw(s, rest[rest.index("via") + 1], replace=sub == "replace")
        return f'Command "{sub}" is unknown, try "ip route help".\n'
    sub = rest[0] if rest else "show"
    only = rest[rest.index("dev") + 1] if "dev" in rest[:-1] else None
    tables = [t for f, t in ((4, dev.arp_table), (6, getattr(dev, "nd_cache", {}))) if fam in (0, f)]
    if sub == "flush":
        if not only and "all" not in rest:
            return "Flush requires arguments.\n"
        if (err := _need_root(s)):
            return err
        for table in tables:
            for ip in [ip for ip, (_m, ifn) in table.items() if only in (None, ifn)]:
                del table[ip]
        return ""
    if sub not in ("show", "list", "ls", "s"):
        return f'Command "{sub}" is unknown, try "ip neigh help".\n'
    return "".join(f"{ip} dev {ifn} lladdr {mac} REACHABLE\n" for t in tables for ip, (mac, ifn) in t.items()
                   if only in (None, ifn))


def _set_gw(s: CliSession, gw: str, replace: bool = False) -> str:
    dev = s.device
    try:
        g = IPv4Address(gw)
    except ValueError:
        return f'Error: inet address is expected rather than "{gw}".\n'
    if not any(g in ip.network for i in dev.interfaces.values() for ip in i.ips):
        return "Error: Nexthop has invalid gateway.\n"
    if dev.default_gateway is not None and not replace and dev.default_gateway != g:
        return "RTNETLINK answers: File exists\n"
    dev.default_gateway = g
    return ""


@cmd("ifconfig")
def c_ifconfig(s, a, inp):
    ifs = {i.name: i for i in _ifaces(s)}
    if len(a) >= 2 and a[0] in ifs:
        if (not s.hs.root):
            return "SIOCSIFADDR: Operation not permitted\n"
        i = ifs[a[0]]
        words = a[1:]
        if words[0] in ("up", "down"):
            i.enabled = words[0] == "up"
            return ""
        try:
            mask = words[words.index("netmask") + 1] if "netmask" in words else "255.255.255.0"
            i.ips = [IPv4Interface(f"{words[0]}/{mask}")]
        except (ValueError, IndexError):
            return "ifconfig: bad address\n"
        if words[-1] in ("up", "down"):
            i.enabled = words[-1] == "up"
        return ""
    if a and a[0] not in ("-a", "-s") and a[0] not in ifs and a[0] != "lo":
        return f"{a[0]}: error fetching interface information: Device not found\n"
    out = []
    for i in _ifaces(s):
        if a and a[0] in ifs and a[0] != i.name:
            continue
        flags, state = _flags(i)
        code = 4163 if "LOWER_UP" in flags else 4099 if i.enabled else 4098
        run = ",RUNNING" if code == 4163 else ""
        c = i.counters
        out.append(f"{i.name}: flags={code}<{'UP,' if i.enabled else ''}BROADCAST{run},MULTICAST>  mtu {_mtu(i)}\n")
        for ip in i.ips:
            brd = f"  broadcast {ip.network.broadcast_address}" if ip.network.prefixlen < 31 else ""
            out.append(f"        inet {ip.ip}  netmask {ip.netmask}{brd}\n")
        for ip6 in i.all_ips6():
            out.append(f"        inet6 {ip6.ip}  prefixlen {ip6.network.prefixlen}  scopeid {'0x20<link>' if ip6.ip.is_link_local else '0x0<global>'}\n")
        out.append(f"        ether {i.mac}  txqueuelen 1000  (Ethernet)\n"
                   f"        RX packets {c.rx_frames}  bytes {c.rx_bytes} ({_human(c.rx_bytes)})\n"
                   f"        RX errors 0  dropped 0  overruns 0  frame 0\n"
                   f"        TX packets {c.tx_frames}  bytes {c.tx_bytes} ({_human(c.tx_bytes)})\n"
                   f"        TX errors 0  dropped {c.drops_down}  overruns 0  carrier 0  collisions 0\n\n")
    if not a or a[0] in ("-a", "lo"):
        out.append("lo: flags=73<UP,LOOPBACK,RUNNING>  mtu 65536\n        inet 127.0.0.1  netmask 255.0.0.0\n"
                   "        inet6 ::1  prefixlen 128  scopeid 0x10<host>\n        loop  txqueuelen 1000  (Local Loopback)\n"
                   "        RX packets 0  bytes 0 (0.0 B)\n        RX errors 0  dropped 0  overruns 0  frame 0\n"
                   "        TX packets 0  bytes 0 (0.0 B)\n        TX errors 0  dropped 0 overruns 0  carrier 0  collisions 0\n\n")
    return "".join(out)


def _human(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return ""


@cmd("hostname")
def c_hostname(s, a, inp):
    if a[:1] == ["-I"]:
        return " ".join(str(ip.ip) for i in _ifaces(s) for ip in i.ips) + " \n"
    if a[:1] == ["-i"]:
        return "127.0.1.1\n"
    if a and not a[0].startswith("-"):
        return "hostname: you must be root to change the host name\n" if not s.hs.root else "hostname: the host name follows the node name; rename the node in the Inspector\n"
    return s.device.name + "\n"


@cmd("route")
def c_route(s, a, inp):
    dev = s.device
    out = ["Kernel IP routing table\nDestination     Gateway         Genmask         Flags Metric Ref    Use Iface\n"]
    gw = dev.default_gateway
    nic = next((i for i in _ifaces(s) for ip in i.ips if gw is not None and gw in ip.network), None)
    if gw is not None and nic is not None:
        out.append(f"{'0.0.0.0':<15} {str(gw):<15} {'0.0.0.0':<15} {'UG':<5} {0:<6} {0:<6} {0:>3} {nic.name}\n")
    for i in _ifaces(s):
        for ip in i.ips:
            out.append(f"{str(ip.network.network_address):<15} {'0.0.0.0':<15} {str(ip.netmask):<15} {'U':<5} {0:<6} {0:<6} {0:>3} {i.name}\n")
    return "".join(out)


@cmd("arp")
def c_arp(s, a, inp):
    table = s.device.arp_table
    if "-d" in a:
        who = a[a.index("-d") + 1] if a.index("-d") + 1 < len(a) else None
        if who is None:
            return "arp: need host name\n"
        if not s.hs.root:
            return "SIOCDARP(dontpub): Operation not permitted\n"
        try:
            key = IPv4Address(who)
        except ValueError:
            return f"{who}: Unknown host\n"
        return "" if table.pop(key, None) else "No ARP entry for " + who + "\n"
    if "-a" in a:  # BSD style
        return "".join(f"? ({ip}) at {mac} [ether] on {ifn}\n" for ip, (mac, ifn) in table.items())
    rows = [f"{str(ip):<24}{'ether':<9}{mac:<20}{'C':<6}{'':<7}{ifn}\n" for ip, (mac, ifn) in s.device.arp_table.items()]
    return f"{'Address':<24}{'HWtype':<9}{'HWaddress':<20}{'Flags':<6}{'Mask':<7}Iface\n" + "".join(rows) if rows else ""


def _ms(t: float) -> str:
    return f"{t:.0f}" if t >= 100 else f"{t:.1f}" if t >= 10 else f"{t:.2f}" if t >= 1 else f"{t:.3f}"


def _resolve(s: CliSession, who: str, cmdname: str, v6: bool = False):
    """``who`` as an address: IPv4 or a name from /etc/hosts or DNS; an IPv6 literal too when ``v6``.

    shortcut: names resolve to IPv4 only (no AAAA lookup), upgrade when the hosts file and DNS carry IPv6."""
    try:
        ip = ip_address(who)
        if isinstance(ip, IPv4Address) or v6:
            return ip, ""
        return None, f"{cmdname}: connect: Network is unreachable\n"
    except ValueError:
        pass
    ip = hostsh.resolve_name(s, who, HOSTS)
    if ip is not None:
        return ip, ""
    dev = s.device
    no_dns = dev.dns_server is None and dev.dns_server6 is None
    return None, f"{cmdname}: {who}: {'Temporary failure in name resolution' if no_dns else 'Name or service not known'}\n"


@cmd("ping")
def c_ping(s, a, inp):
    count, src, dest, i, size, df, ttl = 4, None, None, 0, 56, True, 64  # Linux sets DF by default (-M want, PMTU discovery)
    family = 0
    while i < len(a):
        o = a[i]
        if o in ("-4", "-6"):
            family = int(o[1])
        if o in ("-c", "-I", "-i", "-W", "-s", "-t", "-w", "-M") and i + 1 < len(a):
            val = a[i + 1]
            if o == "-t":  # IP time to live / IPv6 hop limit
                if not val.isdigit() or not 1 <= int(val) <= 255:
                    return f"ping: invalid argument: '{val}': out of range: 1 <= value <= 255\n"
                ttl = int(val)
            elif o == "-s":  # payload bytes (RC23 N-29)
                if not val.isdigit() or int(val) > 65507:
                    return f"ping: invalid argument: '{val}'\n"
                size = int(val)
            elif o == "-M":  # path-MTU discovery: do = DF set; dont/want = may fragment
                if val not in ("do", "dont", "want", "probe"):
                    return f"ping: wrong value for -M: do, dont, want are valid ones.\n"
                df = val != "dont"
            elif o == "-c":
                if not val.isdigit() or int(val) < 1:
                    return f"ping: invalid argument: '{val}'\n"
                count = min(int(val), 100)
            elif o == "-I":
                nic = s.device.interfaces.get(val)
                try:
                    src = nic.ips[0].ip if nic is not None and nic.ips else IPv4Address(val)
                except ValueError:
                    return f"ping: Warning: source address might be selected on device other than: {val}\n"
            i += 2
            continue
        if o.startswith("-"):
            i += 1
            continue
        if dest is not None and o.isdigit():     # generic-console spelling `ping HOST COUNT` older projects use
            count = min(max(int(o), 1), 100)
        else:
            dest = o
        i += 1
    if dest is None:
        return "ping: usage error: Destination address required\n"
    ip, err = _resolve(s, dest, "ping", v6=True)
    if ip is None:
        return err
    if family and ip.version != family:
        return f"ping: {dest}: Address family for hostname not supported\n"
    if ip.version == 6:
        return _ping6(s, ip, count, size, ttl)
    label = f"{dest} ({ip})" if dest != str(ip) else f"{ip} ({ip})"
    head = f"PING {label} {size}({size + 28}) bytes of data.\n"
    eg = s.device.egress_for(ip)
    att = eg[0].attachment if eg else None
    if df and "do" in a and att is not None and size + 28 > att.mtu:  # -M do: the kernel refuses before the wire (EMSGSIZE)
        return (head + f"ping: local error: message too long, mtu={att.mtu}\n" * count
                + f"\n--- {dest} ping statistics ---\n{count} packets transmitted, 0 received, +{count} errors, 100% packet loss, "
                f"time {(count - 1) * 1000}ms\n")
    rep = hostsh.probe_ping(s, ip, count, src, size=size, df=df, ttl=ttl)
    if rep is None:
        return "ping: connect: Network is unreachable\n"
    out = [head]
    for n, (rtt, ttl) in enumerate(zip(rep["rtts_ms"], rep["reply_ttls"]), 1):
        who = f"{dest} ({ip})" if dest != str(ip) else str(ip)
        out.append(f"{size + 8} bytes from {who}: icmp_seq={n} ttl={ttl} time={_ms(rtt)} ms\n")
    for n, e in enumerate(rep["errors"], rep["received"] + 1):
        frm = e.rsplit(" from ", 1)[-1]
        what = ("Time to live exceeded" if e.startswith("time-exceeded") else "Frag needed and DF set" if "code=4" in e
                else "Destination Net Unreachable" if "code=0" in e else "Destination Host Unreachable")
        out.append(f"From {frm} icmp_seq={n} {what}\n")
    sent, got, errs = rep["sent"], rep["received"], len(rep["errors"])
    loss = 100 - round(100 * got / sent) if sent else 0
    elapsed = int((count - 1) * 1000 + (rep["max_ms"] or 0))
    out.append(f"\n--- {dest} ping statistics ---\n{sent} packets transmitted, {got} received, "
               + (f"+{errs} errors, " if errs else "") + f"{loss}% packet loss, time {elapsed}ms\n")
    if got:
        r = rep["rtts_ms"]
        avg = sum(r) / len(r)
        mdev = (sum((x - avg) ** 2 for x in r) / len(r)) ** 0.5
        out.append(f"rtt min/avg/max/mdev = {min(r):.3f}/{avg:.3f}/{max(r):.3f}/{mdev:.3f} ms\n")
    return "".join(out)


def _ping6(s: CliSession, ip, count: int, size: int, hlim: int) -> str:
    """iputils ping to an IPv6 address."""
    rep = hostsh.probe_ping(s, ip, count, size=size, ttl=hlim)
    if rep is None:
        return "ping: connect: Network is unreachable\n"
    out = [f"PING {ip}({ip}) {size} data bytes\n"]
    for n, (rtt, hl) in enumerate(zip(rep["rtts_ms"], rep["reply_ttls"]), 1):
        out.append(f"{size + 8} bytes from {ip}: icmp_seq={n} ttl={hl} time={_ms(rtt)} ms\n")
    for n, e in enumerate(rep["errors"], rep["received"] + 1):
        what = "Time exceeded: Hop limit" if e.startswith("time-exceeded") else "Destination unreachable: Address unreachable"
        out.append(f"From {e.rsplit(' from ', 1)[-1]} icmp_seq={n} {what}\n")
    sent, got, errs = rep["sent"], rep["received"], len(rep["errors"])
    out.append(f"\n--- {ip} ping statistics ---\n{sent} packets transmitted, {got} received, "
               + (f"+{errs} errors, " if errs else "") + f"{100 - round(100 * got / sent) if sent else 0}% packet loss, "
               f"time {int((count - 1) * 1000 + (rep['max_ms'] or 0))}ms\n")
    if got:
        r = rep["rtts_ms"]
        avg = sum(r) / len(r)
        out.append(f"rtt min/avg/max/mdev = {min(r):.3f}/{avg:.3f}/{max(r):.3f}/"
                   f"{(sum((x - avg) ** 2 for x in r) / len(r)) ** 0.5:.3f} ms\n")
    return "".join(out)


@cmd("ping6")
def c_ping6(s, a, inp):
    return c_ping(s, ["-6", *a], inp)


@cmd("traceroute6")
def c_traceroute6(s, a, inp):
    return c_traceroute(s, ["-6", *a], inp)


@cmd("traceroute")
def c_traceroute(s, a, inp):
    maxh = int(a[a.index("-m") + 1]) if "-m" in a[:-1] and a[a.index("-m") + 1].isdigit() else 30
    dest = next((x for x in a if not x.startswith("-") and not x.isdigit()), None)
    if dest is None:
        return "Usage:\n  traceroute [ -46dFITnreAUDV ] [ -f first_ttl ] [ -g gate,... ] [ -i device ] [ -m max_ttl ] host [ packetlen ]\n"
    ip, err = _resolve(s, dest, "traceroute", v6=True)
    if ip is None:
        return err.replace("traceroute: ", "")
    if ("-6" in a and ip.version != 6) or ("-4" in a and ip.version != 4):
        return f"{dest}: Address family for hostname not supported\nCannot handle \"host\" cmdline arg `{dest}' on position 1 (argc 2)\n"
    if not hostsh.routable(s, ip):
        return "connect: Network is unreachable\n"
    hops, reached = hostsh.probe_trace(s, ip, maxh)
    out = [f"traceroute to {dest} ({ip}), {maxh} hops max, {80 if ip.version == 6 else 60} byte packets\n"]
    last = max(hops) if hops else 0
    for h in range(1, (last if reached else maxh) + 1):
        parts, prev = [], None
        for probe in hops.get(h, [None] * 3):
            if probe is None:
                parts.append("*")
                continue
            addr, rtt = probe
            parts.append((f"{addr} ({addr})  " if addr != prev else "") + f"{rtt:.3f} ms")
            prev = addr
        out.append(f"{h:>2}  " + " ".join(parts).replace("  ", "  ") + "\n")
    return "".join(out)


@cmd("tracepath")
def c_tracepath(s, a, inp):
    if not a:
        return "Usage\n  tracepath [options] <destination>\n"
    ip, err = _resolve(s, a[-1], "tracepath")
    if ip is None:
        return err
    if s.device.egress_for(ip) is None:
        return "tracepath: connect: Network is unreachable\n"
    hops, reached = hostsh.probe_trace(s, ip, 30, probes=1)
    out = [f" 1?: [LOCALHOST]                      pmtu {_mtu(next(iter(_ifaces(s))))}\n"]
    last = max(hops) if hops else 0
    for h in range(1, (last if reached else 8) + 1):
        p = (hops.get(h) or [None])[0]
        out.append(f"{h:>2}:  {p[0]:<45}{p[1]:.3f}ms \n" if p else f"{h:>2}:  no reply\n")
    out.append(f"     Resume: pmtu {_mtu(next(iter(_ifaces(s))))} hops {last} back {last}\n" if reached else "     Too many hops: pmtu 1500\n     Resume: pmtu 1500\n")
    return "".join(out)


@cmd("nslookup")
def c_nslookup(s, a, inp):
    if not a:
        return "> "
    dev = s.device
    dns = dev.dns_server or dev.dns_server6
    if dns is None:
        return ";; connection timed out; no servers could be reached\n\n"
    name = a[0]
    ans, _ms_ = hostsh.dns_lookup(s, name)
    head = f"Server:\t\t{dns}\nAddress:\t{dns}#53\n\n"
    if ans is None:
        return head + f"** server can't find {name}: NXDOMAIN\n\n"
    return head + f"Non-authoritative answer:\nName:\t{name}\nAddress: {ans}\n\n"


@cmd("dig")
def c_dig(s, a, inp):
    dev = s.device
    names = [x for x in a if not x.startswith(("@", "+", "-"))]
    if not names:
        return "\n; <<>> DiG 9.18.18-0ubuntu0.22.04.1-Ubuntu <<>>\n;; global options: +cmd\n;; Got answer:\n;; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n"
    name = names[0]
    qtype = names[1].upper() if len(names) > 1 else "A"
    server = next((x[1:] for x in a if x.startswith("@")), None) or dev.dns_server or dev.dns_server6
    if server is None:
        return f"\n; <<>> DiG 9.18.18-0ubuntu0.22.04.1-Ubuntu <<>> {name}\n;; global options: +cmd\n;; connection timed out; no servers could be reached\n"
    ans, ms = hostsh.dns_lookup(s, name, qtype if qtype in ("A", "AAAA") else "A")
    status = "NOERROR" if ans is not None else "NXDOMAIN"
    ident = (zlib_crc(name) % 60000) + 1000
    out = (f"\n; <<>> DiG 9.18.18-0ubuntu0.22.04.1-Ubuntu <<>> {name}\n;; global options: +cmd\n;; Got answer:\n"
           f";; ->>HEADER<<- opcode: QUERY, status: {status}, id: {ident}\n"
           f";; flags: qr rd ra; QUERY: 1, ANSWER: {1 if ans is not None else 0}, AUTHORITY: 0, ADDITIONAL: 1\n\n"
           f";; QUESTION SECTION:\n;{name}.\t\t\tIN\t{qtype}\n\n")
    if ans is not None:
        out += f";; ANSWER SECTION:\n{name}.\t\t300\tIN\t{qtype}\t{ans}\n\n"
    out += f";; Query time: {ms} msec\n;; SERVER: {server}#53({server}) (UDP)\n;; WHEN: {clock(s):%a %b %d %H:%M:%S UTC %Y}\n;; MSG SIZE  rcvd: {len(name) + 44}\n\n"
    return out


def zlib_crc(text: str) -> int:
    import zlib
    return zlib.crc32(text.encode())


@cmd("dhclient")
def c_dhclient(s, a, inp):
    dev = s.device
    if not s.hs.root:
        return "dhclient: Can't create /var/lib/dhcp/dhclient.leases: Permission denied\n"
    names = [x for x in a if not x.startswith("-")]
    nic = dev.interfaces.get(names[0]) if names else next(iter(dev.interfaces.values()), None)
    if nic is None:
        return f"Cannot find device \"{names[0]}\"\n" if names else "No broadcast interfaces found - exiting.\n"
    if "-r" in a:
        nic.ips = []
        return f"Killed old client process\n"
    s.net.start()
    dev.dhcp_discover(s.net, nic.name)
    s.net.run_for(5.0)
    if nic.ips:
        return ""
    return (f"Listening on LPF/{nic.name}/{nic.mac}\nSending on   LPF/{nic.name}/{nic.mac}\nSending on   Socket/fallback\n"
            f"DHCPDISCOVER on {nic.name} to 255.255.255.255 port 67 interval 3 (xid=0x{dev._dhcp_xid:x})\n"
            "No DHCPOFFERS received.\nNo working leases in persistent database - sleeping.\n")


@cmd("ss", "netstat")
def c_ss(s, a, inp):
    flags = "".join(x.lstrip("-") for x in a if x.startswith("-"))
    dev = s.device
    rows = []
    if "l" in flags or "a" in flags:
        for port in sorted(dev.tcp_listen_ports):
            rows.append(f"{'tcp':<6}{'LISTEN':<8}{0:<7}{128:<7}{'0.0.0.0:' + str(port):<24}{'0.0.0.0:*':<22}\n")
    if "l" not in flags or "a" in flags:
        for c in dev.tcp_conns.values():
            if c.state == "ESTABLISHED":
                rows.append(f"{'tcp':<6}{'ESTAB':<8}{0:<7}{0:<7}{f'{c.local_ip}:{c.local_port}':<24}{f'{c.remote_ip}:{c.remote_port}':<22}\n")
    return f"{'Netid':<6}{'State':<8}{'Recv-Q':<7}{'Send-Q':<7}{'Local Address:Port':<24}{'Peer Address:Port':<22}Process\n" + "".join(rows)


# =============================== filesystem =======================================
def _path(s: CliSession, path: str) -> str:
    hs = s.hs
    if path == "~" or path.startswith("~/"):
        path = hs.home + path[1:]
    return hs.fs.norm(hs.cwd, path)


@cmd("pwd")
def c_pwd(s, a, inp):
    return s.hs.cwd + "\n"


@cmd("cd")
def c_cd(s, a, inp):
    hs = s.hs
    p = _path(s, a[0] if a else "~")
    e = hs.fs.get(p)
    if e is None:
        return f"bash: cd: {a[0]}: No such file or directory\n"
    if e[1] is not None:
        return f"bash: cd: {a[0]}: Not a directory\n"
    hs.cwd = p
    return ""


def _columns(names: list[str], width: int = 80) -> str:
    if not names:
        return ""
    for cols in range(len(names), 0, -1):
        rows = -(-len(names) // cols)
        grid = [names[c * rows:(c + 1) * rows] for c in range(cols)]
        widths = [max(len(n) for n in col) for col in grid if col]
        if sum(widths) + 2 * (len(widths) - 1) <= width or cols == 1:
            break
    lines = []
    for r in range(rows):
        cells = [col[r] for col in grid if r < len(col)]
        lines.append("  ".join(c.ljust(w) for c, w in zip(cells[:-1], widths)) + ("  " if len(cells) > 1 else "") + cells[-1])
    return "\n".join(ln.rstrip() for ln in lines) + "\n"


@cmd("ls", "ll", "dir")
def c_ls(s, a, inp):
    hs = s.hs
    flags = "".join(x[1:] for x in a if x.startswith("-") and not x.startswith("--"))
    paths = [x for x in a if not x.startswith("-")] or ["."]
    out = []
    for raw in paths:
        p = _path(s, raw)
        e = hs.fs.get(p)
        if e is None:
            out.append(f"ls: cannot access '{raw}': No such file or directory\n")
            continue
        if len(paths) > 1:
            out.append(f"{raw}:\n")
        ents = hs.fs.children(p) if e[1] is None else [(e[0].rsplit("/", 1)[-1], False, len(e[1]), e[2])]
        if "a" not in flags:
            ents = [x for x in ents if not x[0].startswith(".")] if e[1] is None else ents
        elif e[1] is None:
            ents = [(".", True, 0, e[2]), ("..", True, 0, hs.fs.get(hs.fs.parent(p))[2]), *ents]
        if "l" in flags:
            lines = [f"{'d' if d else '-'}{'rwxr-xr-x' if d else 'rw-r--r--'} {2 if d else 1} {'root' if p.startswith(('/etc', '/root', '/var', '/usr')) else 'user'} "
                     f"{'root' if p.startswith(('/etc', '/root', '/var', '/usr')) else 'user'} {4096 if d else n:>5} {t:%b %e %H:%M} {name}\n" for name, d, n, t in ents]
            out.append(f"total {sum(4 if d else 4 for _, d, _, _ in ents)}\n" + "".join(lines))
        else:
            names = [x[0] for x in ents]
            out.append(_columns(names))
        if len(paths) > 1:
            out.append("\n")
    return "".join(out)


@cmd("cat")
def c_cat(s, a, inp):
    files = [x for x in a if not x.startswith("-")]
    if not files:
        return inp or ""
    out = []
    for f in files:
        p = _path(s, f)
        e = s.hs.fs.get(p)
        if e is None:
            out.append(f"cat: {f}: No such file or directory\n")
        elif e[1] is None:
            out.append(f"cat: {f}: Is a directory\n")
        else:
            out.append(s.hs.fs.read(p))
    return "".join(out)


_ENV = {"HOME": lambda s: s.hs.home, "USER": lambda s: "root" if s.hs.root else "user", "PWD": lambda s: s.hs.cwd,
        "HOSTNAME": lambda s: s.device.name, "SHELL": lambda s: "/bin/bash", "?": lambda s: "0"}


@cmd("echo")
def c_echo(s, a, inp):
    nl = True
    if a[:1] == ["-n"]:
        nl, a = False, a[1:]
    text = re.sub(r"\$(\{?)(\w+|\?)\}?", lambda m: _ENV[m.group(2)](s) if m.group(2) in _ENV else "", " ".join(a))
    return text + ("\n" if nl else "")


@cmd("touch")
def c_touch(s, a, inp):
    out = ""
    for f in a:
        p = _path(s, f)
        if s.hs.fs.get(p) is None:
            err = s.hs.fs.put(p, "", clock(s))
            if err:
                out += f"touch: cannot touch '{f}': No such file or directory\n"
    return out


@cmd("mkdir")
def c_mkdir(s, a, inp):
    out = ""
    parents = "-p" in a
    for f in [x for x in a if not x.startswith("-")]:
        p = _path(s, f)
        if parents:
            s.hs.fs.mkdirs(p)
            continue
        err = s.hs.fs.mkdir(p, clock(s))
        if err:
            out += f"mkdir: cannot create directory '{f}': {'File exists' if err == 'exists' else 'No such file or directory'}\n"
    return out


@cmd("rmdir")
def c_rmdir(s, a, inp):
    out = ""
    for f in a:
        p = _path(s, f)
        if not s.hs.fs.isdir(p):
            out += f"rmdir: failed to remove '{f}': No such file or directory\n"
        elif s.hs.fs.children(p):
            out += f"rmdir: failed to remove '{f}': Directory not empty\n"
        else:
            s.hs.fs.remove(p)
    return out


@cmd("rm")
def c_rm(s, a, inp):
    flags = "".join(x[1:] for x in a if x.startswith("-"))
    out = ""
    for f in [x for x in a if not x.startswith("-")]:
        p = _path(s, f)
        e = s.hs.fs.get(p)
        if e is None:
            out += "" if "f" in flags else f"rm: cannot remove '{f}': No such file or directory\n"
        elif e[1] is None and not ("r" in flags or "R" in flags):
            out += f"rm: cannot remove '{f}': Is a directory\n"
        elif p.startswith(("/etc", "/usr", "/bin", "/var")) and not s.hs.root:
            out += f"rm: cannot remove '{f}': Permission denied\n"
        else:
            s.hs.fs.remove(p)
    return out


def _copy(s: CliSession, a: list[str], move: bool) -> str:
    name = "mv" if move else "cp"
    flags = [x for x in a if x.startswith("-")]
    args = [x for x in a if not x.startswith("-")]
    if len(args) < 2:
        return f"{name}: missing destination file operand after '{args[0]}'\n" if args else f"{name}: missing file operand\n"
    fs = s.hs.fs
    dst = _path(s, args[-1])
    out = ""
    for f in args[:-1]:
        src = _path(s, f)
        e = fs.get(src)
        if e is None:
            out += f"{name}: cannot stat '{f}': No such file or directory\n"
            continue
        target = dst + fs.sep + src.rsplit(fs.sep, 1)[-1] if fs.isdir(dst) else dst
        if e[1] is None:
            if not move and not any("r" in x or "R" in x for x in flags):
                out += f"cp: -r not specified; omitting directory '{f}'\n"
                continue
            prefix = src.rstrip("/") + "/"
            for real, content, t in [v for k, v in list(fs.n.items()) if k == fs.key(src) or k.startswith(fs.key(prefix))]:
                new = target + real[len(src):]
                if content is None:
                    fs.n[fs.key(new)] = [new, None, clock(s)]
                else:
                    fs.n[fs.key(new)] = [new, content, clock(s)]
        else:
            err = fs.put(target, fs.read(src) or "", clock(s))
            if err:
                out += f"{name}: cannot create regular file '{args[-1]}': No such file or directory\n"
                continue
        if move:
            fs.remove(src)
    return out


@cmd("cp")
def c_cp(s, a, inp):
    return _copy(s, a, False)


@cmd("mv")
def c_mv(s, a, inp):
    return _copy(s, a, True)


def _stdin_or_files(s: CliSession, files: list[str], inp: str | None, cmdname: str) -> tuple[str, str]:
    if not files:
        return inp or "", ""
    text, err = "", ""
    for f in files:
        e = s.hs.fs.get(_path(s, f))
        if e is None:
            err += f"{cmdname}: {f}: No such file or directory\n"
        elif e[1] is None:
            err += f"{cmdname}: {f}: Is a directory\n"
        else:
            text += s.hs.fs.read(_path(s, f))
    return text, err


@cmd("grep")
def c_grep(s, a, inp):
    flags = "".join(x[1:] for x in a if x.startswith("-") and len(x) > 1)
    args = [x for x in a if not x.startswith("-") or len(x) == 1]
    if not args:
        return "Usage: grep [OPTION]... PATTERNS [FILE]...\nTry 'grep --help' for more information.\n"
    pat, files = args[0], args[1:]
    text, err = _stdin_or_files(s, files, inp, "grep")
    try:
        rx = re.compile(pat, re.I if "i" in flags else 0)
    except re.error:
        return f"grep: Invalid regular expression\n"
    hits = [(n, ln) for n, ln in enumerate(text.splitlines(), 1) if bool(rx.search(ln)) != ("v" in flags)]
    if "c" in flags:
        return f"{len(hits)}\n" + err
    pre = f"{files[0]}:" if len(files) > 1 else ""
    return "".join(f"{pre}{str(n) + ':' if 'n' in flags else ''}{ln}\n" for n, ln in hits) + err


def _count(a: list[str]) -> tuple[int, list[str]]:
    n, rest, i = 10, [], 0
    while i < len(a):
        if a[i] == "-n" and i + 1 < len(a) and a[i + 1].lstrip("+").isdigit():
            n, i = int(a[i + 1].lstrip("+")), i + 2
            continue
        if m := re.fullmatch(r"-n?(\d+)", a[i]):
            n = int(m.group(1))
        elif not a[i].startswith("-"):
            rest.append(a[i])
        i += 1
    return n, rest


@cmd("head")
def c_head(s, a, inp):
    n, files = _count(a)
    text, err = _stdin_or_files(s, files, inp, "head")
    return "".join(ln + "\n" for ln in text.splitlines()[:n]) + err


@cmd("tail")
def c_tail(s, a, inp):
    n, files = _count(a)
    text, err = _stdin_or_files(s, files, inp, "tail")
    return "".join(ln + "\n" for ln in (text.splitlines()[-n:] if n else [])) + err


@cmd("wc")
def c_wc(s, a, inp):
    files = [x for x in a if not x.startswith("-")]
    text, err = _stdin_or_files(s, files, inp, "wc")
    nums = {"l": text.count("\n"), "w": len(text.split()), "c": len(text.encode())}
    want = [k for k in "lwc" if any(k in x for x in a if x.startswith("-"))] or list("lwc")
    return " ".join(str(nums[k]) for k in want) + (f" {files[0]}" if files else "") + "\n" + err


@cmd("sort")
def c_sort(s, a, inp):
    text, err = _stdin_or_files(s, [x for x in a if not x.startswith("-")], inp, "sort")
    lines = sorted(text.splitlines(), reverse="-r" in a)
    return "".join(ln + "\n" for ln in lines) + err


@cmd("which")
def c_which(s, a, inp):
    return "".join(f"/usr/bin/{x}\n" for x in a if x in CMDS and x not in ("cd", "exit", "history", "help"))


# =============================== system ===========================================
@cmd("whoami")
def c_whoami(s, a, inp):
    return ("root" if s.hs.root else "user") + "\n"


@cmd("id")
def c_id(s, a, inp):
    return "uid=0(root) gid=0(root) groups=0(root)\n" if s.hs.root else "uid=1000(user) gid=1000(user) groups=1000(user),27(sudo)\n"


@cmd("uname")
def c_uname(s, a, inp):
    flags = "".join(x.lstrip("-") for x in a)
    kernel = "5.15.0-91-generic"
    if "a" in flags:
        return f"Linux {s.device.name} {kernel} #101-Ubuntu SMP Tue Nov 14 13:30:08 UTC 2023 x86_64 x86_64 x86_64 GNU/Linux\n"
    parts = []
    if not flags or "s" in flags:
        parts.append("Linux")
    if "n" in flags:
        parts.append(s.device.name)
    if "r" in flags:
        parts.append(kernel)
    if "m" in flags:
        parts.append("x86_64")
    return " ".join(parts) + "\n"


@cmd("date")
def c_date(s, a, inp):
    return f"{clock(s):%a %b} {clock(s).day:>2} {clock(s):%H:%M:%S} UTC {clock(s):%Y}\n"


def _up_words(sec: int) -> str:
    m = sec // 60
    return f"{m} min" if m < 60 else f"{m // 60}:{m % 60:02d}"


@cmd("uptime")
def c_uptime(s, a, inp):
    sec = uptime_s(s)
    if "-p" in a:
        m = sec // 60
        return f"up {m} minute{'s' if m != 1 else ''}\n"
    if "-s" in a:
        return f"{hostsh.BOOT:%Y-%m-%d %H:%M:%S}\n"
    return f" {clock(s):%H:%M:%S} up {_up_words(sec)},  1 user,  load average: 0.00, 0.01, 0.00\n"


def _mem(s: CliSession) -> tuple[int, int]:
    total = 2035000
    return total, 280000 + 24000 * len(s.hs.active) + 8 * s.net.kernel.dispatched % 1000


@cmd("free")
def c_free(s, a, inp):
    total, used = _mem(s)
    cache = 310000
    free = total - used - cache
    div, unit = (1024, "m") if "-m" in a else (1, "k")
    if "-h" in a:
        h = lambda kb: f"{kb / 1024 / 1024:.1f}Gi" if kb > 1048576 else f"{kb // 1024}Mi"
        return (f"{'':<14}{'total':>12}{'used':>12}{'free':>12}{'shared':>12}{'buff/cache':>12}{'available':>12}\n"
                f"{'Mem:':<14}{h(total):>12}{h(used):>12}{h(free):>12}{h(1200):>12}{h(cache):>12}{h(free + cache):>12}\n"
                f"{'Swap:':<14}{'0B':>12}{'0B':>12}{'0B':>12}\n")
    d = lambda kb: kb // div
    return (f"{'':<14}{'total':>12}{'used':>12}{'free':>12}{'shared':>12}{'buff/cache':>12}{'available':>12}\n"
            f"{'Mem:':<14}{d(total):>12}{d(used):>12}{d(free):>12}{d(1200):>12}{d(cache):>12}{d(free + cache):>12}\n"
            f"{'Swap:':<14}{0:>12}{0:>12}{0:>12}\n")


@cmd("df")
def c_df(s, a, inp):
    used = 4_820_000 + sum(len(v[1] or "") for v in s.hs.fs.n.values()) // 1024
    size = 25_000_000
    if "-h" in a:
        return (f"{'Filesystem':<15}{'Size':>6}{'Used':>6}{'Avail':>6}{'Use%':>5} Mounted on\n"
                f"{'/dev/sda1':<15}{'24G':>6}{used / 1048576:>5.1f}G{(size - used) / 1048576:>5.1f}G{100 * used // size:>4}% /\n"
                f"{'tmpfs':<15}{'994M':>6}{'0':>6}{'994M':>6}{'0':>4}% /dev/shm\n")
    return (f"{'Filesystem':<15}{'1K-blocks':>10}{'Used':>10}{'Available':>10}{'Use%':>5} Mounted on\n"
            f"{'/dev/sda1':<15}{size:>10}{used:>10}{size - used:>10}{100 * used // size:>4}% /\n"
            f"{'tmpfs':<15}{1017000:>10}{0:>10}{1017000:>10}{0:>4}% /dev/shm\n")


def _procs(s: CliSession) -> list[tuple[int, str, str, int, str]]:
    hs = s.hs
    rows = [(1, "root", "/sbin/init", 166000, "?"), (2, "root", "[kthreadd]", 0, "?")]
    for n, u in enumerate(sorted(hs.active), 1):
        rows.append((hs.pid_base + 12 * n, "root" if u not in ("postgresql", "mariadb") else u, f"/usr/sbin/{UNIT_PROC.get(u, u)}", 45000 + n * 1000, "?"))
    me = hs.pid_base + 600
    return rows + [(me, "root" if hs.root else "user", "-bash", 11000, "pts/0"), (me + 7, "root" if hs.root else "user", "ps", 12000, "pts/0")]


@cmd("ps")
def c_ps(s, a, inp):
    rows = _procs(s)
    if any(x in ("aux", "-ef", "ef", "-aux", "-e", "-A") for x in a):
        out = f"{'USER':<10}{'PID':>7} {'%CPU':>4} {'%MEM':>4} {'VSZ':>7} {'RSS':>6} TTY      STAT START   TIME COMMAND\n"
        return out + "".join(f"{u:<10}{pid:>7}  0.0  0.1 {vsz:>7} {vsz // 8:>6} {tty:<8} Ss   {clock(s):%H:%M}   0:00 {c}\n" for pid, u, c, vsz, tty in rows)
    me = [r for r in rows if r[4] == "pts/0"]
    return f"{'PID':>7} {'TTY':<8}     TIME CMD\n" + "".join(f"{pid:>7} {tty:<8} 00:00:00 {c.lstrip('-')}\n" for pid, _u, c, _v, tty in me)


@cmd("top")
def c_top(s, a, inp):
    rows = _procs(s)
    total, used = _mem(s)
    out = (f"top - {clock(s):%H:%M:%S} up {_up_words(uptime_s(s))},  1 user,  load average: 0.00, 0.01, 0.00\n"
           f"Tasks: {len(rows):>3} total,   1 running, {len(rows) - 1:>3} sleeping,   0 stopped,   0 zombie\n"
           "%Cpu(s):  0.0 us,  0.0 sy,  0.0 ni,100.0 id,  0.0 wa,  0.0 hi,  0.0 si,  0.0 st\n"
           f"MiB Mem : {total / 1024:8.1f} total, {(total - used - 310000) / 1024:8.1f} free, {used / 1024:8.1f} used, {310000 / 1024:8.1f} buff/cache\n"
           f"MiB Swap:      0.0 total,      0.0 free,      0.0 used. {(total - used) / 1024:8.1f} avail Mem\n\n"
           f"{'PID':>7} {'USER':<9} {'PR':>3} {'NI':>3} {'VIRT':>7} {'RES':>6} {'SHR':>6} S  %CPU  %MEM     TIME+ COMMAND\n")
    return out + "".join(f"{pid:>7} {u:<9} {20:>3} {0:>3} {vsz:>7} {vsz // 8:>6} {vsz // 16:>6} S   0.0   0.1   0:00.01 {c.rsplit('/', 1)[-1].lstrip('-')}\n" for pid, u, c, vsz, _t in rows)


def _unit(name: str) -> str:
    return name[:-8] if name.endswith(".service") else name


def _svc_port(unit: str) -> int | None:
    return next((p[4] for p in CATALOG.values() if p[3] == unit), None)


@cmd("systemctl", "service")
def c_systemctl(s, a, inp):
    hs = s.hs
    if len(a) >= 2 and a[0] not in ("status", "start", "stop", "restart", "enable", "disable", "is-active", "is-enabled", "reload"):
        a = [a[1], a[0]]       # `service nginx start`
    if not a:
        return "UNIT                 LOAD   ACTIVE SUB     DESCRIPTION\n" + "".join(
            f"{u + '.service':<20} loaded active running {UNITS[u]}\n" for u in sorted(hs.active)) + f"\n{len(hs.active)} loaded units listed.\n"
    verb, unit = a[0], _unit(a[1]) if len(a) > 1 else ""
    if verb in ("list-units", "list-unit-files"):
        return c_systemctl(s, [], inp)
    if not unit:
        return "Too few arguments.\n"
    pkg = next((k for k, v in CATALOG.items() if v[3] == unit), None)
    if unit not in UNITS or pkg not in hs.installed:
        return f"Unit {unit}.service could not be found.\n" if verb == "status" else f"Failed to {verb} {unit}.service: Unit {unit}.service not found.\n"
    port = _svc_port(unit)
    if verb == "status":
        on = unit in hs.active
        en = "enabled" if unit in hs.enabled else "disabled"
        since = hs.since.get(unit, hostsh.BOOT)
        age = int(s.net.now + hostsh.BOOT_AGE_S - (since - hostsh.BOOT).total_seconds()) if on else 0
        head = f"{'●' if on else '○'} {unit}.service - {UNITS[unit]}\n     Loaded: loaded (/lib/systemd/system/{unit}.service; {en}; vendor preset: enabled)\n"
        if on:
            return head + (f"     Active: active (running) since {since:%a %Y-%m-%d %H:%M:%S} UTC; {_up_words(max(age, 1))} ago\n"
                           f"   Main PID: {hs.pid_base + 12 * (sorted(hs.active).index(unit) + 1)} ({UNIT_PROC.get(unit, unit)})\n")
        return head + f"     Active: inactive (dead)\n"
    if verb == "is-active":
        return "active\n" if unit in hs.active else "inactive\n"
    if verb == "is-enabled":
        return "enabled\n" if unit in hs.enabled else "disabled\n"
    if not hs.root:
        return f"Failed to {verb} {unit}.service: Interactive authentication required.\nSee system logs and 'systemctl status {unit}.service' for details.\n"
    if verb in ("start", "restart", "reload"):
        hs.active.add(unit)
        hs.since[unit] = clock(s)
        if port:
            s.device.tcp_listen(port)
        return ""
    if verb == "stop":
        hs.active.discard(unit)
        if port and not any(_svc_port(u) == port for u in hs.active):
            s.device.tcp_listen_ports.discard(port)
        return ""
    if verb == "enable":
        hs.enabled.add(unit)
        return f"Created symlink /etc/systemd/system/multi-user.target.wants/{unit}.service → /lib/systemd/system/{unit}.service.\n"
    if verb == "disable":
        hs.enabled.discard(unit)
        return f"Removed /etc/systemd/system/multi-user.target.wants/{unit}.service.\n"
    return f"Unknown command verb {verb}.\n"


@cmd("apt", "apt-get")
def c_apt(s, a, inp):
    hs = s.hs
    verb = next((x for x in a if not x.startswith("-")), "")
    pk = [x for x in a if not x.startswith("-")][1:]
    if verb in ("list",):
        return "Listing...\n" + "".join(f"{p}/jammy,now {CATALOG[p][0]} amd64 [installed]\n" for p in sorted(hs.installed) if p in CATALOG)
    if verb == "search":
        return "Sorting...\nFull Text Search...\n" + "".join(f"{p}/jammy {v[0]} amd64\n  {v[2]}\n\n" for p, v in sorted(CATALOG.items()) if any(k in p or k in v[2] for k in pk))
    if verb not in ("update", "install", "remove", "purge", "upgrade", "autoremove"):
        return f"E: Invalid operation {verb}\n" if verb else "apt 2.4.11 (amd64)\nUsage: apt [options] command\n"
    if not hs.root:
        return ("E: Could not open lock file /var/lib/dpkg/lock-frontend - open (13: Permission denied)\n"
                "E: Unable to acquire the dpkg frontend lock (/var/lib/dpkg/lock-frontend), are you root?\n")
    dev = s.device
    online = dev.default_gateway is not None
    if verb == "update":
        if not online:
            return ("Err:1 http://archive.ubuntu.com/ubuntu jammy InRelease\n  Temporary failure resolving 'archive.ubuntu.com'\nReading package lists... Done\n"
                    "W: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/jammy/InRelease  Temporary failure resolving 'archive.ubuntu.com'\n")
        return "Hit:1 http://archive.ubuntu.com/ubuntu jammy InRelease\nReading package lists... Done\nBuilding dependency tree... Done\nAll packages are up to date.\n"
    if verb in ("upgrade", "autoremove"):
        return "Reading package lists... Done\nBuilding dependency tree... Done\nReading state information... Done\n0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
    head = "Reading package lists... Done\nBuilding dependency tree... Done\nReading state information... Done\n"
    if not pk:
        return "E: No packages specified\n" if verb != "install" else head + "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
    out = head
    for p in pk:
        if p not in CATALOG:
            return out + f"E: Unable to locate package {p}\n"
    if verb == "install":
        new = [p for p in pk if p not in hs.installed]
        for p in pk:
            if p in hs.installed:
                out += f"{p} is already the newest version ({CATALOG[p][0]}).\n"
        if not new:
            return out + "0 upgraded, 0 newly installed, 0 to remove and 0 not upgraded.\n"
        if not online:
            return out + f"Err:1 http://archive.ubuntu.com/ubuntu jammy/main amd64 {new[0]} amd64 {CATALOG[new[0]][0]}\n  Temporary failure resolving 'archive.ubuntu.com'\nE: Failed to fetch http://archive.ubuntu.com/ubuntu/pool/main/{new[0]}.deb  Temporary failure resolving 'archive.ubuntu.com'\n"
        kb = sum(CATALOG[p][1] for p in new)
        out += f"The following NEW packages will be installed:\n  {' '.join(new)}\n0 upgraded, {len(new)} newly installed, 0 to remove and 0 not upgraded.\n"
        out += f"Need to get {kb} kB of archives.\nAfter this operation, {kb * 3} kB of additional disk space will be used.\n"
        for n, p in enumerate(new, 1):
            out += f"Get:{n} http://archive.ubuntu.com/ubuntu jammy/main amd64 {p} amd64 {CATALOG[p][0]} [{CATALOG[p][1]} kB]\n"
        out += f"Fetched {kb} kB in 1s ({kb} kB/s)\n"
        for p in new:
            out += f"Selecting previously unselected package {p}.\nUnpacking {p} ({CATALOG[p][0]}) ...\nSetting up {p} ({CATALOG[p][0]}) ...\n"
            hs.installed.add(p)
            unit, port = CATALOG[p][3], CATALOG[p][4]
            if unit:
                hs.active.add(unit)
                hs.enabled.add(unit)
                hs.since[unit] = clock(s)
                if port:
                    dev.tcp_listen(port)
        return out
    gone = [p for p in pk if p in hs.installed]
    for p in pk:
        if p not in hs.installed:
            out += f"Package '{p}' is not installed, so not removed\n"
    if gone:
        out += f"The following packages will be REMOVED:\n  {' '.join(gone)}\n0 upgraded, 0 newly installed, {len(gone)} to remove and 0 not upgraded.\n"
        for p in gone:
            hs.installed.discard(p)
            unit, port = CATALOG[p][3], CATALOG[p][4]
            if unit:
                hs.active.discard(unit)
                hs.enabled.discard(unit)
                if port:
                    dev.tcp_listen_ports.discard(port)
            out += f"Removing {p} ({CATALOG[p][0]}) ...\n"
    return out


@cmd("dpkg")
def c_dpkg(s, a, inp):
    if a[:1] not in (["-l"], ["--list"]):
        return "Type dpkg --help for help about installing and deinstalling packages [*];\n"
    return ("Desired=Unknown/Install/Remove/Purge/Hold\n| Status=Not/Inst/Conf-files/Unpacked/halF-conf/Half-inst/trig-aWait/Trig-pend\n"
            "|/ Err?=(none)/Reinst-required (Status,Err: uppercase=bad)\n||/ Name           Version                 Architecture Description\n"
            "+++-==============-=======================-============-============================\n"
            + "".join(f"ii  {p:<14} {CATALOG[p][0]:<23} amd64        {CATALOG[p][2]}\n" for p in sorted(s.hs.installed) if p in CATALOG))


@cmd("lsb_release")
def c_lsb(s, a, inp):
    return "No LSB modules are available.\nDistributor ID:\tUbuntu\nDescription:\tUbuntu 22.04.3 LTS\nRelease:\t22.04\nCodename:\tjammy\n"


@cmd("env", "printenv")
def c_env(s, a, inp):
    return "".join(f"{k}={f(s)}\n" for k, f in _ENV.items() if k != "?") + "LANG=C.UTF-8\nTERM=xterm-256color\n"
