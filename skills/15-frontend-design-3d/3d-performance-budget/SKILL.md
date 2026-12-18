---
name: 3d-performance-budget
description: Set and enforce a real-time 3D performance budget for the web - draw calls, triangles, texture GPU memory, lights and shadows, pixel-ratio caps and mobile limits - and shrink glTF assets with free tools (gltf-transform optimize, meshopt/Draco, KTX2 ETC1S/UASTC, resize), instancing, LOD and culling, verified with renderer.info. Includes a stdlib glTF/GLB inspector that counts draw calls, triangles and texture memory against mobile/desktop budgets. Use when a three.js/WebGL/WebGPU or React Three Fiber scene is slow, janky, hot on phones or crashes tabs, when a glTF/GLB model is too big, before shipping a 3D page, or when the user asks how many draw calls, polygons or texture size are OK.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/gltf_budget.py. Optional Node 18+ for npx @gltf-transform/cli (MIT); KTX-Software (Apache-2.0) for ktx2/etc1s/uastc. All free.
metadata:
  domain: 15-frontend-design-3d
  type: decision
  tier: bronze
  hardware: cpu
  tags: threejs,webgl,gltf,performance,mobile,ktx2,meshopt,draco,3d
  verified: "2026-12-19"
  version: "0.1.0"
---

# 3D Performance Budget

A 3D scene is fast when four numbers stay under budget on the **weakest target device**: draw calls (CPU),
triangles (vertex work), texture memory (VRAM, the usual cause of crashes on phones) and pixels shaded
(fill rate). Measure first, decide with the table, then shrink the assets.

## When to use
- The scene is below 60 fps, janks, heats a phone, or the tab crashes or reloads (iOS kills tabs that use
  too much GPU memory).
- A glTF/GLB is large or slow to load, or you are choosing compression.
- Before shipping any 3D page: set the budget, then check it in CI.

## When not to use
- Outdated or removed three.js APIs (colour space, lights, imports): use
  [threejs-current-api](../threejs-current-api/SKILL.md).
- Page-level Core Web Vitals (LCP/INP/CLS) of the HTML around the canvas: a web performance skill, not this one.

## Inputs to gather first
1. Target devices (for example, "3-year-old mid-range Android" or "desktop with integrated GPU") and the
   frame-rate target (60, or 30 for heavy product viewers).
2. The asset(s): `.glb`/`.gltf`, and how many are visible at once.
3. Renderer stats from the running scene: `renderer.info.render.calls`, `.triangles`, and
   `renderer.info.memory.geometries` / `.textures` (in R3F, `useThree((s) => s.gl.info)`).

## Procedure
1. **Measure the asset** (offline, never executes the file):
   ```bash
   python scripts/gltf_budget.py model.glb                       # mobile profile, exit 1 if over budget
   python scripts/gltf_budget.py model.glb --profile desktop --json
   python scripts/gltf_budget.py model.glb --max-triangles 150000 --max-texture-mb 48   # your own budget
   ```
   It reports primitives (one draw call each per rendered node), triangles, vertices, textures with their
   real dimensions, estimated GPU texture memory (RGBA8 × 4/3 for mipmaps; KTX2 ≈ 1 byte per pixel) and
   compression extensions. The size of a PNG on disk says nothing about its cost on the GPU: a 4096²
   texture takes about 85 MB once decoded.

2. **Compare against the budget** (whole scene, one view; heuristics, tune per product):

   | Metric | Mobile (default) | Desktop | Why |
   |---|---|---|---|
   | Draw calls | ≤ 100 | ≤ 1,000 | CPU/driver cost per call dominates on phones |
   | Triangles in view | ≤ 500k | ≤ 3M | vertex work; also the size of the download |
   | Texture GPU memory | ≤ 128 MB | ≤ 512 MB | mobile tabs are killed long before device RAM runs out |
   | Largest texture | 2048 px | 4096 px | 4096² RGBA = 85 MB with mips |
   | Pixel ratio | `min(devicePixelRatio, 2)` (1.5 for heavy scenes) | ≤ 2 | 3× DPR shades 9× the pixels |
   | Shadow-casting lights | 1 (directional) | 1–3 | each one re-renders the scene into a shadow map |
   | Shadow map size | 1024–2048 | 2048–4096 | memory and fill rate |
   | Real-time lights | ≤ 3 | ≤ 8 | every lit fragment loops over all lights |

3. **Pick the fix for the metric that is over budget:**

   | Over budget | Fix (in this order) |
   |---|---|
   | Draw calls | Merge static meshes that share a material (`gltf-transform optimize` joins by default; `BufferGeometryUtils.mergeGeometries`); `InstancedMesh` or `BatchedMesh` for repeats; texture atlases so meshes can share materials |
   | Triangles | `gltf-transform simplify` / `optimize` (simplify is on by default); `THREE.LOD` with 2–3 levels; drop hidden interior geometry; normal maps instead of geometric detail |
   | Download size | `--compress meshopt` (the `optimize` default; decodes fast) or `draco` (smaller for dense meshes, slower to decode); textures to KTX2 or WebP |
   | Texture memory | KTX2: `etc1s` for colour/albedo (smallest), `uastc` for normal maps and fine detail; `resize` to ≤ 2048 (mobile); fewer unique textures |
   | Fill rate / overdraw | cap the pixel ratio; fewer transparent layers; cheaper materials (`MeshLambert`/`MeshBasic` far away); reduce post-processing passes or run them at half resolution |
   | Shadows | one directional light with a tight shadow camera frustum; bake static shadows into textures or lightmaps; `renderer.shadowMap.autoUpdate = false` for static scenes |
   | CPU per frame | no allocations in the frame loop; `frustumCulled = true` (the default, but check `boundingSphere` after editing geometry); render on demand (R3F `frameloop="demand"`) for static viewers |

4. **Optimise the glTF with free tools** (glTF Transform CLI, MIT):
   ```bash
   npx @gltf-transform/cli inspect model.glb                         # what is heavy
   npx @gltf-transform/cli optimize model.glb out.glb --compress meshopt --texture-compress ktx2 --texture-size 2048
   npx @gltf-transform/cli optimize model.glb out.glb --compress draco --texture-compress webp   # no KTX-Software
   npx @gltf-transform/cli resize in.glb out.glb --width 1024 --height 1024
   npx @gltf-transform/cli etc1s in.glb out.glb       # KTX2/Basis, needs KTX-Software (toktx) on PATH
   npx @gltf-transform/cli uastc in.glb out.glb       # higher quality KTX2, larger
   npx @gltf-transform/cli validate out.glb
   ```
   `optimize` defaults to `--compress meshopt` and `--texture-compress auto`. Each compressed format needs
   its decoder at load time: `GLTFLoader.setMeshoptDecoder(MeshoptDecoder)`,
   `setDRACOLoader(dracoLoader)`, and `setKTX2Loader(ktx2Loader.detectSupport(renderer))`. Host the
   decoder and transcoder files yourself.
5. **Re-measure**: run `gltf_budget.py` on the output, then compare `renderer.info` in the running scene
   with the values from step 1.

## Verification
- `python scripts/gltf_budget.py out.glb --profile mobile` exits 0, or the budget overrides are written
  down with a reason.
- In the running scene, `renderer.info.render.calls` and `.triangles` stay within the budget from the
  worst camera position.
- `renderer.info.memory.textures` and `.geometries` stay flat after loading and unloading the model 10×.
- On a real target phone (or remote device lab), a 30 s interaction keeps the frame rate at the target and
  the tab does not reload.

## Common mistakes
- Judging textures by file size. A 300 KB JPEG at 4096² still takes about 85 MB of GPU memory.
- Using Draco everywhere: decoding costs CPU at load time, and meshopt is often close in size and faster.
- Enabling shadows on every light and mesh. Make `castShadow` a deliberate choice for each object.
- Leaving `setPixelRatio(window.devicePixelRatio)` uncapped on 3× phones.
- Optimising triangles when the bottleneck is draw calls (or the reverse). Read `renderer.info` first.
- Compressing to KTX2 without wiring `KTX2Loader`: textures fail to load or the loader throws.

## Security notes
- `gltf_budget.py` parses only. It validates the GLB magic, version, total length and every chunk length
  against the file size, caps JSON and data-URI sizes, and reads only `data:` URIs and files inside the
  asset's own folder. It never fetches `http(s)` URIs. Use it as a pre-check before loading user-uploaded
  models.
- glTF files can reference external URIs. When users can supply models, load only self-contained GLBs, or
  rewrite the URIs server-side. Otherwise a model can make the viewer fetch arbitrary URLs.
- Self-host the Draco, meshopt and Basis decoders: a CDN decoder runs WASM/JS in your origin.

## References
- glTF 2.0 spec (GLB layout, accessor counts, primitive modes): https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html
- glTF Transform CLI (commands and `optimize` options): https://gltf-transform.dev/cli
- KTX-Software (toktx): https://github.com/KhronosGroup/KTX-Software
- three.js `renderer.info`, `InstancedMesh`, `BatchedMesh`, `LOD`: https://threejs.org/docs/
- `assets/make_sample_gltf.py` generates `assets/quad.gltf` (embedded buffer and 2×2 PNG) deterministically.
