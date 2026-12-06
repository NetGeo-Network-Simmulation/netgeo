"""Arista cEOS-lab kind (bring your own image). Fakes only: no image was available, so nothing here is live-proved."""
from __future__ import annotations

import pytest

from engine.emulation.kinds import KINDS, eos_port_name, is_routing
from engine.emulation.podman_adaptor import PodmanAdaptor
from engine.netstack.device import Device
from tests.test_emul_quota import FakeClient, FakeContainer, adaptor_with


def test_kind_is_byoi_and_never_pulled():
    spec = KINDS["eos"]
    assert spec.requires_ack and not spec.bundlable and spec.image == "" and is_routing("eos")
    assert spec.command[0] == "/sbin/init" and "systemd.setenv=INTFTYPE=eth" in spec.command
    assert spec.oneshot_argv("show version") == ["Cli", "-p", "15", "-c", "show version"]


def test_port_names():
    assert [eos_port_name(n) for n in ("Ethernet1", "Ethernet1/1", "Ethernet3/2/1")] == ["eth1", "eth1_1", "eth3_2_1"]
    for bad in ("eth1", "Management0", "Ethernet", "Ethernet1;x"):
        with pytest.raises(ValueError):
            eos_port_name(bad)


class Box(FakeContainer):
    def __init__(self, out=b""):
        super().__init__("netgeo-e1", {"netgeo.managed": "true", "netgeo.project": "p", "netgeo.lab": "l", "netgeo.kind": "eos"})
        self.out, self.execs, self.files = out, [], []

    def exec_run(self, argv, demux=False):
        self.execs.append(list(argv))
        return 0, (self.out if "copy" in argv[-1] else b"", None)

    def put_archive(self, path, data):
        self.files.append(path)
        return True


def test_push_copies_into_the_running_config_and_saves():
    box = Box()
    assert PodmanAdaptor()._push_eos("e1", box, "hostname leaf1\n!\ninterface Ethernet1\n   no switchport\n") == {
        "applied": True, "saved": True}
    words = [" ".join(e) for e in box.execs]
    assert any("copy file:/tmp/.netgeo-" in w and w.endswith("running-config") for w in words)
    assert any(w.endswith("write memory") for w in words) and words[-1].startswith("rm -f") and box.files == ["/tmp"]


def test_push_refuses_programs_and_reports_rejection():
    for line in ("bash rm -rf /", "event-handler x", "  daemon evil", "schedule x", "a\x07b", ""):
        box = Box()
        with pytest.raises(ValueError):
            PodmanAdaptor()._push_eos("e1", box, line)
        assert not box.execs
    with pytest.raises(RuntimeError, match="rejected"):
        PodmanAdaptor()._push_eos("e1", Box(b"% Invalid input at line 1\n"), "nonsense")


async def test_it_starts_only_after_its_links(monkeypatch):
    client = FakeClient()
    started = []
    monkeypatch.setattr(FakeContainer, "start", lambda self: started.append(self.name), raising=False)
    adaptor = adaptor_with(client, image_overrides={"eos": "sha256:" + "a" * 64}, ram_budget_mb=4096)
    await adaptor.spawn(Device(name="e1", node_id="e1", nos="eos", mode="emul"))
    assert started == []
    await adaptor.start_deferred()
    await adaptor.start_deferred()
    assert started == ["netgeo-e1"]
