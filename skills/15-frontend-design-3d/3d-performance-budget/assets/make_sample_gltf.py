#!/usr/bin/env python3
"""Deterministically generate the tiny sample assets used by gltf_budget.py examples and tests.

    python make_sample_gltf.py              # writes quad.gltf next to this script
    python make_sample_gltf.py --out DIR    # writes quad.gltf and quad.glb into DIR

quad.gltf: one mesh, one indexed primitive (2 triangles, 4 vertices, POSITION + TEXCOORD_0), one material
with a 2x2 PNG base-colour texture; buffer and image are embedded as base64 data: URIs.
quad.glb: the same asset in the binary container (JSON chunk + BIN chunk, image in a bufferView).
Python 3.10+, standard library only.
"""

from __future__ import annotations

import argparse
import base64
import json
import struct
import sys
import zlib
from pathlib import Path


def png_rgba(w: int, h: int, rgba: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 0)) + chunk(b"IEND", b"")


def geometry() -> bytes:
    pos = struct.pack("<12f", 0, 0, 0, 1, 0, 0, 1, 1, 0, 0, 1, 0)
    uv = struct.pack("<8f", 0, 1, 1, 1, 1, 0, 0, 0)
    idx = struct.pack("<6H", 0, 1, 2, 0, 2, 3)
    return pos + uv + idx  # 48 + 32 + 12 = 92 bytes


def document(buffer_uri: str | None, image: dict, buffer_len: int, extra_views: list) -> dict:
    buf = {"byteLength": buffer_len}
    if buffer_uri:
        buf["uri"] = buffer_uri
    return {
        "asset": {"version": "2.0", "generator": "make_sample_gltf.py"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0, "name": "quad"}],
        "meshes": [{"name": "quad", "primitives": [
            {"attributes": {"POSITION": 0, "TEXCOORD_0": 1}, "indices": 2, "material": 0, "mode": 4}]}],
        "materials": [{"name": "checker", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                                  "metallicFactor": 0.0}}],
        "textures": [{"source": 0}], "images": [image],
        "buffers": [buf],
        "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteLength": 48, "target": 34962},
                        {"buffer": 0, "byteOffset": 48, "byteLength": 32, "target": 34962},
                        {"buffer": 0, "byteOffset": 80, "byteLength": 12, "target": 34963}] + extra_views,
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3", "min": [0, 0, 0], "max": [1, 1, 0]},
            {"bufferView": 1, "componentType": 5126, "count": 4, "type": "VEC2"},
            {"bufferView": 2, "componentType": 5123, "count": 6, "type": "SCALAR"}],
    }


PNG = png_rgba(2, 2, bytes([255, 255, 255, 255, 40, 40, 40, 255, 40, 40, 40, 255, 255, 255, 255, 255]))


def gltf_text() -> str:
    geo = geometry()
    img = {"mimeType": "image/png", "uri": "data:image/png;base64," + base64.b64encode(PNG).decode()}
    doc = document("data:application/octet-stream;base64," + base64.b64encode(geo).decode(), img, len(geo), [])
    return json.dumps(doc, indent=2) + "\n"


def glb_bytes() -> bytes:
    geo = geometry()
    geo += b"\x00" * (-len(geo) % 4)
    bin_data = geo + PNG
    bin_data += b"\x00" * (-len(bin_data) % 4)
    img = {"mimeType": "image/png", "bufferView": 3}
    doc = document(None, img, len(bin_data), [{"buffer": 0, "byteOffset": len(geo), "byteLength": len(PNG)}])
    js = json.dumps(doc, separators=(",", ":")).encode()
    js += b" " * (-len(js) % 4)
    total = 12 + 8 + len(js) + 8 + len(bin_data)
    return (struct.pack("<III", 0x46546C67, 2, total) + struct.pack("<II", len(js), 0x4E4F534A) + js
            + struct.pack("<II", len(bin_data), 0x004E4942) + bin_data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate tiny deterministic glTF/GLB samples.")
    ap.add_argument("--out", help="output folder (default: this script's folder, quad.gltf only)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    out = Path(a.out) if a.out else Path(__file__).resolve().parent
    if not out.is_dir():
        print(f"error: not a folder: {out}", file=sys.stderr)
        return 2
    (out / "quad.gltf").write_bytes(gltf_text().encode())
    if a.out:
        (out / "quad.glb").write_bytes(glb_bytes())
    print(f"wrote {out / 'quad.gltf'}" + (f" and {out / 'quad.glb'}" if a.out else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
