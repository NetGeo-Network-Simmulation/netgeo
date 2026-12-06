"""A tap interface inside a rootless container, handed to NetGeo as a file descriptor.

A short helper enters the container's user and network namespaces (this user owns both), creates the tap there
and sends its descriptor back over a socketpair. Nothing is created on the host: no bridge, no host interface.

Podman gives the container a NATed ``eth0`` with a default route. Traffic that enters through the tap must not use
it: policy rules (iif = the tap) send the default route and the management subnet to ``prohibit``, so a VM reaches
only what the lab itself routes. NetGeo has no NAT/cloud node yet; when it does, that node is the way out.
"""
from __future__ import annotations

import shutil
import socket
import subprocess
import sys

from engine.emulation.vm_images import CLEAN_ENV

_HELPER = r"""
import fcntl, os, socket, struct, sys
sock, name = socket.socket(fileno=int(sys.argv[1])), sys.argv[2].encode()
fd = os.open("/dev/net/tun", os.O_RDWR)
fcntl.ioctl(fd, 0x400454CA, struct.pack("16sH22x", name, 0x0002 | 0x1000))  # TUNSETIFF: IFF_TAP | IFF_NO_PI
ctl = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
flags = struct.unpack("16sH", fcntl.ioctl(ctl, 0x8913, struct.pack("16sH22x", name, 0))[:18])[1]
fcntl.ioctl(ctl, 0x8914, struct.pack("16sH22x", name, flags | 1))  # SIOCSIFFLAGS: IFF_UP
import json, subprocess
iif = name.decode()
def ip(*a, check=True):
    return subprocess.run(["ip", *a], capture_output=True, text=True, check=check).stdout
for fam in ("-4", "-6"):
    while subprocess.run(["ip", fam, "rule", "del", "iif", iif], capture_output=True).returncode == 0:
        pass  # rules of an earlier tap with this name
    devs = {r["dev"] for r in json.loads(ip(fam, "-j", "route", "show", "default") or "[]") if "dev" in r}
    nets = {f"{a['local']}/{a['prefixlen']}" for d in devs for l in json.loads(ip(fam, "-j", "addr", "show", "dev", d) or "[]")
            for a in l.get("addr_info", []) if a.get("scope") == "global"}
    for net in nets:  # the management subnet, gateway included (the host side of podman)
        ip(fam, "rule", "add", "pref", "90", "iif", iif, "to", net, "prohibit")
    ip(fam, "rule", "add", "pref", "91", "iif", iif, "lookup", "main", "suppress_prefixlength", "0")
    ip(fam, "rule", "add", "pref", "92", "iif", iif, "prohibit")  # what only the default route would reach
socket.send_fds(sock, [b"t"], [fd])
"""


class TapFailed(RuntimeError):
    pass


def valid_name(name: str) -> bool:
    return 0 < len(name) <= 15 and all(c.isascii() and (c.isalnum() or c in "-_.") for c in name) and name[0].isalpha()


def open_tap(pid: int, name: str) -> int:
    """Create tap ``name`` in the namespaces of container process ``pid``; returns its descriptor."""
    nsenter = shutil.which("nsenter")
    python = shutil.which("python3") if getattr(sys, "frozen", False) else sys.executable
    if not nsenter or not python:
        raise TapFailed("linking a VM to a container needs nsenter (util-linux) and python3")
    if pid < 2 or not valid_name(name):
        raise TapFailed("the container cannot be entered by this user")
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.settimeout(10)
        try:
            subprocess.run([nsenter, "--preserve-credentials", "-U", "-n", "-t", str(pid), "--",
                            python, "-I", "-c", _HELPER, str(theirs.fileno()), name],
                           pass_fds=(theirs.fileno(),), stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                           env=CLEAN_ENV, check=True)
            fds = socket.recv_fds(ours, 1, 1)[1]
        except (OSError, subprocess.SubprocessError):
            raise TapFailed("the container's network could not be joined") from None
    if not fds:
        raise TapFailed("the container's network could not be joined")
    return fds[0]


_CONNECT = r"""
import socket, sys
out = socket.socket(fileno=int(sys.argv[1]))
s = socket.create_connection(("127.0.0.1", int(sys.argv[2])), timeout=3)
socket.send_fds(out, [b"c"], [s.fileno()])
"""


def ns_connect(pid: int, port: int) -> socket.socket:
    """A TCP connection to 127.0.0.1:``port`` inside the network namespace of ``pid`` (a sandbox this user made):
    the socket keeps its namespace, so a server that listens only in there is reachable by NetGeo alone."""
    nsenter = shutil.which("nsenter")
    python = shutil.which("python3") if getattr(sys, "frozen", False) else sys.executable
    if not nsenter or not python:
        raise TapFailed("this needs nsenter (util-linux) and python3")
    ours, theirs = socket.socketpair()
    with ours, theirs:
        ours.settimeout(10)
        try:
            subprocess.run([nsenter, "--preserve-credentials", "-U", "-n", "-t", str(pid), "--",
                            python, "-I", "-c", _CONNECT, str(theirs.fileno()), str(int(port))],
                           pass_fds=(theirs.fileno(),), stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                           env=CLEAN_ENV, check=True)
            fds = socket.recv_fds(ours, 1, 1)[1]
        except (OSError, subprocess.SubprocessError):
            raise TapFailed("the sandbox could not be reached") from None
    if not fds:
        raise TapFailed("the sandbox could not be reached")
    return socket.socket(fileno=fds[0])
