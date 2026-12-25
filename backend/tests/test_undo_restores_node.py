"""Undo of a deleted device recreates it with its modules, power switch and mounting (canvas undo sends them on create)."""


async def test_create_keeps_modules_power_and_mount(client):
    pid = (await client.post("/api/projects", json={"name": "undo"})).json()["id"]
    body = {"project_id": pid, "name": "r1", "kind": "router", "nos": "ios", "power_state": "off",
            "installed_modules": [{"part": "SFP-10G-LR", "port": "x"}], "mount": {"type": "pole", "height_agl_m": 28}}
    made = (await client.post("/api/nodes", json=body)).json()
    got = (await client.get(f"/api/nodes/{made['id']}")).json()
    assert got["power_state"] == "off" and got["mount"] == {"type": "pole", "height_agl_m": 28}
    assert [m["part"] for m in got["installed_modules"]] == ["SFP-10G-LR"]
