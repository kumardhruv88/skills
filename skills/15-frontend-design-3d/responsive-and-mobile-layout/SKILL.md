---
name: responsive-and-mobile-layout
description: Build and fix layouts that work on phones first - mobile-first CSS with min-width breakpoints, fluid type with clamp(), container queries for components, touch targets (WCAG 2.2 SC 2.5.8 minimum 24x24 CSS px, 44-48px recommended), safe areas with env(safe-area-inset-*), dvh/svh/lvh instead of 100vh, responsive images (srcset/sizes, width/height, aspect-ratio) and no horizontal scroll, tested with free tools (Playwright device emulation, browser devtools). Includes a standard-library linter for HTML/CSS/JSX that flags blocked zoom, missing viewport meta, fixed widths, 100vw/100vh traps, images without dimensions, tiny fonts, small tap targets and desktop-first media queries. Use when a page breaks or scrolls sideways on mobile, text is tiny on phones, buttons are hard to tap, content hides under the notch or browser toolbar, or the user asks to make a site responsive or mobile-friendly.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/responsive_lint.py. Browser testing with Playwright (Apache-2.0, npm i -D playwright) or Chrome/Firefox devtools device mode. No paid tools.
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: frontend,responsive,mobile,css,layout,accessibility,container-queries
  verified: "2026-12-19"
  version: "0.1.0"
  requires: design-qa-in-browser
---

# Responsive and Mobile Layout

Most visitors arrive on a phone, yet most broken layouts were designed at 1440px and squeezed. Write the
narrow layout as the base, let content (not device names) decide the breakpoints, and verify at real
widths before calling it done.

## When to use
- Building any new page or component (mobile is the default, not a later pass).
- Something sideways-scrolls, overlaps, or hides under the notch/toolbar on phones.
- Text too small, buttons hard to hit, images jumping while loading.

## When not to use
- Choosing the visual direction or tokens: [design-direction](../design-direction/SKILL.md),
  [design-system-generation](../design-system-generation/SKILL.md).
- Full accessibility audit: [accessibility-audit](../accessibility-audit/SKILL.md) (this skill covers only
  target size, zoom and reflow).
- Slow loading on mobile: [web-performance-vitals](../web-performance-vitals/SKILL.md).
- Native apps (SwiftUI, Jetpack Compose, Flutter): different layout systems.

## Inputs to gather first
1. Source paths (HTML templates, CSS, components) and the framework (plain CSS, Tailwind, CSS-in-JS).
2. The narrowest width to support: 320 CSS px (WCAG 1.4.10 Reflow) unless agreed otherwise.
3. Whether it is a full-screen app (needs safe areas and dynamic viewport units) or a document page.

## Procedure
1. **Lint the source** (exit 1 on warnings by default; `--fail-on error` for only zoom/viewport errors):
   ```bash
   python scripts/responsive_lint.py src/
   python scripts/responsive_lint.py assets/bad.example.html                                # 2 errors, 7 warnings
   python scripts/responsive_lint.py assets/good.example.html assets/good.example.css      # clean
   ```
   Fix errors first: a blocked zoom (`user-scalable=no`, `maximum-scale=1`) fails WCAG 1.4.4 for every
   low-vision user.
2. **Viewport meta, exactly:** `<meta name="viewport" content="width=device-width, initial-scale=1">`. Add
   `viewport-fit=cover` only if you then pad with safe areas (step 7).
3. **Mobile-first CSS:** base styles = one column; add `@media (min-width: 48rem)` for wider layouts. Put
   breakpoints where the content breaks (line length > ~75ch, cards too wide), not at device widths.
   Containers get `width: 100%; max-width: 72rem;` never a fixed `width: 1200px`.
4. **Fluid type and space with clamp():**
   `font-size: clamp(1rem, 0.95rem + 0.25vw, 1.125rem)` for body; larger slope for display steps. Always
   include a rem part so text still scales with browser zoom (pure `vw` type breaks 1.4.4). Body ≥ 16px,
   nothing below 12px.
5. **Components respond to their container, not the viewport:** `container-type: inline-size` on the
   wrapper, `@container (min-width: 40rem) { ... }` inside. A card in a sidebar and the same card in
   the main column then lay themselves out correctly.
6. **Touch targets:** at least **24x24 CSS px** for every pointer target (WCAG 2.2 SC 2.5.8, AA; exceptions
   for enough spacing, inline links in text, an equivalent control, or browser-default controls). Aim for
   **44x44** (SC 2.5.5, AAA; Apple HIG 44pt) to **48x48** (Material) for primary touch controls. Grow the
   hit area with padding or `min-height`/`min-width`, not by enlarging the icon. Keep ≥ 8px between
   adjacent targets.
7. **Viewport height and safe areas:** `100vh` on mobile equals the *largest* viewport, so content sits
   under the toolbar. Use `min-height: 100vh; min-height: 100svh;` (fallback first) for heroes,
   `100dvh` only for app shells that must track the toolbar (it resizes while scrolling). With
   `viewport-fit=cover`, pad fixed bars with `env(safe-area-inset-bottom)` etc., e.g.
   `padding-bottom: max(1rem, env(safe-area-inset-bottom))`.
8. **Images:** always `width` and `height` attributes (the browser reserves the box: no layout shift) plus
   `max-width: 100%; height: auto`. Use `srcset` + `sizes` so phones download small files; use
   `aspect-ratio` for CSS-sized media (video embeds, cards).
9. **No horizontal scroll:** find the overflowing element instead of hiding it with
   `overflow-x: hidden` on `body`. Usual causes: fixed widths, `100vw` (includes the scrollbar), long
   unbroken strings (`overflow-wrap: anywhere`), wide tables (wrap in `overflow-x: auto` container),
   negative margins.
10. **Test at real widths:** 320, 375, 390/414, 768, 1024, 1440 px, portrait and landscape, and at 200%
    zoom. Use devtools device mode, or Playwright device emulation (`devices['iPhone 13']`,
    `devices['Pixel 7']`). [design-qa-in-browser](../design-qa-in-browser/SKILL.md) runs a multi-viewport
    overflow check and screenshots. Emulation is not a real phone: check one physical device before launch.

## Verification
- `responsive_lint.py` exits 0 on the source (or every remaining warning is justified in the review).
- At 320 CSS px: no horizontal scrollbar (`document.documentElement.scrollWidth <= innerWidth`), all
  content and actions reachable.
- At 200% browser zoom on desktop the layout reflows to one column without clipped text.
- Every interactive element measures ≥ 24x24 CSS px (devtools box model), primary actions ≥ 44px.
- Images have dimensions; Lighthouse/field CLS stays ≤ 0.1.

## Common mistakes
- Designing at 1440px and stacking things with `max-width` queries at the end (desktop-first).
- `maximum-scale=1` "to stop iOS zooming into inputs": fix it with 16px input font size instead.
- Breakpoints named after devices (`iphone`, `ipad`); devices change, content widths don't.
- `overflow-x: hidden` on `body` to hide an overflow: it also breaks `position: sticky` and hides content.
- Icon buttons with 16px hit areas; hover-only menus and tooltips (no hover on touch).
- Fluid type with only `vw` units: text stops responding to zoom.
- Testing only in the devtools responsive mode at one width.

## Security notes
- The linter only reads local files (2 MB/file, 5,000 files, skips `node_modules`, `dist`, `.git`); it
  executes nothing and makes no network calls. Regexes are bounded for minified input.
- When testing with Playwright against staging, use test accounts; do not record screenshots of real
  user data into shared artefacts.

## References
- WCAG 2.2: SC 1.4.4 Resize Text, 1.4.10 Reflow, 2.5.8 Target Size (Minimum, AA, 24x24 CSS px),
  2.5.5 Target Size (Enhanced, AAA, 44x44): https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html
- CSS Values and Units Level 4 (small/large/dynamic viewport units svh/lvh/dvh): https://www.w3.org/TR/css-values-4/
- CSS Containment Level 3 (container queries): https://www.w3.org/TR/css-contain-3/
- CSS Environment Variables (safe-area-inset-*): https://drafts.csswg.org/css-env-1/
- MDN, `<img>` srcset and sizes: https://developer.mozilla.org/en-US/docs/Web/HTML/Element/img
- Playwright device emulation (Apache-2.0): https://playwright.dev/docs/emulation
