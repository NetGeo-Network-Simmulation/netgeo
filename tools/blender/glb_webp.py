"""Store the PNG textures of our GLBs as lossless WebP (EXT_texture_webp): the same pixels in 40 % of the bytes.

usage: glb_webp.py [--check] [file.glb ...]     default: every GLB under frontend/public/3d
"""
from __future__ import annotations

import io
import json
import struct
import sys
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "3d"
EXT = "EXT_texture_webp"


def read(path: Path) -> tuple[dict, bytes]:
    data = path.read_bytes()
    size = struct.unpack_from("<I", data, 12)[0]
    rest = 20 + size
    return json.loads(data[20:rest]), data[rest + 8:rest + 8 + struct.unpack_from("<I", data, rest)[0]] if rest < len(data) else b""


def pack(doc: dict, blob: bytes) -> bytes:
    head = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
    head += b" " * (-len(head) % 4)
    blob += b"\0" * (-len(blob) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 28 + len(head) + len(blob)) + struct.pack("<I4s", len(head), b"JSON") + head
            + struct.pack("<I4s", len(blob), b"BIN\0") + blob)


@cache  # the same few atlases are in hundreds of files
def webp(raw: bytes) -> bytes:
    from PIL import Image

    image = Image.open(io.BytesIO(raw))
    image.load()
    keep = image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info else "RGB")
    out = io.BytesIO()
    keep.save(out, "WEBP", lossless=True, quality=100, method=4, exact=True)
    assert Image.open(out).convert(keep.mode).tobytes() == keep.tobytes(), "not lossless"
    return out.getvalue()


def convert(path: Path) -> bool:
    doc, blob = read(path)
    todo = {i["bufferView"]: i for i in doc.get("images", []) if i.get("mimeType") == "image/png" and "bufferView" in i}
    if not todo:
        return False
    out = bytearray()
    for n, view in enumerate(doc["bufferViews"]):
        # a meshopt view points at an empty fallback buffer and has its bytes in the extension
        at = view if view.get("buffer", 0) == 0 else view["extensions"]["EXT_meshopt_compression"]
        raw = blob[at.get("byteOffset", 0):at.get("byteOffset", 0) + at["byteLength"]]
        if n in todo:
            raw = webp(raw)
            todo[n]["mimeType"] = "image/webp"
        out += b"\0" * (-len(out) % 4)
        at["byteOffset"], at["byteLength"] = len(out), len(raw)
        out += raw
    converted = {n for n, i in enumerate(doc["images"]) if i.get("mimeType") == "image/webp"}
    for t in doc.get("textures", []):
        if t.get("source") in converted:
            t.setdefault("extensions", {})[EXT] = {"source": t.pop("source")}
    for key in ("extensionsUsed", "extensionsRequired"):
        doc[key] = sorted({*doc.get(key, []), EXT})
    doc["buffers"][0]["byteLength"] = len(out)
    path.write_bytes(pack(doc, bytes(out)))
    return True


if __name__ == "__main__":
    names = [a for a in sys.argv[1:] if a != "--check"]
    files = [Path(n) for n in names] or sorted(ROOT.rglob("*.glb"))
    if "--check" in sys.argv:
        bad = [str(f) for f in files if any(i.get("mimeType") == "image/png" for i in read(f)[0].get("images", []))]
        print("\n".join(bad) or f"{len(files)} GLBs, no PNG left")
        sys.exit(bool(bad))
    before = sum(f.stat().st_size for f in files)
    done = sum(convert(f) for f in files)
    print(f"{done} of {len(files)} GLBs converted, {before / 1e6:.1f} -> {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")
