"""A tap interface inside a rootless container, handed to NetGeo as a file descriptor.

A short helper enters the container's user and network namespaces (this user owns both), creates the tap there
and sends its descriptor back over a socketpair. Nothing is created on the host: no bridge, no host interface.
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
