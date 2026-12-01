"""The remote native shell serves the UI from its own loopback port, so its PUTs (annotations, ui-prefs) are
cross-origin: the CORS preflight must allow PUT or shapes never save (RC23 F-07/F-12 repro)."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_preflight_allows_put(client):
    r = await client.options(
        "/api/projects/p1/annotations",
        headers={"Origin": "http://127.0.0.1:41234", "Access-Control-Request-Method": "PUT",
                 "Access-Control-Request-Headers": "authorization,content-type"},
    )
    assert r.status_code == 200
    assert "PUT" in r.headers["access-control-allow-methods"]
