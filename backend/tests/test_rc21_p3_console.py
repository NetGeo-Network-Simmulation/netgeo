"""RC21 P3: behaviour through the real console WebSocket the frontend uses."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import make_auth_headers, make_test_token


def _frr_ws_question(line: str, *pre: str) -> dict:
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "n01"}, headers=make_auth_headers()).json()
    node = client.post(
        "/api/nodes", json={"project_id": project["id"], "name": "R1", "nos": "frr"}, headers=make_auth_headers()
    ).json()
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        assert ws.receive_json()["type"] == "banner"
        for cmd in pre:
            ws.send_json({"type": "input", "data": cmd})
            ws.receive_json()
        ws.send_json({"type": "complete", "request_id": "q", "line": line, "cursor": len(line), "trigger": "question"})
        return ws.receive_json()


def test_frr_router_ospf_question_lists_area_over_websocket():
    for line in ("", " "):
        ans = _frr_ws_question(line, "enable", "configure terminal", "router ospf")
        assert "area" in ans["help_text"], (line, ans)


def test_routeros_question_mark_input_shows_help_and_never_executes():
    """RC22 F-04: a line ending in `?` that reaches the session as input only prints help."""
    client = TestClient(app)
    project = client.post("/api/projects", json={"name": "f04"}, headers=make_auth_headers()).json()
    node = client.post(
        "/api/nodes", json={"project_id": project["id"], "name": "R1", "nos": "routeros"}, headers=make_auth_headers()
    ).json()
    with client.websocket_connect(f"/ws/console/{node['id']}?token={make_test_token()}") as ws:
        ws.receive_json()

        def run(line):
            ws.send_json({"type": "input", "data": line})
            return ws.receive_json()

        out = run("/routing bgp connection add ?")
        assert "remote.address=" in out["data"] and out["prompt"] == "[admin@R1] > "
        assert "connection" in run("/routing bgp ?")["data"] and run("")["prompt"] == "[admin@R1] > "
        assert run("/routing bgp connection print")["data"].strip() == ""  # no empty entry #0
