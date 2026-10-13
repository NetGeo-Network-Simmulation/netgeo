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
FRR_CAPTURE_IMAGE = "localhost/netgeo/frr-capture:10.7.0"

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
    port_name: Callable[[str], str] | None = None  # native port name -> in-container Linux interface name; None = podman's ethN

    @property
    def requires_ack(self) -> bool:
        """EULA-class images are usable only after the user acknowledged the EULA (BYOI)."""
        return self.license_class == "eula"

    def oneshot_argv(self, command: str) -> list[str]:
        # birdc (no flag) joins its arguments back into one command line.
        extra = [self.oneshot_flag, command] if self.oneshot_flag else command.split()
        return [*self.console_cmd, *extra]


KINDS: dict[str, KindSpec] = {
    "frr": KindSpec(
        image="quay.io/frrouting/frr:10.7.0",
        license_class="free",
        bundlable=True,
        mem_limit_mb=96,
        caps=["NET_ADMIN", "NET_RAW", "SYS_ADMIN"],
        console_cmd=("vtysh",),
        oneshot_flag="-c",
        push_strategy="frr-vtysh",
        capture_image=FRR_CAPTURE_IMAGE,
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
    # Built locally from packaging/nos/bird/Containerfile (BIRD 3.1.4, GPLv2+).
    # NET_ADMIN syncs routes to the kernel, NET_RAW covers OSPF's raw sockets.
    "bird": KindSpec(
        image="localhost/netgeo/bird:3.1.4",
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
}


def routing_kinds() -> tuple[str, ...]:
    """Kinds that are L3 routers with an in-container shell: they take pings, config
    pushes and a console. Anything else (ovs) is a switch with no IP of its own."""
    return tuple(name for name, spec in KINDS.items() if spec.push_strategy)


ROUTING_KINDS = routing_kinds()  # built-ins only; use routing_kinds() when kinds can be added


def is_routing(nos) -> bool:
    spec = KINDS.get(str(nos))
    return bool(spec and spec.push_strategy)
