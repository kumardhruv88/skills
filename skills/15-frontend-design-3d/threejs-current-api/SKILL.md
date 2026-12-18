---
name: threejs-current-api
description: Write three.js code against the current release (r187, late 2026) instead of the outdated patterns models reproduce from old tutorials - legacy Geometry/Face3, outputEncoding/sRGBEncoding, physicallyCorrectLights/useLegacyLights, examples/js globals, applyMatrix, THREE.Math - with correct ES module imports, colour management, physical light units, WebGPURenderer/TSL entry points, CDN import maps, resize and dispose. Includes a stdlib linter that reports removed APIs with the release they changed in. Use when writing, reviewing, upgrading or debugging three.js code, when a scene looks too dark/washed out after an upgrade, when an import from three/examples fails, or when the user mentions three.js, WebGL, WebGPU, TSL or a three.js migration.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/three_lint.py. three.js itself is MIT. No network needed.
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: threejs,webgl,webgpu,tsl,3d,migration,frontend
  verified: "2026-12-19"
  version: "0.1.0"
---

# three.js: Current API

three.js breaks its API in most releases (`rNNN`), and most tutorials predate the big changes: legacy
`Geometry` (gone since r125), colour management (r152) and physical light units (r155). Code that mixes
eras either throws or renders too dark or washed out without any error. This skill pins the current API and
lints for the old one.

**Current release when verified:** r187 (GitHub release, 30 Oct 2026; npm `three@0.187.0`). The `dev`
branch reports `188dev`, and the Migration Guide already has a 187 → 188 section. Check
`THREE.REVISION` in the project before you trust any version-specific advice.

## When to use
- Writing new three.js code, or reviewing or upgrading existing code.
- A scene goes dark, overexposed or desaturated after an upgrade, or colours don't match the design.
- `import ... from 'three/examples/js/...'` 404s, or `THREE.Geometry is not a constructor`.
- Choosing between `WebGLRenderer` and `WebGPURenderer`/TSL.

## When not to use
- Frame rate, draw calls, triangle or texture memory budgets: use
  [3d-performance-budget](../3d-performance-budget/SKILL.md).
- Page-level visual direction: use [design-direction](../design-direction/SKILL.md).
- Accessibility of the page around the canvas: use [accessibility-audit](../accessibility-audit/SKILL.md).

## Inputs to gather first
1. The installed version: `npm ls three`, or `THREE.REVISION` in the console, or the import-map URL.
2. Bundler (Vite/webpack/none), and whether TypeScript (`@types/three` should match the release).
3. Renderer target: WebGL 2 only, or WebGPU with fallback.

## Procedure
1. **Lint first** (cheap, finds the outdated patterns before you read the code):
   ```bash
   python scripts/three_lint.py src/ index.html          # exit 1 = removed APIs present
   python scripts/three_lint.py src/ --strict --json     # warnings fail too (CI)
   ```
   Fix every `REMOVED` finding using the table below. Each finding names the release where the API changed.

2. **Replace removed APIs** (from the three.js wiki Migration Guide):

   | Old (do not write) | Current | Changed |
   |---|---|---|
   | `renderer.gammaOutput = true` | `renderer.outputColorSpace = THREE.SRGBColorSpace` (default) | r112 |
   | `obj.applyMatrix(m)` | `obj.applyMatrix4(m)` | r113 |
   | `THREE.Math.degToRad` | `THREE.MathUtils.degToRad` | r113 |
   | `new THREE.Geometry()`, `vertices`, `faces` | `BufferGeometry` + `setAttribute('position', new Float32BufferAttribute(...))` | r125 |
   | `new THREE.Face3(a, b, c)` | `geometry.setIndex([a, b, c, ...])` | r126 |
   | `<script src=".../examples/js/...">` globals | `import { X } from 'three/addons/.../X.js'` | r148 |
   | `renderer.physicallyCorrectLights = true` | delete it: physical units are the only mode | r150 |
   | `renderer.outputEncoding = sRGBEncoding` | `renderer.outputColorSpace = SRGBColorSpace` (default) | r152 |
   | `texture.encoding = sRGBEncoding` | `texture.colorSpace = THREE.SRGBColorSpace` (colour maps only) | r152 |
   | `renderer.useLegacyLights = false` | delete it (it was deprecated in r155, then removed) | r155 |

3. **Imports.** Use ES modules only: `import * as THREE from 'three'` and
   `import { OrbitControls } from 'three/addons/controls/OrbitControls.js'` (`three/addons/` maps to
   `examples/jsm/`). Without a bundler, use an import map with one pinned version for both entries:
   ```html
   <script type="importmap">
   { "imports": {
       "three": "https://cdn.jsdelivr.net/npm/three@0.187.0/build/three.module.js",
       "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.187.0/examples/jsm/" } }
   </script>
   ```
   Mismatched versions between `three` and the add-ons cause the "multiple instances of three.js" warning
   and `instanceof` failures. For production, bundle or self-host instead of loading a third-party CDN.

4. **Colour management** (on by default since r152; `ColorManagement.enabled = true`):
   - Leave `renderer.outputColorSpace` at its default `SRGBColorSpace`.
   - Set `texture.colorSpace = THREE.SRGBColorSpace` on colour textures you load yourself (`map`,
     `emissiveMap`). Leave data textures (normal, roughness, metalness, AO) linear. `GLTFLoader` does this
     for you.
   - Hex and CSS colours (`0xff8800`, `'#ff8800'`) are treated as sRGB and converted. Don't pre-convert them.
   - Pick tone mapping deliberately (`ACESFilmicToneMapping`, `AgXToneMapping`, `NeutralToneMapping`) and
     tune `toneMappingExposure`. Don't adjust lights to hide a tone-mapping problem.

5. **Lights in physical units.** Intensities are candela (point/spot), lux (directional) and nits
   (`RectAreaLight`). Point and spot lights fall off with the inverse square of distance, so old scenes
   ported from legacy mode usually need much higher point/spot intensities or a smaller `distance`. Prefer an
   HDR environment (`scene.environment` from `RGBELoader`/`HDRLoader` + `PMREMGenerator`) for PBR materials,
   then add a few direct lights.

6. **Renderer choice.**

   | Need | Use |
   |---|---|
   | Widest support, existing GLSL `ShaderMaterial`, post-processing via `EffectComposer` | `WebGLRenderer` from `'three'` |
   | Compute shaders, node materials, TSL shaders written once for WebGPU and WebGL 2 | `WebGPURenderer` from `'three/webgpu'`, TSL from `'three/tsl'` (entry points since r171) |

   `WebGPURenderer` falls back to a WebGL 2 backend when WebGPU is unavailable. Call
   `await renderer.init()` before the first `render()`, or drive it with `renderer.setAnimationLoop()`.
   Don't mix `ShaderMaterial` GLSL with node materials. Check the Migration Guide on every upgrade, because
   TSL still changes between releases (for example, r187 changed TSL type coercion).

7. **Lifecycle** (the linter warns when these are missing):
   - Cap the pixel ratio: `renderer.setPixelRatio(Math.min(devicePixelRatio, 2))`.
   - On resize, update `camera.aspect`, call `camera.updateProjectionMatrix()` and `renderer.setSize(w, h, false)`.
     A `ResizeObserver` on the canvas container is better than `window.resize` for non-fullscreen canvases.
   - Use `renderer.setAnimationLoop(fn)` (needed for WebXR and WebGPU) instead of a manual
     `requestAnimationFrame`.
   - Create geometries, materials and textures once. If you replace one, call `.dispose()` on the old one.
     On teardown, dispose everything plus `controls.dispose()`, `renderer.dispose()`, and remove listeners.
     Watch `renderer.info.memory`: the counts must not grow as you navigate.

   See `assets/modern-scene.example.js` (passes the linter) and `assets/legacy-scene.example.js` (fails it).

## Verification
- `python scripts/three_lint.py <src>` exits 0. With `--strict`, it shows no warnings, or each one has a
  written reason.
- The console has no three.js deprecation warnings and no "multiple instances" warning.
- `THREE.REVISION` matches the version in `package.json` or the import map, and `@types/three` matches too.
- `renderer.info.memory.geometries` and `.textures` stay flat after mounting and unmounting the scene 10×.
- A colour swatch rendered with `MeshBasicMaterial({ color: '#ff8800' })` matches the CSS `#ff8800` beside it.

## Common mistakes
- Copying a pre-2023 snippet that sets `outputEncoding` or `physicallyCorrectLights`. Current builds ignore
  the setting or throw.
- Setting `texture.colorSpace = SRGBColorSpace` on normal or roughness maps. Lighting goes subtly wrong.
- Raising every light's intensity until the scene "looks right" instead of fixing colour space or tone mapping.
- Importing from `three/examples/jsm/...` in one file and `three/addons/...` in another while also loading
  a CDN copy: you end up with two three.js instances.
- Following WebGL-era `onBeforeCompile` hacks in `WebGPURenderer` code. Use TSL node materials there.
- No `dispose()` when swapping models in a single-page app: GPU memory grows until the tab crashes.

## Security notes
- Pin exact versions in import maps, and prefer self-hosting or bundling. A floating `three@latest` CDN URL
  runs whatever is published. If the page uses a strict CSP, an inline import map needs a hash or nonce
  allowed in `script-src`.
- Treat loaded models as untrusted input when users can upload them: size-limit them and load them in a
  worker or with timeouts. See [3d-performance-budget](../3d-performance-budget/SKILL.md) for a safe
  pre-load check.
- The linter only reads files. It never executes them and never uses the network.

## References
- three.js Migration Guide (source for every rule's release): https://github.com/mrdoob/three.js/wiki/Migration-Guide
- Releases: https://github.com/mrdoob/three.js/releases · Docs: https://threejs.org/docs/
- Colour management manual: https://threejs.org/manual/#en/color-management
- Lighting change announcement (r155): https://discourse.threejs.org/t/updates-to-lighting-in-three-js-r155/53733
- `scripts/three_lint.py`, `assets/modern-scene.example.js`, `assets/legacy-scene.example.js`.
