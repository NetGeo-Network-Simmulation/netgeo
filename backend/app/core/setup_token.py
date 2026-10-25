"""One-time first-run setup token.

POST /api/auth/setup creates the admin account for whoever calls it first, so on
a LAN-exposed install the first network visitor would win. The token closes that:
it is generated at startup (or supplied via NETGEO_SETUP_TOKEN), shown only on the
server console/log, and is invalidated as soon as the admin exists. In-memory by
design — a restart before setup simply mints a new one.
"""
from __future__ import annotations

import hmac
import secrets

_token: str | None = None


def init_setup_token(configured: str = "") -> tuple[str, bool]:
    """(Re)initialise the token; returns (token, generated_here)."""
    global _token
    configured = configured.strip()
    _token = configured or secrets.token_urlsafe(24)
    return _token, not configured


def current_setup_token() -> str:
    global _token
    if _token is None:
        _token = secrets.token_urlsafe(24)
    return _token


def verify_setup_token(candidate: str | None) -> bool:
    """Constant-time comparison; an empty candidate never matches."""
    if not candidate:
        return False
    return hmac.compare_digest(candidate.encode(), current_setup_token().encode())


def clear_setup_token() -> None:
    """Invalidate the token (admin created). A later verify() compares against a
    fresh random value nobody has seen, so it can never succeed."""
    global _token
    _token = secrets.token_urlsafe(24)
