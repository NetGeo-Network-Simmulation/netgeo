"""What the radio rules of the country say about an outdoor link that has no station licence. It warns, it never blocks.

Indonesia: Peraturan Menteri Komdigi 2/2025, appendix II (operating limits of RLAN under a class licence), which amends Permenkominfo
2/2023. Bands that are not in that table need a radio station licence.
https://jdih.komdigi.go.id/produk_hukum/unduh/id/949/t/peraturan+menteri+komunikasi+dan+digital+nomor+2+tahun+2025
"""
from __future__ import annotations

SOURCE = "Indonesia, Permen Komdigi 2/2025"
# lower and upper edge (MHz), highest EIRP (dBm) and widest channel (MHz) outdoors; None: not allowed outdoors at all
INDONESIA = (
    (2400.0, 2483.5, (36.0, 20.0)),
    (5150.0, 5350.0, None),
    (5725.0, 5825.0, (36.0, 20.0)),
    (5925.0, 6425.0, (14.0, 320.0)),
    (57000.0, 64000.0, None),
)


def in_indonesia(lat: float, lon: float) -> bool:
    # ponytail: a box round the archipelago, so border areas of the neighbours are inside it too; use the real outline when it matters
    return -11.1 <= lat <= 6.1 and 94.9 <= lon <= 141.1


def outdoor_warnings(lat: float, lon: float, freq_mhz: float, stations: list[tuple[str, float, float]]) -> list[str]:
    """``stations``: name, EIRP (dBm) and channel width (MHz) of every transmitter of the link."""
    if not in_indonesia(lat, lon):
        return []
    band = next((b for b in INDONESIA if b[0] <= freq_mhz <= b[1]), None)
    if band is None:
        return [f"{freq_mhz:g} MHz needs a radio station licence ({SOURCE})"]
    low, high, limit = band
    name = f"{low:g}-{high:g} MHz"
    if limit is None:
        return [f"{name} may not be used outdoors ({SOURCE})"]
    out = []
    for who, eirp, _ in stations:
        if eirp > limit[0] + 0.05:
            out.append(f"{who} radiates {eirp:.1f} dBm EIRP, the limit in {name} is {limit[0]:g} dBm: turn it down by {eirp - limit[0]:.1f} dB ({SOURCE})")
    wide = max(w for _, _, w in stations)
    if wide > limit[1]:
        out.append(f"a {wide:g} MHz channel is too wide, the limit in {name} is {limit[1]:g} MHz ({SOURCE})")
    elif freq_mhz - wide / 2 < low or freq_mhz + wide / 2 > high:
        out.append(f"the {wide:g} MHz channel reaches outside {name} ({SOURCE})")
    return out
