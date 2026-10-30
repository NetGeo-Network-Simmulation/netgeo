"""Launcher-only claim for the native-offline desktop session.

POST /api/auth/native-session lets the packaged desktop open straight into the
app without a password screen.  That is only safe when the engine is private to
one user, so the endpoint is OFF unless the native launcher switched it on
*inside the same process* (``enable_native_session``).  Server, docker and
headless profiles never call it, so the route answers 404 there.

The secret is generated fresh by the launcher on every start, travels only
in-process (never an env var, never a config file, never logged) and is distinct
from the first-run setup token, which operators see on the server console.
"""
from __future__ import annotations

import hmac

_secret: str | None = None


def enable_native_session(secret: str) -> None:
    global _secret
    if len(secret) < 24:
        raise ValueError("native session secret must be at least 24 characters")
    _secret = secret


def disable_native_session(secret: str | None = None) -> None:
    """Turn the endpoint off (only if ``secret`` is still the active one, so an
    overlapping engine during a runtime switch is not switched off by the old one)."""
    global _secret
    if secret is None or (_secret is not None and hmac.compare_digest(secret, _secret)):
        _secret = None


def native_session_enabled() -> bool:
    return _secret is not None


def verify_native_claim(candidate: str | None) -> bool:
    if not candidate or _secret is None:
        return False
    return hmac.compare_digest(candidate.encode(), _secret.encode())
