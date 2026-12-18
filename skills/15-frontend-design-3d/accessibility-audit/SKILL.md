---
name: accessibility-audit
description: Audit and fix a web page or component for WCAG 2.2 AA accessibility, combining automated axe-core checks with the manual checks automation misses (keyboard, focus, headings, labels, contrast, zoom/reflow, motion, target size). Use when the user asks about accessibility, a11y, WCAG, screen readers, keyboard navigation, colour contrast, an accessibility audit, or before shipping any UI.
license: MIT
compatibility: Python 3.10+ for scripts/contrast.py. Node 22.12+ for axe-core via Playwright (npm i -D playwright @axe-core/playwright) or npx @axe-core/cli. All free.
metadata:
  domain: 15-frontend-design-3d
  type: review
  tier: bronze
  hardware: cpu
  tags: frontend,accessibility,a11y,wcag,qa
  verified: "2026-12-18"
  version: "0.1.0"
---

# Accessibility Audit

Automated tools find only part of accessibility problems. A real audit combines **automated scanning** with
**manual checks**, then fixes issues in priority order. Target: WCAG 2.2 level AA.

## When to use
- Before shipping any page, component or design change.
- The user mentions accessibility, a11y, WCAG, screen readers, keyboard users or contrast.
- After a redesign. Visual changes often break contrast and focus styles.

## When not to use
- Visual direction and styling decisions: use [design-direction](../design-direction/SKILL.md) (then come
  back here).
- Full multi-viewport QA (console errors, overflow, screenshots): use
  [design-qa-in-browser](../design-qa-in-browser/SKILL.md), which also runs axe.

## Inputs to gather first
1. What to audit: URL, local build folder, or component (and its states: hover, focus, error, empty, loading).
2. The palette/tokens (for contrast checks before the page even renders).
3. Known user needs, e.g. "used by older users" or "must work with screen readers in Hindi" 🌐 (`lang` attributes).

## Procedure
1. **Check palette contrast first** (cheapest, prevents rework):
   ```bash
   python scripts/contrast.py "#57534e" "#faf7f2"          # one pair
   python scripts/contrast.py --pairs palette.txt           # "fg bg label" per line
   ```
   Body text ≥ 4.5:1, large text (≥ 24px, or ≥ 18.66px bold) ≥ 3:1, UI components and focus indicators
   ≥ 3:1.
2. **Run automated checks** with axe-core (free). Either use design-qa-in-browser's `qa.mjs`, which runs axe,
   or `npx @axe-core/cli <url>`. Record violations grouped by impact (critical → serious → moderate → minor).
3. **Manual checks** (automation can't judge these):

   | Check | How | WCAG |
   |---|---|---|
   | Keyboard only | Unplug the mouse: Tab/Shift+Tab through everything; Enter/Space activate; Esc closes dialogs; no traps | 2.1.1, 2.1.2 |
   | Visible focus | Every focused element has a clearly visible indicator (≥ 3:1); never `outline: none` without a replacement | 2.4.7, 2.4.11 |
   | Focus order | Order follows the visual and reading order; modals trap focus inside and return it on close | 2.4.3 |
   | Headings and landmarks | One `h1`; no skipped levels; `header`/`nav`/`main`/`footer` present | 1.3.1, 2.4.6 |
   | Names and labels | Every input has a `<label>`; icon buttons have accessible names; links make sense out of context | 1.3.1, 2.4.4, 4.1.2 |
   | Images | Informative images have meaningful `alt`; decorative images use `alt=""` | 1.1.1 |
   | Zoom and reflow | 200% zoom stays usable; no horizontal scroll at 320 CSS px width | 1.4.4, 1.4.10 |
   | Motion | Animations respect `prefers-reduced-motion`; nothing flashes > 3 times/second; autoplay can be paused | 2.3.1, 2.2.2 |
   | Target size | Interactive targets ≥ 24×24 CSS px (or have enough spacing) | 2.5.8 |
   | Language | `<html lang="…">` set; `lang` on passages in other languages 🌐 | 3.1.1, 3.1.2 |
   | Forms and errors | Errors are described in text (not colour only), linked to the field, announced | 3.3.1, 3.3.3 |
   | ARIA | Prefer native elements. No ARIA is better than wrong ARIA; check roles, states, `aria-*` references | 4.1.2 |

4. **Prioritise and fix**: blockers first (keyboard traps, missing names on controls, critical/serious axe
   issues, contrast on body text), then the rest. Fix in source and tokens, not with one-off overrides.
5. **Re-run** steps 1–3 on the fixed build.

## Verification
- axe: **0 critical and 0 serious** violations on every audited page/state.
- The contrast script passes for all text/background token pairs.
- The manual checklist is recorded with pass/fail per row and evidence (what was tested).
- Keyboard walk-through completes every primary task without a mouse.

## Common mistakes
- Treating a clean automated scan as "accessible". Keyboard, focus order and meaning need a human check.
- Removing focus outlines for aesthetics.
- `div`/`span` click handlers instead of `button`/`a`.
- Placeholder text used as the only label.
- Adding ARIA roles to fix problems that native HTML would avoid.
- Checking only the default state; hover, focus, error and disabled states fail more often.

## References
- [references/fix-patterns.md](references/fix-patterns.md): common violations and their fixes.
- `scripts/contrast.py`: WCAG contrast calculator (offline).
- WCAG 2.2: https://www.w3.org/TR/WCAG22/ · axe-core rules: https://dequeuniversity.com/rules/axe/
