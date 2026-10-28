"""JWT authentication tests — covers RB-01, RB-03, and RB-07 from
docs/security/REMEDIATION_BACKLOG.md.

Test matrix:
  * Login success → 200 + valid JWT
  * Bad password → 401 UNAUTHORIZED
  * Unknown user → 401 UNAUTHORIZED (same response to prevent enumeration)
  * Missing token on protected route → 401
  * Malformed / expired token on protected route → 401
  * Valid token passes protected route → 200
  * GET /auth/me requires token
  * GET /auth/me returns correct identity with valid token
  * WS /ws/topology rejects connection without token
  * WS /ws/topology accepts connection with valid token + responds to ping

Fixtures (autouse from conftest): ``_seed_admin`` seeds the test admin user
before each test; ``_reset_repo`` clears the in-memory store.
"""
from __future__ import annotations

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.config import get_settings
from app.core.security import create_access_token
from app.core.setup_token import current_setup_token
from app.main import app

# ---- Fixtures ---------------------------------------------------------------

_TEST_USER = "testadmin"
_TEST_PASS = "TestPass123!"

# Note: conftest._seed_admin autouse fixture seeds _TEST_USER before each test.


@pytest_asyncio.fixture
async def anon():
    """Unauthenticated async client — no Authorization header (for 401 scenario tests)."""
    from httpx import ASGITransport, AsyncClient
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


# ---- Login endpoint ---------------------------------------------------------

async def test_login_success(anon):
    """Valid credentials → 200 with access_token."""
    resp = await anon.post("/api/auth/login", json={"username": _TEST_USER, "password": _TEST_PASS})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"
    assert isinstance(data["expires_in"], int) and data["expires_in"] > 0


async def test_login_bad_password(anon):
    """Wrong password → 401 with standard error envelope."""
    resp = await anon.post("/api/auth/login", json={"username": _TEST_USER, "password": "wrong!"})
    assert resp.status_code == 401, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"
    # Response must never hint at whether the username or password was wrong.
    assert "Invalid username or password" in body["error"]["message"]


async def test_login_unknown_user(anon):
    """Unknown username → same 401 shape (prevents username enumeration)."""
    resp = await anon.post("/api/auth/login", json={"username": "ghost", "password": "anything"})
    assert resp.status_code == 401
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "UNAUTHORIZED"


# ---- Protected route — missing or invalid token ----------------------------

async def test_protected_route_no_token(anon):
    """No Authorization header → 401."""
    resp = await anon.get("/api/projects")
    assert resp.status_code == 401


async def test_protected_route_malformed_token(anon):
    """Garbage bearer token → 401."""
    resp = await anon.get("/api/projects", headers={"Authorization": "Bearer notavalidjwt"})
    assert resp.status_code == 401


async def test_protected_route_wrong_scheme(anon):
    """Basic auth instead of Bearer → 401."""
    resp = await anon.get("/api/projects", headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert resp.status_code == 401


async def test_protected_route_expired_token(anon):
    """Token with exp in the past → 401."""
    settings = get_settings()
    expired_token = create_access_token(
        sub=_TEST_USER, role="admin",
        secret=settings.SECRET_KEY,
        expires_in=-1,  # already expired
    )
    resp = await anon.get(
        "/api/projects",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert resp.status_code == 401


# ---- Protected route — valid token -----------------------------------------

async def test_protected_route_valid_token(anon):
    """Valid JWT → 200 from a protected endpoint."""
    # First get a token via login.
    login_resp = await anon.post(
        "/api/auth/login",
        json={"username": _TEST_USER, "password": _TEST_PASS},
    )
    assert login_resp.status_code == 200
    token = login_resp.json()["access_token"]

    resp = await anon.get(
        "/api/projects",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200


# ---- /auth/me ---------------------------------------------------------------

async def test_auth_me_no_token(anon):
    """/auth/me without a token → 401."""
    resp = await anon.get("/api/auth/me")
    assert resp.status_code == 401


async def test_auth_me_with_valid_token(anon):
    """/auth/me with a valid token → 200 + identity."""
    login_resp = await anon.post(
        "/api/auth/login",
        json={"username": _TEST_USER, "password": _TEST_PASS},
    )
    token = login_resp.json()["access_token"]
    resp = await anon.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["username"] == _TEST_USER
    assert data["role"] == "admin"


async def test_native_session_requires_launcher_claim(anon):
    """A loopback request without the launcher's HttpOnly claim stays locked."""
    resp = await anon.post("/api/auth/native-session")
    assert resp.status_code == 403


async def test_native_session_claim_skips_account_login_for_local_desktop(anon):
    """The packaged local runtime gets a renewable admin JWT without credentials."""
    anon.cookies.set("netgeo_setup", current_setup_token(), path="/api/auth")
    resp = await anon.post("/api/auth/native-session")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["expires_in"] == 7 * 24 * 60 * 60
    token = data["access_token"]

    me = await anon.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json() == {"username": "local-desktop", "role": "admin"}
    protected = await anon.get("/api/projects", headers={"Authorization": f"Bearer {token}"})
    assert protected.status_code == 200


# ---- Public endpoints stay public ------------------------------------------

async def test_health_is_public(anon):
    """GET /api/health requires no token."""
    resp = await anon.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


# ---- WebSocket auth (RB-03) — sync TestClient ------------------------------

def test_ws_topology_rejects_missing_token():
    """WS connect without ?token → connection closed (4401 or generic error)."""
    client = TestClient(app, raise_server_exceptions=False)
    with pytest.raises((WebSocketDisconnect, Exception)), client.websocket_connect("/ws/topology") as ws:
        # If we ever get data after connecting, we fail the test.
        ws.receive_text()


def test_ws_topology_rejects_invalid_token():
    """WS connect with garbage token → connection closed."""
    client = TestClient(app, raise_server_exceptions=False)
    with pytest.raises((WebSocketDisconnect, Exception)), client.websocket_connect("/ws/topology?token=notvalid") as ws:
        ws.receive_text()


def test_ws_topology_accepts_valid_token():
    """WS connect with valid JWT token → accepted + ping/pong works."""
    settings = get_settings()
    token = create_access_token(
        sub=_TEST_USER, role="admin",
        secret=settings.SECRET_KEY,
        expires_in=3600,
    )
    auth_headers = {"Authorization": f"Bearer {token}"}
    client = TestClient(app, headers=auth_headers)

    # Create a project (requires auth on the REST side too)
    pid = client.post(
        "/api/projects", json={"name": "auth-ws-test", "description": ""}
    ).json()["id"]

    with client.websocket_connect(f"/ws/topology?project={pid}&token={token}") as ws:
        first = ws.receive_json()
        assert first["type"] == "snapshot"
        ws.receive_json()   # wireless.plan
        ws.send_text("ping")
        assert ws.receive_text() == "pong"


def test_ws_console_rejects_missing_token():
    """WS console without ?token → connection closed."""
    client = TestClient(app, raise_server_exceptions=False)
    with pytest.raises((WebSocketDisconnect, Exception)), client.websocket_connect("/ws/console/fake-node-id") as ws:
        ws.receive_text()


# ---- First-run setup (/auth/setup) ------------------------------------------

async def test_setup_status_false_when_admin_exists(anon):
    """Admin already seeded → setup_required is False."""
    resp = await anon.get("/api/auth/setup")
    assert resp.status_code == 200
    assert resp.json()["setup_required"] is False


async def test_setup_conflict_when_admin_exists(anon):
    """POST /setup after an account exists → 409 CONFLICT."""
    resp = await anon.post("/api/auth/setup", json={"password": "SomePass123!"})
    assert resp.status_code == 409


async def test_first_run_setup_flow(anon):
    """Fresh install: status → create admin → auto-login token → setup closes."""
    from app.core import security as sec
    sec._users.clear()  # simulate a fresh install (no NETGEO_ADMIN_PASSWORD)

    resp = await anon.get("/api/auth/setup")
    assert resp.json()["setup_required"] is True

    resp = await anon.post(
        "/api/auth/setup",
        json={"username": "surya", "password": "SuperSecret1", "setup_token": current_setup_token()},
    )
    assert resp.status_code == 200, resp.text
    assert "access_token" in resp.json()

    # Setup is now closed and cannot be repeated.
    resp = await anon.get("/api/auth/setup")
    assert resp.json()["setup_required"] is False
    resp = await anon.post("/api/auth/setup", json={"password": "AnotherPass1"})
    assert resp.status_code == 409

    # The chosen credentials work through the normal login flow.
    resp = await anon.post(
        "/api/auth/login", json={"username": "surya", "password": "SuperSecret1"}
    )
    assert resp.status_code == 200


async def test_setup_rejects_short_password(anon):
    """Password below the minimum length → 422, no account created."""
    from app.core import security as sec
    sec._users.clear()

    resp = await anon.post(
        "/api/auth/setup", json={"password": "short", "setup_token": current_setup_token()}
    )
    assert resp.status_code == 422
    assert sec.is_setup_required()


async def test_setup_persists_across_restart(tmp_path, anon):
    """Password chosen during setup survives a simulated backend restart."""
    from app.core import security as sec
    sec._users.clear()
    sec.configure_auth_store(tmp_path / "auth.json")

    resp = await anon.post(
        "/api/auth/setup",
        json={"username": "surya", "password": "SuperSecret1", "setup_token": current_setup_token()},
    )
    assert resp.status_code == 200
    assert (tmp_path / "auth.json").is_file()

    # Simulate restart: wipe memory, reload from the store.
    sec._users.clear()
    sec.configure_auth_store(tmp_path / "auth.json")
    assert not sec.is_setup_required()
    resp = await anon.post(
        "/api/auth/login", json={"username": "surya", "password": "SuperSecret1"}
    )
    assert resp.status_code == 200
    sec._auth_store_path = None


# ---- Change password (/auth/change-password) --------------------------------

async def test_change_password_requires_auth(anon):
    """No token → 401."""
    resp = await anon.post(
        "/api/auth/change-password",
        json={"current_password": _TEST_PASS, "new_password": "BrandNewPass1"},
    )
    assert resp.status_code == 401


async def test_change_password_wrong_current(anon):
    """Wrong current password → 401, old password still works."""
    from tests.conftest import make_auth_headers
    resp = await anon.post(
        "/api/auth/change-password",
        json={"current_password": "wrong-password", "new_password": "BrandNewPass1"},
        headers=make_auth_headers(),
    )
    assert resp.status_code == 401
    resp = await anon.post(
        "/api/auth/login", json={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert resp.status_code == 200


async def test_change_password_flow(anon):
    """Correct current password → changed; old rejected, new accepted."""
    from tests.conftest import make_auth_headers
    resp = await anon.post(
        "/api/auth/change-password",
        json={"current_password": _TEST_PASS, "new_password": "BrandNewPass1"},
        headers=make_auth_headers(),
    )
    assert resp.status_code == 200, resp.text

    resp = await anon.post(
        "/api/auth/login", json={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert resp.status_code == 401
    resp = await anon.post(
        "/api/auth/login", json={"username": _TEST_USER, "password": "BrandNewPass1"}
    )
    assert resp.status_code == 200


async def test_change_password_rejects_short_new(anon):
    """New password below minimum length → 422, password unchanged."""
    from tests.conftest import make_auth_headers
    resp = await anon.post(
        "/api/auth/change-password",
        json={"current_password": _TEST_PASS, "new_password": "short"},
        headers=make_auth_headers(),
    )
    assert resp.status_code == 422
    resp = await anon.post(
        "/api/auth/login", json={"username": _TEST_USER, "password": _TEST_PASS}
    )
    assert resp.status_code == 200
