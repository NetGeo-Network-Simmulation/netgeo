import pytest

from engine.emulation.kinds import (
    BIRD_SOCKET,
    KINDS,
    KindSpec,
    is_routing,
    routing_kinds,
)
from engine.emulation.podman_adaptor import PUSH_STRATEGIES
from engine.netstack.device import Device
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with

BLOCKED = ("cisco", "ios", "iol", "iou")


def test_frr_is_registered_and_free():
    assert "frr" in KINDS
    assert KINDS["frr"].license_class == "free"


def test_no_cisco_kind_registered():
    for name in KINDS:
        assert not any(term in name for term in BLOCKED), name


# --- declarative dispatch (slice 2.1) -----------------------------------------
def test_every_routing_kind_has_a_registered_push_strategy_and_console():
    assert routing_kinds() == ("frr", "bird", "vyos", "srl", "eos")
    for name in routing_kinds():
        assert KINDS[name].push_strategy in PUSH_STRATEGIES, name
        assert KINDS[name].console_cmd, name
    assert not is_routing("ovs") and not is_routing("nope")


def test_oneshot_argv_matches_what_the_adaptor_used_to_hardcode():
    assert KINDS["frr"].oneshot_argv("show ip route") == ["vtysh", "-c", "show ip route"]
    assert KINDS["bird"].oneshot_argv("show protocols all") == ["birdc", "-s", BIRD_SOCKET, "show", "protocols", "all"]
    assert KINDS["bird"].validate_cmd == ("bird", "-p", "-c", "{path}")
    assert KINDS["frr"].capture_image and KINDS["bird"].capture_image is None


def test_requires_ack_follows_license_class():
    for spec in KINDS.values():
        assert spec.requires_ack == (spec.license_class == "eula")
    assert KindSpec(image="x", license_class="eula", bundlable=False, mem_limit_mb=1).requires_ack


class _DummyBox(FakeContainer):
    def __init__(self):
        super().__init__("netgeo-d1", {"netgeo.managed": "true", "netgeo.project": "p",
                                       "netgeo.lab": "l", "netgeo.kind": "dummy"})
        self.execs = []

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        return 0, (b"ok\n", None)


async def test_a_new_kind_needs_one_spec_entry_and_one_push_strategy(monkeypatch):
    created = {}

    class Client(FakeClient):
        def create(self, image, name, labels, **kw):
            created.update(kw)
            return super().create(image, name, labels)

    pushed = []
    monkeypatch.setitem(KINDS, "dummy", KindSpec(
        image="localhost/netgeo/dummy:1", license_class="free", bundlable=False, mem_limit_mb=32,
        caps=["NET_ADMIN"], console_cmd=("dummyctl",), oneshot_flag="-x", push_strategy="dummy-push",
        devices=("/dev/net/tun",), sysctls={"net.ipv4.ip_forward": "1"}))
    monkeypatch.setitem(PUSH_STRATEGIES, "dummy-push",
                        lambda adaptor, node_id, container, config: pushed.append((node_id, config)) or {"applied": True})

    box = _DummyBox()
    adaptor = adaptor_with(Client([box]), lease_guard=lambda: True)

    assert is_routing("dummy") and "dummy" in routing_kinds()
    await adaptor.spawn(Device(name="d2", node_id="d2", nos="dummy", mode="emul"))
    assert created["devices"] == ["/dev/net/tun"] and created["sysctls"] == {"net.ipv4.ip_forward": "1"}
    assert await adaptor.push_config("d1", "hello") == {"applied": True}
    assert pushed == [("d1", "hello")]
    assert await adaptor.command("d1", "show x") == "ok\n"
    assert box.execs == [["dummyctl", "-x", "show x"]]


async def test_builtin_kinds_pass_no_devices_or_sysctls_to_create():
    created = {}

    class Client(FakeClient):
        def create(self, image, name, labels, **kw):
            created.update(kw)
            return super().create(image, name, labels)

    await adaptor_with(Client()).spawn(Device(name="r1", node_id="r1", nos="frr", mode="emul"))
    assert not {"devices", "sysctls", "privileged", "volumes", "environment", "user"} & created.keys()
    assert created["command"] == list(KINDS["frr"].command)  # the in-container restart loop


async def test_unsupported_config_format_is_rejected_before_any_container_lookup():
    with pytest.raises(ValueError, match="CLI"):
        await adaptor_with(FakeClient()).push_config("n", "x", "yaml")
