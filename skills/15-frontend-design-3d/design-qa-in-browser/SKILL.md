---
name: design-qa-in-browser
description: Verify a web page in a real headless browser before calling UI work done. Checks console and page errors, failed requests, broken images, horizontal overflow and small tap targets at mobile, tablet and desktop widths, runs an axe-core accessibility scan and saves screenshots. Use when the user asks to test, check or QA a website or UI, after building or changing a page, when layout "breaks on mobile", or before a release or demo.
license: MIT
compatibility: Node 22.12+ with free packages playwright and @axe-core/playwright (npm i -D playwright @axe-core/playwright; npx playwright install chromium). Windows, macOS, Linux.
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: frontend,qa,testing,playwright,accessibility,responsive
  network: "true"
  verified: "2026-12-18"
  version: "0.1.0"
---

# Design QA in Browser

"It compiles" is not "it works". Agents routinely ship pages that overflow on phones, throw console errors or
fail basic accessibility, because they never looked. This skill makes looking mandatory and objective.

## When to use
- After building or changing any page or component, before reporting it done.
- The user says it "breaks on mobile", "looks off", or asks to test or QA the UI.
- Before releases, demos and design reviews.

## When not to use
- Deciding the visual direction: [design-direction](../design-direction/SKILL.md).
- A full accessibility audit with manual checks: [accessibility-audit](../accessibility-audit/SKILL.md).
  This skill runs the automated part only.
- Unit testing component logic: use your test runner.

## Inputs to gather first
1. Target: a built folder (e.g. `dist/`, `out/`, a static site) or a running URL.
2. Widths that matter (default 375, 768, 1440 px) and the key pages and states to check.
3. Whether the project already has Playwright. If so, reuse its install.

## Procedure
1. **Install once** (free; skip if present):
   ```bash
   npm i -D playwright @axe-core/playwright
   npx playwright install chromium
   ```
2. **Build** the site (or start the dev server) so you check what users get.
3. **Run QA** with the bundled script (copy it into the project or run it from the skill folder):
   ```bash
   node scripts/qa.mjs ./dist --out qa-report --fail-on serious
   node scripts/qa.mjs http://localhost:3000 --widths 375,1440
   ```
   A folder is served on `127.0.0.1` only. Output: a per-width summary, axe counts, `qa-report/report.json`
   and full-page screenshots `qa-report/w<width>.png`.
4. **Look at the screenshots** (if your agent can view images), at least the 375 px one. Check that the
   hierarchy reads correctly, the primary action is visible, nothing overlaps, and text isn't clipped.
5. **Triage failures** in this order:

   | Finding | Usual cause | Fix |
   |---|---|---|
   | Page errors / console errors | Runtime exceptions, missing assets, bad imports | Fix the code; don't suppress logs |
   | Failed requests (404) | Wrong asset paths, case-sensitive file names | Correct paths; check the build output |
   | Horizontal overflow | Fixed widths, long words/URLs, `100vw` with scrollbars, wide images or tables | `max-width: 100%`, `min-width: 0` on flex children, `overflow-wrap: anywhere`, responsive tables |
   | Broken images | Wrong path or missing file | Fix the path; add width/height to avoid layout shift |
   | Small tap targets | Icon-only links, tight inline buttons | ≥ 24×24 px (44 px preferred on touch), or add spacing |
   | axe serious/critical | Contrast, names, labels | See accessibility-audit fix patterns |

6. **Re-run until it passes**, then report the summary (per-width flags and axe counts) to the user.
7. *(Optional)* **Performance**: `npx lighthouse <url> --only-categories=performance,accessibility,best-practices,seo --output=json --output-path=lh.json --chrome-flags="--headless"`.

## Verification
- `qa.mjs` exits 0 with `--fail-on serious` at all requested widths.
- The screenshots were produced and reviewed (or the user was told they need a visual check).
- The final message includes the QA summary, not just "done".

## Security notes
- The script only serves the folder you pass, bound to `127.0.0.1`, and blocks path traversal outside it.
- The headless browser executes the page's JavaScript and loads whatever it requests. Only QA sites you
  trust, or run them in a sandbox or container.
- Don't commit screenshots that show real user data or secrets.

## Common mistakes
- Checking only desktop width.
- Running against the dev server with hot-reload overlays hiding errors; prefer the production build.
- Treating `--fail-on none` as a pass.
- Fixing overflow with `overflow-x: hidden` on `body`, which hides the bug and breaks sticky elements.
- Ignoring console warnings that become errors in production builds.

## References
- `scripts/qa.mjs`: the QA runner (also used by the repo's Design Arena scorer).
- Playwright: https://playwright.dev · axe-core: https://github.com/dequelabs/axe-core
