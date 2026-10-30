"""Authentication endpoints.

POST /api/auth/login           — exchange credentials for a JWT token (public)
POST /api/auth/native-session  — launcher-claimed local desktop JWT     (public)
GET  /api/auth/setup           — is first-run setup still pending?    (public)
POST /api/auth/setup           — create the admin account, one time   (public,
                                 needs the one-time setup token)
GET  /api/auth/setup/claim     — browser hand-off: store the setup token in a
                                 cookie, then redirect                  (public)
GET  /api/auth/me              — current user's identity        (requires auth)
POST /api/auth/change-password — change own password             (requires auth)

The public endpoints intentionally have no Depends(get_current_user) — the
router is included in api/__init__.py WITHOUT the auth dependency so login and
first-run setup are always reachable.  /setup hard-fails with 409 once any
account exists, so it is only ever usable on a fresh install.

The authenticated endpoints apply get_current_user at the handler level, which
lets the auth contract file and the frontend clearly see that every call must
carry a valid Bearer token.
"""

from __future__ import annotations

import logging
import ipaddress
from typing import Annotated

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.security import (
    MIN_PASSWORD_LENGTH,
    authenticate_user,
    change_password,
    check_rate_limit,
    create_access_token,
    create_initial_admin,
    is_setup_required,
)
from app.core.native_session import native_session_enabled, verify_native_claim
from app.core.setup_token import clear_setup_token, verify_setup_token
from app.exceptions.base import Conflict, Forbidden, NotFound, Unauthorized, ValidationError

SETUP_COOKIE = "netgeo_setup"
NATIVE_COOKIE = "netgeo_native"
_PROXY_HEADERS = ("x-forwarded-for", "x-forwarded-host", "x-real-ip", "forwarded")
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})

logger = logging.getLogger(__name__)

NATIVE_SESSION_EXPIRES_SECONDS = 7 * 24 * 60 * 60

router = APIRouter(prefix="/auth", tags=["auth"])


# ---------------------------------------------------------------------------
# Request / response schemas
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    username: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class SetupStatusResponse(BaseModel):
    setup_required: bool


class SetupRequest(BaseModel):
    # Username defaults to the configured admin name when omitted.
    username: str | None = None
    password: str = Field(min_length=MIN_PASSWORD_LENGTH)
    # One-time token printed in the server log. May also arrive as the
    # X-Setup-Token header or the cookie set by GET /auth/setup/claim.
    setup_token: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH)


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request) -> TokenResponse:
    """Exchange username + password for a signed HS256 JWT access token.

    Rate-limited: 10 requests per minute per source IP (enforced by
    RateLimitMiddleware in main.py; this handler adds a second layer via
    check_rate_limit for defence in depth when the middleware is bypassed
    in unit tests).

    On success returns:
        {"access_token": "<jwt>", "token_type": "bearer", "expires_in": <seconds>}

    On failure always returns 401 UNAUTHORIZED with a generic message — the
    response never reveals whether the username or the password was wrong.
    """
    # In-handler rate-limit guard (defence in depth; middleware is the primary layer)
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"login:{client_ip}", max_calls=10, window_seconds=60.0):
        # Re-use Unauthorized so the response envelope stays consistent.
        # 429 is handled by the middleware; here we just abort the handler.
        raise Unauthorized("Too many login attempts. Please wait and try again.")

    user = authenticate_user(body.username, body.password)
    if user is None:
        logger.warning(
            "Failed login attempt for username=%r from %s", body.username, client_ip
        )
        # Generic message — never reveal whether it's the username or password.
        raise Unauthorized("Invalid username or password")

    settings = get_settings()
    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    token = create_access_token(
        sub=user["sub"],
        role=user["role"],
        secret=settings.SECRET_KEY,
        expires_in=expires_in,
    )
    logger.info("Successful login for username=%r from %s", body.username, client_ip)
    return TokenResponse(access_token=token, token_type="bearer", expires_in=expires_in)


@router.post("/native-session", response_model=TokenResponse)
async def native_session(request: Request) -> TokenResponse:
    """Issue a local-only session to the packaged native desktop.

    Exists only when the native launcher enabled it in-process (404 otherwise:
    server, docker and headless profiles).  Needs the launcher's per-start
    secret, delivered as an HttpOnly cookie by ``/setup/claim?native=...``; the
    first-run setup token is NOT accepted here.  The peer must be loopback and
    the request direct: any proxy header means a gateway sits in front, so the
    peer address says nothing about the real client.
    """
    if not native_session_enabled():
        raise NotFound("Not found")
    headers = request.headers
    if any(h in headers for h in _PROXY_HEADERS):
        raise Forbidden("Native sessions are not available through a proxy.")
    client_host = request.client.host if request.client else ""
    try:
        loopback = ipaddress.ip_address(client_host.split("%")[0]).is_loopback
    except ValueError:
        loopback = False
    if not loopback:
        raise Forbidden("Native sessions are available only from the local desktop launcher.")
    host = headers.get("host", "").strip().lower()
    host_name = host.rpartition(":")[0] if host.rpartition(":")[2].isdigit() else host
    if host_name not in _LOOPBACK_HOSTS:
        raise Forbidden("Native sessions are available only on a loopback address.")
    origin = headers.get("origin")
    if origin is not None and urlsplit(origin).netloc.lower() != host:
        raise Forbidden("Cross-origin native session requests are refused.")
    if not verify_native_claim(request.cookies.get(NATIVE_COOKIE)):
        raise Forbidden("A valid native launcher claim is required.")

    settings = get_settings()
    token = create_access_token(
        sub="local-desktop",
        role="admin",
        secret=settings.SECRET_KEY,
        expires_in=NATIVE_SESSION_EXPIRES_SECONDS,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=NATIVE_SESSION_EXPIRES_SECONDS,
    )


@router.get("/setup", response_model=SetupStatusResponse)
async def setup_status() -> SetupStatusResponse:
    """Report whether first-run setup is still pending (no account exists yet).

    Public — the login page calls this to decide whether to show the
    "create admin password" form instead of the sign-in form.
    """
    return SetupStatusResponse(setup_required=is_setup_required())


@router.post("/setup", response_model=TokenResponse)
async def setup(body: SetupRequest, request: Request) -> TokenResponse:
    """First-run setup: create the admin account and sign in immediately.

    Only available while no account exists — returns 409 CONFLICT once setup
    has been completed (or an admin was seeded via NETGEO_ADMIN_PASSWORD).
    The chosen password is persisted to NETGEO_AUTH_STORE so it survives
    restarts.
    """
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"setup:{client_ip}", max_calls=10, window_seconds=60.0):
        raise Unauthorized("Too many attempts. Please wait and try again.")

    if not is_setup_required():
        raise Conflict("Setup has already been completed")

    candidate = (
        body.setup_token
        or request.headers.get("x-setup-token")
        or request.cookies.get(SETUP_COOKIE)
    )
    if not verify_setup_token(candidate):
        logger.warning("First-run setup refused from %s: missing or wrong setup token", client_ip)
        raise Forbidden("A valid one-time setup token is required (see the server log).")

    settings = get_settings()
    username = (body.username or settings.NETGEO_ADMIN_USER).strip()
    try:
        user = create_initial_admin(username, body.password)
    except ValueError as exc:
        raise ValidationError(str(exc))
    clear_setup_token()

    logger.info(
        "First-run setup completed: admin user %r created from %s", username, client_ip
    )
    expires_in = settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60
    token = create_access_token(
        sub=user["sub"],
        role=user["role"],
        secret=settings.SECRET_KEY,
        expires_in=expires_in,
    )
    return TokenResponse(access_token=token, token_type="bearer", expires_in=expires_in)


@router.get("/setup/claim", include_in_schema=False)
async def claim_setup(token: str = "", next: str = "/", native: str = "") -> RedirectResponse:
    """Hand the one-time token to the browser so the existing setup form works.

    The operator (or the native launcher) opens
    ``/api/auth/setup/claim?token=...``; a correct token is stored in an
    HttpOnly SameSite=Strict cookie that POST /auth/setup then reads (only while
    setup is pending). A wrong token still redirects (no oracle), just without
    the cookie. ``native=`` carries the launcher-only secret (see
    app.core.native_session). ``next`` must be
    a same-origin path.
    """
    parts = urlsplit(next)
    if parts.scheme or parts.netloc or not next.startswith("/") or next.startswith("//") or "\\" in next:
        next = "/"
    response = RedirectResponse(next, status_code=303)
    # The setup cookie is only useful (and only set) while setup is pending, so a
    # leaked setup token cannot be turned into anything once the admin exists.
    if is_setup_required() and verify_setup_token(token):
        response.set_cookie(
            SETUP_COOKIE, token, max_age=3600, path="/api/auth",
            httponly=True, samesite="strict",
        )
    # Launcher-only claim for /native-session: a session cookie (no max_age; the
    # secret changes every launcher start) that never reaches JS.
    if native and verify_native_claim(native):
        response.set_cookie(
            NATIVE_COOKIE, native, path="/api/auth", httponly=True, samesite="strict",
        )
    return response


@router.post("/change-password")
async def change_own_password(
    body: ChangePasswordRequest,
    request: Request,
    current_user: Annotated[dict, Depends(get_current_user)],
) -> dict:
    """Change the authenticated user's password.

    Requires the current password (re-authentication) so a stolen token alone
    cannot rotate credentials.  The new password is persisted to
    NETGEO_AUTH_STORE.  Existing tokens stay valid until they expire.
    """
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"chpass:{client_ip}", max_calls=10, window_seconds=60.0):
        raise Unauthorized("Too many attempts. Please wait and try again.")

    try:
        change_password(current_user["sub"], body.current_password, body.new_password)
    except ValueError as exc:
        # Wrong current password → 401; policy violations → 422.
        if "incorrect" in str(exc).lower():
            logger.warning(
                "Failed password change for username=%r from %s",
                current_user["sub"],
                client_ip,
            )
            raise Unauthorized(str(exc))
        raise ValidationError(str(exc))

    return {"success": True, "message": "Password updated"}


@router.get("/me")
async def me(current_user: Annotated[dict, Depends(get_current_user)]) -> dict:
    """Return the identity of the currently authenticated user.

    Requires:  Authorization: Bearer <access_token>
    """
    return {
        "username": current_user["sub"],
        "role": current_user["role"],
    }
