"""F-24: node renames must be RFC 1123 hostnames."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_rename_rejects_non_hostname(client):
    """F-24: a rename is the exported hostname; markup or spaces are refused."""
    pid = (await client.post("/api/projects", json={"name": "host"})).json()["id"]
    n = (await client.post("/api/nodes", json={"project_id": pid, "name": "r1"})).json()
    bad = await client.patch(f"/api/nodes/{n['id']}", json={"name": "<img src=x onerror=alert(1)>"})
    assert bad.status_code == 422
    assert (await client.patch(f"/api/nodes/{n['id']}", json={"name": "edge-r1.campus"})).status_code == 200
