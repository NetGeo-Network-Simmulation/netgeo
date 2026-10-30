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


_NATIVE_SECRET = "n" * 40
_LOOPBACK = "http://127.0.0.1:8126"


@pytest.fixture
def native_enabled():
    """What the native launcher does in-process; server profiles never do."""
    from app.core.native_session import disable_native_session, enable_native_session

    enable_native_session(_NATIVE_SECRET)
    yield
    disable_native_session()


@pytest_asyncio.fixture
async def loopback():
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url=_LOOPBACK) as ac:
        yield ac


async def test_native_session_is_404_in_server_profile(loopback):
    """Not enabled by a launcher => the route does not exist, claim or not."""
    loopback.cookies.set("netgeo_native", _NATIVE_SECRET, path="/api/auth")
    loopback.cookies.set("netgeo_setup", current_setup_token(), path="/api/auth")
    resp = await loopback.post("/api/auth/native-session")
    assert resp.status_code == 404


async def test_native_session_proxied_loopback_peer_is_404_in_server_profile(loopback):
    """nginx on the same host makes every client look like 127.0.0.1."""
    resp = await loopback.post("/api/auth/native-session", headers={"X-Forwarded-For": "203.0.113.9"})
    assert resp.status_code == 404


async def test_native_session_setup_token_is_not_a_claim(loopback, native_enabled):
    """The server setup token (visible in logs / env) never mints a session."""
    loopback.cookies.set("netgeo_setup", current_setup_token(), path="/api/auth")
    resp = await loopback.post("/api/auth/native-session")
    assert resp.status_code == 403


@pytest.mark.parametrize("cookie", [None, "wrong-" + "n" * 34, ""])
async def test_native_session_wrong_or_missing_claim_is_403(loopback, native_enabled, cookie):
    if cookie is not None:
        loopback.cookies.set("netgeo_native", cookie, path="/api/auth")
    resp = await loopback.post("/api/auth/native-session")
    assert resp.status_code == 403


@pytest.mark.parametrize(
    "headers",
    [
        {"X-Forwarded-For": "203.0.113.9"},
        {"Forwarded": "for=203.0.113.9"},
        {"X-Real-IP": "203.0.113.9"},
        {"Host": "evil.example"},
        {"Origin": "http://127.0.0.1:9999"},
    ],
)
async def test_native_session_refuses_proxied_rebound_or_cross_origin(loopback, native_enabled, headers):
    loopback.cookies.set("netgeo_native", _NATIVE_SECRET, path="/api/auth")
    resp = await loopback.post("/api/auth/native-session", headers=headers)
    assert resp.status_code == 403


async def test_native_session_refuses_non_loopback_peer(native_enabled):
    from httpx import ASGITransport, AsyncClient

    transport = ASGITransport(app=app, client=("192.0.2.10", 5555))
    async with AsyncClient(transport=transport, base_url=_LOOPBACK) as ac:
        ac.cookies.set("netgeo_native", _NATIVE_SECRET, path="/api/auth")
        assert (await ac.post("/api/auth/native-session")).status_code == 403


async def test_native_session_claim_skips_account_login_for_local_desktop(loopback, native_enabled):
    """Launcher claim URL -> HttpOnly cookie -> renewable admin JWT, no credentials."""
    claim = await loopback.get(
        "/api/auth/setup/claim",
        params={"token": current_setup_token(), "native": _NATIVE_SECRET, "next": "/"},
    )
    assert claim.status_code == 303
    cookie = claim.headers.get_list("set-cookie")
    native_cookie = next(c for c in cookie if c.startswith("netgeo_native="))
    assert "HttpOnly" in native_cookie and "SameSite=strict" in native_cookie
    assert "Max-Age" not in native_cookie  # session cookie: the secret changes per start

    resp = await loopback.post("/api/auth/native-session", headers={"Origin": _LOOPBACK})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["expires_in"] == 7 * 24 * 60 * 60
    token = data["access_token"]

    me = await loopback.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json() == {"username": "local-desktop", "role": "admin"}
    protected = await loopback.get("/api/projects", headers={"Authorization": f"Bearer {token}"})
    assert protected.status_code == 200


async def test_claim_ignores_native_secret_when_disabled_and_setup_token_after_setup(loopback):
    """Server profile: ?native= is inert; after setup the setup token sets no cookie."""
    resp = await loopback.get(
        "/api/auth/setup/claim",
        params={"token": current_setup_token(), "native": _NATIVE_SECRET},
    )
    assert "netgeo_native" not in "".join(resp.headers.get_list("set-cookie"))
    # conftest seeds an admin => setup is no longer required.
    assert "netgeo_setup" not in "".join(resp.headers.get_list("set-cookie"))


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
