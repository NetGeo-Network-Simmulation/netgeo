"""Fixtures bersama untuk test backend NetGeo.

Catatan desain:
- ``app.store.get_repo`` adalah singleton ber-``lru_cache`` (state hidup selama
  proses). Fixture ``client`` membersihkan repo singleton sebelum tiap test
  sehingga test saling terisolasi tanpa menyentuh kontrak API.
- Memakai ``httpx.AsyncClient`` + ``ASGITransport`` agar request menabrak app
  ASGI langsung (tanpa soket TCP) — cepat & deterministik.
- Auth (RB-01): ``_seed_admin`` menanam user tes sebelum tiap test dan
  membersihkan setelah selesai. Fixture ``client`` sudah menyertakan header
  Authorization yang valid sehingga test yang sudah ada tidak perlu diubah.
"""
from __future__ import annotations

import os
from pathlib import Path

# Matikan persistensi auth store SEBELUM app diimpor — TestClient menjalankan
# lifespan yang memanggil configure_auth_store(); tanpa ini test bisa menulis
# ke ~/.config/netgeo/auth.json milik developer.
os.environ.setdefault("NETGEO_AUTH_STORE", "")
# Sama untuk state store (S2 PERSIST-01) — get_repo() singleton dibuat di test
# pertama yang jalan; tanpa ini test bisa menulis ke ~/.config/netgeo/state.json
# milik developer.
os.environ.setdefault("NETGEO_STATE_STORE", "")
# Sama untuk offline map tiles (OFFLINE-MAP-1) — default path menunjuk ke
# ~/.config/netgeo/offline-map.mbtiles milik developer; kosongkan supaya tes
# tidak diam-diam melihat "available: true" kalau file itu kebetulan ada.
os.environ.setdefault("NETGEO_OFFLINE_MAP_PATH", "")
# Preferensi (opt-in cek update) — jangan baca/tulis ~/.config/netgeo milik developer.
os.environ.setdefault("NETGEO_PREFS_STORE", "")
# Launcher tests start the real local engine, which persists a per-install
# SECRET_KEY next to runtime.json; keep that out of the developer's real
# ~/.config/netgeo.
import tempfile as _tempfile

os.environ.setdefault(
    "NETGEO_RUNTIME_CONFIG", str(Path(_tempfile.mkdtemp(prefix="netgeo-test-")) / "runtime.json")
)

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core import security as sec
from app.core.config import get_settings
from app.core.security import create_access_token
from app.main import app
from app.store import get_repo

# ---- Credentials used by every test ----------------------------------------
# Kept separate from production defaults so tests are hermetic.
_TEST_USER = "testadmin"
_TEST_PASS = "TestPass123!"


def make_test_token() -> str:
    """Create a valid JWT for _TEST_USER. Useful in both async and sync tests."""
    settings = get_settings()
    return create_access_token(
        sub=_TEST_USER,
        role="admin",
        secret=settings.SECRET_KEY,
        expires_in=3600,
    )


def make_auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {make_test_token()}"}


# ---- autouse fixtures — run for every test ---------------------------------

@pytest.fixture(autouse=True)
def _sync_state_writes(monkeypatch):
    """Persistence tests reload from disk right after a mutation; the debounce
    is exercised explicitly in test_store_debounce.py."""
    monkeypatch.setattr("app.store.memory.MemoryRepository.FLUSH_INTERVAL", 0)


@pytest.fixture(autouse=True)
def _reset_repo():
    """Kosongkan repo in-memory singleton sebelum setiap test."""
    repo = get_repo()
    repo._projects.clear()
    repo._nodes.clear()
    repo._links.clear()
    repo._scenarios.clear()
    repo._configs.clear()
    repo._configs_by_node.clear()
    repo._sites.clear()
    repo._racks.clear()
    repo._cables.clear()
    repo._power_feeds.clear()
    repo._activities.clear()
    repo._grade_results.clear()
    repo._fiber_paths.clear()
    repo._rf_studies.clear()
    repo._import_snapshots.clear()
    yield


@pytest.fixture(autouse=True)
def _seed_admin():
    """Tanam user admin tes sebelum tiap test (RB-01).

    Membersihkan ``security._users`` setelah test selesai sehingga state
    tidak bocor antar test. Fixture ini bersifat *autouse* agar test yang
    menggunakan ``TestClient`` secara langsung juga mendapat user yang valid.
    """
    sec._users.clear()
    sec._rate_buckets.clear()   # isolasi rate-limit antar test
    sec._auth_store_path = None  # jangan pernah menulis auth store dari test
    sec.init_admin_user(_TEST_USER, _TEST_PASS)
    yield
    sec._users.clear()


# ---- Client fixtures -------------------------------------------------------

@pytest_asyncio.fixture
async def client():
    """Authenticated AsyncClient yang berbicara langsung ke aplikasi ASGI.

    Semua request menyertakan header ``Authorization: Bearer <token>`` yang
    valid sehingga test yang sudah ada tidak perlu menambahkan auth secara
    eksplisit.
    """
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport,
        base_url="http://test",
        headers=make_auth_headers(),
    ) as ac:
        yield ac


@pytest_asyncio.fixture
async def anon_client():
    """Unauthenticated AsyncClient — dipakai untuk test skenario error 401."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
