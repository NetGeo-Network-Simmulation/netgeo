"""Batfish test helper: find or start a Batfish service, analyse a snapshot of configs.

Used by ``test_batfish_oracle.py``. Everything heavy (pybatfish, a container runtime) is
optional: ``connect()`` raises ``BatfishUnavailable(reason)`` so tests can SKIP locally and
FAIL in CI (``NETGEO_BATFISH_REQUIRED=1``).

Service discovery order:
  1. a Batfish already listening on ``NETGEO_BATFISH_HOST`` (default ``localhost``) :9996/:9997
     (the CI service container, or one the developer started by hand); when the variable is set
     the Batfish is waited for (up to ``STARTUP_SECONDS``), never replaced;
  2. else start ``IMAGE`` with podman or docker, publish both ports, remove it on exit.
"""
from __future__ import annotations

import atexit
import os
import shutil
import socket
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

# pybatfish and this image are released as a pair (tag 2025.07.07.2423 <-> pybatfish 2025.7.7.2423,
# see requirements-batfish.txt). Bump both together. Digest = the multi-arch manifest list.
IMAGE = "batfish/allinone:2025.07.07.2423@sha256:09817554db90e2f2674b72562c2d659427094187de0a3dfc23534ab58bf26207"
PORTS = (9996, 9997)  # v2 REST, v1 coordinator
STARTUP_SECONDS = 180


class BatfishUnavailable(RuntimeError):
    """Batfish cannot be used here; the message is the skip reason."""


@dataclass
class Analysis:
    """Per-snapshot results. DataFrames are pybatfish answer frames."""

    status: dict[str, str]  # config file basename -> PASSED / PARTIALLY_UNRECOGNIZED / FAILED / ...
    formats: dict[str, str]  # config file basename -> the format Batfish actually parsed it as (e.g. ARISTA)
    warnings: list[dict] = field(default_factory=list)  # parseWarning rows: file, line, text, comment
    issues: list[dict] = field(default_factory=list)  # initIssues rows: type, details
    questions: object = None  # callable(name) -> DataFrame, bound to this snapshot


def _reachable(host: str) -> bool:
    try:
        for port in PORTS:
            socket.create_connection((host, port), timeout=2).close()
        return True
    except OSError:
        return False


def _runtime() -> str | None:
    for exe in ("podman", "docker"):
        if shutil.which(exe) and subprocess.run([exe, "info"], capture_output=True, timeout=60, check=False).returncode == 0:
            return exe
    return None


def _start_container() -> None:
    exe = _runtime()
    if exe is None:
        raise BatfishUnavailable("no Batfish on localhost:9996/9997 and no working podman/docker to start one")
    cmd = [exe, "run", "-d", "--rm", *(a for p in PORTS for a in ("-p", f"{p}:{p}")), IMAGE]
    run = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, check=False)  # first run pulls ~1 GB
    if run.returncode:
        raise BatfishUnavailable(f"{exe} could not start {IMAGE}: {run.stderr.strip()[:300]}")
    cid = run.stdout.strip()
    atexit.register(lambda: subprocess.run([exe, "rm", "-f", cid], capture_output=True, check=False))


def connect():
    """Return a ready ``pybatfish.client.session.Session`` or raise ``BatfishUnavailable``."""
    try:
        from pybatfish.client.session import Session
    except ImportError as e:
        raise BatfishUnavailable(f"pybatfish not installed (pip install -r requirements-batfish.txt): {e}") from e
    # An explicit NETGEO_BATFISH_HOST (the CI service container) is only waited for below: a service
    # container is still booting when the first step runs, and starting a second one would fight it
    # for the ports. Without it, use a local Batfish if one answers, else start our own.
    host = os.environ.get("NETGEO_BATFISH_HOST")
    if host is None:
        host = "localhost"
        if not _reachable(host):
            _start_container()
    deadline, last = time.monotonic() + STARTUP_SECONDS, None
    while time.monotonic() < deadline:
        try:
            bf = Session(host=host)
            bf.list_networks()
            return bf
        except Exception as e:  # noqa: BLE001 - service still booting
            last = e
            time.sleep(3)
    raise BatfishUnavailable(f"Batfish on {host} did not become ready in {STARTUP_SECONDS}s: {last}")


def analyze(bf, name: str, configs: dict[str, Path], fmt: str, comment: str) -> Analysis:
    """Load ``configs`` ({file name: path}, one file per device) as ``configs/`` of a fresh snapshot.

    Batfish guesses the vendor from content that a device's own ``show running-config`` carries
    (``! device: ... EOS-4``, ``set system config-management``, ``end-policy``) but a generated paste-in
    config does not, so it would silently parse EOS/XR/VyOS with the wrong grammar. Every file therefore
    gets Batfish's explicit ``BATFISH-FORMAT`` marker (a comment in every dialect, ``comment`` is the
    dialect's comment char) and the caller asserts the format Batfish reports back.
    """
    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / name
        (snap / "configs").mkdir(parents=True)
        for fname, src in configs.items():
            text = Path(src).read_text(encoding="utf-8")
            body = "\n".join([f"{comment} BATFISH-FORMAT: {fmt}", text])
            (snap / "configs" / fname).write_text(body, encoding="utf-8", newline="\n")
        bf.set_network("netgeo-golden")
        bf.init_snapshot(str(snap), name=name, overwrite=True)

    def ask(question: str, **kw):
        return getattr(bf.q, question)(**kw).answer(snapshot=name).frame()

    parsed = ask("fileParseStatus")
    status = {Path(r.File_Name).name: str(r.Status) for r in parsed.itertuples()}
    formats = {Path(r.File_Name).name: str(r.File_Format) for r in parsed.itertuples()}
    warnings = [
        {"file": Path(str(r.Filename)).name, "line": r.Line - 1, "text": str(r.Text), "comment": str(r.Comment)}
        for r in ask("parseWarning").itertuples()
    ]
    issues = [{"type": str(r.Type), "details": str(r.Details)} for r in ask("initIssues").itertuples()]
    return Analysis(status=status, formats=formats, warnings=warnings, issues=issues, questions=ask)
