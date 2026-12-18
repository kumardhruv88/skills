"""Tests for the domain-15 3D and AI-UI skill scripts: three_lint.py, gltf_budget.py, sse_check.py, render_audit.py."""

from __future__ import annotations

import base64
import importlib.util
import io
import json
import struct
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
D15 = REPO / "skills/15-frontend-design-3d"
THREE = D15 / "threejs-current-api"
BUDGET = D15 / "3d-performance-budget"
CHAT = D15 / "chat-ui-streaming"
SAFE = D15 / "safe-llm-output-rendering"


def load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


three_lint = load("three_lint", THREE / "scripts/three_lint.py")
gltf_budget = load("gltf_budget", BUDGET / "scripts/gltf_budget.py")
make_sample = load("make_sample_gltf", BUDGET / "assets/make_sample_gltf.py")
sse_check = load("sse_check", CHAT / "scripts/sse_check.py")
render_audit = load("render_audit", SAFE / "scripts/render_audit.py")


def run(mod, argv, stdin: bytes | None = None):
    out, err = io.StringIO(), io.StringIO()
    old = sys.stdin
    if stdin is not None:
        sys.stdin = io.TextIOWrapper(io.BytesIO(stdin))
    try:
        with redirect_stdout(out), redirect_stderr(err):
            rc = mod.main(argv)
    finally:
        sys.stdin = old
    return rc, out.getvalue(), err.getvalue()


def write(d: str, name: str, data) -> str:
    p = Path(d) / name
    if isinstance(data, str):
        data = data.encode()
    p.write_bytes(data)
    return str(p)


# ------------------------------------------------------------------ three_lint

class ThreeLint(unittest.TestCase):
    def test_legacy_fixture_fails_with_versions(self):
        rc, out, _ = run(three_lint, [str(THREE / "assets/legacy-scene.example.js"), "--json"])
        self.assertEqual(rc, 1)
        r = json.loads(out)
        rules = {f["rule"]: f for f in r["findings"]}
        for rid, ver in (("geometry-class", "r125"), ("face3", "r126"), ("output-encoding", "r152"),
                         ("encoding-constants", "r152"), ("texture-encoding", "r152"),
                         ("physically-correct-lights", "r150"), ("gamma-output", "r112"),
                         ("apply-matrix", "r113"), ("three-math", "r113")):
            with self.subTest(rule=rid):
                self.assertIn(rid, rules)
                self.assertEqual(rules[rid]["changed_in"], ver)
                self.assertEqual(rules[rid]["severity"], "removed")
        for rid in ("pixel-ratio-uncapped", "no-resize-handler", "dispose-missing"):
            self.assertEqual(rules[rid]["severity"], "warning")

    def test_modern_fixture_passes_strict(self):
        rc, out, _ = run(three_lint, [str(THREE / "assets/modern-scene.example.js"), "--strict", "--json"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out)["findings"], [])

    def test_specific_patterns(self):
        cases = {
            "renderer.useLegacyLights = false;": "use-legacy-lights",
            "<script src='three/examples/js/controls/OrbitControls.js'></script>": "examples-js",
            "import { X } from 'three/examples/jsm/X.js';": "examples-jsm-path",
        }
        for src, rid in cases.items():
            with self.subTest(src=src):
                self.assertIn(rid, {f.rule for f in three_lint.lint_text(src, "x.js")})
        modern = "const g = new THREE.BufferGeometry(); g.applyMatrix4(m); THREE.MathUtils.clamp(1, 0, 2);"
        self.assertEqual(three_lint.lint_text(modern, "x.js"), [])

    def test_warnings_only_pass_unless_strict(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, "a.js", "const r = new THREE.WebGLRenderer();\nr.setPixelRatio(window.devicePixelRatio);\n")
            self.assertEqual(run(three_lint, [d])[0], 0)
            self.assertEqual(run(three_lint, [d, "--strict"])[0], 1)

    def test_dispose_present_silences_loop_warning(self):
        src = "for (const p of pts) {\n  const g = new THREE.SphereGeometry(1);\n  old.dispose();\n}\n"
        self.assertNotIn("dispose-missing", {f.rule for f in three_lint.lint_text(src, "a.js")})
        self.assertIn("dispose-missing", {f.rule for f in three_lint.lint_text(src.replace("old.dispose();", ""), "a.js")})

    def test_minified_line_is_fast(self):
        blob = ("a.b(c);var x=new THREE.Mesh(g,m);" * 60000) + "renderer.outputEncoding=1;"
        t = time.perf_counter()
        rules = {f.rule for f in three_lint.lint_text(blob, "min.js")}
        self.assertLess(time.perf_counter() - t, 3.0)
        self.assertIn("output-encoding", rules)

    def test_usage_errors(self):
        self.assertEqual(run(three_lint, ["nope/does-not-exist"])[0], 2)
        self.assertEqual(run(three_lint, [])[0], 2)
        self.assertEqual(run(three_lint, ["--help"])[0], 0)


# ------------------------------------------------------------------ gltf_budget

def glb(json_bytes: bytes, bin_bytes: bytes | None = None, version=2, magic=0x46546C67, fix_len=True) -> bytes:
    js = json_bytes + b" " * (-len(json_bytes) % 4)
    body = struct.pack("<II", len(js), 0x4E4F534A) + js
    if bin_bytes is not None:
        bb = bin_bytes + b"\x00" * (-len(bin_bytes) % 4)
        body += struct.pack("<II", len(bb), 0x004E4942) + bb
    total = 12 + len(body)
    return struct.pack("<III", magic, version, total if fix_len else total + 4) + body


def minimal_doc(**extra) -> dict:
    doc = {"asset": {"version": "2.0"}, "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"count": 30, "componentType": 5126, "type": "VEC3"}], "nodes": [{"mesh": 0}]}
    doc.update(extra)
    return doc


def png_header(w: int, h: int) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)


class GltfBudget(unittest.TestCase):
    def test_committed_sample_is_deterministic(self):
        self.assertEqual((BUDGET / "assets/quad.gltf").read_text(encoding="utf-8"), make_sample.gltf_text())
        self.assertEqual(make_sample.glb_bytes(), make_sample.glb_bytes())

    def test_sample_gltf_and_glb(self):
        rc, out, _ = run(gltf_budget, [str(BUDGET / "assets/quad.gltf"), "--json"])
        self.assertEqual(rc, 0)
        r = json.loads(out)
        self.assertEqual((r["meshes"], r["draw_calls"], r["triangles"], r["vertices"]), (1, 1, 2, 4))
        self.assertEqual(r["textures"][0]["width"], 2)
        self.assertTrue(r["pass"])
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "quad.glb", make_sample.glb_bytes())
            r2 = json.loads(run(gltf_budget, [p, "--json"])[1])
            self.assertEqual(r2["container"], "glb")
            self.assertEqual((r2["triangles"], r2["textures"][0]["format"]), (2, "png"))
            self.assertEqual(run(gltf_budget, [p, "--max-triangles", "1"])[0], 1)

    def test_generator_cli(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(make_sample, ["--out", d])[0], 0)
            self.assertTrue((Path(d) / "quad.glb").is_file())
            self.assertEqual(run(make_sample, ["--out", str(Path(d) / "missing")])[0], 2)

    def test_modes_instancing_and_texture_memory(self):
        doc = minimal_doc()
        doc["meshes"][0]["primitives"].append({"attributes": {"POSITION": 0}, "mode": 5})  # strip: 28 tris
        doc["meshes"][0]["primitives"].append({"attributes": {"POSITION": 0}, "mode": 1})  # lines: 0
        doc["nodes"] = [{"mesh": 0}, {"mesh": 0, "extensions": {"EXT_mesh_gpu_instancing": {
            "attributes": {"TRANSLATION": 1}}}}]
        doc["accessors"].append({"count": 100, "componentType": 5126, "type": "VEC3"})
        img = "data:image/png;base64," + base64.b64encode(png_header(2048, 2048)).decode()
        doc["images"] = [{"uri": img}]
        doc["extensionsUsed"] = ["EXT_mesh_gpu_instancing"]
        with tempfile.TemporaryDirectory() as d:
            p = write(d, "a.gltf", json.dumps(doc))
            rc, out, _ = run(gltf_budget, [p, "--json"])
            r = json.loads(out)
            self.assertEqual(r["draw_calls"], 6)  # 3 primitives x 2 nodes (instanced node = 1 draw each)
            self.assertEqual(r["triangles"], (10 + 28) * 101)
            self.assertAlmostEqual(r["texture_mb"], 2048 * 2048 * 4 * 4 / 3 / 2**20, places=1)
            self.assertEqual(rc, 0)
            self.assertEqual(run(gltf_budget, [p, "--max-texture-size", "1024"])[0], 1)
            self.assertEqual(run(gltf_budget, [p, "--max-texture-mb", "10"])[0], 1)

    def test_image_headers(self):
        jpeg = b"\xff\xd8\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00" + b"\x00" * 9 + \
            b"\xff\xc0" + struct.pack(">HBHH", 17, 8, 480, 640) + b"\x00" * 12
        self.assertEqual(gltf_budget.image_info(jpeg), ("jpeg", 640, 480, 1))
        self.assertEqual(gltf_budget.image_info(png_header(3, 5)), ("png", 3, 5, 1))
        ktx = b"\xabKTX 20\xbb\r\n\x1a\n" + struct.pack("<IIIII", 0, 1, 1024, 512, 0) + struct.pack("<III", 0, 1, 11)
        self.assertEqual(gltf_budget.image_info(ktx), ("ktx2", 1024, 512, 11))
        vp8x = b"RIFF" + b"\x00" * 4 + b"WEBPVP8X" + b"\x00" * 8 + (799).to_bytes(3, "little") + (599).to_bytes(3, "little")
        self.assertEqual(gltf_budget.image_info(vp8x), ("webp", 800, 600, 1))
        self.assertIsNone(gltf_budget.image_info(b"\xff\xd8\xff\xe0\x00"))
        self.assertIsNone(gltf_budget.image_info(b"GIF89a" + b"\x00" * 40))
        self.assertAlmostEqual(gltf_budget.texture_bytes("ktx2", 1024, 1024) * 4, gltf_budget.texture_bytes("png", 1024, 1024))

    def test_never_fetches_or_escapes(self):
        doc = minimal_doc(images=[{"uri": "https://attacker.example/x.png"}, {"uri": "../secret.png"}])
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d) / "asset"
            sub.mkdir()
            write(d, "secret.png", png_header(64, 64))
            p = write(str(sub), "a.gltf", json.dumps(doc))
            r = json.loads(run(gltf_budget, [p, "--json"])[1])
            self.assertEqual(r["textures_unknown_size"], 2)
            self.assertTrue(any("not fetched" in n for n in r["notes"]))
            self.assertTrue(any("outside" in n for n in r["notes"]))

    def test_reads_local_sibling_image(self):
        with tempfile.TemporaryDirectory() as d:
            write(d, "tex.png", png_header(512, 256))
            p = write(d, "a.gltf", json.dumps(minimal_doc(images=[{"uri": "tex.png"}])))
            r = json.loads(run(gltf_budget, [p, "--json"])[1])
            self.assertEqual((r["textures"][0]["width"], r["textures"][0]["height"]), (512, 256))

    def test_malformed_inputs(self):
        good = json.dumps(minimal_doc()).encode()
        bad_bins = {
            "magic": glb(good, magic=0x12345678),
            "version": glb(good, version=1),
            "length": glb(good, fix_len=False),
            "short": b"glTF\x02\x00\x00\x00",
        }
        overrun = bytearray(glb(good))
        struct.pack_into("<I", overrun, 12, 10_000)  # JSON chunk length past EOF
        bad_bins["overrun"] = bytes(overrun)
        first_bin = bytearray(glb(good))
        struct.pack_into("<I", first_bin, 16, 0x004E4942)
        bad_bins["first-not-json"] = bytes(first_bin)
        bad_docs = {
            "v1": {"asset": {"version": "1.0"}},
            "no-pos": minimal_doc(meshes=[{"primitives": [{"attributes": {}}]}]),
            "bad-acc": minimal_doc(meshes=[{"primitives": [{"attributes": {"POSITION": 7}}]}]),
            "bad-count": minimal_doc(accessors=[{"count": -1}]),
            "bad-b64": minimal_doc(images=[{"uri": "data:image/png;base64,@@@"}]),
            "bad-mesh-ref": minimal_doc(nodes=[{"mesh": 3}]),
        }
        with tempfile.TemporaryDirectory() as d:
            for name, data in bad_bins.items():
                with self.subTest(case=name):
                    self.assertEqual(run(gltf_budget, [write(d, f"{name}.glb", data)])[0], 2)
            for name, doc in bad_docs.items():
                with self.subTest(case=name):
                    self.assertEqual(run(gltf_budget, [write(d, f"{name}.gltf", json.dumps(doc))])[0], 2)
            self.assertEqual(run(gltf_budget, [write(d, "junk.gltf", "{not json")])[0], 2)
            self.assertEqual(run(gltf_budget, [write(d, "ok.glb", glb(good)), "--max-triangles", "0"])[0], 2)
        self.assertEqual(run(gltf_budget, ["missing.glb"])[0], 2)
        self.assertEqual(run(gltf_budget, ["--help"])[0], 0)


# ------------------------------------------------------------------ sse_check

class SseCheck(unittest.TestCase):
    def test_fixtures(self):
        r = json.loads(run(sse_check, [str(CHAT / "assets/stream.example.sse"), "--json"])[1])
        self.assertEqual((r["events"], r["comments"], r["retry_ms"], r["last_event_id"]), (4, 1, 3000, "2"))
        self.assertEqual(r["events_sample"][1]["data"], '{"text":\n "lo"}')  # one leading space removed, LF join
        self.assertEqual(run(sse_check, [str(CHAT / "assets/openai.example.sse"), "--openai"])[0], 0)
        rc, out, _ = run(sse_check, [str(CHAT / "assets/broken.example.sse"), "--openai", "--json"])
        self.assertEqual(rc, 1)
        msgs = " ".join(i["message"] for i in json.loads(out)["issues"])
        for needle in ("retry", "case-sensitive", "whitespace", "not JSON", "blank line"):
            self.assertIn(needle, msgs)

    def test_line_endings_bom_and_dispatch_rules(self):
        raw = b"\xef\xbb\xbfdata: a\rdata:b\r\r: c\n\nevent: x\nid: 9\n\ndata\n\n"
        r = sse_check.parse(raw)
        self.assertEqual([e["data"] for e in r["events_sample"]], ["a\nb", ""])
        self.assertEqual(r["last_event_id"], "9")
        self.assertEqual(r["errors"], 0)
        self.assertEqual(r["warnings"], 2)  # mixed endings + event block without data
        self.assertEqual(r["events_sample"][1]["type"], "message")

    def test_errors(self):
        r = sse_check.parse(b"id: a\x00b\ndata: x\n\n")
        self.assertEqual(r["errors"], 1)
        self.assertEqual(r["last_event_id"], "")
        r = sse_check.parse(b"data: \xff\xfe\n\n")
        self.assertTrue(any("UTF-8" in i["message"] for i in r["issues"]))
        r = sse_check.parse(b'data: {"a":1}\n\ndata: [DONE]\n\ndata: {"b":2}\n\n', openai=True)
        self.assertTrue(r["done_seen"])
        self.assertTrue(any("after data: [DONE]" in i["message"] for i in r["issues"]))
        r = sse_check.parse(b'data: {"a":1}\n\n', openai=True)
        self.assertTrue(any("[DONE]" in i["message"] for i in r["issues"]))

    def test_stdin_and_usage(self):
        self.assertEqual(run(sse_check, ["-"], stdin=b"data: hi\n\n")[0], 0)
        self.assertEqual(run(sse_check, ["-", "--strict"], stdin=b"foo: x\ndata: hi\n\n")[0], 1)
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(sse_check, [write(d, "e.sse", b"")])[0], 2)
        self.assertEqual(run(sse_check, ["nope.sse"])[0], 2)
        self.assertEqual(run(sse_check, ["--help"])[0], 0)

    def test_assets_exist_and_client_has_parser(self):
        js = (CHAT / "assets/stream-client.js").read_text(encoding="utf-8")
        for needle in ("export class SSEParser", "stream: true", "AbortController", "[DONE]", "reader.cancel"):
            self.assertIn(needle, js)
        html = (CHAT / "assets/chat.html").read_text(encoding="utf-8")
        self.assertIn('aria-live="polite"', html)
        self.assertNotIn("http://", html.replace("http.server", ""))
        self.assertNotIn("https://", html)


# ------------------------------------------------------------------ render_audit

class RenderAudit(unittest.TestCase):
    def test_vulnerable_fixture(self):
        rc, out, _ = run(render_audit, ["scan", str(SAFE / "assets/vulnerable-chat.example.jsx"), "--json"])
        self.assertEqual(rc, 1)
        rules = {(f["rule"], f["severity"]) for f in json.loads(out)["findings"]}
        for expected in (("markdown-it-html", "high"), ("react-dangerously-set", "high"), ("inner-html", "high"),
                         ("javascript-url", "high"), ("marked-unsanitized", "high"),
                         ("target-blank-no-rel", "medium")):
            self.assertIn(expected, rules)

    def test_safe_fixture_passes(self):
        rc, out, _ = run(render_audit, ["scan", str(SAFE / "assets/safe-render.example.js"), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual({f["severity"] for f in json.loads(out)["findings"]}, {"low"})

    def test_sink_variants(self):
        src = {
            "el.innerHTML = '';": "info",
            "el.insertAdjacentHTML('beforeend', reply);": "high",
            "document.write(x)": "high",
            '<div v-html="answer"></div>': "high",
            "{@html reply}": "high",
            "el.innerHTML = DOMPurify.sanitize(html);": "low",
            "el.innerHTML == other": None,
        }
        for line, sev in src.items():
            with self.subTest(line=line):
                found = render_audit.scan_text(line, "x.js")
                self.assertEqual(found[0].severity if found else None, sev)
        self.assertEqual(render_audit.scan_text('<a href="/x" target="_blank" rel="noopener">', "x.html"), [])

    def test_csp(self):
        strict = ("default-src 'self'; script-src 'self' 'nonce-abc'; img-src 'self' https://cdn.app.example; "
                  "object-src 'none'; base-uri 'none'; require-trusted-types-for 'script'")
        self.assertEqual(render_audit.check_csp(strict), [])
        weak = {f.rule: f.severity for f in render_audit.check_csp("default-src *; script-src 'self' 'unsafe-inline' 'unsafe-eval' https:")}
        self.assertEqual(weak["csp-unsafe-inline"], "high")
        self.assertEqual(weak["csp-unsafe-eval"], "high")
        self.assertEqual(weak["csp-script-wildcard"], "high")
        self.assertEqual(weak["csp-img-wildcard"], "high")  # falls back to default-src *
        nonce = {f.rule: f.severity for f in render_audit.check_csp(strict.replace("'nonce-abc'", "'nonce-abc' 'unsafe-inline'"))}
        self.assertEqual(nonce["csp-unsafe-inline"], "low")
        none = {f.rule for f in render_audit.check_csp("frame-ancestors 'none'")}
        self.assertTrue({"csp-no-script-src", "csp-no-img-src"} <= none)
        self.assertEqual(run(render_audit, ["scan", "--csp", strict])[0], 0)
        self.assertEqual(run(render_audit, ["scan", "--csp", "img-src *; script-src 'self'"])[0], 1)
        self.assertEqual(run(render_audit, ["scan", "--csp", " ; "])[0], 2)

    def test_exfil_fixture(self):
        rc, out, _ = run(render_audit, ["exfil", str(SAFE / "assets/model-output.example.md"),
                                        "--allow-host", ".myapp.example", "--json"])
        self.assertEqual(rc, 1)
        fs = json.loads(out)["findings"]
        lines_high = sorted(f["line"] for f in fs if f["severity"] == "high")
        self.assertEqual(lines_high, [5, 7, 9, 11, 13])
        self.assertTrue(all("myapp.example/" not in f["fix"] or "@" in f["fix"] for f in fs))

    def test_exfil_rules(self):
        allow = ["cdn.app.example"]
        cases = {
            "![a](https://cdn.app.example/x.png)": None,
            "![a](data:image/png;base64,AAAA)": None,
            "![a](//evil.example/p.png)": "high",
            "[a](JaVaScRiPt&#58;alert(1))": "high",
            '<a href="java&#9;script:alert(1)">x</a>': "high",
            "[a](/relative/path)": None,
            "[a](https://news.example/a)": "medium",
            '<img src="https://evil.example/x">': "high",
            "<https://evil.example/" + "A" * 60 + ">": "high",
        }
        for text, sev in cases.items():
            with self.subTest(text=text):
                found = render_audit.scan_output(text, allow)
                self.assertEqual(found[0].severity if found else None, sev)
        self.assertEqual(run(render_audit, ["exfil", "-", "--strict"], stdin=b"see https://news.example/a")[0], 1)
        self.assertEqual(run(render_audit, ["exfil", "-"], stdin=b"see https://news.example/a")[0], 0)

    def test_minified_and_usage(self):
        blob = "a.b=c;" * 200000 + "x.innerHTML=y;" + "![q](https://e.example/" * 5000
        t = time.perf_counter()
        self.assertTrue(render_audit.scan_text(blob, "m.js"))
        render_audit.scan_output(blob, [])
        self.assertLess(time.perf_counter() - t, 5.0)
        self.assertEqual(run(render_audit, ["scan"])[0], 2)
        self.assertEqual(run(render_audit, ["exfil", "x.md", "--allow-host", "https://x.example/"])[0], 2)
        self.assertEqual(run(render_audit, ["exfil", "missing.md"])[0], 2)
        self.assertEqual(run(render_audit, ["--help"])[0], 0)
        self.assertEqual(run(render_audit, [])[0], 2)


if __name__ == "__main__":
    unittest.main()
