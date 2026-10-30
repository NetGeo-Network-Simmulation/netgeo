"""Remove vendor-logo geometry from a GLB, stdlib only (struct + json).

A node is a logo when its name contains "logo" or its extras flag it (`extras.logo` or
"logo" in `extras.tags`). The node, its descendants and everything only they reach (mesh,
material, texture, image, sampler, accessor, bufferView) are dropped and the BIN chunk is
repacked, so no logo byte survives.

EXT_meshopt_compression is safe to cut: every compressed bufferView is an independent stream
(a stored range in buffer 0 plus a decoded-size view in the virtual fallback buffer 1), so a
view is removed or moved as a unit and never re-encoded.

prune(raw) -> (bytes, removed node names). Raises ValueError if a logo name would survive
(for example a logo mesh hung on a node not named logo); the caller reports the file.
"""
from __future__ import annotations

import copy
import json
import struct

_MESHOPT = ("EXT_meshopt_compression", "KHR_meshopt_compression")
_TEX_KEYS = ("baseColorTexture", "metallicRoughnessTexture", "normalTexture", "occlusionTexture", "emissiveTexture")


def parse(raw: bytes) -> tuple[dict, bytes]:
    jlen, jtype = struct.unpack_from("<I4s", raw, 12)
    if raw[:4] != b"glTF" or jtype != b"JSON":
        raise ValueError("not a GLB")
    doc = json.loads(raw[20:20 + jlen])
    cursor = 20 + jlen
    blob = b""
    if cursor < len(raw):
        blen, btype = struct.unpack_from("<I4s", raw, cursor)
        if btype != b"BIN\x00":
            raise ValueError("unexpected second chunk")
        blob = raw[cursor + 8:cursor + 8 + blen]
    return doc, blob


def pack(doc: dict, blob: bytes) -> bytes:
    text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\x00" * (-len(blob) % 4)
    body = struct.pack("<I4s", len(text), b"JSON") + text
    if blob:
        body += struct.pack("<I4s", len(blob), b"BIN\x00") + blob
    return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def is_logo(item: dict) -> bool:
    extras = item.get("extras") or {}
    return ("logo" in str(item.get("name", "")).casefold() or bool(extras.get("logo"))
            or "logo" in [str(t).casefold() for t in extras.get("tags", [])])


def logo_names(doc: dict) -> list[str]:
    """Every named/tagged logo item still present (empty after a successful prune)."""
    return [f"{key}:{item.get('name')}" for key in ("nodes", "meshes", "materials", "textures", "images", "samplers")
            for item in doc.get(key, []) if is_logo(item)]


def _tex_refs(material: dict):
    """Yield every texture-info dict ({"index": n}) in a material, extensions included."""
    stack = [material]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            for key, child in value.items():
                if key in _TEX_KEYS and isinstance(child, dict) and isinstance(child.get("index"), int):
                    yield child
                else:
                    stack.append(child)
        elif isinstance(value, list):
            stack.extend(value)


def _keep(items: list, used: set[int]) -> dict[int, int]:
    return {old: new for new, old in enumerate(i for i in range(len(items)) if i in used)}


def prune(raw: bytes) -> tuple[bytes, list[str]]:
    doc, blob = parse(raw)
    doc = copy.deepcopy(doc)
    nodes = doc.get("nodes", [])
    dead = {i for i, node in enumerate(nodes) if is_logo(node)}
    stack = list(dead)
    while stack:
        for child in nodes[stack.pop()].get("children", []):
            if child not in dead:
                dead.add(child)
                stack.append(child)
    if not dead:
        if logo_names(doc):
            raise ValueError(f"logo items without a logo node: {logo_names(doc)}")
        return raw, []
    removed = [nodes[i].get("name", f"#{i}") for i in sorted(dead)]

    # ---- reachability from the scene roots, minus the dead nodes ----------------------------
    live: set[int] = set()
    stack = [r for scene in doc.get("scenes", []) for r in scene.get("nodes", []) if r not in dead]
    while stack:
        i = stack.pop()
        if i not in live:
            live.add(i)
            stack.extend(c for c in nodes[i].get("children", []) if c not in dead)
    meshes = {nodes[i]["mesh"] for i in live if "mesh" in nodes[i]}
    prims = [p for m in sorted(meshes) for p in doc["meshes"][m]["primitives"]]
    materials = {p["material"] for p in prims if "material" in p}
    textures: set[int] = set()
    for m in sorted(materials):
        textures |= {ref["index"] for ref in _tex_refs(doc["materials"][m])}
    for t in textures:
        if set(doc["textures"][t]) - {"source", "sampler", "name", "extras"}:
            raise ValueError("texture extensions are not supported by the pruner")
    images = {doc["textures"][t]["source"] for t in textures}
    samplers = {doc["textures"][t]["sampler"] for t in textures if "sampler" in doc["textures"][t]}
    accessors = {a for p in prims for a in (*p["attributes"].values(), *([p["indices"]] if "indices" in p else []))}
    views = {doc["accessors"][a]["bufferView"] for a in accessors} | {doc["images"][i]["bufferView"] for i in images}

    maps = {key: _keep(doc.get(key, []), used) for key, used in (
        ("nodes", live), ("meshes", meshes), ("materials", materials), ("textures", textures),
        ("images", images), ("samplers", samplers), ("accessors", accessors), ("bufferViews", views))}
    for key, mapping in maps.items():
        items = doc.get(key, [])
        doc[key] = [items[old] for old in mapping]
        if not doc[key]:
            del doc[key]
    for node in doc["nodes"]:
        if "children" in node:
            node["children"] = [maps["nodes"][c] for c in node["children"] if c in maps["nodes"]]
            if not node["children"]:
                del node["children"]
        if "mesh" in node:
            node["mesh"] = maps["meshes"][node["mesh"]]
    for scene in doc["scenes"]:
        scene["nodes"] = [maps["nodes"][r] for r in scene.get("nodes", []) if r in maps["nodes"]]
    for mesh in doc["meshes"]:
        for p in mesh["primitives"]:
            p["attributes"] = {k: maps["accessors"][v] for k, v in p["attributes"].items()}
            if "indices" in p:
                p["indices"] = maps["accessors"][p["indices"]]
            if "material" in p:
                p["material"] = maps["materials"][p["material"]]
    for material in doc.get("materials", []):
        for ref in _tex_refs(material):
            ref["index"] = maps["textures"][ref["index"]]
    for tex in doc.get("textures", []):
        tex["source"] = maps["images"][tex["source"]]
        if "sampler" in tex:
            tex["sampler"] = maps["samplers"][tex["sampler"]]
    for acc in doc["accessors"]:
        acc["bufferView"] = maps["bufferViews"][acc["bufferView"]]
    for img in doc.get("images", []):
        img["bufferView"] = maps["bufferViews"][img["bufferView"]]

    # ---- repack the BIN chunk: each view's stored bytes move as a unit ----------------------
    out, fallback = bytearray(), 0
    for view in doc["bufferViews"]:
        ext = next((view["extensions"][k] for k in _MESHOPT if k in view.get("extensions", {})), None)
        stored = ext if ext is not None else view
        if stored.get("buffer", view["buffer"]) != 0:
            raise ValueError("stored bytes outside the embedded buffer")
        start = stored.get("byteOffset", 0)
        data = blob[start:start + stored["byteLength"]]
        out += b"\x00" * (-len(out) % 4)
        stored["byteOffset"] = len(out)
        out += data
        if ext is not None:  # decoded-size view in the virtual fallback buffer
            view["byteOffset"] = fallback
            fallback += view["byteLength"] + (-view["byteLength"] % 4)
    out += b"\x00" * (-len(out) % 4)
    doc["buffers"][0]["byteLength"] = len(out)
    if len(doc["buffers"]) > 1:
        if fallback:
            doc["buffers"][1]["byteLength"] = fallback
        else:  # no compressed view left: drop the fallback buffer and the extension
            del doc["buffers"][1]
            for key in ("extensionsUsed", "extensionsRequired"):
                doc[key] = [e for e in doc.get(key, []) if e not in _MESHOPT]
                if not doc[key]:
                    del doc[key]
    if leftovers := logo_names(doc):
        raise ValueError(f"logo items survived pruning: {leftovers}")
    return pack(doc, bytes(out)), removed



def split_tree(root, overlay) -> list[str]:
    """Tracked tree keeps the pruned GLB, `overlay` (git-ignored, same relative path) keeps the logo original.

    Idempotent: an already-pruned file changes nothing, and a stale overlay copy of a now logo-free file is removed.
    Returns the relative paths that were pruned. Text files stay untouched; a GLB that fails to prune raises.
    """
    from pathlib import Path
    root, overlay, done = Path(root), Path(overlay), []
    for path in sorted(root.rglob("*.glb")):
        rel = path.relative_to(root)
        raw = path.read_bytes()
        out, removed = prune(raw)
        twin = overlay / rel
        if removed:
            twin.parent.mkdir(parents=True, exist_ok=True)
            twin.write_bytes(raw)
            path.write_bytes(out)
            done.append(str(rel))
        elif twin.exists() and logo_names(parse(twin.read_bytes())[0]) == []:
            twin.unlink()  # overlay copy has no logo either: nothing to prefer
    return done


if __name__ == "__main__":
    import sys
    root = sys.argv[1] if len(sys.argv) > 1 else "frontend/public/3d"
    done = split_tree(root, sys.argv[2] if len(sys.argv) > 2 else root.rstrip("/") + "-local")
    print(f"pruned {len(done)} GLB(s) under {root}")
