"""First concrete :class:`EmulationAdaptor`: spawns real NOS containers via
the rootless Podman REST socket (``podman-py``).

One Podman network per link uses explicit static IPs. FRR configuration and
single-command console operations are scoped to labeled, leased containers.
Interactive consoles use :meth:`open_pty` (raw Upgrade client, ``pty_exec``);
the legacy ``attach_console`` hook remains unsupported.
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import signal
import socket as _socket
import tarfile
import time
import uuid
from collections import Counter, defaultdict
from collections.abc import Callable

try:
    from podman import PodmanClient
    from podman.errors import APIError, NotFound
except ModuleNotFoundError:  # the Windows bundle leaves it out: rootless Podman needs Linux, `socket_reachable` refuses before a client is made
    PodmanClient = None

    class APIError(Exception):
        pass

    class NotFound(APIError):
        pass

from engine.emulation.adaptor import (
    EmulatedNodeHandle,
    EmulationAdaptor,
    EmulationStatus,
)
from engine.emulation.ip_alloc import link_subnet
from engine.emulation.kinds import (  # noqa: F401 (BIRD_SOCKET re-export)
    BIRD_SOCKET,
    FRR_CAPTURE_IMAGE,
    KINDS,
    SRL_LICENSE_PATH,
    SRL_TOPOLOGY_PATH,
    routing_kinds,
    srl_chassis,
    srl_topology,
)
from engine.emulation.pty_exec import PtyExec, unix_connector
from engine.model import InterfaceModel, LinkModel
from engine.netstack.device import Device

SOCKET_PATH = f"/run/user/{os.getuid()}/podman/podman.sock" if hasattr(os, "getuid") else ""
CONTAINER_PREFIX = "netgeo-"
LINK_NETWORK_PREFIX = "netgeo-link-"
BIRD_CONF = "/etc/bird.conf"
logger = logging.getLogger(__name__)


# Push strategies by name (KindSpec.push_strategy): fn(adaptor, node_id, container, config) -> result.
PUSH_STRATEGIES: dict[str, Callable] = {}


# A VyOS config line is run as shell text: plain set/delete words only, no control chars or
# shell metacharacters (single quotes allowed, balanced; the template quotes values with them).
_VYOS_LINE = r"(set|delete) [^\x00-\x1f$`;&|<>\\(){}\"!]*"

# SR Linux config is fed to a CLI session (not a shell), so the risk is other CLI commands
# (`bash`, `quit`, `commit`): only flat `set /` / `delete /` lines pass, with no control
# characters, pipes or shell metacharacters (parentheses and brackets are fine in descriptions).
_SRL_LINE = r"(set|delete) /[^\x00-\x1f$`;&|<>\\]*"
# EOS config lines that run programs rather than configure the switch.
_EOS_REFUSED = re.compile(r"\s*(bash|python|event-handler|daemon|exec|schedule|run|trigger|action)\b", re.IGNORECASE)
SRL_CLI = "/opt/srlinux/bin/sr_cli"  # absolute path, as containerlab calls it
# sr_cli does not always come back: live, one `commit now` in five applied the config and then never
# returned (candidate session left open), so every sr_cli run is bounded by coreutils `timeout`.
SRL_CLI_TIMEOUT_S = 120
# Readiness probes, as containerlab's srl node polls them (nodes/srl/srl.go `Ready`).
_SRL_MGMT_STATE = "info from state system app-management application mgmt_server state | grep running"
_SRL_READY_FILE = "/etc/opt/srlinux/devices/app_ephemeral.mgmt_server.ready_for_config"
# UNVERIFIED on a live SR Linux: the wording of CLI errors. Any of these words in the output of
# a load or commit fails the push, on top of a nonzero exit and a missing success line.
_SRL_ERROR = re.compile(r"(?im)\b(error|invalid|unknown|failed|rejected)\b")
_SRL_COMMITTED = "All changes have been committed"  # `commit now` output, 26.7 config-basics guide
# On a busy host SR Linux's own first commit can time out ("failed in 33016 milliseconds", seen live with
# three containers booting at once); a node in that state later hangs on `commit now`. The log line is
# the management server's own.
_SRL_MGMT_LOG = "/var/log/srlinux/debug/sr_mgmt_server.log"
_SRL_BOOT_COMMIT_FAILED = "Commit of initial factory configuration failed"


# A Linux interface facing an SR Linux port must have TX checksum offload off. SR Linux's datapath
# reads raw frames and never completes a partial checksum, so every TCP segment from a kernel-stack
# peer (BGP!) is dropped while ICMP, checksummed in software, still passes (live-proved with FRR).
# containerlab does the same, `ethtool -K <if> tx off`. The FRR image has python3 but no ethtool,
# hence the ioctl fallback: ETHTOOL_STXCSUM (0x17) = 0 via SIOCETHTOOL (0x8946), stdlib only.
_TX_OFF_PY = (
    "import ctypes,fcntl,socket,struct,sys;"
    "b=ctypes.create_string_buffer(struct.pack('II',0x17,0));"
    "s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);"
    "fcntl.ioctl(s.fileno(),0x8946,struct.pack('16sP',sys.argv[1].encode(),ctypes.addressof(b)))"
)


# frr.conf names a VRF port (`interface X vrf V`) but the kernel needs the VRF device and X enslaved to it,
# or FRR has no VRF to put the port in. config-gen's `! netgeo vrf V table T` comment carries T (vrf.table,
# else 100 + position, as vyos.j2). Names are IFNAMSIZ-safe and never start with `-`: they go to `ip` as argv.
_VRF_NAME = r"[A-Za-z][\w.-]{0,14}"
_VRF_STANZA = re.compile(rf"^vrf ({_VRF_NAME})$", re.MULTILINE)
_VRF_TABLE = re.compile(rf"^! netgeo vrf ({_VRF_NAME}) table (\d+)$", re.MULTILINE)
_VRF_PORT = re.compile(rf"^interface ([\w.-]+) vrf ({_VRF_NAME})$", re.MULTILINE)


def frr_vrf_plan(config: str) -> tuple[dict[str, int], list[tuple[str, str]]]:
    """(vrf -> kernel table, [(port, vrf)]) from an frr.conf; empty when it has no VRF."""
    marked = {v: int(t) for v, t in _VRF_TABLE.findall(config)}
    tables = {v: marked.get(v, 100 + i) for i, v in enumerate(dict.fromkeys(_VRF_STANZA.findall(config)), 1)}
    return tables, _VRF_PORT.findall(config)


def push_strategy(name: str) -> Callable:
    def register(fn: Callable) -> Callable:
        PUSH_STRATEGIES[name] = fn
        return fn

    return register


def socket_reachable(path: str = SOCKET_PATH) -> bool:
    """True if the rootless Podman REST socket exists and accepts a connection."""
    if not path or not os.path.exists(path):
        return False
    sock = _socket.socket(_socket.AF_UNIX, _socket.SOCK_STREAM)
    try:
        sock.connect(path)
        return True
    except OSError:
        return False
    finally:
        sock.close()


def shell_escape_attempt(command: str) -> bool:
    """True for a console line that would drop to a shell inside the container.

    vtysh takes unique prefixes, so ``start-shell`` is also ``start-sh`` / ``sta``;
    ``do start-shell`` works from config mode and a leading ``!`` is the classic
    escape. Only the command position (and the one after ``do``) is checked so a
    legitimate argument such as ``show ip route static`` is untouched. The
    interactive PTY is a raw byte stream and cannot be filtered this way; the
    pinned FRR image answers ``% Unknown command: start-shell`` (checked live).
    """
    words = command.lower().split()
    if not words:
        return False
    if words[0].startswith("!"):
        return True
    heads = [words[0]] + ([words[1]] if words[0] == "do" and len(words) > 1 else [])
    return any(len(w) >= 3 and "start-shell".startswith(w) for w in heads)


class PodmanSocketUnreachable(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            f"podman REST socket unreachable at {SOCKET_PATH} — enable it with: "
            "systemctl --user enable --now podman.socket"
        )


class UnknownKind(RuntimeError):
    pass


class QuotaExceeded(RuntimeError):
    """Spawn refused: per-project node cap or host RAM budget would be exceeded."""


# Defaults mirror app.core.config; EmulLabManager passes the live settings in.
DEFAULT_MAX_NODES_PER_PROJECT = 10
DEFAULT_RAM_BUDGET_MB = 1536


class LocalImageMissing(RuntimeError):
    """Spawn refused: a local-build-only kind (e.g. ovs) has no image built yet."""

    def __init__(self, kind: str, image: str) -> None:
        super().__init__(
            f"kind {kind!r} unsupported in this environment: local image {image!r} is not built. "
            f"Build it as described in packaging/nos/{kind}/README.md; "
            "NetGeo never pulls it."
        )


class LicenseMissing(RuntimeError):
    """Spawn refused: the node's chassis only runs with a vendor licence file the user did not provide."""

    def __init__(self, nos_type: str) -> None:
        super().__init__(
            f"SR Linux type {nos_type!r} needs a Nokia licence: without one sr_linux kills the whole node "
            "(measured: 'license is in violation'). Obtain a licence from Nokia and set EMUL_SRL_LICENSE_FILE "
            "to the file's path, or use a 7220 IXR-D type (see packaging/nos/srl/README.md)."
        )


class ImageNotLocal(RuntimeError):
    """Raised for EULA-gated kinds whose image the user must fetch themselves."""

    def __init__(self, kind: str, image: str) -> None:
        super().__init__(
            f"kind {kind!r} needs image {image!r}, which is not present locally. "
            "NetGeo never pulls EULA-gated images: obtain it yourself under the vendor's license, "
            "load it into podman, then register it and acknowledge the EULA "
            f"(POST /api/emulation/images; see packaging/nos/{kind}/README.md)."
        )


# frr.conf section -> daemon that must be enabled in /etc/frr/daemons
FRR_CONFIG_DAEMONS = {"router ospf": "ospfd", "router ospf6": "ospf6d", "router bgp": "bgpd", "router isis": "isisd",
                      "router rip": "ripd", "router ripng": "ripngd", "router eigrp": "eigrpd",
                      "router babel": "babeld", "mpls ldp": "ldpd", "bfd": "bfdd"}


def _parse_busybox_ping(output: str, sent: int) -> dict:
    """Parse Alpine/busybox ``ping -c`` output (the FRR image's shell) into
    the shape ``PingReport.as_dict()`` uses for sim-mode pings."""
    rtts = [round(float(m), 3) for m in re.findall(r"time=([\d.]+)\s*ms", output)]
    m = re.search(r"(\d+) packets transmitted, (\d+)(?: packets)? received", output)  # busybox / iputils
    received = int(m.group(2)) if m else len(rtts)
    return {
        "sent": sent,
        "received": received,
        "loss_pct": round(100.0 * (sent - received) / sent, 1) if sent else 0.0,
        "rtts_ms": rtts,
        "min_ms": min(rtts) if rtts else None,
        "avg_ms": round(sum(rtts) / len(rtts), 3) if rtts else None,
        "max_ms": max(rtts) if rtts else None,
        "errors": [] if received else ["no reply"],
    }


_ROUTE_IN_VRF = re.compile(r"^(ip(?:v6)? route .+?) vrf (\S+)$")


def _config_tree(text: str) -> tuple[set[tuple[str, ...]], dict[tuple[str, ...], list[str]]]:
    """Keep FRR stanza ancestry and command order; ignore display metadata.

    Spellings FRR rewrites when it prints the running config are folded to the printed form, on both sides
    of the comparison: `interface X vrf V` prints as `interface X` (the kernel binding is made by
    ``_bind_vrfs``), `ip route .. vrf V` moves into the `vrf V` stanza, a matching `rt vpn import|export`
    pair prints as `rt vpn both`, and OSPF `network` and `import|export vpn` lines print in a fixed order.
    """
    scopes: set[tuple[str, ...]] = set()
    commands: dict[tuple[str, ...], list[str]] = defaultdict(list)
    stack: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if (not line or line.startswith(("!", "%", "Configuration file[", "frr version ", "frr defaults "))
                or line in {"Building configuration...", "Current configuration:", "end",
                            "exit", "exit-vrf", "exit-address-family"}):
            continue
        indent = len(raw) - len(raw.lstrip())
        while stack and indent <= stack[-1][0]:
            stack.pop()
        parent = tuple(name for _, name in stack)
        if route := _ROUTE_IN_VRF.match(line):
            commands[(f"vrf {route[2]}",)].append(route[1])
            continue
        if line.startswith(("interface ", "router ", "vrf ", "address-family ")) or line == "line vty":
            line = re.sub(r"^(interface \S+) vrf \S+$", r"\1", line)
            scope = (*parent, line)
            if line != "line vty":  # an empty line-vty stanza is omitted by FRR
                scopes.add(scope)
            stack.append((indent, line))
        else:
            commands[parent].append(line)
    for scope, lines in commands.items():
        slots = [i for i, x in enumerate(lines)  # printed in a fixed order, whatever order they were written in
                 if scope and (scope[-1].startswith("router ospf") and x.startswith("network ")
                               or x in ("import vpn", "export vpn"))]
        for i, x in zip(slots, sorted(lines[i] for i in slots)):
            lines[i] = x
        for v in {x.split()[-1] for x in lines if x.startswith("rt vpn import ")}:
            if f"rt vpn export {v}" in lines:
                lines[lines.index(f"rt vpn import {v}")] = f"rt vpn both {v}"
                lines.remove(f"rt vpn export {v}")
    return scopes, commands


def _running_contains(config: str, running: str) -> bool:
    wanted_scopes, wanted = _config_tree(config)
    actual_scopes, actual = _config_tree(running)
    if not wanted_scopes and not any(wanted.values()):
        return False
    for scope in [s for s in wanted if s and s[-1] == "address-family ipv4 unicast"]:
        # FRR does not print an IPv4-unicast `neighbor .. activate` (implicit) unless `no bgp default ipv4-unicast`:
        # one the running config leaves out is not a difference; one it prints must still match in order.
        wanted[scope] = [x for x in wanted[scope]
                         if not (re.fullmatch(r"neighbor \S+ activate", x) and x not in actual.get(scope, []))]
        if not wanted[scope] and scope not in actual_scopes:
            wanted_scopes.discard(scope)
    if not wanted_scopes.issubset(actual_scopes):
        return False
    for scope, requested in wanted.items():
        observed = actual.get(scope, [])
        counts = Counter(requested)
        seen = Counter(observed)
        if any(seen[line] != count for line, count in counts.items()):
            return False
        remaining = iter(observed)
        if not all(any(line == candidate for candidate in remaining) for line in requested):
            return False
    return True


class PodmanAdaptor(EmulationAdaptor):
    """Spawns/destroys containers over the rootless Podman REST socket."""

    name = "podman"

    def __init__(
        self, project_id: str | None = None, lab_id: str | None = None,
        lease_guard: Callable[[], bool] | None = None,
        max_nodes_per_project: int = DEFAULT_MAX_NODES_PER_PROJECT,
        ram_budget_mb: int = DEFAULT_RAM_BUDGET_MB,
        image_overrides: dict[str, str] | None = None,
        srl_license: str | None = None,
    ) -> None:
        self._client = None  # lazy: only import/connect podman on first use
        self._srl_license = srl_license  # the user's own Nokia licence file, mounted read-only into SR Linux nodes
        # kind -> user-registered image ID, for EULA kinds (BYOI); see app.services.byoi.
        self._image_overrides = image_overrides or {}
        self._max_nodes = max_nodes_per_project
        self._ram_budget_mb = ram_budget_mb
        self._lease_guard = lease_guard
        self._srl_links: set[str] = set()  # link ids with an SR Linux endpoint; see _tx_off_links
        self._deferred: list = []  # containers created but started only once their links exist
        self._srl_ready: set[str] = set()  # container ids already seen ready: each later port skips the probes
        self._labels = {"netgeo.managed": "true"}
        self.capture_enabled = False
        if project_id:
            self._labels["netgeo.project"] = project_id
        if lab_id:
            self._labels["netgeo.lab"] = lab_id

    def _get_client(self):
        if self._client is None:
            if not socket_reachable():
                raise PodmanSocketUnreachable
            self._client = PodmanClient(base_url=f"unix://{SOCKET_PATH}")
        return self._client

    def use_local_capture_image(self) -> bool:
        """Choose the opt-in local image before spawning this lab's nodes."""
        self.capture_enabled = self._get_client().images.exists(FRR_CAPTURE_IMAGE)
        return self.capture_enabled

    def _check_quota(self, client, mem_limit_mb: int) -> None:
        """Refuse before create when this node would break the node cap or RAM budget.

        ponytail: check-then-create is not atomic across projects (labs spawn
        under a per-project lock only); add a global spawn lock if two labs
        starting at once ever overshoot the budget.
        """
        # sparse=False: podman-py >=5.8 lists sparsely by default, and a sparse
        # Container.status raises TypeError (attrs["State"] is a plain string).
        live = client.containers.list(
            all=True, sparse=False, filters={"label": "netgeo.managed=true"})
        project = self._labels.get("netgeo.project")
        if project:
            used = sum((c.labels or {}).get("netgeo.project") == project for c in live)
            if used + 1 > self._max_nodes:
                raise QuotaExceeded(
                    f"emulation quota reached: project already has {used} of "
                    f"{self._max_nodes} emulated nodes (MAX_EMUL_NODES_PER_PROJECT); remove a node, or raise "
                    "MAX_EMUL_NODES_PER_PROJECT in the server environment if this host has the RAM"
                )
        # Only containers that can hold RAM count; a stopped one frees its cgroup.
        reserved = sum(
            KINDS[k].mem_limit_mb if (k := (c.labels or {}).get("netgeo.kind")) in KINDS else 0
            for c in live if c.status in ("running", "created", "paused")
        )
        if reserved + mem_limit_mb > self._ram_budget_mb:
            raise QuotaExceeded(
                f"emulation RAM budget exceeded: {reserved} MB reserved + {mem_limit_mb} MB "
                f"for this node > {self._ram_budget_mb} MB (EMUL_RAM_BUDGET_MB); stop another lab, or raise "
                "EMUL_RAM_BUDGET_MB in the server environment if this host has the RAM"
            )

    async def spawn(self, device: Device) -> EmulatedNodeHandle:
        kind = device.nos
        spec = KINDS.get(kind)
        if spec is None:
            raise UnknownKind(f"unregistered emulation kind {kind!r}")

        client = self._get_client()
        self._check_quota(client, spec.mem_limit_mb)
        if kind == "srl" and srl_chassis(device.nos_type).licensed and not self._srl_license:
            raise LicenseMissing(device.nos_type)
        if spec.requires_ack:  # BYOI: only the user's own acknowledged image, by ID
            image = self._image_overrides.get(kind)
            if image is None:
                raise RuntimeError(f"kind {kind!r} needs a user-registered image (BYOI)")
        else:
            image = spec.capture_image if spec.capture_image and self.capture_enabled else spec.image
        if not client.images.exists(image):
            if image == spec.capture_image:
                raise RuntimeError("local FRR capture image disappeared before lab startup")
            if image.startswith("localhost/"):  # local-build-only kind: never pulled
                raise LocalImageMissing(kind, image)
            if spec.requires_ack or not spec.bundlable:  # EULA images are never pulled, whatever bundlable says
                raise ImageNotLocal(kind, image)
            client.images.pull(spec.image)

        name = f"{CONTAINER_PREFIX}{device.node_id}"
        binds = {p: {"bind": p, "mode": "ro"} for p in spec.ro_binds}
        if kind == "srl" and self._srl_license:
            binds[self._srl_license] = {"bind": SRL_LICENSE_PATH, "mode": "ro"}
        extra = {k: v for k, v in (("devices", list(spec.devices)), ("sysctls", spec.sysctls),
                                   ("privileged", spec.privileged), ("volumes", binds),
                                   ("command", list(spec.command)), ("environment", spec.env),
                                   ("user", spec.user)) if v}
        container = client.containers.create(
            image,
            name=name,
            cap_add=spec.caps,
            mem_limit=f"{spec.mem_limit_mb}m",
            labels={**self._labels, "netgeo.kind": kind},
            hostname=device.name,
            detach=True,
            # bridge, not the rootless default (pasta) — pasta-mode containers
            # can't join the extra per-link networks wire_link() attaches (N-3).
            network_mode="bridge",
            **extra,
        )
        if kind == "srl" and device.nos_type:  # the chassis; no file = the image's own default
            self._put_file(container, SRL_TOPOLOGY_PATH, srl_topology(device.nos_type, device.node_id))
        if spec.start_after_links:
            self._deferred.append(container)
        else:
            container.start()
            if kind == "frr":  # a config push or console right after spawn must find the daemons up
                # podman's default route (eth0, management) is a kernel route: zebra never installs a lab
                # 0/0 over it, so lab traffic to remote prefixes left through the host instead.
                self._exec(container, ["ip", "route", "del", "default", "dev", "eth0"])
                self._frr_ready(container, "after start")
        container.reload()
        return EmulatedNodeHandle(
            node_id=device.node_id,
            container_id=container.id,
            status=EmulationStatus.RUNNING
            if container.status == "running"
            else EmulationStatus.PROVISIONING,
            meta={"name": name, "kind": kind},
        )

    async def start_deferred(self) -> None:
        """Start the nodes that had to wait for their links (``KindSpec.start_after_links``)."""
        while self._deferred:
            await asyncio.to_thread(self._deferred.pop(0).start)

    @staticmethod
    def _put_file(container, path: str, text: str) -> None:
        """Write ``text`` to ``path`` in a created (not yet started) container."""
        directory, _, name = path.rpartition("/")
        with io.BytesIO() as archive:
            with tarfile.open(fileobj=archive, mode="w") as tar:
                payload = text.encode()
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(payload))
            if not container.put_archive(directory or "/", archive.getvalue()):
                raise RuntimeError(f"could not write {path} into the container")

    async def destroy(self, node_id: str) -> None:
        client = self._get_client()
        try:
            container = client.containers.get(f"{CONTAINER_PREFIX}{node_id}")
        except NotFound:
            return  # already gone — idempotent
        try:
            container.stop()
        except (NotFound, APIError):
            pass
        except ValueError:  # podman 5.8 answers stop on an already-exited container with an empty body (JSONDecodeError)
            pass
        try:
            container.remove(force=True)
        except NotFound:
            pass
        self._srl_ready.discard(container.id)

    def _owned_container(self, node_id: str, client=None, kind: str | tuple[str, ...] = "frr"):
        if not self._labels.get("netgeo.project") or not self._labels.get("netgeo.lab"):
            raise PermissionError("a project lab is required for console/config access")
        if self._lease_guard is None or not self._lease_guard():
            raise PermissionError("NetGeo emulation lease is required")
        container = (client or self._get_client()).containers.get(f"{CONTAINER_PREFIX}{node_id}")
        container.reload()
        labels = container.labels or {}
        kinds = (kind,) if isinstance(kind, str) else kind
        if any(labels.get(k) != v for k, v in self._labels.items()) or labels.get("netgeo.kind") not in kinds:
            raise PermissionError("container ownership mismatch")
        if container.status != "running":
            raise RuntimeError(f"{labels['netgeo.kind'].upper()} container is not running")
        return container

    @staticmethod
    def _reap_exec_conmon(container) -> None:
        """Podman's REST exec leaves its conmon alive for ``--exit-delay 300`` after the command
        ended (the CLI does not); thousands of execs pile up. Kill the ones whose session finished.
        Linux ``/proc`` only; best effort, never raises."""
        try:
            cid, done = str(container.id), {}
            for d in os.scandir("/proc"):
                if not d.name.isdigit():
                    continue
                try:
                    with open(f"{d.path}/cmdline", "rb") as f:
                        a = f.read().split(b"\0")
                except OSError:
                    continue
                if not a[0].endswith(b"conmon") or b"-c" not in a or a[a.index(b"-c") + 1].decode() != cid:
                    continue
                sid = a[a.index(b"-u") + 1].decode() if b"-u" in a else cid
                if sid == cid:  # the container's own conmon
                    continue
                if sid not in done:
                    r = container.client.get(f"/exec/{sid}/json")
                    done[sid] = r.status_code == 200 and not r.json().get("Running", True)
                if done[sid]:
                    os.kill(int(d.name), signal.SIGTERM)
        except Exception:
            logger.debug("exec conmon reap skipped", exc_info=True)

    @classmethod
    def _exec(cls, container, argv: list[str]) -> tuple[int, str]:
        code, streams = container.exec_run(argv, demux=True)
        cls._reap_exec_conmon(container)
        stdout, stderr = streams if isinstance(streams, tuple) else (streams, None)
        return code, ((stdout or b"") + (stderr or b"")).decode(errors="replace")

    @classmethod
    def _enable_daemons(cls, container, config: str) -> None:
        """The image ships ``ospfd=no`` etc.: a ``router ospf`` section needs its daemon switched on
        before the restart, or ``vtysh -b`` cannot apply it."""
        names = {FRR_CONFIG_DAEMONS[m] for m in re.findall(r"^(router \w+|mpls ldp|bfd)\b", config, re.MULTILINE)
                 if m in FRR_CONFIG_DAEMONS}
        for name in sorted(names):
            if cls._exec(container, ["sed", "-i", f"s/^{name}=no/{name}=yes/", "/etc/frr/daemons"])[0]:
                raise RuntimeError(f"could not enable {name}")

    @classmethod
    def _restart_ready(cls, container) -> None:
        # Restart resets daemon state, making the file a replacement instead
        # of vtysh -b's additive merge. In-container: the FRR kind's start loop
        # relaunches watchfrr with the new daemon list. A container restart would
        # tear down the rootless netns, which Ubuntu 24.04's AppArmor refuses
        # ("rootless netns: kill network process: permission denied").
        _, stopped = cls._exec(container, ["/usr/lib/frr/frrinit.sh", "stop"])
        cls._frr_ready(container, f"after restart (stop: {stopped.strip()[-300:]!r})")

    @classmethod
    def _frr_ready(cls, container, when: str) -> None:
        """Wait until vtysh reaches every daemon /etc/frr/daemons enables."""
        _, enabled = cls._exec(container, ["grep", "-E", "^[a-z0-9]+d=yes", "/etc/frr/daemons"])
        want = {"mgmtd", "zebra", "staticd"} | {l.split("=")[0] for l in enabled.split()}
        for _ in range(int(KINDS["frr"].boot_timeout_s / 0.5)):
            code, daemons = cls._exec(container, ["vtysh", "-c", "show daemons"])
            if code == 0 and want.issubset(daemons.split()):
                return
            time.sleep(0.5)
        _, procs = cls._exec(container, ["ps", "-eo", "pid,ppid,stat,args"])
        raise RuntimeError(f"FRR daemons did not become ready {when}: want {sorted(want)}, "
                           f"vtysh={daemons.strip()[-300:]!r}, ps={procs.strip()[-800:]!r}")

    @classmethod
    def _bind_vrfs(cls, container, config: str) -> None:
        """Create the kernel VRF devices ``config`` uses and enslave their ports; idempotent.

        ponytail: an existing device keeps its table (no `ip -d link` comparison); a table clash
        between two intents surfaces as FRR routes landing in the wrong table, not as an error here.
        """
        tables, ports = frr_vrf_plan(config)
        steps = []
        for vrf, table in tables.items():
            steps += [(["ip", "link", "show", vrf], ["ip", "link", "add", vrf, "type", "vrf", "table", str(table)]),
                      (None, ["ip", "link", "set", vrf, "up"])]
        steps += [(None, ["ip", "link", "set", port, "master", vrf]) for port, vrf in ports]
        for probe, argv in steps:
            if probe and cls._exec(container, probe)[0] == 0:
                continue
            code, out = cls._exec(container, argv)
            if code:
                raise RuntimeError(f"FRR VRF binding failed ({' '.join(argv)}): {out.strip()}")

    @classmethod
    def _apply_file(cls, container) -> tuple[int, str]:
        code, config = cls._exec(container, ["cat", "/etc/frr/frr.conf"])
        if code == 0:
            cls._enable_daemons(container, config)
        cls._restart_ready(container)
        # `vtysh -b` needs the VRF devices in place first (idempotent when they survived).
        if code == 0:
            cls._bind_vrfs(container, config)
        return cls._exec(container, ["vtysh", "-b"])

    async def push_config(self, node_id: str, config: str, fmt: str = "cli") -> dict:
        return await asyncio.to_thread(self._push_config, node_id, config, fmt)

    def _push_config(self, node_id: str, config: str, fmt: str = "cli") -> dict:
        if fmt not in {KINDS[k].config_format for k in routing_kinds()}:
            raise ValueError("only CLI configuration text is supported")
        if not config.strip() or "\x00" in config or len(config.encode()) > 1024 * 1024:
            raise ValueError("configuration must be nonempty UTF-8 text under 1 MiB")
        container = self._owned_container(node_id, kind=routing_kinds())
        spec = KINDS[container.labels["netgeo.kind"]]
        if fmt != spec.config_format:
            raise ValueError(f"only {spec.config_format.upper()} configuration text is supported")
        return PUSH_STRATEGIES[spec.push_strategy](self, node_id, container, config)

    @push_strategy("frr-vtysh")
    def _push_frr(self, node_id: str, container, config: str) -> dict:
        before_code, before = self._exec(container, ["vtysh", "-c", "show running-config"])
        if before_code:
            raise RuntimeError("FRR running state unavailable before apply")
        temporary = f".netgeo-{uuid.uuid4().hex}.conf"
        backup = f"{temporary}.backup"
        target = "/etc/frr/frr.conf"
        staged = f"/etc/frr/{temporary}"
        saved = f"/etc/frr/{backup}"
        moved = False
        applied = False
        result = {"applied": True, "verified": True}
        keep_backup = False
        had_original = self._exec(container, ["test", "-f", target])[0] == 0
        vtysh_config = "/etc/frr/vtysh.conf"
        had_vtysh = self._exec(container, ["test", "-f", vtysh_config])[0] == 0
        try:
            with io.BytesIO() as archive:
                with tarfile.open(fileobj=archive, mode="w") as tar:
                    payload = config.encode()
                    info = tarfile.TarInfo(temporary)
                    info.size = len(payload)
                    info.mode = 0o600
                    tar.addfile(info, io.BytesIO(payload))
                if not container.put_archive("/etc/frr", archive.getvalue()):
                    raise RuntimeError("FRR configuration upload failed")
            if not had_vtysh and self._exec(container, ["touch", vtysh_config])[0]:
                raise RuntimeError("FRR vtysh initialization failed")
            operations = (["cp", "-p", target, saved], ["mv", staged, target]) if had_original else (["mv", staged, target],)
            operations += (["chown", "frr:frr", target], ["chmod", "640", target])
            for argv in operations:
                code, _ = self._exec(container, argv)
                if code:
                    raise RuntimeError("FRR configuration staging failed")
                if argv[0] == "mv":
                    moved = True
            code, _ = self._apply_file(container)
            self._tx_off_links(container)
            if code:
                raise RuntimeError("FRR rejected configuration")
            code, running = self._exec(container, ["vtysh", "-c", "show running-config"])
            if code:
                raise RuntimeError("FRR running configuration verification failed")
            if not _running_contains(config, running):
                raise RuntimeError("FRR running configuration differs from artifact")
            applied = True
            return result
        except Exception as exc:
            if moved:
                try:
                    code, _ = self._exec(container, ["mv", saved, target] if had_original else ["rm", "-f", target])
                except Exception as rollback_exc:  # noqa: BLE001 - Podman can fail with transport errors
                    keep_backup = had_original
                    logger.error("FRR rollback failed for node=%s; backup at %s; cause=%s",
                                 node_id, saved, type(rollback_exc).__name__)
                    raise RuntimeError(
                        f"FRR apply failed and file rollback failed ({type(rollback_exc).__name__})"
                    ) from exc
                if code:
                    keep_backup = had_original
                    if keep_backup:
                        logger.error("FRR rollback failed for node=%s; backup preserved at %s", node_id, saved)
                    raise RuntimeError("FRR apply failed and file rollback failed") from exc
                # Fresh daemons restore the previous running configuration.
                try:
                    if had_original:
                        rollback_code, _ = self._apply_file(container)
                        self._tx_off_links(container)
                        if rollback_code:
                            raise RuntimeError("rollback reload returned a nonzero status")
                    else:
                        self._restart_ready(container)
                        self._tx_off_links(container)
                    code, restored = self._exec(container, ["vtysh", "-c", "show running-config"])
                    if code or not _running_contains(before, restored):
                        raise RuntimeError("previous running state was not restored")
                except Exception as rollback_exc:  # noqa: BLE001 - include Podman transport failures
                    logger.error("FRR rollback reload failed for node=%s: %s", node_id, type(rollback_exc).__name__)
                    raise RuntimeError(
                        f"FRR apply failed and rollback reload failed ({type(rollback_exc).__name__})"
                    ) from exc
            raise
        finally:
            cleanup_failed = False
            try:
                cleanup_code, _ = self._exec(container, ["rm", "-f", staged] if keep_backup else ["rm", "-f", staged, saved])
                cleanup_failed = cleanup_code != 0
                if cleanup_failed:
                    logger.warning("FRR temporary file cleanup returned %s for node=%s", cleanup_code, node_id)
            except Exception as cleanup_exc:  # noqa: BLE001 - cleanup must not mask apply/rollback
                cleanup_failed = True
                logger.warning("FRR temporary file cleanup failed for node=%s: %s", node_id, type(cleanup_exc).__name__)
            if not had_vtysh and not applied:
                try:
                    cleanup_code, _ = self._exec(container, ["rm", "-f", vtysh_config])
                    cleanup_failed |= cleanup_code != 0
                    if cleanup_code:
                        logger.warning("FRR vtysh cleanup returned %s for node=%s", cleanup_code, node_id)
                except Exception as cleanup_exc:  # noqa: BLE001 - cleanup must not mask apply/rollback
                    cleanup_failed = True
                    logger.warning("FRR vtysh cleanup failed for node=%s: %s", node_id, type(cleanup_exc).__name__)
            if cleanup_failed and applied:
                result["cleanup_verified"] = False

    @push_strategy("bird-birdc")
    def _push_bird(self, node_id: str, container, config: str) -> dict:
        """Validate with ``bird -p`` before touching /etc/bird.conf, then reload with
        ``birdc configure``; a failed reload puts the previous file back."""
        spec = KINDS["bird"]
        birdc = list(spec.console_cmd)
        temporary = f".netgeo-{uuid.uuid4().hex}.conf"
        staged, saved = f"/etc/{temporary}", f"/etc/{temporary}.backup"
        moved = had_original = False
        try:
            with io.BytesIO() as archive:
                with tarfile.open(fileobj=archive, mode="w") as tar:
                    payload = config.encode()
                    info = tarfile.TarInfo(temporary)
                    info.size = len(payload)
                    info.mode = 0o600
                    tar.addfile(info, io.BytesIO(payload))
                if not container.put_archive("/etc", archive.getvalue()):
                    raise RuntimeError("BIRD configuration upload failed")
            if self._exec(container, [a.format(path=staged) for a in spec.validate_cmd])[0]:
                raise RuntimeError("BIRD rejected configuration")
            had_original = self._exec(container, ["test", "-f", BIRD_CONF])[0] == 0
            if had_original and self._exec(container, ["cp", "-p", BIRD_CONF, saved])[0]:
                raise RuntimeError("BIRD configuration backup failed")
            if self._exec(container, ["mv", staged, BIRD_CONF])[0]:
                raise RuntimeError("BIRD configuration staging failed")
            moved = True
            code, output = self._exec(container, [*birdc, "configure"])
            if code or not ("Reconfigured" in output or "Reconfiguration in progress" in output):
                raise RuntimeError("BIRD rejected configuration")
            if self._exec(container, [*birdc, "show", "status"])[0]:
                raise RuntimeError("BIRD running state verification failed")
            return {"applied": True, "verified": True}
        except Exception:
            if moved:
                restore = ["mv", saved, BIRD_CONF] if had_original else ["rm", "-f", BIRD_CONF]
                if self._exec(container, restore)[0] == 0:
                    self._exec(container, [*birdc, "configure"])
            raise
        finally:
            self._exec(container, ["rm", "-f", staged, saved])

    @staticmethod
    def _vyos_script(config: str) -> str:
        """vbash script that loads ``set``/``delete`` lines. The text runs as shell, so anything
        but plain config lines is refused up front (no quoting rules to get wrong)."""
        lines = [ln.strip() for ln in config.splitlines()]
        lines = [ln for ln in lines if ln and not ln.startswith("#")]
        for ln in lines:
            if not re.fullmatch(_VYOS_LINE, ln) or ln.count("'") % 2:
                raise ValueError("VyOS configuration accepts only plain set/delete lines")
        if not lines:
            raise ValueError("VyOS configuration has no set/delete lines")
        # Failure paths follow docs.vyos.io/en/1.5/cli.html ("exit discard", commit, save).
        # UNVERIFIED on a live VyOS: that a failed commit/save makes these `||` branches fire.
        return "\n".join([
            "#!/bin/vbash",
            "source /opt/vyatta/etc/functions/script-template",
            "configure", *lines,
            "commit || { exit discard; exit 1; }",
            "save || { exit; exit 1; }",
            "exit", ""])

    @push_strategy("vyos-vbash")
    def _push_vyos(self, node_id: str, container, config: str) -> dict:
        """Wait for systemd to finish booting, then run the vbash script under ``vyattacfg``
        (the group the VyOS docs use for config scripts): configure, set..., commit, save."""
        script = self._vyos_script(config)
        for _ in range(int(KINDS["vyos"].boot_timeout_s / 0.5)):
            _, state = self._exec(container, ["systemctl", "is-system-running"])
            if state.strip() in ("running", "degraded"):  # degraded = booted with a failed unit
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("VyOS did not finish booting")
        name = f".netgeo-{uuid.uuid4().hex}.sh"
        staged = f"/tmp/{name}"
        try:
            with io.BytesIO() as archive:
                with tarfile.open(fileobj=archive, mode="w") as tar:
                    payload = script.encode()
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    info.mode = 0o700
                    tar.addfile(info, io.BytesIO(payload))
                if not container.put_archive("/tmp", archive.getvalue()):
                    raise RuntimeError("VyOS configuration upload failed")
            if self._exec(container, ["sg", "vyattacfg", "-c", f"/bin/vbash {staged}"])[0]:
                raise RuntimeError("VyOS rejected configuration")
            return {"applied": True, "saved": True}
        finally:
            self._exec(container, ["rm", "-f", staged])

    @staticmethod
    def _srl_lines(config: str) -> list[str]:
        """The `set /` / `delete /` lines of ``config``: comments and blanks dropped, anything
        else refused up front (see ``_SRL_LINE``)."""
        lines = [ln.strip() for ln in config.splitlines()]
        lines = [ln for ln in lines if ln and not ln.startswith("#")]
        for ln in lines:
            if not re.fullmatch(_SRL_LINE, ln) or ln.count('"') % 2:
                raise ValueError("SR Linux configuration accepts only plain set/delete lines")
        if not lines:
            raise ValueError("SR Linux configuration has no set/delete lines")
        return lines

    def _srl_session(self, container, lines: list[str]) -> tuple[int, str]:
        """Run ``lines`` through ``sr_cli -ed`` (containerlab's candidate-mode script entry) from
        a private file inside the container, and remove the file again."""
        name = f".netgeo-{uuid.uuid4().hex}.cli"
        staged = f"/tmp/{name}"
        try:
            with io.BytesIO() as archive:
                with tarfile.open(fileobj=archive, mode="w") as tar:
                    payload = "\n".join(lines).encode() + b"\n"
                    info = tarfile.TarInfo(name)
                    info.size = len(payload)
                    info.mode = 0o600
                    tar.addfile(info, io.BytesIO(payload))
                if not container.put_archive("/tmp", archive.getvalue()):
                    raise RuntimeError("SR Linux configuration upload failed")
            return self._exec(container, ["bash", "-c", f"timeout {SRL_CLI_TIMEOUT_S} {SRL_CLI} -ed < {staged}"])
        finally:
            self._exec(container, ["rm", "-f", staged])

    def _srl_wait_ready(self, container, _retry: bool = True) -> None:
        """Block until the management server runs and has loaded its startup configuration.

        Many nodes may boot at once (3 boot in ~60 s, one after the other ~115 s), so the poll is cheap: the
        ready-file `cat` first, the ~1 s `sr_cli` probe only once that is true. A node whose own first
        commit failed (busy host) is restarted once, still before any data port is attached."""
        if container.id in self._srl_ready:
            return
        for _ in range(int(KINDS["srl"].boot_timeout_s / 0.5)):
            if "loaded initial configuration" in self._exec(container, ["cat", _SRL_READY_FILE])[1] and (
                    "running" in self._exec(container, ["timeout", "10", SRL_CLI, "-d", _SRL_MGMT_STATE])[1]):
                if _SRL_BOOT_COMMIT_FAILED in self._exec(container, ["grep", "-h", _SRL_BOOT_COMMIT_FAILED, _SRL_MGMT_LOG])[1]:
                    if not _retry:
                        raise RuntimeError("SR Linux's first commit failed while booting twice (is the host too busy?): "
                                           "remove the node and start it again")
                    logger.warning("SR Linux first commit failed on %s: restarting it once", container.name)
                    self._exec(container, ["rm", "-f", _SRL_READY_FILE, _SRL_MGMT_LOG])  # else the old files pass the retry at once
                    try:
                        container.restart(timeout=5)
                    except APIError:  # live: netavark fails to delete eth0 (SR Linux already tore it down) yet leaves the node stopped
                        container.reload()
                        if container.status != "running":
                            container.start()
                    return self._srl_wait_ready(container, _retry=False)
                self._srl_ready.add(container.id)
                return
            time.sleep(0.5)
        raise RuntimeError("SR Linux did not finish booting")

    @staticmethod
    def _srl_reason(code: int, out: str) -> str:
        """The CLI's own first error line (e.g. ``At line 24: Parsing error: ...``), bounded: it
        quotes only the user's pushed config and the device's model, so it is safe to show."""
        if code == 124:  # coreutils timeout
            return f"sr_cli did not return within {SRL_CLI_TIMEOUT_S} s"
        lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
        return next((ln for ln in lines if _SRL_ERROR.search(ln)), lines[0] if lines else "no output")[:300]

    @push_strategy("srl-sr_cli")
    def _push_srl(self, node_id: str, container, config: str) -> dict:
        """Wait for the management server, dry-run the lines with ``commit validate`` (then
        ``discard now``), and only if that is clean load them again and ``commit now``."""
        lines = self._srl_lines(config)
        self._srl_wait_ready(container)
        try:
            code, out = self._srl_session(container, [*lines, "commit validate", "discard now"])
            if code or _SRL_ERROR.search(out):
                raise RuntimeError(f"SR Linux rejected configuration: {self._srl_reason(code, out)}")
            code, out = self._srl_session(container, [*lines, "commit now"])
            if code or _SRL_ERROR.search(out) or _SRL_COMMITTED not in out:
                raise RuntimeError(f"SR Linux commit failed: {self._srl_reason(code, out)}")
        except Exception:
            try:  # a failed commit leaves the shared candidate behind
                self._exec(container, ["bash", "-c", f"timeout 30 {SRL_CLI} -ed discard now"])
            except Exception:  # noqa: BLE001 - cleanup must not mask the push failure
                logger.warning("SR Linux candidate discard failed for node=%s", node_id)
            raise
        return {"applied": True, "validated": True}

    @push_strategy("eos-cli")
    def _push_eos(self, node_id: str, container, config: str) -> dict:
        """Merge the lines into the running config with ``copy file: running-config``, then save.
        UNTESTED on a live cEOS: commands per Arista's CLI guide."""
        lines = [ln.rstrip() for ln in config.splitlines() if ln.strip()]
        if not lines or any(_EOS_REFUSED.match(ln) or any(ord(c) < 32 for c in ln) for ln in lines):
            raise ValueError("EOS configuration accepts only configuration lines (no shell or script commands)")
        cli = list(KINDS["eos"].console_cmd)
        for _ in range(int(KINDS["eos"].boot_timeout_s / 2)):
            if self._exec(container, [*cli, "-c", "show version"])[0] == 0:
                break
            time.sleep(2)
        else:
            raise RuntimeError("EOS did not finish booting")
        staged = f"/tmp/.netgeo-{uuid.uuid4().hex}.cfg"
        try:
            self._put_file(container, staged, "\n".join(lines) + "\n")
            code, out = self._exec(container, [*cli, "-c", f"copy file:{staged} running-config"])
            if code or re.search(r"(?m)^\s*(%|>.*(invalid|incomplete))", out, re.IGNORECASE):
                raise RuntimeError("EOS rejected configuration")
            if self._exec(container, [*cli, "-c", "write memory"])[0]:
                raise RuntimeError("EOS could not save the configuration")
            return {"applied": True, "saved": True}
        finally:
            self._exec(container, ["rm", "-f", staged])

    async def command(self, node_id: str, command: str) -> str:
        return await asyncio.to_thread(self._command, node_id, command)

    def _command(self, node_id: str, command: str) -> str:
        if not command.strip() or len(command) > 4096 or any(c in command for c in "\r\n\x00"):
            raise ValueError("one nonempty console command per request is required")
        if shell_escape_attempt(command):
            raise ValueError("shell escapes are not available from the console")
        container = self._owned_container(node_id, kind=routing_kinds())
        kind = container.labels["netgeo.kind"]
        code, output = self._exec(container, KINDS[kind].oneshot_argv(command))
        if code:
            raise RuntimeError(f"{kind.upper()} console command failed")
        return output

    def netns_pid(self, node_id: str) -> int:
        """Host pid whose network namespace is this node's, for a VM link (tap). Routing kinds that take any
        interface name, and SR Linux (the tap carries its port's Linux name, made once it is ready: ports present
        while it boots crash its datapath). cEOS and OVS attach their ports themselves."""
        kinds = tuple(k for k in routing_kinds() if not KINDS[k].port_name or k == "srl")
        container = self._owned_container(node_id, kind=kinds)
        if container.labels.get("netgeo.kind") == "srl":
            self._srl_wait_ready(container)
        return int(((container.attrs or {}).get("State") or {}).get("Pid") or 0)

    async def open_pty(self, node_id: str, cols: int = 80, rows: int = 24) -> PtyExec:
        """Interactive ``vtysh`` (``birdc`` for bird) on a real PTY, behind the same lease/ownership checks."""
        def open_() -> PtyExec:
            container = self._owned_container(node_id, kind=routing_kinds())
            spec = KINDS[container.labels["netgeo.kind"]]
            shell = list(spec.pty_cmd or spec.console_cmd)
            return PtyExec.open(container.id, shell, cols, rows, unix_connector(SOCKET_PATH))

        return await asyncio.to_thread(open_)

    async def wire_link(self, link: LinkModel, a: InterfaceModel, b: InterfaceModel,
                        segment_addresses: dict[str, str] | None = None) -> None:
        """``segment_addresses`` maps node id to the ``ip/prefix`` it takes in the shared
        OVS segment this link joins (see ``ip_alloc.segment_plan``)."""
        client = self._get_client()
        cidr, gateway, ip_a, ip_b = link_subnet(link.id)
        container_a = client.containers.get(f"{CONTAINER_PREFIX}{a.node_id}")
        container_b = client.containers.get(f"{CONTAINER_PREFIX}{b.node_id}")
        ends = ((container_a, a, ip_a), (container_b, b, ip_b))
        names = [self._linux_name(c, e.name) for c, e, _ in ends]  # refuse a bad port name before attaching anything
        network = client.networks.create(
            f"{LINK_NETWORK_PREFIX}{link.id}",
            driver="bridge",
            labels={**self._labels, "netgeo.link": link.id},
            ipam={"Config": [{"Subnet": cidr, "Gateway": gateway}]},
            options={"no_default_route": "true"},  # the bridge's gateway is not a lab router: a default via it shadows the lab's 0/0
        )
        for (container, _, ip), name in zip(ends, names):
            await self._connect(network, container, name, ip)
        if any(self._port_kind(c) for c, _, _ in ends):
            self._srl_links.add(link.id)
            for container, _, ip in ends:
                if not self._port_kind(container):
                    await asyncio.to_thread(self._tx_off, container, ip)
        # An ovs endpoint is a switch port, not an L3 interface: hand its new
        # interface to br0. FRR endpoints are untouched.
        for container, node_id, address in ((container_a, a.node_id, ip_a), (container_b, b.node_id, ip_b)):
            if (container.labels or {}).get("netgeo.kind") == "ovs":
                await asyncio.to_thread(self._ovs_add_port, node_id, address)
            elif node_id in (segment_addresses or {}):
                await asyncio.to_thread(self._add_segment_address, node_id, address, segment_addresses[node_id])

    @staticmethod
    def _linux_name(container, port: str) -> str | None:
        """The Linux interface name a kind demands for data port ``port`` (SR Linux: ``e1-N``),
        or None when podman's own ``ethN`` will do."""
        spec = KINDS.get((container.labels or {}).get("netgeo.kind", ""))
        return spec.port_name(port) if spec and spec.port_name else None

    async def _connect(self, network, container, linux_name: str | None, ip: str) -> None:
        """Attach ``container`` to a link network at ``ip``. A kind that names its own ports
        (SR Linux) only sees them under those Linux names, so the interface is created with
        ``linux_name``; podman-py's ``connect`` cannot name the interface, hence the libpod
        request it would send plus ``interface_name``."""
        if linux_name is None:
            network.connect(container, ipv4_address=ip)
            return
        # Hot-plug only once SR Linux is up: ports present while it boots crash its datapath
        # (sr_xdp_lc SRL_ASSERT in pkt_buf.c, live-proved); ports added afterwards are picked up.
        if (container.labels or {}).get("netgeo.kind") == "srl":
            await asyncio.to_thread(self._srl_wait_ready, container)
        response = self._get_client().api.post(
            f"/networks/{network.name}/connect",
            data=json.dumps({"container": container.id, "static_ips": [ip], "interface_name": linux_name}),
            headers={"Content-type": "application/json"},
        )
        response.raise_for_status()

    @staticmethod
    def _port_kind(container) -> bool:
        """True for a kind that names its own data ports (SR Linux)."""
        spec = KINDS.get((container.labels or {}).get("netgeo.kind", ""))
        return bool(spec and spec.port_name)

    def _tx_off(self, container, address: str) -> None:
        """Turn TX checksum offload off on the container interface that carries ``address``."""
        interface = self._interface_by_address(container, address)
        for argv in (["ethtool", "-K", interface, "tx", "off"], ["python3", "-c", _TX_OFF_PY, interface]):
            if self._exec(container, argv)[0] == 0:
                return
        # ponytail: best effort, an image with neither tool (BIRD, OVS) keeps TCP to SR Linux broken
        logger.warning("TX checksum offload left on for %s on %s: no ethtool or python3", interface, container.name)

    def _tx_off_links(self, container) -> None:
        """Redo :meth:`_tx_off` for this container's SR Linux links; a restart recreates the
        interfaces (and may change their addresses), and with it the offload setting."""
        if not self._srl_links or self._port_kind(container):
            return
        container.reload()
        networks = (container.attrs.get("NetworkSettings") or {}).get("Networks") or {}
        for link_id in self._srl_links:
            address = (networks.get(f"{LINK_NETWORK_PREFIX}{link_id}") or {}).get("IPAddress")
            if address:
                self._tx_off(container, address)

    def _add_segment_address(self, node_id: str, link_address: str, cidr: str) -> None:
        # Added beside the link /29 (podman needs that subnet per link network, and
        # capture_interface finds the interface by it); the /29 stays, unused.
        container = self._owned_container(node_id, kind=routing_kinds())
        interface = self._interface_by_address(container, link_address)
        if self._exec(container, ["ip", "addr", "add", cidr, "dev", interface])[0]:
            raise RuntimeError("OVS segment address setup failed")

    def _ovs_add_port(self, node_id: str, address: str) -> None:
        container = self._owned_container(node_id, kind="ovs")
        for _ in range(int(KINDS["ovs"].boot_timeout_s / 0.5)):  # ovsdb-server/ovs-vswitchd come up a moment after start
            if self._exec(container, ["ovs-vsctl", "--timeout=2", "br-exists", "br0"])[0] == 0:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("OVS bridge br0 did not become ready")
        interface = self._interface_by_address(container, address)
        # A switch port must not answer for itself at L3.
        # ponytail: ports are not removed in destroy_link; a stale port is
        # harmless (lab teardown removes the container) and add-port is --may-exist.
        for argv in (["ip", "addr", "flush", "dev", interface],
                     ["ovs-vsctl", "--timeout=10", "--may-exist", "add-port", "br0", interface]):
            if self._exec(container, argv)[0]:
                raise RuntimeError("OVS port attach failed")

    @classmethod
    def _interface_by_address(cls, container, address: str) -> str:
        code, output = cls._exec(container, ["ip", "-4", "addr", "show"])
        if code:
            raise RuntimeError("container interface discovery failed")
        current = None
        for line in output.splitlines():
            match = re.match(r"^\d+: ([^:@]+)(?:@[^:]+)?:", line)
            if match:
                current = match.group(1)
            if current and re.search(rf"\binet {re.escape(address)}/\d+\b", line):
                if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", current):
                    break
                return current
        raise RuntimeError("container interface for link address unavailable")

    async def destroy_link(self, link_id: str) -> None:
        client = self._get_client()
        self._srl_links.discard(link_id)
        network_name = f"{LINK_NETWORK_PREFIX}{link_id}"
        try:
            network = client.networks.get(network_name)
        except NotFound:
            return
        # The network's own "containers" field (libpod inspect) is not
        # reliably populated on every podman version/timing (see
        # test_link_e2e.py's CI regression) — ask each container directly
        # instead, via its own NetworkSettings.Networks, which is stable.
        for container in client.containers.list(all=True, sparse=False):
            if network_name in ((container.attrs.get("NetworkSettings") or {}).get("Networks") or {}):
                try:
                    network.disconnect(container, force=True)
                except (NotFound, APIError):
                    pass
        # Do not swallow a genuine removal failure (e.g. still in use because
        # a disconnect above silently failed) — that hid this exact bug.
        try:
            network.remove()
        except NotFound:
            pass

    async def status(self, node_id: str) -> EmulationStatus:
        client = self._get_client()
        try:
            container = client.containers.get(f"{CONTAINER_PREFIX}{node_id}")
        except NotFound:
            return EmulationStatus.ABSENT
        container.reload()
        return EmulationStatus.RUNNING if container.status == "running" else EmulationStatus.STOPPED

    async def ping(self, node_id: str, dest_ip: str, count: int = 4) -> dict:
        client = self._get_client()
        try:
            container = client.containers.get(f"{CONTAINER_PREFIX}{node_id}")
        except NotFound:
            raise NotFound(f"no running container for node {node_id!r}") from None
        # demux=True: exec_run's combined-stream bytes are docker/podman's
        # multiplexed frame format (8-byte binary header per chunk) — decoding
        # that as UTF-8 text corrupts/crashes on the header bytes. demux gives
        # back already-deframed (stdout, stderr).
        _exit_code, (stdout, _stderr) = container.exec_run(
            ["ping", "-c", str(count), "-W", "2", dest_ip], demux=True
        )
        self._reap_exec_conmon(container)
        text = (stdout or b"").decode(errors="replace")
        return _parse_busybox_ping(text, count)

    async def link_address(self, node_id: str, link_id: str) -> str:
        """Read the address Podman actually assigned to this link endpoint."""
        def read() -> str:
            container = self._owned_container(node_id, kind=routing_kinds())
            container.reload()
            network = ((container.attrs.get("NetworkSettings") or {}).get("Networks") or {}).get(
                f"{LINK_NETWORK_PREFIX}{link_id}", {}
            )
            address = network.get("IPAddress")
            if not address:
                raise RuntimeError("emulation link address unavailable")
            return address

        return await asyncio.to_thread(read)

    def capture_interface(self, node_id: str, link_id: str) -> str:
        """Resolve a stored link to the actual interface in its owned container."""
        container = self._owned_container(node_id)
        container.reload()
        network = ((container.attrs.get("NetworkSettings") or {}).get("Networks") or {}).get(
            f"{LINK_NETWORK_PREFIX}{link_id}", {}
        )
        address = network.get("IPAddress")
        if not address:
            raise ValueError("interface is not attached to this node and link")
        network = self._get_client().networks.get(f"{LINK_NETWORK_PREFIX}{link_id}")
        labels = (network.attrs or {}).get("labels") or (network.attrs or {}).get("Labels") or {}
        if any(labels.get(k) != v for k, v in {**self._labels, "netgeo.link": link_id}.items()):
            raise PermissionError("link ownership mismatch")
        return self._interface_by_address(container, address)

    def capture_pcap(self, node_id: str, interface: str, path: str, duration: int) -> bytes:
        with PodmanClient(base_url=f"unix://{SOCKET_PATH}", timeout=duration + 5) as client:
            container = self._owned_container(node_id, client)
            try:
                # No user-supplied command, filter, path, or interface reaches exec.
                code, _ = self._exec(container, [
                    "timeout", "-s", "INT", str(duration), "tcpdump", "-i", interface,
                    "-s", "160", "-c", "256", "-U", "-w", path,
                ])
                if code not in (0, 124):
                    raise RuntimeError("tcpdump capture failed")
                code, data = container.exec_run(["head", "-c", "65537", path], demux=True)
                self._reap_exec_conmon(container)
                payload = data[0] if isinstance(data, tuple) else data
                if code or not isinstance(payload, bytes) or len(payload) > 65536 or payload[:4] not in (
                    b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4",
                ):
                    raise RuntimeError("bounded PCAP result unavailable")
                return payload
            finally:
                try:
                    self._exec(container, ["rm", "-f", path])
                except Exception:  # noqa: BLE001 - best-effort cleanup; any podman/exec error is logged, never masks the result
                    logger.warning("capture file cleanup failed for node=%s", node_id)

    def stop_capture(self, node_id: str, path: str) -> None:
        """Signal only the tcpdump process for this internal capture path."""
        with PodmanClient(base_url=f"unix://{SOCKET_PATH}", timeout=5) as client:
            container = self._owned_container(node_id, client)
            code, output = self._exec(container, ["ps", "-o", "pid,args"])
            if code:
                raise RuntimeError("capture process inspection failed")
            for line in output.splitlines():
                fields = line.strip().split(None, 1)
                if len(fields) == 2 and fields[0].isdigit() and "tcpdump" in fields[1].split() and path in fields[1].split():
                    self._exec(container, ["kill", "-INT", fields[0]])
            self._exec(container, ["rm", "-f", path])

    async def attach_console(self, node_id: str):
        raise NotImplementedError("attach_console lands with ws.py wiring")
