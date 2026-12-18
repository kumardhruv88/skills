#!/usr/bin/env python3
"""Measure a glTF 2.0 asset (.gltf JSON or .glb binary) against a real-time rendering budget.

    python gltf_budget.py model.glb                          # mobile profile (default)
    python gltf_budget.py model.gltf --profile desktop --json
    python gltf_budget.py model.glb --max-triangles 150000 --max-texture-mb 32

Reports meshes, primitives (~ draw calls per rendered node), triangles (from accessor counts and primitive
mode), vertices, textures with dimensions read from embedded/local image headers (PNG IHDR, JPEG SOF,
WebP VP8/VP8L/VP8X, KTX2), estimated GPU texture memory (x4/3 for mipmaps), and extensions used.

Safety: the file is parsed, never executed. GLB header magic/version/length and chunk lengths are
validated (glTF 2.0 spec, "GLB File Format Specification"). Only data: URIs and relative files inside the
asset's own folder are read, with size limits; http(s) and other schemes are never fetched.
Budgets are heuristics for a whole scene on the target device class; tune them for your app.

Exit codes: 0 = within budget, 1 = over budget, 2 = usage/input error. Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import struct
import sys
from pathlib import Path
from urllib.parse import unquote

GLB_MAGIC = 0x46546C67  # "glTF"
CHUNK_JSON = 0x4E4F534A  # "JSON"
CHUNK_BIN = 0x004E4942  # "BIN\0"
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_JSON_BYTES = 64 * 1024 * 1024
MAX_DATA_URI_BYTES = 64 * 1024 * 1024
HEADER_READ = 256 * 1024  # bytes read from external images to find dimensions
MAX_JPEG_SEGMENTS = 512

PROFILES = {
    # whole-scene budgets for one view; heuristics, not hard limits of any GPU
    "mobile": {"draw_calls": 100, "triangles": 500_000, "texture_mb": 128.0, "max_texture_size": 2048},
    "desktop": {"draw_calls": 1000, "triangles": 3_000_000, "texture_mb": 512.0, "max_texture_size": 4096},
}
COMPRESSION_EXT = {"KHR_draco_mesh_compression", "EXT_meshopt_compression", "KHR_meshopt_compression"}
TEXTURE_EXT = {"KHR_texture_basisu": "ktx2", "EXT_texture_webp": "webp", "EXT_texture_avif": "avif"}


class InputError(ValueError):
    pass


# ------------------------------------------------------------------ container parsing

def parse_glb(data: bytes) -> tuple[dict, bytes | None]:
    if len(data) < 20:
        raise InputError("GLB too short for header + JSON chunk header")
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != GLB_MAGIC:
        raise InputError("not a GLB: bad magic (expected 'glTF')")
    if version != 2:
        raise InputError(f"unsupported GLB version {version} (only 2)")
    if length != len(data):
        raise InputError(f"GLB header length {length} != file size {len(data)}")
    off, doc, bin_chunk, idx = 12, None, None, 0
    while off < length:
        if off + 8 > length:
            raise InputError(f"truncated chunk header at byte {off}")
        clen, ctype = struct.unpack_from("<II", data, off)
        start, end = off + 8, off + 8 + clen
        if end > length:
            raise InputError(f"chunk {idx} length {clen} runs past end of file")
        if idx == 0:
            if ctype != CHUNK_JSON:
                raise InputError("first GLB chunk must be JSON")
            if clen > MAX_JSON_BYTES:
                raise InputError(f"JSON chunk {clen} bytes exceeds {MAX_JSON_BYTES}")
            doc = _load_json(data[start:end])
        elif idx == 1 and ctype == CHUNK_BIN:
            bin_chunk = data[start:end]
        elif ctype == CHUNK_JSON:
            raise InputError("more than one JSON chunk")
        # other chunk types: ignored, as the spec requires
        off = end + (-clen % 4)  # chunks are 4-byte aligned
        idx += 1
        if idx > 1024:
            raise InputError("too many chunks")
    if doc is None:
        raise InputError("GLB has no JSON chunk")
    return doc, bin_chunk


def _load_json(raw: bytes) -> dict:
    try:
        doc = json.loads(raw.decode("utf-8").rstrip(" \t\r\n\x00"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise InputError(f"invalid glTF JSON: {e}") from None
    if not isinstance(doc, dict):
        raise InputError("glTF JSON root must be an object")
    ver = str((doc.get("asset") or {}).get("version", ""))
    if not ver.startswith("2."):
        raise InputError(f"asset.version {ver!r} is not glTF 2.x")
    return doc


def _list(doc: dict, key: str) -> list:
    v = doc.get(key, [])
    if not isinstance(v, list):
        raise InputError(f"'{key}' must be an array")
    return v


def _get(arr: list, i, what: str) -> dict:
    if not isinstance(i, int) or isinstance(i, bool) or not 0 <= i < len(arr) or not isinstance(arr[i], dict):
        raise InputError(f"invalid {what} index {i!r}")
    return arr[i]


class Resolver:
    """Reads data: URIs and relative files inside base_dir only; never the network."""

    def __init__(self, base_dir: Path, bin_chunk: bytes | None):
        self.base = base_dir.resolve()
        self.bin = bin_chunk
        self.budget = MAX_DATA_URI_BYTES
        self.notes: list[str] = []

    def uri_bytes(self, uri: str, limit: int | None = None) -> bytes | None:
        if uri.startswith("data:"):
            head, _, payload = uri.partition(",")
            if not head.endswith(";base64"):
                self.notes.append("non-base64 data: URI skipped")
                return None
            if len(payload) * 3 // 4 > self.budget:
                raise InputError("embedded data: URIs exceed the decode limit")
            try:
                raw = base64.b64decode(payload, validate=True)
            except (binascii.Error, ValueError):
                raise InputError("invalid base64 in data: URI") from None
            self.budget -= len(raw)
            return raw
        if ":" in uri.split("/", 1)[0]:
            self.notes.append(f"external URI not fetched: {uri[:80]}")
            return None
        path = (self.base / unquote(uri)).resolve()
        if not path.is_relative_to(self.base) or not path.is_file():
            self.notes.append(f"local file missing or outside the asset folder: {uri[:80]}")
            return None
        with path.open("rb") as fh:
            return fh.read(limit if limit else MAX_DATA_URI_BYTES + 1)


def buffer_view_bytes(doc: dict, res: Resolver, bv_index, cache: dict) -> bytes | None:
    bv = _get(_list(doc, "bufferViews"), bv_index, "bufferView")
    bi = bv.get("buffer")
    buf = _get(_list(doc, "buffers"), bi, "buffer")
    if bi not in cache:
        if "uri" in buf:
            cache[bi] = res.uri_bytes(str(buf["uri"]))
        else:
            cache[bi] = res.bin  # GLB-stored buffer
    data = cache[bi]
    if data is None:
        return None
    off, length = int(bv.get("byteOffset", 0)), int(bv.get("byteLength", -1))
    if off < 0 or length < 0 or off + length > len(data):
        raise InputError(f"bufferView {bv_index} out of range of its buffer")
    return data[off:off + length]


# ------------------------------------------------------------------ image headers

def image_info(b: bytes) -> tuple[str, int, int, int] | None:
    """(format, width, height, mip_levels_in_file) from the first bytes of an image, else None."""
    if b[:8] == b"\x89PNG\r\n\x1a\n" and len(b) >= 24 and b[12:16] == b"IHDR":
        w, h = struct.unpack(">II", b[16:24])
        return "png", w, h, 1
    if b[:3] == b"\xff\xd8\xff":
        return _jpeg(b)
    if b[:12] == b"\xabKTX 20\xbb\r\n\x1a\n" and len(b) >= 44:
        w, h = struct.unpack_from("<II", b, 20)
        levels = struct.unpack_from("<I", b, 40)[0]
        return "ktx2", w, max(h, 1), max(levels, 1)
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP" and len(b) >= 30:
        kind = b[12:16]
        if kind == b"VP8X":
            w = 1 + int.from_bytes(b[24:27], "little")
            h = 1 + int.from_bytes(b[27:30], "little")
            return "webp", w, h, 1
        if kind == b"VP8L" and b[20] == 0x2F:
            bits = int.from_bytes(b[21:25], "little")
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1, 1
        if kind == b"VP8 " and b[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack_from("<HH", b, 26)
            return "webp", w & 0x3FFF, h & 0x3FFF, 1
    return None


def _jpeg(b: bytes):
    i, n = 2, 0
    while i + 9 < len(b) and n < MAX_JPEG_SEGMENTS:
        if b[i] != 0xFF:
            return None
        marker = b[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            h, w = struct.unpack_from(">HH", b, i + 5)
            return "jpeg", w, h, 1
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            i += 2
        else:
            i += 2 + struct.unpack_from(">H", b, i + 2)[0]
        n += 1
    return None


def texture_bytes(fmt: str, w: int, h: int) -> float:
    """Estimated GPU bytes with a full mip chain: RGBA8 for decoded images, ~1 B/px for KTX2 transcoded
    to a block format (BC7/ASTC 4x4; ETC1S to BC1/ETC1 is ~0.5 B/px, so this is conservative)."""
    bpp = 1.0 if fmt == "ktx2" else 4.0
    return w * h * bpp * 4 / 3


# ------------------------------------------------------------------ analysis

def analyse(path: Path) -> dict:
    size = path.stat().st_size
    if size > MAX_FILE_BYTES:
        raise InputError(f"{size} bytes exceeds the {MAX_FILE_BYTES} byte limit")
    raw = path.read_bytes()
    if raw[:4] == b"glTF":
        doc, bin_chunk = parse_glb(raw)
        container = "glb"
    else:
        if size > MAX_JSON_BYTES:
            raise InputError(f".gltf JSON larger than {MAX_JSON_BYTES} bytes")
        doc, bin_chunk, container = _load_json(raw), None, "gltf"
    res = Resolver(path.parent, bin_chunk)
    accessors, meshes, nodes = _list(doc, "accessors"), _list(doc, "meshes"), _list(doc, "nodes")
    used = sorted(str(x) for x in _list(doc, "extensionsUsed"))

    def count(i) -> int:
        c = _get(accessors, i, "accessor").get("count")
        if not isinstance(c, int) or c < 0:
            raise InputError(f"accessor {i} has invalid count")
        return c

    mesh_stats = []
    for mi, m in enumerate(meshes):
        prims = m.get("primitives") if isinstance(m, dict) else None
        if not isinstance(prims, list) or not prims:
            raise InputError(f"mesh {mi} has no primitives")
        tris, verts = 0, set()
        for p in prims:
            if not isinstance(p, dict) or not isinstance(p.get("attributes"), dict) or \
                    "POSITION" not in p["attributes"]:
                raise InputError(f"mesh {mi}: primitive without POSITION attribute")
            pos = p["attributes"]["POSITION"]
            verts.add(pos)
            n = count(p["indices"]) if "indices" in p else count(pos)
            mode = p.get("mode", 4)
            tris += n // 3 if mode == 4 else max(n - 2, 0) if mode in (5, 6) else 0
        mesh_stats.append({"primitives": len(prims), "triangles": tris,
                           "vertices": sum(count(v) for v in verts)})

    # instances: nodes referencing a mesh (EXT_mesh_gpu_instancing = 1 draw, N copies)
    uses = [[0, 0] for _ in meshes]  # [draws, copies]
    for node in nodes:
        if isinstance(node, dict) and "mesh" in node:
            _get(meshes, node["mesh"], "mesh")
            inst = (node.get("extensions") or {}).get("EXT_mesh_gpu_instancing")
            copies = 1
            if isinstance(inst, dict) and isinstance(inst.get("attributes"), dict) and inst["attributes"]:
                copies = count(next(iter(inst["attributes"].values())))
            uses[node["mesh"]][0] += 1
            uses[node["mesh"]][1] += copies
    if not any(u[0] for u in uses):
        uses = [[1, 1] for _ in meshes]  # no scene graph: count each mesh once
    draw_calls = sum(ms["primitives"] * u[0] for ms, u in zip(mesh_stats, uses))
    triangles = sum(ms["triangles"] * u[1] for ms, u in zip(mesh_stats, uses))
    vertices = sum(ms["vertices"] for ms in mesh_stats)

    textures, cache, tex_mem, unknown = [], {}, 0.0, 0
    images = _list(doc, "images")
    for ii, img in enumerate(images):
        if not isinstance(img, dict):
            raise InputError(f"image {ii} must be an object")
        if "bufferView" in img:
            blob = buffer_view_bytes(doc, res, img["bufferView"], cache)
        elif "uri" in img:
            blob = res.uri_bytes(str(img["uri"]), HEADER_READ)
        else:
            raise InputError(f"image {ii} has neither uri nor bufferView")
        info = image_info(blob[:HEADER_READ]) if blob else None
        uri = str(img.get("uri", ""))
        entry = {"index": ii, "name": img.get("name") or (uri[:60] if uri and not uri.startswith("data:")
                                                          else f"image{ii}")}
        if info:
            fmt, w, h, levels = info
            mem = texture_bytes(fmt, w, h)
            tex_mem += mem
            entry.update(format=fmt, width=w, height=h, est_gpu_mb=round(mem / 2**20, 2))
        else:
            unknown += 1
            entry.update(format="unknown")
        textures.append(entry)

    return {"file": path.name, "container": container, "meshes": len(meshes),
            "primitives": sum(ms["primitives"] for ms in mesh_stats), "draw_calls": draw_calls,
            "triangles": triangles, "vertices": vertices, "materials": len(_list(doc, "materials")),
            "textures": textures, "texture_mb": round(tex_mem / 2**20, 2), "textures_unknown_size": unknown,
            "extensions_used": used, "notes": res.notes}


def check_budget(r: dict, budget: dict) -> tuple[list[str], list[str]]:
    over, advice = [], []
    for key, label in (("draw_calls", "draw calls"), ("triangles", "triangles"), ("texture_mb", "texture MB")):
        if r[key] > budget[key]:
            over.append(f"{label} {r[key]:,} > {budget[key]:,}")
    for t in r["textures"]:
        if t.get("width") and max(t["width"], t["height"]) > budget["max_texture_size"]:
            over.append(f"texture {t['index']} {t['width']}x{t['height']} > {budget['max_texture_size']}px")
    used = set(r["extensions_used"])
    if r["triangles"] > 50_000 and not used & COMPRESSION_EXT:
        advice.append("no mesh compression: gltf-transform optimize in.glb out.glb --compress meshopt")
    raster = [t for t in r["textures"] if t.get("format") in ("png", "jpeg", "webp")]
    if raster and "KHR_texture_basisu" not in used:
        advice.append(f"{len(raster)} PNG/JPEG/WebP texture(s) decode to RGBA8 on the GPU; KTX2 (etc1s/uastc) "
                      "cuts GPU memory ~4-8x: gltf-transform optimize ... --texture-compress ktx2 (needs KTX-Software)")
    if r["textures_unknown_size"]:
        advice.append(f"{r['textures_unknown_size']} texture(s) of unknown size (external or unreadable): "
                      "texture MB is a lower bound")
    if r["draw_calls"] > budget["draw_calls"] // 2 and r["meshes"] > 1:
        advice.append("many draw calls: merge static meshes sharing a material (gltf-transform optimize joins "
                      "by default) or use instancing for repeats")
    return over, advice


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="glTF/GLB draw-call, triangle and texture-memory budget check.")
    ap.add_argument("file", help=".gltf or .glb")
    ap.add_argument("--profile", choices=sorted(PROFILES), default="mobile")
    ap.add_argument("--max-draw-calls", type=int)
    ap.add_argument("--max-triangles", type=int)
    ap.add_argument("--max-texture-mb", type=float)
    ap.add_argument("--max-texture-size", type=int)
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    budget = dict(PROFILES[a.profile])
    for key, val in (("draw_calls", a.max_draw_calls), ("triangles", a.max_triangles),
                     ("texture_mb", a.max_texture_mb), ("max_texture_size", a.max_texture_size)):
        if val is not None:
            if not val > 0:
                print(f"error: --max-{key.replace('_', '-')} must be > 0", file=sys.stderr)
                return 2
            budget[key] = val
    path = Path(a.file)
    try:
        if not path.is_file():
            raise InputError(f"not found: {a.file}")
        r = analyse(path)
    except (InputError, OSError, struct.error, OverflowError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    over, advice = check_budget(r, budget)
    r.update({"profile": a.profile, "budget": budget, "over_budget": over, "advice": advice, "pass": not over})
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        print(f"{r['file']} ({r['container']}), profile {a.profile}")
        print(f"  meshes {r['meshes']}  primitives {r['primitives']}  ~draw calls {r['draw_calls']:,}  "
              f"materials {r['materials']}")
        print(f"  triangles {r['triangles']:,}  vertices {r['vertices']:,}")
        print(f"  textures {len(r['textures'])}  est. GPU texture memory {r['texture_mb']} MB (mips x4/3)")
        for t in r["textures"]:
            dims = f"{t['width']}x{t['height']} {t['format']} ~{t['est_gpu_mb']} MB" if "width" in t else "size unknown"
            print(f"    [{t['index']}] {dims}")
        print(f"  extensions: {', '.join(r['extensions_used']) or 'none'}")
        for n in r["notes"]:
            print(f"  note: {n}")
        for o in over:
            print(f"  OVER   {o}")
        for adv in advice:
            print(f"  ADVICE {adv}")
        print("PASS" if not over else "FAIL: over budget")
    return 1 if over else 0


if __name__ == "__main__":
    sys.exit(main())
