"""Whole-project vendor export tests (NG-CFG-01)."""
from __future__ import annotations

import io
import re
import zipfile
from datetime import UTC, datetime

import pytest

from app.services import configgen


async def _project_two_routers(client) -> str:
    pid = (await client.post("/api/projects", json={"name": "core"})).json()["id"]
    for name, iface, ip in [("r1", "r1-e0", "10.0.0.1/24"), ("r2", "r2-e0", "10.0.0.2/24")]:
        await client.post("/api/nodes", json={
            "project_id": pid, "name": name, "kind": "router", "nos": "ios",
            "interfaces": [{"id": iface, "node_id": "", "name": "eth0", "ip": [ip]}],
            "intent": {"ospf": {"process_id": 1, "areas": [{"id": 0, "networks": ["10.0.0.0/24"]}]}},
        })
    return pid


async def test_export_all_nodes_to_vendor(client):
    pid = await _project_two_routers(client)
    resp = await client.get(f"/api/projects/{pid}/configs/export?vendor=ios")
    assert resp.status_code == 200
    body = resp.json()
    assert body["vendor"] == "ios"
    assert set(body["configs"]) == {"r1", "r2"}
    assert all(cfg.strip() for cfg in body["configs"].values())


async def test_export_native_when_vendor_omitted(client):
    pid = await _project_two_routers(client)
    body = (await client.get(f"/api/projects/{pid}/configs/export")).json()
    assert body["vendor"] == "native"
    assert set(body["configs"]) == {"r1", "r2"}


async def test_export_unknown_vendor_422(client):
    pid = await _project_two_routers(client)
    assert (await client.get(f"/api/projects/{pid}/configs/export?vendor=nope")).status_code == 422


async def test_export_unknown_project_404(client):
    assert (await client.get("/api/projects/ghost/configs/export")).status_code == 404


async def test_single_device_download_uses_native_vendor_filename(client):
    pid = await _project_two_routers(client)
    node = (await client.get(f"/api/projects/{pid}/topology")).json()["nodes"][0]
    resp = await client.get(f"/api/nodes/{node['id']}/config/download")
    assert resp.status_code == 200
    disposition = resp.headers["content-disposition"]
    assert re.search(r'filename="r[12]-ios-\d{8}-\d{4}\.cfg";', disposition)
    assert "filename*=UTF-8''" in disposition


async def test_single_device_routeros_download_uses_rsc(client):
    pid = (await client.post("/api/projects", json={"name": "ros"})).json()["id"]
    node = (await client.post("/api/nodes", json={
        "project_id": pid, "name": "CCR1", "kind": "router", "nos": "routeros",
    })).json()
    resp = await client.get(f"/api/nodes/{node['id']}/config/download")
    assert resp.status_code == 200
    assert re.search(r'filename="CCR1-routeros-\d{8}-\d{4}\.rsc";', resp.headers["content-disposition"])


async def test_project_download_is_a_named_zip_with_vendor_files(client):
    pid = await _project_two_routers(client)
    resp = await client.get(f"/api/projects/{pid}/configs/download")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/zip"
    assert re.search(
        r'filename="core-configs-\d{8}-\d{4}\.zip";',
        resp.headers["content-disposition"],
    )
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = sorted(zf.namelist())
        assert len(names) == 2
        assert all(re.fullmatch(r"r[12]-ios-\d{8}-\d{4}\.cfg", name) for name in names)


@pytest.mark.parametrize("vendor,extension", [
    ("routeros", ".rsc"),
    ("ios", ".cfg"),
    ("iosxr", ".cfg"),
    ("nxos", ".cfg"),
    ("junos", ".conf"),
    ("eos", ".cfg"),
    ("vyos", ".conf"),
    ("frr", ".conf"),
    ("vrp", ".cfg"),
    ("srl", ".conf"),
    ("sros", ".cfg"),
    ("bird", ".conf"),
])
def test_single_device_filename_uses_target_tool_extension(vendor, extension):
    assert configgen.config_filename("edge-1", vendor, datetime(2026, 11, 26, 18, 45, tzinfo=UTC)) == (
        f"edge-1-{vendor}-20261126-1845{extension}"
    )
