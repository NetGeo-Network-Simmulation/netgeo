import sys

from engine.emulation import cloud_nat


def test_the_packaged_netgeo_wire_is_found(monkeypatch, tmp_path):
    monkeypatch.delenv("NETGEO_WIRE", raising=False)
    monkeypatch.setattr(cloud_nat.shutil, "which", lambda _: None)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert cloud_nat.wire_program() is None  # not shipped: the uplink reports it, nothing crashes

    (tmp_path / "netgeo-wire").write_bytes(b"")
    assert cloud_nat.wire_program() == str(tmp_path / "netgeo-wire")
    monkeypatch.setenv("NETGEO_WIRE", "/opt/x/netgeo-wire")
    assert cloud_nat.wire_program() == "/opt/x/netgeo-wire"  # an explicit choice wins
