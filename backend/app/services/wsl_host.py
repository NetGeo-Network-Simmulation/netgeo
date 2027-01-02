"""Windows: run the NetGeo engine inside a Linux the user already has in WSL 2, so VMs and containers work there.

The window stays on Windows. The engine's own source travels with the app (``payload``) and is unpacked in the chosen
Linux under ``~/.local/share/netgeo/wsl-engine`` with a Python environment of its own; nothing else there is touched
except the packages the user agrees to install (``install``). Standard library only: the launcher and the packaging
recipe import this file too.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import threading
from collections import deque
from pathlib import Path

PAYLOAD_NAME = "wsl-engine.tar.gz"
MIN_PYTHON = (3, 12)
# In the engine's home: what the packaged app holds as modules and data files (netgeo.spec), in the repository's layout.
_TREES = ("backend/app", "backend/engine", "network/devices", "network/cli-reference", "config-gen")
_FILES = ("packaging/launcher.py", "packaging/shell_contract.py")
_NOT_NEEDED = re.compile(r"(sqlalchemy|asyncpg|pytest|pytest-asyncio|jsonschema|ruff)\b", re.IGNORECASE)  # PostgreSQL and tests
_NAME = re.compile(r"[\w.-]{1,64}")

_STATUS = r"""
echo "os=$(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
echo "user=$(id -un)"
echo "python=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
python3 -c 'import ensurepip, venv' 2>/dev/null && echo "venv=yes"
for c in qemu-system-x86_64 qemu-img dynamips bwrap; do echo "$c=$(command -v $c)"; done
if [ -r /dev/kvm ] && [ -w /dev/kvm ]; then echo kvm=ok; elif [ -e /dev/kvm ]; then echo kvm=denied; else echo kvm=missing; fi
[ -f "$HOME/.local/share/netgeo/wsl-engine/venv/.want" ] && echo prepared=yes
for m in apt-get dnf; do command -v $m >/dev/null && { echo "manager=$m"; break; }; done
"""
# Run as root, only after the user pressed the button that names these packages.
_PACKAGES = {
    "apt-get": "python3 python3-venv qemu-system-x86 qemu-utils bubblewrap util-linux",
    "dnf": "python3 qemu-system-x86-core qemu-img bubblewrap util-linux",
}
_INSTALL = {
    "apt-get": "set -e; export DEBIAN_FRONTEND=noninteractive; apt-get update; "
               f"apt-get install -y --no-install-recommends {_PACKAGES['apt-get']}; "
               "apt-get install -y --no-install-recommends dynamips || echo 'dynamips is not in this system'\\''s packages'; ",
    "dnf": f"set -e; dnf install -y --setopt=install_weak_deps=False {_PACKAGES['dnf']}; ",
}
# All WSL systems share one /dev: whichever started last gives /dev/kvm to *its* kvm group (measured: gid 991 of Ubuntu
# seen in Fedora, where kvm is 36), so group membership does not hold. 0666 is what systemd itself ships for this device.
_KVM = "if [ -e /dev/kvm ]; then chmod 0666 /dev/kvm; fi"
# $1: payload id. The payload is on stdin. Older versions are removed: this folder is NetGeo's own.
_PREPARE = r"""
set -e
umask 077
root="$HOME/.local/share/netgeo/wsl-engine"; dir="$root/$1"
mkdir -p "$root"
if [ -f "$dir/.done" ]; then cat >/dev/null; else
  rm -rf "$dir"; mkdir "$dir"; tar xzf - -C "$dir"; touch "$dir/.done"
fi
want=$(cat "$dir/requirements.txt" <(python3 -V) | sha256sum | cut -c1-16)
if [ "$(cat "$root/venv/.want" 2>/dev/null)" != "$want" ]; then
  echo "Downloading the Python packages of the engine"
  python3 -m venv --clear "$root/venv"
  "$root/venv/bin/pip" install --quiet --disable-pip-version-check --prefer-binary -r "$dir/requirements.txt"
  echo "$want" > "$root/venv/.want"
fi
for old in "$root"/*/; do case "$(basename "$old")" in "$1"|venv) ;; *) rm -rf "$old" ;; esac; done
echo "The NetGeo engine is ready"
"""
_RUN = ('root="$HOME/.local/share/netgeo/wsl-engine"; cd "$root"; '
        'exec "$root/venv/bin/python" "$root/$1/packaging/launcher.py" engine --native --port "$2"')


class WslError(RuntimeError):
    """The text is safe to show."""


def supported() -> bool:
    return sys.platform == "win32" and shutil.which("wsl") is not None


def _text(raw: bytes) -> str:
    return raw.decode("utf-8", "replace").replace("\0", "")  # wsl.exe's own messages are UTF-16 on older versions


def _popen(args: list[str], **kw) -> subprocess.Popen:
    return subprocess.Popen([shutil.which("wsl") or "wsl", *args], env={**os.environ, "WSL_UTF8": "1"},
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kw)


def _run(args: list[str], timeout: float, data: bytes = b"") -> tuple[int, str]:
    proc = _popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        out, _ = proc.communicate(data, timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise WslError("WSL did not answer in time") from None
    return proc.returncode, _text(out)


def _bash(distro: str, script: str, *args: str, root: bool = False) -> list[str]:
    return ["-d", distro, *(["-u", "root"] if root else []), "--exec", "bash", "-c", script, "netgeo", *args]


def parse_list(text: str) -> list[dict]:
    """The usable systems of ``wsl --list --verbose`` (WSL 2 only; Docker's own are not for other programs)."""
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(\*?)\s*([\w.-]+)\s+\S.*?\s+(\d)\s*$", line)
        if m and m[3] == "2" and not m[2].startswith("docker-desktop"):
            out.append({"name": m[2], "default": bool(m[1])})
    return out


def distros() -> list[dict]:
    if not supported():
        return []
    code, text = _run(["--list", "--verbose"], 15)
    return parse_list(text) if code == 0 else []


def _known(distro: str) -> str:
    if not _NAME.fullmatch(distro) or distro not in {d["name"] for d in distros()}:
        raise WslError("this Linux is not installed in WSL 2 on this computer")
    return distro


def read_status(name: str, text: str) -> dict:
    facts = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
    version = tuple(int(x) for x in facts.get("python", "").split(".") if x.isdigit())
    manager = facts.get("manager", "")
    tools = {"qemu": bool(facts.get("qemu-system-x86_64") and facts.get("qemu-img")),
             "dynamips": bool(facts.get("dynamips")), "sandbox": bool(facts.get("bwrap"))}
    if version and version < MIN_PYTHON and manager:  # its own packages would not bring a newer one
        problem = f"NetGeo needs Python 3.12 or newer; this system has {facts['python']}. Update it or choose another."
    elif version < MIN_PYTHON or "venv" not in facts:
        problem = "Python and its venv module are missing."
    else:
        problem = None
    return {"name": name, "os": facts.get("os") or name, "user": facts.get("user", ""), "python": facts.get("python", ""),
            "ready": problem is None, "prepared": "prepared" in facts, "problem": problem, "kvm": facts.get("kvm", "missing"), **tools,
            "manager": manager, "packages": _PACKAGES.get(manager, "").split()}


def status(distro: str) -> dict:
    code, text = _run(_bash(_known(distro), _STATUS), 60)  # a stopped system boots first
    if code:
        raise WslError(f"{distro} did not start: {text.strip()[-200:] or code}")
    return read_status(distro, text)


# --- the engine's files -----------------------------------------------------------------------------------------------
def requirements(text: str) -> str:
    """The engine's part of backend/requirements.txt. PyYAML is unpinned: its pinned version has no build for every
    Python a Linux may bring."""
    keep = [ln.split("#")[0].strip() for ln in text.splitlines()]
    keep = [ln for ln in keep if ln and not _NOT_NEEDED.match(ln)]
    return "\n".join("pyyaml>=6.0.2,<7" if ln.lower().startswith("pyyaml") else ln for ln in keep) + "\n"


def build_payload(repo: Path) -> bytes:
    """The engine as a tar.gz; the same source always gives the same bytes."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        def add(name: str, data: bytes) -> None:
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o600
            tar.addfile(info, io.BytesIO(data))

        names = [p for t in _TREES for p in (repo / t).rglob("*") if p.is_file() and "__pycache__" not in p.parts]
        for path in sorted({*names, *(repo / f for f in _FILES)}, key=lambda p: p.relative_to(repo).as_posix()):
            add(path.relative_to(repo).as_posix(), path.read_bytes())
        add("requirements.txt", requirements((repo / "backend" / "requirements.txt").read_text(encoding="utf-8")).encode())
    return gzip.compress(raw.getvalue(), 9, mtime=0)


def payload() -> bytes:
    bundle = getattr(sys, "_MEIPASS", None)
    return (Path(bundle) / PAYLOAD_NAME).read_bytes() if bundle else build_payload(Path(__file__).resolve().parents[3])


def _payload_id(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()[:12]


def _prepare(distro: str, log=lambda _line: None) -> str:
    data = payload()
    _stream(_bash(distro, _PREPARE, _payload_id(data)), log, 900, data)
    return _payload_id(data)


def _stream(args: list[str], log, timeout: float, data: bytes = b"") -> None:
    """Run to the end, giving every output line to ``log``; WslError with the last lines when it fails."""
    proc = _popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    watchdog = threading.Timer(timeout, proc.kill)
    watchdog.start()

    def feed() -> None:
        try:
            proc.stdin.write(data)
            proc.stdin.close()
        except OSError:  # it ended before reading everything: its exit code tells
            pass

    threading.Thread(target=feed, daemon=True).start()
    last: deque[str] = deque(maxlen=4)
    try:
        for raw in proc.stdout:
            if line := re.sub(r"\x1b\[[0-9;]*m", "", _text(raw)).strip():
                last.append(line)
                log(line)
        code = proc.wait()
    finally:
        watchdog.cancel()
    if code:
        raise WslError("; ".join(last)[-400:] or f"WSL ended with code {code}")


# --- install, in the background -----------------------------------------------------------------------------------------
_job: dict = {"distro": None, "state": "idle", "log": []}
_job_lock = threading.Lock()


def job() -> dict:
    return {**_job, "log": list(_job["log"])}


def install(distro: str) -> dict:
    """Install what is missing in ``distro`` (its own packages, as root there) and prepare the engine."""
    facts = status(distro)
    missing = not facts["ready"] or not (facts["qemu"] and facts["sandbox"]) or (
        facts["manager"] == "apt-get" and not facts["dynamips"])
    if missing and facts["manager"] not in _INSTALL:
        raise WslError("NetGeo can install packages with apt or dnf only. In this Linux install Python 3.12 with venv, "
                       "QEMU, qemu-img and bubblewrap yourself, then check again.")
    with _job_lock:
        if _job["state"] == "running":
            raise WslError(f"an installation in {_job['distro']} is still running")
        _job.update(distro=distro, state="running", log=deque(maxlen=12))

    def work() -> None:
        try:
            if missing:
                _stream(_bash(distro, _INSTALL[facts["manager"]], root=True), _job["log"].append, 1800)
            after = status(distro)
            if not after["ready"]:
                raise WslError(after["problem"])
            _prepare(distro, _job["log"].append)
            _job["state"] = "done"
        except (WslError, OSError) as exc:
            _job["log"].append(str(exc))
            _job["state"] = "failed"

    threading.Thread(target=work, daemon=True, name="wsl-install").start()
    return job()


# --- run ------------------------------------------------------------------------------------------------------------------
def start(distro: str, port: int, hello: dict, on_stderr, timeout: float = 90) -> subprocess.Popen:
    """Start the engine and wait for its ready line. ``hello`` (secrets, settings) goes over stdin, never argv; the
    engine ends when that pipe closes, so it cannot outlive the app."""
    _run(_bash(_known(distro), _KVM, root=True), 60)
    run = _bash(distro, _RUN, _prepare(distro, on_stderr), str(port))
    proc = _popen(run, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    ready = threading.Event()
    last: deque[str] = deque(maxlen=3)

    def errors() -> None:
        for raw in proc.stderr:
            if line := _text(raw).rstrip():
                last.append(line)
                on_stderr(line)

    def out() -> None:
        for raw in proc.stdout:
            if b"NETGEO_ENGINE_READY" in raw:
                ready.set()
        ended.set()

    ended = threading.Event()
    threading.Thread(target=errors, daemon=True).start()
    threading.Thread(target=out, daemon=True).start()
    try:
        proc.stdin.write(json.dumps(hello).encode() + b"\n")
        proc.stdin.flush()
    except OSError:
        pass
    waited = 0.0
    while not ready.wait(0.1):
        waited += 0.1
        if ended.is_set() or waited > timeout:
            stop(proc)
            raise WslError(f"the engine did not start in {distro}: " + ("; ".join(last)[-300:] or "no message"))
    return proc


def stop(proc: subprocess.Popen, timeout: float = 30) -> None:
    """Close the pipe: the engine saves, shuts its VMs down and ends."""
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(timeout)
    except subprocess.TimeoutExpired:
        proc.kill()


# --- inside WSL -----------------------------------------------------------------------------------------------------------
def active() -> str | None:
    """Inside the engine in WSL: the name of its Linux."""
    return os.environ.get("NETGEO_WSL") or None


def linux_path(path: str) -> str:
    """``C:\\Images\\r.bin`` as the Linux side sees it; anything else unchanged."""
    path = path.strip().strip('"')
    if not active() or not re.match(r"[A-Za-z]:[\\/]", path):
        return path
    done = subprocess.run(["wslpath", "-a", "-u", path], capture_output=True, text=True, timeout=10, check=False)
    return done.stdout.strip() or path
