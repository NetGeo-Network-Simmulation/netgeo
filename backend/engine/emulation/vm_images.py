"""Checks for a user-supplied VM disk or router image. The file is untrusted input.

A disk image can make QEMU open *other* files (qcow2 backing/data file, VMDK extents and parents), and any
readable file passes as ``raw``; so the header is checked here first, then ``qemu-img info`` must agree, and
the result is pinned to the file's identity so a later swap is refused.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

# Host programs get a plain environment: a packaged app's own library path must not reach them.
CLEAN_ENV = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "TERM": "xterm", "LANG": "C"}
FORMATS = ("raw", "qcow2", "vmdk")
MAX_VIRTUAL_SIZE = 256 << 30
MAX_IOS_SIZE = 512 << 20
_BLOCKED = ("/dev", "/proc", "/sys", "/run/user")  # /run/media holds removable disks: allowed


class ImageRejected(ValueError):
    """The image failed a safety check; the text is safe to show (basename only)."""


@dataclass(frozen=True, slots=True)
class ImageFacts:
    path: str
    fmt: str  # raw | qcow2 | vmdk | ios
    size: int
    virtual_size: int
    identity: str  # inode:size:mtime (no device number: it changes between boots); a changed file must be added again


def _identity(st: os.stat_result) -> str:
    return f"{st.st_ino}:{st.st_size}:{st.st_mtime_ns}"


def resolve_path(path: str, image_dir: str = "", forbidden: tuple[str, ...] = ()) -> tuple[str, os.stat_result]:
    """The real path of ``path`` if it is a plain readable file we may use."""
    if not path or len(path) > 1024 or any(ord(c) < 32 for c in path):
        raise ImageRejected("the image path is not valid")
    if not os.path.isabs(path):
        raise ImageRejected("give the full path of the image, starting with /")
    name = os.path.basename(path)
    try:
        real = os.path.realpath(path, strict=True)
        st = os.lstat(real)
    except (OSError, ValueError):
        raise ImageRejected(f"{name}: no such file, or it cannot be read") from None
    if os.path.islink(path):
        raise ImageRejected(f"{name} is a symbolic link; give the path of the file itself")
    if not stat.S_ISREG(st.st_mode):
        raise ImageRejected(f"{name} is not a regular file")
    if any(real == d or real.startswith(d + "/") for d in (*_BLOCKED, *(os.path.realpath(f) for f in forbidden if f))):
        raise ImageRejected(f"{name}: images from this folder are not accepted")
    if image_dir and not Path(real).is_relative_to(os.path.realpath(os.path.expanduser(image_dir))):
        raise ImageRejected(f"{name} is outside the image folder set by the server administrator")
    if not os.access(real, os.R_OK):
        raise ImageRejected(f"{name} cannot be read by this user")
    return real, st


def _check_qcow2(head: bytes, name: str) -> None:
    if len(head) < 104:
        raise ImageRejected(f"{name} is not a complete qcow2 image")
    version, backing = struct.unpack(">IQ", head[4:16])
    crypt = struct.unpack(">I", head[32:36])[0]
    if version not in (2, 3):
        raise ImageRejected(f"{name}: qcow2 version {version} is not supported")
    if backing:
        raise ImageRejected(f"{name} depends on another file (backing file); convert it to a single disk first")
    if crypt:
        raise ImageRejected(f"{name} is encrypted")
    if version == 3 and struct.unpack(">Q", head[72:80])[0] & 0b100:
        raise ImageRejected(f"{name} depends on another file (external data file)")


def _check_vmdk(fh, head: bytes, name: str) -> None:
    if head[:4] != b"KDMV":
        raise ImageRejected(f"{name}: a VMDK descriptor file points at other files; use a single-file VMDK")
    capacity, _grain, desc_off, desc_size = struct.unpack("<QQQQ", head[12:44])
    if not capacity or not desc_off or not 0 < desc_size <= 2048:
        raise ImageRejected(f"{name}: this VMDK layout is not accepted")
    fh.seek(desc_off * 512)
    text = fh.read(desc_size * 512).split(b"\0", 1)[0].decode("latin-1")
    kind = re.search(r'createType\s*=\s*"?(\w+)', text)
    if not kind or kind[1] not in ("monolithicSparse", "streamOptimized"):
        raise ImageRejected(f"{name}: only a single-file VMDK (monolithicSparse or streamOptimized) is accepted")
    parent = re.search(r"parentCID\s*=\s*(\w+)", text)
    if "parentFileNameHint" in text or (parent and parent[1].lower() != "ffffffff"):
        raise ImageRejected(f"{name} depends on another file (VMDK parent)")


def sniff(fh, name: str) -> str:
    """Format from the first bytes; raises for anything that is not an accepted single-file disk."""
    head = fh.read(512)
    if head[:4] == b"QFI\xfb":
        _check_qcow2(head, name)
        return "qcow2"
    if head[:4] in (b"KDMV", b"COWD") or head.lstrip()[:21].lower() == b"# disk descriptorfile":
        _check_vmdk(fh, head, name)
        return "vmdk"
    if head[:2] in (b"PK", b"\x1f\x8b", b"7z", b"BZ") or head[:6] == b"\xfd7zXZ\0":
        raise ImageRejected(f"{name} is a compressed archive; extract it and choose the disk inside")
    for magic, what in ((b"conectix", "VHD"), (b"vhdxfile", "VHDX"), (b"<<< ", "VDI"), (b"QED\0", "QED")):
        if head.startswith(magic):
            raise ImageRejected(f"{name}: {what} images are not accepted; convert it to qcow2")
    # Any file is valid "raw", so a raw disk must carry a boot sector: private files never become a disk.
    if len(head) < 512 or head[510:512] != b"\x55\xaa":
        raise ImageRejected(f"{name} is not a bootable disk image (raw, qcow2 or VMDK)")
    return "raw"


def run_tool(argv: list[str], timeout: float = 30) -> str:
    """Run a helper (argv list, no shell) with CPU/memory limits; returns stdout or raises RuntimeError."""
    limits = [shutil.which("prlimit") or "", "--as=2147483648", "--cpu=60", "--"]
    try:
        done = subprocess.run([*(limits if limits[0] else []), *argv], capture_output=True, timeout=timeout,
                              stdin=subprocess.DEVNULL, env=CLEAN_ENV, check=False)
    except FileNotFoundError:
        raise RuntimeError(f"{os.path.basename(argv[0])} is not installed") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{os.path.basename(argv[0])} did not answer in time") from None
    if done.returncode:
        raise RuntimeError(f"{os.path.basename(argv[0])} failed")
    return done.stdout[: 1 << 20].decode(errors="replace")


def check_disk(path: str, qemu_img: str | None, image_dir: str = "", forbidden: tuple[str, ...] = (),
               wrap=lambda argv, real: argv) -> ImageFacts:
    """Full check of a QEMU disk. ``wrap`` may put the qemu-img call in a sandbox."""
    real, st = resolve_path(path, image_dir, forbidden)
    name = os.path.basename(real)
    with open(real, "rb") as fh:
        if _identity(os.fstat(fh.fileno())) != _identity(st):
            raise ImageRejected(f"{name} changed while it was being checked")
        fmt = sniff(fh, name)
    if not qemu_img:
        raise ImageRejected("qemu-img is not installed, so the image cannot be checked")
    try:
        info = json.loads(run_tool(wrap([qemu_img, "info", "--output=json", "-U", real], real)))
    except (RuntimeError, ValueError):
        raise ImageRejected(f"{name}: qemu-img could not read this image") from None
    found = info.get("format") if isinstance(info, dict) else None
    if found not in FORMATS or found != fmt:
        raise ImageRejected(f"{name}: the disk format is not accepted (raw, qcow2 and VMDK only)")
    data = (info.get("format-specific") or {}).get("data") or {}
    if info.get("backing-filename") or info.get("full-backing-filename") or data.get("data-file"):
        raise ImageRejected(f"{name} depends on another file")
    if info.get("encrypted"):
        raise ImageRejected(f"{name} is encrypted")
    if fmt == "vmdk" and any(e.get("filename") != real for e in data.get("extents") or []):
        raise ImageRejected(f"{name} depends on another file")
    virtual = info.get("virtual-size")
    if not isinstance(virtual, int) or not 0 < virtual <= MAX_VIRTUAL_SIZE:
        raise ImageRejected(f"{name}: the disk size is not accepted")
    after = os.lstat(real)
    if _identity(after) != _identity(st):
        raise ImageRejected(f"{name} changed while it was being checked")
    return ImageFacts(real, fmt, st.st_size, virtual, _identity(st))


def check_ios(path: str, image_dir: str = "", forbidden: tuple[str, ...] = ()) -> ImageFacts:
    """A Dynamips router image: a big-endian 32-bit ELF file of a plausible size. Never parsed further here."""
    real, st = resolve_path(path, image_dir, forbidden)
    name = os.path.basename(real)
    with open(real, "rb") as fh:
        head = fh.read(6)
    if head[:2] == b"PK":
        raise ImageRejected(f"{name} is a zip archive; extract it and choose the image inside")
    if head != b"\x7fELF\x01\x02" or not 1 << 10 <= st.st_size <= MAX_IOS_SIZE:
        raise ImageRejected(f"{name} is not a router image Dynamips can run")
    return ImageFacts(real, "ios", st.st_size, st.st_size, _identity(st))


def still_same(path: str, identity: str) -> bool:
    """True when ``path`` is still the very file that was checked (no swapped link, no edit)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return os.path.realpath(path) == path and stat.S_ISREG(st.st_mode) and _identity(st) == identity
