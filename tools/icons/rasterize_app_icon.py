"""Rasterize packaging/icons/svg/*.svg -> netgeo-N.png, netgeo.ico, web favicon, contact sheet.
Needs only PySide6 (QSvgRenderer). Usage: python rasterize_app_icon.py [sheet.png]"""
import sys
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer
import struct
from PySide6.QtGui import QColor

ROOT = Path(__file__).resolve().parents[2]
ICONS = ROOT / "packaging/icons"
SIZES = [16, 32, 48, 64, 128, 256, 512]
master = lambda n: ICONS / "svg" / f"netgeo-{16 if n <= 16 else 32 if n <= 48 else 64}.svg"

app = QGuiApplication.instance() or QGuiApplication(["x"])
def render(n):
    img = QImage(n, n, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img); p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    QSvgRenderer(str(master(n))).render(p); p.end()
    out = ICONS / f"netgeo-{n}.png"
    img.save(str(out))
    return img, out.read_bytes()

ims = {n: render(n) for n in SIZES}

# PNG-in-ICO container (Vista+), written by hand so Pillow is not needed.
ico_sizes = [16, 32, 48, 256]
off = 6 + 16 * len(ico_sizes)
hdr, body = struct.pack("<HHH", 0, 1, len(ico_sizes)), b""
for n in ico_sizes:
    data = ims[n][1]
    hdr += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), off + len(body))
    body += data
(ICONS / "netgeo.ico").write_bytes(hdr + body)
(ROOT / "frontend/public/netgeo.svg").write_text((ICONS / "svg/netgeo-64.svg").read_text())

if len(sys.argv) > 1:
    W = sum(SIZES) + 40 * (len(SIZES) + 1); H = 592
    sheet = QImage(W, 2 * H, QImage.Format_RGB32)
    p = QPainter(sheet)
    for row, bg in enumerate(["#F4F1EA", "#14161A"]):
        p.fillRect(0, row * H, W, H, QColor(bg))
        x = 40
        for n in SIZES:
            p.drawImage(x, row * H + 40, ims[n][0]); x += n + 40
    p.end()
    Path(sys.argv[1]).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(sys.argv[1])
