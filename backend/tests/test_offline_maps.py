"""Test: offline map tiles (OFFLINE-MAP-1).

Two paths must both work:
  1. No local MBTiles file (test default, see conftest) -> status reports
     unavailable and the tile endpoint 404s, i.e. today's online-only
     behavior is untouched.
  2. A valid local MBTiles file is configured -> status reports it and the
     tile endpoint serves bytes straight out of the file.
Plus: a corrupt file must fail honestly (unavailable), never a silent blank
tile.
"""
from __future__ import annotations

import gzip
import json
import sqlite3

import httpx
import pytest

from app.core.config import get_settings
from app.services import offline_maps

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_FAKE_TILE = _PNG_MAGIC + b"fake-tile-bytes"
_FAKE_MVT = b"not-real-protobuf-but-thats-fine-for-a-header-test"


def _make_mbtiles(path, *, with_tile=True):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    conn.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
    conn.executemany(
        "INSERT INTO metadata (name, value) VALUES (?, ?)",
        [("name", "Test Region"), ("attribution", "Test Attribution"), ("minzoom", "0"), ("maxzoom", "10")],
    )
    if with_tile:
        # XYZ (3, 2, 5) <-> MBTiles TMS row = 2**3 - 1 - 5 = 2
        conn.execute(
            "INSERT INTO tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (3, 2, 2, ?)",
            (_FAKE_TILE,),
        )
    conn.commit()
    conn.close()


def _make_vector_mbtiles(path):
    """A minimal MBTiles fixture shaped like a real Planetiler/Martin output
    (memory mbtiles-vector-spike-2026-09-19): format=pbf, a vector_layers
    schema in the 'json' metadata value, and a gzip-compressed MVT blob —
    exactly what Martin measured serving for real cartography."""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    conn.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
    vector_layers = [{"id": "water", "fields": {"class": "String"}, "minzoom": 0, "maxzoom": 14}]
    conn.executemany(
        "INSERT INTO metadata (name, value) VALUES (?, ?)",
        [
            ("name", "Vector Test Region"),
            ("attribution", "© OpenMapTiles © OpenStreetMap contributors"),
            ("format", "pbf"),
            ("minzoom", "0"),
            ("maxzoom", "14"),
            ("json", json.dumps({"vector_layers": vector_layers})),
        ],
    )
    gz = gzip.compress(_FAKE_MVT)
    conn.execute(
        "INSERT INTO tiles (zoom_level, tile_column, tile_row, tile_data) VALUES (3, 2, 2, ?)",
        (gz,),
    )
    conn.commit()
    conn.close()


async def test_no_local_file_falls_back_to_online(client):
    """Test default: NETGEO_OFFLINE_MAP_PATH="" -> unavailable, tile 404s."""
    resp = await client.get("/api/maps/status")
    assert resp.status_code == 200
    assert resp.json() == {
        "available": False,
        "path": None,
        "region": None,
        "attribution": None,
        "format": None,
        "vector_layers": None,
    }

    tile_resp = await client.get("/api/maps/tiles/3/2/5")
    assert tile_resp.status_code == 404


async def test_valid_local_file_is_served(client, tmp_path, monkeypatch):
    mbtiles = tmp_path / "region.mbtiles"
    _make_mbtiles(mbtiles)
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(mbtiles))

    status = (await client.get("/api/maps/status")).json()
    assert status["available"] is True
    assert status["region"] == "Test Region"
    assert status["attribution"] == "Test Attribution"
    assert status["min_zoom"] == 0
    assert status["max_zoom"] == 10
    assert status["format"] is None  # raster fixture has no metadata.format
    assert status["vector_layers"] is None

    tile_resp = await client.get("/api/maps/tiles/3/2/5")
    assert tile_resp.status_code == 200
    assert tile_resp.content == _FAKE_TILE
    assert tile_resp.headers["content-type"] == "image/png"
    assert "content-encoding" not in tile_resp.headers


async def test_missing_tile_in_valid_file_404s(client, tmp_path, monkeypatch):
    mbtiles = tmp_path / "region.mbtiles"
    _make_mbtiles(mbtiles, with_tile=False)
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(mbtiles))

    tile_resp = await client.get("/api/maps/tiles/3/2/5")
    assert tile_resp.status_code == 404


async def test_vector_format_status_and_tile_headers(client, tmp_path, monkeypatch):
    """OFFLINE-MAP-4: format=pbf MBTiles installs and serves like Martin does
    (memory mbtiles-vector-spike-2026-09-19) — status exposes format/
    vector_layers, and a gzip-accepting client gets the compressed blob back
    unchanged with Content-Encoding: gzip."""
    mbtiles = tmp_path / "vector.mbtiles"
    _make_vector_mbtiles(mbtiles)
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(mbtiles))

    status = (await client.get("/api/maps/status")).json()
    assert status["available"] is True
    assert status["format"] == "pbf"
    assert status["vector_layers"] == [{"id": "water", "fields": {"class": "String"}, "minzoom": 0, "maxzoom": 14}]
    assert "OpenStreetMap" in status["attribution"]

    # httpx sends "Accept-Encoding: gzip" by default and transparently
    # decodes a gzip-Content-Encoding response, so .content below is already
    # the decompressed MVT bytes even though the wire body was untouched.
    tile_resp = await client.get("/api/maps/tiles/3/2/5")
    assert tile_resp.status_code == 200
    assert tile_resp.headers["content-type"] == "application/x-protobuf"
    assert tile_resp.headers["content-encoding"] == "gzip"
    assert tile_resp.content == _FAKE_MVT


async def test_vector_tile_decompressed_for_client_without_gzip(client, tmp_path, monkeypatch):
    """A client that can't decompress gzip itself (no Accept-Encoding: gzip)
    must get plain, already-decompressed bytes and no Content-Encoding
    header — matching Martin's measured no-Accept-Encoding behavior."""
    mbtiles = tmp_path / "vector.mbtiles"
    _make_vector_mbtiles(mbtiles)
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(mbtiles))

    tile_resp = await client.get("/api/maps/tiles/3/2/5", headers={"Accept-Encoding": "identity"})
    assert tile_resp.status_code == 200
    assert tile_resp.headers["content-type"] == "application/x-protobuf"
    assert "content-encoding" not in tile_resp.headers
    assert tile_resp.content == _FAKE_MVT


def _make_view_backed_vector_mbtiles(path):
    """Real Planetiler output (memory mbtiles-vector-spike-2026-09-19, and
    confirmed against the actual maluku.mbtiles fixture during this slice's
    manual QA) stores tiles as tiles_shallow + tiles_data with a `tiles` VIEW
    joining them for de-duplication — not a plain table. A validity check
    that only looks for type='table' rejects every real vector MBTiles this
    feature exists to support; this fixture is the regression guard for
    that (see offline_maps.py `_has_tiles`)."""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
    conn.execute("CREATE TABLE tiles_data (tile_data_id INTEGER PRIMARY KEY, tile_data BLOB)")
    conn.execute(
        "CREATE TABLE tiles_shallow (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data_id INTEGER)"
    )
    conn.execute(
        "CREATE VIEW tiles AS SELECT zoom_level, tile_column, tile_row, tile_data "
        "FROM tiles_shallow JOIN tiles_data USING (tile_data_id)"
    )
    conn.executemany(
        "INSERT INTO metadata (name, value) VALUES (?, ?)",
        [("name", "View Region"), ("attribution", "Test Attribution"), ("format", "pbf")],
    )
    gz = gzip.compress(_FAKE_MVT)
    conn.execute("INSERT INTO tiles_data (tile_data_id, tile_data) VALUES (1, ?)", (gz,))
    conn.execute(
        "INSERT INTO tiles_shallow (zoom_level, tile_column, tile_row, tile_data_id) VALUES (3, 2, 2, 1)"
    )
    conn.commit()
    conn.close()


async def test_view_backed_tiles_schema_is_accepted(client, tmp_path, monkeypatch):
    """Planetiler-shaped MBTiles (tiles as a VIEW, not a table) must install
    and serve exactly like a plain-table file."""
    mbtiles = tmp_path / "view.mbtiles"
    _make_view_backed_vector_mbtiles(mbtiles)
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(mbtiles))

    status = (await client.get("/api/maps/status")).json()
    assert status["available"] is True
    assert status["format"] == "pbf"

    tile_resp = await client.get("/api/maps/tiles/3/2/5")
    assert tile_resp.status_code == 200
    assert tile_resp.content == _FAKE_MVT


async def test_upload_accepts_view_backed_tiles_schema(client, tmp_path, monkeypatch):
    target = tmp_path / "installed.mbtiles"
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))
    src = tmp_path / "src.mbtiles"
    _make_view_backed_vector_mbtiles(src)

    resp = await client.post(
        "/api/maps/offline-map/upload",
        files={"file": ("view.mbtiles", src.read_bytes(), "application/octet-stream")},
    )
    assert resp.status_code == 200
    assert resp.json()["available"] is True


async def test_corrupt_file_falls_back_honestly(client, tmp_path, monkeypatch):
    """Not-a-database file must report unavailable, never a blank 200 tile."""
    corrupt = tmp_path / "broken.mbtiles"
    corrupt.write_bytes(b"this is not a sqlite database")
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(corrupt))

    status = (await client.get("/api/maps/status")).json()
    assert status["available"] is False

    tile_resp = await client.get("/api/maps/tiles/3/2/5")
    assert tile_resp.status_code == 404


async def test_configured_path_that_does_not_exist_is_unavailable(client, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(tmp_path / "nope.mbtiles"))

    status = (await client.get("/api/maps/status")).json()
    assert status["available"] is False
    assert status["path"] is None


# --------------------------------------------------------------------------
# Install endpoints (OFFLINE-MAP-3) — upload / download-by-URL / remove.
# The .rpm/.deb install path has no interactive step, so these let the
# in-app first-run screen (and Settings, later) install a region file
# instead of only the CLI installer flags.
# --------------------------------------------------------------------------


def _mbtiles_bytes() -> bytes:
    """A minimal-but-valid MBTiles file, as raw bytes (for upload)."""
    import tempfile
    from pathlib import Path

    # TemporaryDirectory, not NamedTemporaryFile: Windows cannot reopen a still-open temp file by name.
    with tempfile.TemporaryDirectory() as d:
        _make_mbtiles(Path(d) / "t.mbtiles")
        return (Path(d) / "t.mbtiles").read_bytes()


async def test_upload_installs_and_status_reflects_it(client, tmp_path, monkeypatch):
    target = tmp_path / "installed.mbtiles"
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))

    resp = await client.post(
        "/api/maps/offline-map/upload",
        files={"file": ("region.mbtiles", _mbtiles_bytes(), "application/octet-stream")},
    )
    assert resp.status_code == 200
    assert resp.json()["available"] is True
    assert target.is_file()

    status = (await client.get("/api/maps/status")).json()
    assert status["available"] is True
    assert status["region"] == "Test Region"


async def test_upload_rejects_non_mbtiles_and_leaves_nothing_behind(client, tmp_path, monkeypatch):
    target = tmp_path / "installed.mbtiles"
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))

    resp = await client.post(
        "/api/maps/offline-map/upload",
        files={"file": ("garbage.mbtiles", b"not a sqlite file", "application/octet-stream")},
    )
    assert resp.status_code == 422
    assert not target.exists()
    # No leftover .part temp files either.
    assert list(tmp_path.iterdir()) == []


async def test_download_rejects_non_http_url(client, tmp_path, monkeypatch):
    target = tmp_path / "installed.mbtiles"
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))

    resp = await client.post("/api/maps/offline-map/download", json={"url": "file:///etc/passwd"})
    assert resp.status_code == 422
    assert not target.exists()


async def test_remove_deletes_installed_file(client, tmp_path, monkeypatch):
    target = tmp_path / "installed.mbtiles"
    _make_mbtiles(target)
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))

    assert (await client.get("/api/maps/status")).json()["available"] is True

    resp = await client.delete("/api/maps/offline-map")
    assert resp.status_code == 200
    assert resp.json()["available"] is False
    assert not target.exists()


async def test_remove_is_a_noop_when_nothing_installed(client, tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(tmp_path / "nope.mbtiles"))

    resp = await client.delete("/api/maps/offline-map")
    assert resp.status_code == 200
    assert resp.json()["available"] is False


# --- SEC-2: attribution sanitizer + download SSRF guard -------------------


def test_sanitize_attribution_strips_iframe_srcdoc_payload():
    payload = (
        'OSM <iframe srcdoc="<script>parent.sessionStorage</script>"></iframe>'
        '<img src=x onerror=alert(1)><script>alert(1)</script>'
        '<a href="javascript:alert(1)" onclick="x()">bad</a>'
        '<a href="https://osm.org/copyright" onclick="x()" style="x">&copy; OSM</a>'
    )
    out = offline_maps.sanitize_attribution(payload)
    assert out == (
        'OSM bad<a href="https://osm.org/copyright" target="_blank" '
        'rel="noopener noreferrer">\xa9 OSM</a>'
    )
    for bad in ("iframe", "srcdoc", "script", "onerror", "onclick", "javascript:", "<img", "style"):
        assert bad not in out


def test_sanitize_attribution_keeps_plain_text_and_escapes():
    assert offline_maps.sanitize_attribution("\xa9 OpenMapTiles \xa9 OpenStreetMap contributors") == (
        "\xa9 OpenMapTiles \xa9 OpenStreetMap contributors"
    )
    assert offline_maps.sanitize_attribution("a < b & c") == "a &lt; b &amp; c"
    assert offline_maps.sanitize_attribution(None) is None
    assert offline_maps.sanitize_attribution("<iframe></iframe>") is None
    # http:// and data: links lose the anchor but keep the text
    assert offline_maps.sanitize_attribution('<a href="http://x.test">t</a>') == "t"
    assert offline_maps.sanitize_attribution('<a href="https://x.test">t') == (
        '<a href="https://x.test" target="_blank" rel="noopener noreferrer">t</a>'
    )


async def test_status_returns_sanitized_attribution(client, tmp_path, monkeypatch):
    path = tmp_path / "evil.mbtiles"
    _make_mbtiles(path)
    conn = sqlite3.connect(path)
    conn.execute(
        "UPDATE metadata SET value=? WHERE name='attribution'",
        ('<iframe srcdoc="<script>alert(1)</script>"></iframe>ok',),
    )
    conn.commit()
    conn.close()
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(path))
    body = (await client.get("/api/maps/status")).json()
    assert body["attribution"] == "ok"


def _dns(monkeypatch, table):
    def fake(host, port, *a, **k):
        if host not in table:
            raise OSError("nxdomain")
        ips = table[host]
        return [(2 if ":" not in ip else 10, 1, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(offline_maps.socket, "getaddrinfo", fake)


@pytest.mark.parametrize(
    "ip",
    ["127.0.0.1", "10.0.0.5", "192.168.1.1", "172.16.0.1", "169.254.169.254", "100.64.0.1",
     "224.0.0.1", "0.0.0.0", "::1", "fe80::1", "fd00:ec2::254", "::ffff:127.0.0.1", "ff02::1"],
)
def test_public_addresses_rejects_non_public(monkeypatch, ip):
    _dns(monkeypatch, {"h.test": [ip]})
    with pytest.raises(ValueError, match="not a public address"):
        offline_maps._public_addresses("h.test", 443)


def test_public_addresses_rejects_mixed_answers_and_accepts_public(monkeypatch):
    _dns(monkeypatch, {"mixed.test": ["93.184.216.34", "10.0.0.1"], "ok.test": ["93.184.216.34"]})
    with pytest.raises(ValueError):
        offline_maps._public_addresses("mixed.test", 443)
    assert offline_maps._public_addresses("ok.test", 443) == ["93.184.216.34"]


def _sec2_mbtiles_bytes(tmp_path):
    p = tmp_path / "src.mbtiles"
    _make_mbtiles(p)
    return p.read_bytes()


async def test_download_blocks_private_initial_url(client, tmp_path, monkeypatch):
    target = tmp_path / "installed.mbtiles"
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))
    _dns(monkeypatch, {"internal.test": ["10.1.2.3"]})
    for url in ("http://internal.test/x.mbtiles", "http://127.0.0.1:8000/x", "http://[::1]/x"):
        resp = await client.post("/api/maps/offline-map/download", json={"url": url})
        assert resp.status_code == 422, url
    assert not target.exists()


def test_download_blocks_redirect_to_metadata_and_pins_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(tmp_path / "i.mbtiles"))
    _dns(monkeypatch, {"pub.test": ["93.184.216.34"], "meta.test": ["169.254.169.254"]})
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.host, request.headers["host"]))
        return httpx.Response(302, headers={"location": "http://meta.test/latest"})

    with pytest.raises(ValueError, match="not a public address"):
        offline_maps.install_from_url("http://pub.test/a", transport=httpx.MockTransport(handler))
    # first hop went to the pinned IP with the original Host; second never sent
    assert seen == [("93.184.216.34", "pub.test")]
    assert not (tmp_path / "i.mbtiles").exists()


def test_download_limits_redirect_hops(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(tmp_path / "i.mbtiles"))
    _dns(monkeypatch, {"pub.test": ["93.184.216.34"]})
    count = []

    def handler(request):
        count.append(1)
        return httpx.Response(301, headers={"location": "/again"})

    with pytest.raises(ValueError, match="too many redirects"):
        offline_maps.install_from_url("https://pub.test/a", transport=httpx.MockTransport(handler))
    assert len(count) == offline_maps.MAX_REDIRECTS + 1


def test_download_follows_public_redirect_and_installs(tmp_path, monkeypatch):
    target = tmp_path / "i.mbtiles"
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(target))
    _dns(monkeypatch, {"pub.test": ["93.184.216.34"], "cdn.test": ["93.184.216.35"]})
    data = _sec2_mbtiles_bytes(tmp_path)

    def handler(request):
        if request.headers["host"] == "pub.test":
            return httpx.Response(302, headers={"location": "https://cdn.test/f.mbtiles"})
        return httpx.Response(200, content=data)

    status = offline_maps.install_from_url("http://pub.test/a", transport=httpx.MockTransport(handler))
    assert status["available"] is True and target.exists()


def test_download_enforces_size_and_time_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "NETGEO_OFFLINE_MAP_PATH", str(tmp_path / "i.mbtiles"))
    _dns(monkeypatch, {"pub.test": ["93.184.216.34"]})
    monkeypatch.setattr(offline_maps, "MAX_OFFLINE_MAP_BYTES", 10)
    big = httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 100))
    with pytest.raises(ValueError, match="exceeds"):
        offline_maps.install_from_url("http://pub.test/a", transport=big)

    monkeypatch.setattr(offline_maps, "MAX_OFFLINE_MAP_BYTES", 4 * 1024**3)
    monkeypatch.setattr(offline_maps, "MAX_DOWNLOAD_SECONDS", -1.0)
    with pytest.raises(ValueError, match="time limit"):
        offline_maps.install_from_url("http://pub.test/a", transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x")))
    assert list(tmp_path.glob("*.part")) == []
