"""Application configuration loaded from environment variables.

Mirrors the secureops/storagehub settings style (pydantic-settings + a cached
``settings`` singleton) so the three projects share a baseline. NetGeo adds
Redis (realtime state / job queue) and engine knobs.
"""
from __future__ import annotations

import sys
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Single source of truth for the running version. Deliberately NOT a Settings
# field: install.sh used to stamp APP_VERSION into .env / compose env, and that
# stale value overrode the code default forever — self-updated installs kept
# reporting the version they were first installed at (e.g. "0.1"), so the
# updater always saw an update available. The env var is now ignored.
APP_VERSION = "1.3.0"
# Release channel: "stable", or the tag's suffix ("alpha.2", "beta.1"). Kept out of APP_VERSION so the updater's
# numeric version comparison against GitHub releases keeps working.
APP_CHANNEL = "alpha.2"

# SECRET_KEY values that ship in repo templates / docs (backend/.env.example,
# infra/.env.prod.example, the dev default). Anyone can read them on GitHub, so
# a key matching one is as good as no key. Prefix-matched on purpose: operators
# often append a suffix to the template line and think that makes it secret.
MIN_SECRET_KEY_LENGTH = 32
_PUBLISHED_KEY_PREFIXES = ("change-me", "ganti-dengan")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # App
    APP_NAME: str = "NetGeo"
    ENVIRONMENT: str = "development"
    SECRET_KEY: str = "change-me"
    # Comma-separated Host header allow-list ("host" or "host:port"; [::1] for IPv6).
    # Empty = no check (server profile behind a reverse proxy). The native launcher
    # sets NETGEO_ALLOWED_HOSTS to loopback + its bound port (DNS-rebinding guard);
    # the middleware re-reads the environment per request, so a later value wins.
    NETGEO_ALLOWED_HOSTS: str = ""
    # Comma-separated IPs/CIDRs of reverse proxies (the gateway) whose X-Forwarded-For /
    # X-Real-IP may be believed for rate limiting. Empty = never (native, direct).
    NETGEO_TRUSTED_PROXIES: str = ""
    # One-time first-run setup token. Empty = generate a random one at startup and
    # log it. The native launcher supplies its own and auto-claims it.
    NETGEO_SETUP_TOKEN: str = ""
    CORS_ORIGINS: str = "http://localhost,http://localhost:5173,http://localhost:3000"
    # Native packages serve their frontend from a random loopback port. This
    # narrowly permits that origin to call an explicitly configured remote
    # backend; it does not allow arbitrary network origins.
    NATIVE_CORS_ORIGIN_REGEX: str = r"^https?://(127\.0\.0\.1|localhost|\[::1\]):\d+$"

    # URLs
    FRONTEND_URL: str = "http://localhost:5173"
    BACKEND_URL: str = "http://localhost:8000"
    API_V1_PREFIX: str = "/api"

    # Database (PostgreSQL per MASTER_SPEC §2; async driver)
    DATABASE_URL: str = "postgresql+asyncpg://netgeo:netgeo@localhost:5432/netgeo"

    # Redis — realtime state, pub/sub for WS fan-out, job queue
    REDIS_URL: str = "redis://localhost:6379/0"

    # Simulation engine
    SIM_MAX_NODES: int = 5000          # soft guard for a single in-process run
    SIM_DEFAULT_SEED: int = 0
    SIM_MAX_EVENTS: int = 5_000_000    # runaway guard
    SIM_METRIC_INTERVAL: float = 1.0

    # Emulation backend: "null" | "containerlab" | "docker"
    EMULATION_BACKEND: str = "null"

    # Emulation quotas (N-7). Node cap is per project; the RAM budget is the sum
    # of mem_limit_mb over every live NetGeo container on the host. 1536 MB is
    # ~16 FRR nodes at their 96 MB limit (real use is ~28 MB each), small enough
    # to leave a laptop with 8 GB usable, and one full 10-node project (960 MB)
    # still fits beside a second small lab. Raise it on dedicated hosts.
    MAX_EMUL_NODES_PER_PROJECT: int = 10
    EMUL_RAM_BUDGET_MB: int = 1536
    # Path of the user's own Nokia SR Linux licence file (never shipped). Mounted read-only into every
    # SR Linux node; required by the 7250 IXR types (the ones with IP-VPN). Empty = none.
    EMUL_SRL_LICENSE_FILE: str = ""

    # Virtual machines (QEMU/Dynamips) that run the user's own NOS image.
    # "auto" = on only in the native desktop window (one user, loopback). "on" = also on a server: every
    # signed-in user may then start VMs, so NETGEO_VM_IMAGE_DIR must name the one folder images may come
    # from (otherwise any file the server can read could be attached as a disk). "off" = never.
    NETGEO_VM: Literal["auto", "on", "off"] = "auto"
    NETGEO_VM_IMAGE_DIR: str = ""
    # Saved VM disks (qcow2 overlays, Dynamips NVRAM). Kept apart from state.json: never in an export.
    NETGEO_VM_STORE: str = "~/.local/share/netgeo/vms"
    # Per-user limits. 0 RAM/vCPU = 60 % of the computer's RAM / its CPU count.
    EMUL_VM_MAX: int = 8
    EMUL_VM_RAM_MB: int = 0
    EMUL_VM_VCPUS: int = 0
    EMUL_VM_DISK_GB: int = 20
    EMUL_VM_RAM_RESERVE_MB: int = 512  # left free for the desktop, checked before every start

    # Interactive FRR console (PTY). One session per node; an idle or overlong
    # session is closed so a forgotten browser tab cannot pin a vtysh forever.
    # The buffer caps one read/one input chunk (output is not queued beyond it).
    EMUL_PTY_IDLE_TIMEOUT_S: int = 300
    EMUL_PTY_MAX_SECONDS: int = 3600
    EMUL_PTY_MAX_BUFFER_BYTES: int = 65536

    # Opt-in Telnet bridge for simulated device consoles. It binds ephemeral
    # ports on 127.0.0.1 only and has no authentication, like a local GNS3/EVE
    # console port. Keep it off unless the desktop user explicitly enables it.
    NETGEO_TELNET_CONSOLE: bool = False

    # Security headers
    ENABLE_HSTS: bool = False

    # Auth — JWT
    # HS256 with SECRET_KEY is the chosen algorithm (single-node; no RS256 keypair files needed).
    # ACCESS_TOKEN_EXPIRE_MINUTES controls JWT lifetime.
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # Auth — admin seed account (RB-01)
    # NETGEO_ADMIN_USER and NETGEO_ADMIN_PASSWORD are read once at startup.
    # If NETGEO_ADMIN_PASSWORD is empty (and no auth store file exists yet),
    # the web UI enters first-run setup mode: the first visitor creates the
    # admin password via POST /api/auth/setup.
    NETGEO_ADMIN_USER: str = "admin"
    NETGEO_ADMIN_PASSWORD: str = ""
    # JSON file where password hashes set via the UI (first-run setup /
    # change-password) are persisted across restarts. Empty = disabled.
    NETGEO_AUTH_STORE: str = "~/.config/netgeo/auth.json"
    # JSON file where MemoryRepository state (projects/nodes/links/...) is
    # persisted across restarts (S2 PERSIST-01). Empty = disabled (in-memory only).
    NETGEO_STATE_STORE: str = "~/.config/netgeo/state.json"
    # JSON file for bring-your-own-image rows and per-user EULA acknowledgements
    # (BYOI). Kept apart from state.json so project archives can never carry it.
    NETGEO_IMAGES_STORE: str = "~/.config/netgeo/emulation-images.json"

    # MBTiles file to serve raster map tiles from when present (OFFLINE-MAP-1,
    # native full-offline distribution variant). Auto-detected at this default
    # path; point it at a user-supplied region package to override. Empty, or
    # a missing/corrupt file, means "no offline map" — the frontend then keeps
    # using its existing online tile providers, unchanged.
    NETGEO_OFFLINE_MAP_PATH: str = "~/.config/netgeo/offline-map.mbtiles"

    # In-app self-update (see app/services/updater.py + scripts/self-update.sh).
    # GITHUB_REPO is the "owner/name" slug whose releases we compare against.
    GITHUB_REPO: str = "NetGeo-Network-Simmulation/netgeo"
    UPDATE_BRANCH: str = "main"
    # Optional extra guard for POST /api/update/apply. The endpoint always
    # requires an authenticated admin session (RB-05); when UPDATE_TOKEN is
    # set, the X-Update-Token header must ALSO match (defence in depth).
    UPDATE_TOKEN: str = ""
    # Sentinel + status files exchanged with the host-side scripts/self-update.sh.
    UPDATE_TRIGGER_FILE: str = "/var/lib/netgeo/update.request"
    UPDATE_STATUS_FILE: str = "/var/lib/netgeo/update.status"
    # When "1" the backend may run scripts/self-update.sh itself (needs the repo +
    # docker socket mounted). Otherwise it only drops the trigger file for a
    # host-side watcher to pick up — the safer default in containers.
    UPDATE_INPROC: bool = False
    # Privacy default: NetGeo contacts GitHub only when the user clicks "Check now"
    # unless this is turned on (here for headless/server installs, or per user in
    # Settings -> General, which persists to NETGEO_PREFS_STORE and wins over this).
    NETGEO_AUTO_UPDATE_CHECK: bool = False
    NETGEO_PREFS_STORE: str = "~/.config/netgeo/preferences.json"

    # StorageHub backup connector (C-2): POST /projects/{id}/backup-to-storagehub
    # pushes a project archive into a StorageHub instance's log-ingest endpoint.
    # Default OFF — both URL and API key must be set to enable it.
    NETGEO_STORAGEHUB_URL: str = ""
    NETGEO_STORAGEHUB_API_KEY: str = ""
    NETGEO_STORAGEHUB_SOURCE: str = "netgeo"
    NETGEO_STORAGEHUB_VERIFY_TLS: bool = True

    # ---------------------------------------------------------------------------
    # Validators
    # ---------------------------------------------------------------------------

    @field_validator(
        "ENABLE_HSTS", "UPDATE_INPROC", "NETGEO_STORAGEHUB_VERIFY_TLS",
    "NETGEO_AUTO_UPDATE_CHECK", mode="before"
    )
    @classmethod
    def _parse_bool(cls, v):
        if isinstance(v, str):
            return v.strip().lower() in {"1", "true", "yes", "on"}
        return v

    @model_validator(mode="after")
    def _check_secret_key(self) -> Settings:
        """RB-07: Refuse to start in production with a weak or published SECRET_KEY.

        Weak = shorter than 32 chars, or starts with a value shipped in the repo
        templates/docs (see ``_PUBLISHED_KEY_PREFIXES``). Outside production a
        prominent warning goes to stderr instead, so the developer sees it even
        before the logging system is configured.
        """
        key = self.SECRET_KEY
        problems = []
        if len(key) < MIN_SECRET_KEY_LENGTH:
            problems.append(f"it is shorter than {MIN_SECRET_KEY_LENGTH} characters")
        if key.lower().startswith(_PUBLISHED_KEY_PREFIXES):
            problems.append("it matches a placeholder published in the repo templates/docs")
        if not problems:
            return self
        why = " and ".join(problems)
        if self.ENVIRONMENT == "production":
            raise ValueError(
                f"[FATAL] SECRET_KEY is not acceptable in production: {why}. "
                "Set SECRET_KEY to a cryptographically random string of at least "
                f"{MIN_SECRET_KEY_LENGTH} characters in your environment or .env file "
                "before deploying."
            )
        print(
            "\n"
            "*** SECURITY WARNING ***\n"
            f"SECRET_KEY is weak ({why}).\n"
            "Any party who knows or guesses it can forge JWT tokens.\n"
            "Set SECRET_KEY to a unique random string before deploying.\n"
            "Example: SECRET_KEY=$(python -c 'import secrets; print(secrets.token_hex(32))')\n"
            "*** SECURITY WARNING ***\n",
            file=sys.stderr,
            flush=True,
        )
        return self

    @model_validator(mode="after")
    def _check_redis_password(self) -> Settings:
        """Production refuses a networked Redis without a password (loopback is exempt)."""
        if self.ENVIRONMENT != "production":
            return self
        u = urlsplit(self.REDIS_URL)
        if u.password or u.hostname in (None, "localhost", "127.0.0.1", "::1"):
            return self
        raise ValueError(
            "[FATAL] REDIS_URL has no password in production. Set REDIS_PASSWORD and use "
            "redis://:<password>@host:6379/0 (the prod compose file does this from REDIS_PASSWORD)."
        )

    # ---------------------------------------------------------------------------
    # Properties
    # ---------------------------------------------------------------------------

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def APP_VERSION(self) -> str:
        """Running version — always the code constant, never the environment."""
        return APP_VERSION


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


def storagehub_enabled() -> bool:
    """True once both the StorageHub URL and API key are configured."""
    return bool(settings.NETGEO_STORAGEHUB_URL and settings.NETGEO_STORAGEHUB_API_KEY)
