"""Missing-image errors point at files that ship (packaging/nos/<kind>/README.md), never at local-only docs/.

Fakes only, no podman.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.services.emul_lab import get_emul_lab_manager
from engine.emulation.kinds import KINDS
from engine.emulation.podman_adaptor import ImageNotLocal, LocalImageMissing
from tests.test_emul_quota import FakeClient, adaptor_with
from tests.test_ovs_lab import _node

PACKAGING = Path(__file__).resolve().parents[2] / "packaging" / "nos"


def test_local_image_message_points_at_the_shipped_readme():
    message = str(LocalImageMissing("bird", "localhost/netgeo/bird:3.1.4"))
    assert "packaging/nos/bird/README.md" in message and "Containerfile" not in message


async def _vyos_pair(client, monkeypatch, adaptor):
    manager = get_emul_lab_manager()
    monkeypatch.setattr(manager, "_holds_lease", lambda: True)
    monkeypatch.setattr(manager, "acquire_lease", lambda: None)
    monkeypatch.setattr(manager, "_labs", {})
    monkeypatch.setattr("app.services.emul_lab.PodmanAdaptor", lambda **kw: adaptor)
    pid = (await client.post("/api/projects", json={"name": "Vyos"})).json()["id"]
    a = await _node(client, pid, "v1", "router", "vyos")
    b = await _node(client, pid, "v2", "router", "vyos")
    link = await client.post("/api/links", json={"project_id": pid, "a_iface": a["interfaces"][0]["id"],
                                                 "b_iface": b["interfaces"][0]["id"]})
    assert link.status_code == 201, link.text
    return await client.post(f"/api/lab/{pid}/ping", json={"src": "v1", "dst": "v2", "count": 1})


async def test_lab_start_turns_the_missing_image_into_a_clear_simulation_error(client, monkeypatch):
    fake = FakeClient()
    fake.images = type("I", (), {
        "exists": staticmethod(lambda _: False),
        "pull": staticmethod(lambda _: pytest.fail("VyOS must never be pulled")),
    })()
    resp = await _vyos_pair(client, monkeypatch, adaptor_with(fake, lease_guard=lambda: True))
    assert resp.status_code == 422 and "packaging/nos/vyos/README.md" in resp.text, resp.text


async def test_lab_start_reports_a_missing_byoi_image_instead_of_a_500(client, monkeypatch):
    adaptor = adaptor_with(FakeClient(), lease_guard=lambda: True)

    async def spawn(device):
        raise ImageNotLocal("eos", "abc123")

    monkeypatch.setattr(adaptor, "spawn", spawn)
    resp = await _vyos_pair(client, monkeypatch, adaptor)
    assert resp.status_code == 422 and "/api/emulation/images" in resp.text, resp.text


# --- ImageNotLocal message (EULA / BYOI kinds) -----------------------------------------
def test_byoi_message_points_at_shipped_paths_not_local_only_docs():
    message = str(ImageNotLocal("eos", "abc123"))
    assert "docs/" not in message and "podman pull" not in message
    assert "packaging/nos/eos/README.md" in message and "/api/emulation/images" in message


def test_every_eula_kind_ships_a_readme_for_its_error_message():
    for name, spec in KINDS.items():
        if spec.requires_ack:
            assert (PACKAGING / name / "README.md").is_file(), name
