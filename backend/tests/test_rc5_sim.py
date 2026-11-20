"""RC5 QA sim fixes (R06-R11)."""
from __future__ import annotations

import pytest

from app.services.netlab import get_lab_manager


@pytest.fixture(autouse=True)
def _fresh_labs():
    get_lab_manager()._labs.clear()
    yield
    get_lab_manager()._labs.clear()


async def _cli(client, pid, node, *lines):
    out = ""
    for line in lines:
        resp = await client.post(f"/api/lab/{pid}/cli", json={"node": node, "command": line})
        assert resp.status_code == 200, resp.text
        out += resp.json()["output"]
    return out


async def _pair(client, nos, kind="router"):
    pid = (await client.post("/api/projects", json={"name": f"p-{nos}"})).json()["id"]
    a = (await client.post("/api/nodes", json={"project_id": pid, "name": "R1", "kind": kind, "nos": nos})).json()
    b = (await client.post("/api/nodes", json={"project_id": pid, "name": "R2", "kind": kind, "nos": nos})).json()
    await client.post("/api/links", json={"project_id": pid, "a_iface": a["id"], "b_iface": b["id"]})
    return pid


def _restart():
    get_lab_manager()._labs.clear()  # the app restarts: the lab is rebuilt from the stored topology


_PERSIST = {  # nos -> (config lines, show-running command, a line that must survive)
    "ios": (["enable", "configure terminal", "ip routing", "route-map RM permit 10", "end", "write memory"],
            "show running-config", "route-map RM permit 10"),
    "frr": (["enable", "configure terminal", "router bgp 65001", "bgp router-id 1.1.1.1", "end", "write memory"],
            "show running-config", "bgp router-id 1.1.1.1"),
    "junos": (["configure", "set system domain-name lab.test", "commit", "exit"],
              "show configuration | display set", "set system domain-name lab.test"),
}


@pytest.mark.parametrize("nos", list(_PERSIST))
async def test_console_config_survives_restart(client, nos):
    lines, show, keep = _PERSIST[nos]
    pid = await _pair(client, nos)
    for line in lines:
        out = await _cli(client, pid, "R1", line)
        assert "nvalid" not in out and "syntax error" not in out, (line, out)
    assert keep in await _cli(client, pid, "R1", show)
    _restart()
    assert keep in await _cli(client, pid, "R1", show)


async def test_junos_uncommitted_candidate_is_not_persisted(client):
    pid = await _pair(client, "junos")
    await _cli(client, pid, "R1", "configure", "set system domain-name lab.test", "exit")
    _restart()
    assert "domain-name" not in await _cli(client, pid, "R1", "show configuration | display set")
