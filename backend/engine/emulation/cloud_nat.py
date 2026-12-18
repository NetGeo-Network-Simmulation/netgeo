"""NAT uplink of a cloud node: one ``netgeo-wire`` process (``tools/netgeo-wire``) that the relay sees as a VM's end.

The process runs passt, rootless, and lets the lab reach public IPv4 only. It stops when its stdin closes, so it
does not outlive NetGeo. Linux only, like the VMs it serves.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from engine.emulation.vm_images import CLEAN_ENV

START_S = 5.0


class CloudFailed(RuntimeError):
    pass


def wire_program() -> str | None:
    """``$NETGEO_WIRE``, else the copy the native package ships next to its libraries, else ``PATH``."""
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "netgeo-wire" if getattr(sys, "frozen", False) else None
    return (os.environ.get("NETGEO_WIRE") or (str(bundled) if bundled and bundled.is_file() else None)
            or shutil.which("netgeo-wire"))


class CloudNat:
    def __init__(self, run_root: Path) -> None:
        program = wire_program()
        if not program:
            raise CloudFailed("the cloud uplink needs the netgeo-wire program, which is not installed")
        if not shutil.which("passt", path=CLEAN_ENV["PATH"]):
            raise CloudFailed("the cloud uplink needs passt: install the passt package")
        run_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.dir = Path(tempfile.mkdtemp(prefix="cloud-", dir=run_root))  # 0700
        self.local, self.remote = str(self.dir / "r"), str(self.dir / "w")  # the relay binds r, netgeo-wire w
        try:
            self.proc = subprocess.Popen([program, self.remote, self.local], stdin=subprocess.PIPE,
                                         stdout=subprocess.DEVNULL, env=CLEAN_ENV)
        except OSError:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise CloudFailed("netgeo-wire could not be started") from None
        deadline = time.monotonic() + START_S
        while not os.path.exists(self.remote):
            if self.proc.poll() is not None or time.monotonic() > deadline:
                self.close()
                raise CloudFailed("netgeo-wire did not start; the NetGeo log says why")
            time.sleep(0.02)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def close(self) -> None:
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        shutil.rmtree(self.dir, ignore_errors=True)
