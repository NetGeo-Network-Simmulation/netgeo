"""Terrain elevation provider + line-of-sight analysis service.

Fetches a sampled elevation profile between two WGS84 points from public data
and feeds it to the engine's ``line_of_sight`` / Fresnel analysis. Source: the
AWS Open Data "Terrain Tiles" (Terrarium PNG, no key; SRTM/GMTED and national
DEMs, attribution in LEGAL.md), then the open-elevation API when the tiles fail
(open-elevation alone answered 503 on 19 Dec 2026, so every profile was flat).
The provider call is **best-effort and sandboxed**:

  * hard request timeout (no hanging the event loop),
  * the host is pinned to an allowlisted provider (no SSRF: callers cannot point
    this at arbitrary internal hosts),
  * on any failure it raises :class:`ElevationUnavailable` so the API layer can
    return a clean 503 instead of leaking a stack trace.

For fully offline / deterministic use, callers may pass a pre-fetched profile to
the LoS endpoint and skip the network entirely.

F67: ``fetch_profile`` reports *which* of those two things happened via its
``TerrainSource`` return leg. Offline homelab installs still get a usable
(flat-terrain) result when the provider is unreachable — but callers must
propagate that leg into the response so the UI can flag the result as
terrain-flattened rather than presenting it as real DEM data.
"""
from __future__ import annotations

import asyncio
import logging
import math
import struct
import zlib
from collections.abc import Callable
from typing import Literal

import httpx

from engine import wireless as rf

logger = logging.getLogger("netgeo.elevation")

# Allowlisted provider — pinned to avoid SSRF via a user-supplied base URL.
_PROVIDER_URL = "https://api.open-elevation.com/api/v1/lookup"
_TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
_TILE_PX = 256
_MAX_ZOOM = 12        # ~38 m per pixel at the equator, about the native DEM step
_MAX_TILES = 6        # per profile; longer paths drop a zoom level instead of fetching more
_TILE_CACHE_SIZE = 64  # decoded tiles (~200 kB each) kept in memory, oldest dropped first
_TIMEOUT_S = 8.0
_MAX_SAMPLES = 256


class ElevationUnavailable(RuntimeError):
    """The elevation provider could not be reached / returned bad data."""


TerrainSource = Literal["dem", "flat_fallback"]


def _interpolate_points(
    a_lat: float, a_lon: float, b_lat: float, b_lon: float, samples: int
) -> list[tuple[float, float, float]]:
    """Evenly-spaced (lat, lon, distance_from_a_m) samples along the great line."""
    samples = max(2, min(samples, _MAX_SAMPLES))
    total = rf.haversine_m(a_lat, a_lon, b_lat, b_lon)
    out: list[tuple[float, float, float]] = []
    for i in range(samples):
        t = i / (samples - 1)
        lat = a_lat + (b_lat - a_lat) * t
        lon = a_lon + (b_lon - a_lon) * t
        out.append((lat, lon, total * t))
    return out


def _flat_profile(pts: list[tuple[float, float, float]]) -> list[dict]:
    """Return zero-elevation (flat terrain) fallback for all interpolated points."""
    return [
        {
            "lat": lat,
            "lon": lon,
            "elevation_m": 0.0,
            "distance_m": round(dist, 2),
        }
        for lat, lon, dist in pts
    ]


def _decode_png_rgb(data: bytes) -> bytes:
    """Raw RGB rows of a 256x256 8-bit, non-interlaced RGB PNG (the only kind the Terrarium set holds)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    pos, idat = 8, b""
    while pos + 8 <= len(data):
        size, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + size]
        if kind == b"IHDR" and struct.unpack(">IIBBBBB", body) != (_TILE_PX, _TILE_PX, 8, 2, 0, 0, 0):
            raise ValueError("unexpected elevation tile format")
        if kind == b"IDAT":
            idat += body
        pos += 12 + size
    stride = _TILE_PX * 3
    want = (stride + 1) * _TILE_PX
    raw = zlib.decompressobj().decompress(idat, want)  # bounded: a hostile tile cannot inflate past one image
    if len(raw) != want:
        raise ValueError("truncated elevation tile")
    out = bytearray()
    prev = bytearray(stride)
    for y in range(_TILE_PX):
        kind, row = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a, b, c = (row[i - 3] if i >= 3 else 0), prev[i], (prev[i - 3] if i >= 3 else 0)
            if kind == 1:
                row[i] = (row[i] + a) & 255
            elif kind == 2:
                row[i] = (row[i] + b) & 255
            elif kind == 3:
                row[i] = (row[i] + (a + b) // 2) & 255
            elif kind == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += row
        prev = row
    return bytes(out)


_tiles: dict[tuple[int, int, int], bytes] = {}


def _pixel(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    """Web Mercator pixel of a point at ``zoom``."""
    size = _TILE_PX << zoom
    phi = math.radians(max(-85.0, min(85.0, lat)))
    x = int((lon + 180.0) / 360.0 * size)
    y = int((1.0 - math.asinh(math.tan(phi)) / math.pi) / 2.0 * size)
    return min(max(x, 0), size - 1), min(max(y, 0), size - 1)


async def _tile_elevations(pts: list[tuple[float, float, float]], max_tiles: int = _MAX_TILES) -> list[float]:
    """Terrain height (m) at each point from the Terrarium tiles; raises httpx.HTTPError/ValueError."""
    for zoom in range(_MAX_ZOOM, -1, -1):
        pixels = [_pixel(lat, lon, zoom) for lat, lon, _ in pts]
        keys = {(zoom, x // _TILE_PX, y // _TILE_PX) for x, y in pixels}
        if len(keys) <= max_tiles:
            break
    tiles = {k: _tiles[k] for k in keys if k in _tiles}
    missing = [k for k in keys if k not in tiles]
    if missing:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            answers = await asyncio.gather(*(client.get(_TILE_URL.format(z=z, x=x, y=y)) for z, x, y in missing))
        for key, resp in zip(missing, answers, strict=True):
            resp.raise_for_status()
            try:
                tiles[key] = _tiles[key] = await asyncio.to_thread(_decode_png_rgb, resp.content)
            except (zlib.error, struct.error) as exc:
                raise ValueError(f"bad elevation tile: {exc}") from exc
        while len(_tiles) > _TILE_CACHE_SIZE:
            _tiles.pop(next(iter(_tiles)))
    out = []
    for x, y in pixels:
        tile = tiles[zoom, x // _TILE_PX, y // _TILE_PX]
        i = ((y % _TILE_PX) * _TILE_PX + x % _TILE_PX) * 3
        out.append(round(tile[i] * 256 + tile[i + 1] + tile[i + 2] / 256 - 32768, 1))
    return out


async def fetch_profile(
    a_lat: float, a_lon: float, b_lat: float, b_lon: float, samples: int = 24,
    *, fallback_to_flat: bool = False,
) -> tuple[list[dict], TerrainSource]:
    """Return ``([{lat, lon, elevation_m, distance_m}, ...], terrain_source)``.

    When ``fallback_to_flat=True`` (the default for offline-tolerant callers),
    a network or provider error silently returns a flat-terrain profile
    (elevation_m=0.0, ``terrain_source="flat_fallback"``) instead of raising.
    When ``fallback_to_flat=False`` (the default for the elevation-proxy
    endpoint that must signal provider unavailability explicitly), raises
    :class:`ElevationUnavailable`.

    Callers MUST propagate ``terrain_source`` into the response (F67) — a
    flat-fallback result must never be presented to the user as real terrain.
    """
    pts = _interpolate_points(a_lat, a_lon, b_lat, b_lon, samples)
    try:
        heights = await _tile_elevations(pts)
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("terrain tiles unavailable: %s", exc)
    else:
        return [
            {"lat": lat, "lon": lon, "elevation_m": h, "distance_m": round(dist, 2)}
            for (lat, lon, dist), h in zip(pts, heights, strict=True)
        ], "dem"
    locations = [{"latitude": lat, "longitude": lon} for lat, lon, _ in pts]
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S) as client:
            resp = await client.post(_PROVIDER_URL, json={"locations": locations})
            resp.raise_for_status()
            results = resp.json().get("results", [])
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("elevation provider unavailable: %s", exc)
        if fallback_to_flat:
            logger.info("returning flat-terrain profile (elevation_m=0) as offline fallback")
            return _flat_profile(pts), "flat_fallback"
        raise ElevationUnavailable(str(exc)) from exc

    if len(results) != len(pts):
        if fallback_to_flat:
            logger.warning(
                "elevation provider returned mismatched length (%d vs %d); "
                "using flat-terrain fallback",
                len(results), len(pts),
            )
            return _flat_profile(pts), "flat_fallback"
        raise ElevationUnavailable("elevation provider returned mismatched length")

    return [
        {
            "lat": pts[i][0],
            "lon": pts[i][1],
            "elevation_m": float(results[i].get("elevation", 0.0)),
            "distance_m": round(pts[i][2], 2),
        }
        for i in range(len(pts))
    ], "dem"


_GRID = 129           # heights per side of an area
_GRID_TILES = 12


async def height_field(min_lat: float, min_lon: float, max_lat: float, max_lon: float) -> tuple[Callable[[float, float], float], TerrainSource]:
    """Terrain height (m) anywhere inside an area, as a function of latitude and longitude. Flat, and said so, without the tiles."""
    d_lat, d_lon = (max_lat - min_lat) / (_GRID - 1), (max_lon - min_lon) / (_GRID - 1)
    pts = [(min_lat + r * d_lat, min_lon + c * d_lon, 0.0) for r in range(_GRID) for c in range(_GRID)]
    try:
        h = await _tile_elevations(pts, _GRID_TILES)
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("terrain tiles unavailable: %s", exc)
        return (lambda lat, lon: 0.0), "flat_fallback"

    def at(lat: float, lon: float) -> float:
        y, x = min(max((lat - min_lat) / d_lat, 0.0), _GRID - 1.001), min(max((lon - min_lon) / d_lon, 0.0), _GRID - 1.001)
        r, c = int(y), int(x)
        fy, fx, i = y - r, x - c, r * _GRID + c
        return (h[i] * (1 - fx) + h[i + 1] * fx) * (1 - fy) + (h[i + _GRID] * (1 - fx) + h[i + _GRID + 1] * fx) * fy

    return at, "dem"


def analyse_los(
    distance_m: float,
    frequency_ghz: float,
    tx_height_m: float,
    rx_height_m: float,
    profile: list[dict],
) -> rf.LosResult:
    """Run the engine LoS/Fresnel analysis over a ``{distance_m, elevation_m}``
    profile (as produced by :func:`fetch_profile` or supplied by the caller)."""
    samples = [(p["distance_m"], p["elevation_m"]) for p in profile]
    samples.sort(key=lambda s: s[0])
    return rf.line_of_sight(
        distance_m=distance_m,
        freq_hz=frequency_ghz * 1e9,
        tx_height_m=tx_height_m,
        rx_height_m=rx_height_m,
        profile=samples,
    )


def even_heights(profile: list[dict]) -> list[float]:
    """The heights of a profile at equal steps, whatever steps a caller supplied."""
    pts = sorted((p["distance_m"], p["elevation_m"]) for p in profile)
    n, start, step = len(pts), pts[0][0], (pts[-1][0] - pts[0][0]) / (len(pts) - 1)
    out, k = [], 0
    for i in range(n):
        x = start + i * step
        while k < n - 2 and pts[k + 1][0] < x:
            k += 1
        (x0, h0), (x1, h1) = pts[k], pts[k + 1]
        out.append(h0 + (h1 - h0) * min(1.0, max(0.0, (x - x0) / (x1 - x0))) if x1 > x0 else h1)
    return out


def terrain_loss_db(
    distance_m: float, frequency_ghz: float, tx_height_m: float, rx_height_m: float, profile: list[dict]
) -> float:
    """Diffraction loss (dB) over the same profile :func:`analyse_los` judges."""
    samples = sorted((p["distance_m"], p["elevation_m"]) for p in profile)
    return rf.diffraction_loss_db(distance_m, frequency_ghz * 1e9, tx_height_m, rx_height_m, samples)


__all__ = [
    "_PROVIDER_URL",
    "ElevationUnavailable",
    "TerrainSource",
    "analyse_los",
    "even_heights",
    "fetch_profile",
    "height_field",
    "terrain_loss_db",
]
