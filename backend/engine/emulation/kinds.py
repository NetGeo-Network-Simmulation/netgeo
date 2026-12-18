"""Registry of NOS kinds emulation is allowed to spawn.

A kind not listed here does not exist as far as NetGeo is concerned — that is
the license guard, not a runtime blocklist (see test_kinds.py). EULA-gated
images (vJunos, cEOS-lab, cRPD, RouterOS CHR) get added later
with ``bundlable=False``: NetGeo validates they're already present locally but
never pulls them itself. SR Linux (``srl``) is the first such kind.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

BIRD_SOCKET = "/run/bird.ctl"  # explicit in the entrypoint, so birdc never guesses

# Built locally from packaging/nos/frr-capture/Containerfile. Never pulled by NetGeo.
FRR_CAPTURE_IMAGE = "localhost/netgeo/frr-capture:10.7.1"

# Host AppArmor profiles attach by exact path, to container processes as well: Ubuntu 26.04 ships them for
# /usr/lib/frr/{staticd,bgpd,ospfd,ldpd,...} and /usr/bin/tcpdump, and they refuse every signal from the rest
# of the container, so `frrinit.sh stop` and capture's `timeout` cannot stop those processes (CI proof,
# 18 Dec). Each runs as `<name>.ng` behind a symlink instead; the exec'd path no longer matches, and the
# container keeps rootless podman's own confinement.
# `tcpdum[p]`: a glob, so this command line does not itself read as a tcpdump process in `ps`.
_UNPROFILE = ('for f in /usr/lib/frr/*d /usr/bin/tcpdum[p]; do [ -f "$f" ] && [ ! -L "$f" ] && '
              'mv "$f" "$f.ng" && ln -s "${f##*/}.ng" "$f"; done; ')
# Registry images are pinned by manifest-list digest (the tag is kept for humans only; the
# runtime resolves the digest), so a re-pushed or hijacked tag cannot swap the image that gets
# NET_ADMIN/NET_RAW/SYS_ADMIN. Digest = `Docker-Content-Digest` of quay.io .../frr:10.7.1
# (application/vnd.docker.distribution.manifest.list.v2+json), checked 2026-10-25.
# Bumping FRR = change tag AND digest together.
FRR_IMAGE = "quay.io/frrouting/frr:10.7.1@sha256:e995beaa50fdc9edb35eadcfefa29b7f062cc06f2b812613789b68fa541554d2"

_SRL_PORT = re.compile(r"ethernet-(\d+)/(\d+)(?:/(\d+))?")


def srl_port_name(name: str) -> str:
    """Linux interface SR Linux maps to a CLI port: ``ethernet-1/3`` -> ``e1-3``, breakout
    ``ethernet-1/3/2`` -> ``e1-3-2`` (containerlab kinds/srl page: ports are `e1-N`; the breakout form
    is UNVERIFIED, nothing here can run a breakout port). Takes
    the native name (``app.services.ifnames``); anything else is not a data port."""
    m = _SRL_PORT.fullmatch(name)
    if not m:
        raise ValueError(f"SR Linux data port must be named ethernet-<slot>/<port>, got {name!r}")
    return "e" + "-".join(g for g in m.groups() if g)


_EOS_PORT = re.compile(r"Ethernet(\d+(?:/\d+){0,2})")


def eos_port_name(name: str) -> str:
    """Linux interface cEOS-lab maps to a data port with INTFTYPE=eth: ``Ethernet1`` -> ``eth1``,
    ``Ethernet1/1`` -> ``eth1_1`` (containerlab kinds/ceos page; UNVERIFIED live)."""
    m = _EOS_PORT.fullmatch(name)
    if not m:
        raise ValueError(f"Arista EOS data port must be named Ethernet<n>, got {name!r}")
    return "eth" + m[1].replace("/", "_")


SRL_TOPOLOGY_PATH = "/tmp/topology.yml"  # where sr_linux reads its chassis definition (containerlab mounts it there)
SRL_LICENSE_PATH = "/opt/srlinux/etc/license.key"  # where sr_linux reads a Nokia licence (containerlab nodes/srl)
SRL_DEFAULT_TYPE = "ixr-d3l"  # what the image runs when no topology file is given (measured: "7220 IXR-D3L")


@dataclass(frozen=True, slots=True)
class SrlChassis:
    """One SR Linux ``type`` (containerlab's name for it). ``topology`` is the body of the file
    sr_linux reads from ``SRL_TOPOLOGY_PATH`` (minus ``base_mac``); the numbers are Nokia's
    chassis/card/MDA ids, copied from containerlab ``nodes/srl/topology/*.yml`` (BSD-3-Clause,
    (c) Nokia). ``ipvpn``: the platform has the ``ipvpn`` feature, so ``bgp-ipvpn`` and
    ``l3vpn-ipv4-unicast`` commit (SR Linux 26.7 VPN Services Guide, 'IP-VPN services are
    supported on 7250 IXR Gen 2, Gen 2c+, Gen 3 and 7730 SXR'). ``licensed``: sr_linux refuses
    to run it without a Nokia licence file."""

    topology: dict
    ipvpn: bool = False
    licensed: bool = False


def _fixed(chassis: int, cpm: int, card: int, mda: int, **kw) -> SrlChassis:
    return SrlChassis({"modular": False, "chassis_configuration": {"chassis_type": chassis, "cpm_card_type": cpm},
                       "slot_configuration": {1: {"card_type": card, "mda_type": mda}}}, **kw)


def _modular(name: str, mode: str, imm: str, card: int, mda: int) -> SrlChassis:
    return SrlChassis({"modular": True, "chassis_name": name, "chassis_mode": mode, "cpm": "cpm4-ixr", "imm": imm,
                       "chassis_configuration": {"chassis_type": 68, "cpm_card_type": 184},
                       "slot_configuration": {1: {"card_type": card, "mda_type": mda}}}, ipvpn=True, licensed=True)


# MEASURED (rootless podman 5.8.7, image 26.7.2, no licence): every 7220 IXR-D type below boots and
# reports its own platform; none of them has `ipvpn` (commit refuses l3vpn-ipv4-unicast). The 7250
# types are the IP-VPN ones per Nokia's docs, but sr_app_mgr kills the whole node ("killing all apps
# since license is in violation", read in the node's log for ixr-6, ixr-6e and ixr-6e-gen3) without a
# licence, so they were never seen running: UNVERIFIED live. ixr-10 and the 7220 IXR-H* types also
# exit at start-up for a reason that was not read, and are left out.
SRL_CHASSIS: dict[str, SrlChassis] = {
    "ixr-d1": _fixed(64, 175, 175, 196),
    "ixr-d2": _fixed(65, 176, 176, 195),
    "ixr-d2l": _fixed(72, 187, 187, 208),
    "ixr-d3": _fixed(66, 177, 177, 194),
    "ixr-d3l": _fixed(73, 188, 188, 202),
    "ixr-d4": _fixed(78, 189, 189, 210),
    "ixr-d5": _fixed(71, 190, 190, 201),
    "ixr-6": _fixed(42, 69, 127, 36, ipvpn=True, licensed=True),
    "ixr-6e": _modular("7250 IXR-6e-gen2cp", "GEN2CP_ONLY", "imm36-400g-qsfpdd", 182, 199),
    "ixr-6e-gen3-qsfpdd": _modular("7250 IXR-6e-gen3", "GEN3_ONLY", "imm3-36-800g-qsfpdd", 52, 11),
}


def srl_chassis(nos_type: str | None) -> SrlChassis:
    """The chassis for a node's ``nos_type`` (None = what the image runs by default)."""
    try:
        return SRL_CHASSIS[nos_type or SRL_DEFAULT_TYPE]
    except KeyError:
        raise ValueError(f"unknown SR Linux type {nos_type!r}; one of {', '.join(SRL_CHASSIS)}") from None


def check_nos_type(nos: str, nos_type: str | None) -> None:
    """Raise ValueError unless ``nos_type`` (a node's optional hardware variant) is valid for ``nos``."""
    if nos_type is None:
        return
    if nos != "srl":
        raise ValueError(f"nos_type is only defined for srl, not {nos!r}")
    srl_chassis(nos_type)


def srl_topology(nos_type: str | None, node_id: str) -> str:
    """Content of ``SRL_TOPOLOGY_PATH`` for a node: its chassis plus a base MAC derived from the node
    id (locally administered, unicast), so two SR Linux nodes never share one."""
    import hashlib

    import yaml

    digest = hashlib.sha256(node_id.encode()).digest()
    mac = ":".join(f"{b:02x}" for b in (0x1A, 0xB0, *digest[:4]))
    topo = dict(srl_chassis(nos_type).topology)
    topo["chassis_configuration"] = {**topo["chassis_configuration"], "base_mac": mac}
    return yaml.safe_dump(topo, sort_keys=False)


# Op-mode one-shot for VyOS: `run "$@"` keeps the user's words as arguments, never shell text.
# UNVERIFIED on a live VyOS: script-template/`run` per docs.vyos.io/en/1.5/automation/command-scripting.html.
VYOS_OPMODE = ("vbash", "-c", 'source /opt/vyatta/etc/functions/script-template; run "$@"', "netgeo")


@dataclass(frozen=True, slots=True)
class KindSpec:
    """Everything the adaptor needs to know about a kind, so it never branches on a name.

    A routing kind (takes config pushes and a console) sets ``push_strategy`` to a key
    of ``podman_adaptor.PUSH_STRATEGIES`` and ``console_cmd`` to its CLI argv; a switch
    kind (ovs) leaves both empty. Adding a kind = one entry here + one push strategy.

    A ``requires_ack`` (EULA) kind has ``image=""``: it runs only the image the acting
    user registered and acknowledged (``app.services.byoi``), by ID, never pulled.
    """

    image: str
    license_class: Literal["free", "eula"]
    bundlable: bool
    mem_limit_mb: int
    caps: list[str] = field(default_factory=list)
    console_cmd: tuple[str, ...] = ()  # interactive CLI argv, also the prefix of one-shot commands
    oneshot_flag: str | None = None  # "-c" => [*console_cmd, "-c", cmd]; None => cmd words appended
    config_format: str = "cli"
    push_strategy: str | None = None
    validate_cmd: tuple[str, ...] = ()  # offline config check; "{path}" is the staged file
    devices: tuple[str, ...] = ()  # host devices handed to the container (e.g. /dev/net/tun)
    sysctls: dict[str, str] = field(default_factory=dict)
    boot_timeout_s: float = 10.0  # how long to wait for the NOS to become ready
    capture_image: str | None = None  # opt-in local image carrying tcpdump
    pty_cmd: tuple[str, ...] = ()  # interactive console argv when it differs from console_cmd
    privileged: bool = False  # only where the vendor docs require it (rootless: bounded by the user namespace)
    ro_binds: tuple[str, ...] = ()  # host paths bind-mounted read-only at the same path
    command: tuple[str, ...] = ()  # container start command, when the image's own CMD is not enough
    env: dict[str, str] = field(default_factory=dict)
    user: str | None = None  # "uid:gid" the container runs as
    start_after_links: bool = False  # the NOS only sees the ports that exist when it boots
    port_name: Callable[[str], str] | None = None  # native port name -> in-container Linux interface name; None = podman's ethN

    @property
    def requires_ack(self) -> bool:
        """EULA-class images are usable only after the user acknowledged the EULA (BYOI)."""
        return self.license_class == "eula"

    def oneshot_argv(self, command: str) -> list[str]:
        # birdc (no flag) joins its arguments back into one command line.
        extra = [self.oneshot_flag, command] if self.oneshot_flag else command.split()
        return [*self.console_cmd, *extra]


_CEOS_ENV = {"CEOS": "1", "EOS_PLATFORM": "ceoslab", "container": "docker", "ETBA": "1", "INTFTYPE": "eth",
             "SKIP_ZEROTOUCH_BARRIER_IN_SYSDBINIT": "1", "MAPETH0": "1", "MGMT_INTF": "eth0"}

KINDS: dict[str, KindSpec] = {
    "frr": KindSpec(
        image=FRR_IMAGE,
        license_class="free",
        bundlable=True,
        mem_limit_mb=96,
        caps=["NET_ADMIN", "NET_RAW", "SYS_ADMIN"],
        console_cmd=("vtysh",),
        oneshot_flag="-c",
        push_strategy="frr-vtysh",
        capture_image=FRR_CAPTURE_IMAGE,
        # The image's own CMD under tini, in a loop: `frrinit.sh stop` then restarts
        # the daemons in place (PodmanAdaptor._restart_ready), no container restart.
        command=("bash", "-c", _UNPROFILE + "while :; do /usr/lib/frr/docker-start; sleep 0.2; done"),
    ),
    # Built locally from packaging/nos/ovs/Containerfile (userspace netdev datapath,
    # so no kernel module). bundlable=False: NetGeo never pulls it. NET_ADMIN +
    # NET_RAW cover AF_PACKET ports; no SYS_ADMIN. /dev/net/tun is required even for
    # the netdev datapath: br0's own internal port is a tap, and without it
    # ovs-vswitchd fails to create the bridge at all (live-proved, rootless podman).
    "ovs": KindSpec(
        image="localhost/netgeo/ovs:2.17.12",
        license_class="free",
        bundlable=False,
        mem_limit_mb=128,
        caps=["NET_ADMIN", "NET_RAW"],
        devices=("/dev/net/tun",),
    ),
    # Built locally from packaging/nos/bird/Containerfile (BIRD 3.3.3 built from the upstream tarball, GPLv2+).
    # NET_ADMIN syncs routes to the kernel, NET_RAW covers OSPF's raw sockets.
    "bird": KindSpec(
        image="localhost/netgeo/bird:3.3.3",
        license_class="free",
        bundlable=False,
        mem_limit_mb=64,
        caps=["NET_ADMIN", "NET_RAW"],
        console_cmd=("birdc", "-s", BIRD_SOCKET),
        push_strategy="bird-birdc",
        validate_cmd=("bird", "-p", "-c", "{path}"),
    ),
    # Built locally from a user-supplied rolling ISO by packaging/nos/vyos/build.sh. Never
    # pulled, never bundled: binary redistribution rights are UNVERIFIED. The run flags
    # (privileged + /lib/modules) are the ones docs.vyos.io/en/1.5/installation/virtual/docker.html
    # runs it with; it boots systemd (/sbin/init), hence the long boot timeout.
    # UNVERIFIED: mem_limit_mb is a guess; VyOS publishes no container minimum.
    "vyos": KindSpec(
        image="localhost/netgeo/vyos:rolling",
        license_class="free",
        bundlable=False,
        mem_limit_mb=512,
        console_cmd=VYOS_OPMODE,
        pty_cmd=("su", "-", "vyos"),
        push_strategy="vyos-vbash",
        privileged=True,
        ro_binds=("/lib/modules",),
        boot_timeout_s=120.0,
    ),
    # Nokia SR Linux (NOT SR OS): bring-your-own-image only. No image tag here: the user
    # registers a local image and acknowledges its EULA (app.services.byoi), and the adaptor
    # runs that image ID, never pulling. The run recipe is containerlab's SR Linux node
    # (nodes/srl/srl.go): privileged, root, SRLINUX=1, six sysctls, the sr_linux start command
    # (the `touch /.dockerenv` is its fix for non-Docker runtimes), no extra devices. Its host
    # floor is SSSE3, 2 vCPU and 2 GB available memory, hence mem_limit_mb; boot_timeout_s is
    # its readiness budget. sr_cli is the CLI. Nothing here has run under rootless podman:
    # see packaging/nos/srl/README.md.
    "srl": KindSpec(
        image="",
        license_class="eula",
        bundlable=False,
        mem_limit_mb=2048,
        console_cmd=("sr_cli",),
        push_strategy="srl-sr_cli",
        privileged=True,
        user="0:0",
        env={"SRLINUX": "1"},
        command=("sudo", "-E", "bash", "-c", "touch /.dockerenv && /opt/srlinux/bin/sr_linux"),
        sysctls={
            "net.ipv4.ip_forward": "0",
            "net.ipv6.conf.all.disable_ipv6": "0",
            "net.ipv6.conf.all.accept_dad": "0",
            "net.ipv6.conf.default.accept_dad": "0",
            "net.ipv6.conf.all.autoconf": "0",
            "net.ipv6.conf.default.autoconf": "0",
        },
        boot_timeout_s=300.0,
        port_name=srl_port_name,
    ),
    # Arista cEOS-lab: bring-your-own-image only, like srl. Environment and start command are containerlab's
    # cEOS node (kinds/ceos page); it maps eth0 to Management0 and counts its ports once, at boot.
    # UNTESTED: never run here, no image was available. mem_limit_mb is a guess (Arista states no container figure).
    "eos": KindSpec(
        image="",
        license_class="eula",
        bundlable=False,
        mem_limit_mb=1536,
        console_cmd=("Cli", "-p", "15"),
        oneshot_flag="-c",
        push_strategy="eos-cli",
        privileged=True,
        env=_CEOS_ENV,
        command=("/sbin/init", *(f"systemd.setenv={k}={v}" for k, v in _CEOS_ENV.items())),
        boot_timeout_s=180.0,
        start_after_links=True,
        port_name=eos_port_name,
    ),
}


def routing_kinds() -> tuple[str, ...]:
    """Kinds that are L3 routers with an in-container shell: they take pings, config
    pushes and a console. Anything else (ovs) is a switch with no IP of its own."""
    return tuple(name for name, spec in KINDS.items() if spec.push_strategy)


ROUTING_KINDS = routing_kinds()  # built-ins only; use routing_kinds() when kinds can be added


def routing_kinds_text() -> str:
    """The routing kinds, for error messages: they follow KINDS instead of naming a stale subset."""
    return ", ".join(routing_kinds())


def is_routing(nos) -> bool:
    spec = KINDS.get(str(nos))
    return bool(spec and spec.push_strategy)
