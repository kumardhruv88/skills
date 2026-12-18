---
name: design-system-generation
description: Turn a chosen design direction into a small, checked design system - colour roles with declared contrast pairs, an OKLCH tonal palette from one seed colour, a modular type scale, a 4/8-pt spacing scale, radii, shadows and motion durations - exported as W3C Design Tokens (DTCG 2025.10) JSON, CSS custom properties and a Tailwind v4 @theme block. Includes a standard-library script that generates the tokens and checks any tokens file for WCAG contrast, missing roles, near-duplicate colours and off-grid spacing. Use when the user asks for design tokens, a colour palette or theme from a brand colour, a type or spacing scale, CSS variables, a Tailwind theme, a style guide, or says the UI has "too many greys" or inconsistent spacing.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/tokens.py. Output works with plain CSS, Tailwind CSS v4 (@theme), and DTCG-aware tools such as Style Dictionary. No paid tools.
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: frontend,design,design-tokens,design-system,color,oklch,typography,tailwind,css
  verified: "2026-12-19"
  version: "0.1.0"
  requires: design-direction,accessibility-audit
---

# Design System Generation

A design system is a small set of **decisions with names**: which colour is "text", how big "step-2" is,
which spacing values exist. Generic or messy UI usually has values but no decisions: 14 greys, spacing of
13, 15 and 18px, and contrast nobody checked. This skill derives the decisions from the direction, writes
them as tokens, and checks them before any component uses them.

## When to use
- After [design-direction](../design-direction/SKILL.md) has picked a direction and you need the token file.
- The user gives a brand colour and wants a palette, theme, CSS variables or a Tailwind theme.
- An existing codebase has drifting colours/spacing and needs a consolidated, checked token set.

## When not to use
- No direction yet (purpose, tone, fonts undecided): run design-direction first. Tokens without a
  direction just encode the generic default.
- The project already has a design system: extend it; use `tokens.py check` only to audit it.
- Auditing a whole rendered page for accessibility: use [accessibility-audit](../accessibility-audit/SKILL.md).
- Reviewing finished UI for a templated look: use [anti-slop-design-review](../anti-slop-design-review/SKILL.md).

## Inputs to gather first
1. The direction (name, tone, shape personality: sharp, soft or pill) and the font pair.
2. One seed colour (brand or accent). Ask for it; do not invent a purple default.
3. Targets: light theme only or light + dark, minimum body size (16px unless the brief says otherwise),
   framework (plain CSS, Tailwind v4, CSS-in-JS).

## Procedure
1. **Generate the starting tokens** from the seed:
   ```bash
   python scripts/tokens.py generate --seed "#b45309" --ratio 1.25 --grid 4 --shape soft \
     --font-display "Fraunces, Georgia, serif" --font-body "Source Sans 3, system-ui, sans-serif" > tokens.json
   ```
   What it does (see [assets/tokens.example.json](assets/tokens.example.json)):
   - **Palette:** two OKLCH ramps (steps 50-950) at fixed lightness targets with the seed's hue: `accent`
     and a barely tinted `neutral`. Chroma tapers towards white and black and is reduced until each step fits
     sRGB (gamut clipping at constant lightness and hue), so steps are perceptually even and never clip.
   - **Roles** (`color.*`) alias palette steps: `bg, surface, text, text-muted, border, accent, on-accent,
     focus-ring`. `text-muted` and `accent` are the lightest steps that still pass 4.5:1 on both `bg` and
     `surface`.
   - **Type:** modular scale `base x ratio^n`, n = -2..6, in rem. 1.2-1.25 for dense UI, 1.333+ for
     editorial/marketing. Body ≥ 16px; two weights (400/700); line-height 1.5 body, 1.1 display.
   - **Space:** 4-pt (`0,4,8,12,16,24,32,48,64,96`) or 8-pt (`0,4,8,16,...,128`) scale in rem.
   - **Shape and motion:** three radii from the shape personality, two shadow levels in one style,
     durations 150/200/300ms, one easing curve.
2. **Edit, don't accept blindly.** Adjust roles to the direction (e.g. a dark editorial direction swaps
   `bg`/`text`), remove what the product won't use, rename nothing that components already reference.
3. **Declare every real text/background combination** in `$extensions["org.aiforge.contrast"]` with its
   use: `text` (4.5:1), `large-text` (3:1, ≥ 24px or ≥ 18.66px bold) or `ui` (3:1: focus rings, input
   borders, icons that carry meaning). Add a pair each time a component puts text on a new surface.
4. **Check the tokens:**
   ```bash
   python scripts/tokens.py check tokens.json            # exit 1 on any problem
   python scripts/tokens.py check assets/tokens.bad.json # contrast 2.85:1, missing focus-ring, dupes, 13px
   ```
   Fix by moving to another palette step (not by tweaking hex by eye), merging near-duplicates
   (deltaE OK < 0.02 is invisible to most people, so two tokens are one decision), and snapping spacing
   to the grid. Pass `--roles` if your role set differs.
5. **Emit code:**
   ```bash
   python scripts/tokens.py css tokens.json > tokens.css                      # :root custom properties
   python scripts/tokens.py css tokens.json --format tailwind > theme.css     # Tailwind v4 @theme inline
   ```
   Aliases become `var()` references, so changing a palette step updates every role. Durations drop to 0ms
   under `prefers-reduced-motion`. For Tailwind v4, import the `:root` file and the `@theme inline` block;
   utilities like `bg-bg`, `text-text-muted`, `rounded-md`, `p-4` then read the tokens.
6. **Use tokens only.** Components reference `var(--color-*)`, `--space-*`, `--font-size-*`; search the code
   for stray hex colours and px font sizes and replace them.
7. **Hand off:** contrast in context (states, overlays, images) to accessibility-audit; the finished page
   to [anti-slop-design-review](../anti-slop-design-review/SKILL.md) and
   [responsive-and-mobile-layout](../responsive-and-mobile-layout/SKILL.md).

## Verification
- `tokens.py check` exits 0 on the final file, with every text/background combination the UI uses declared.
- The generated example passes: `python scripts/tokens.py check assets/tokens.example.json` prints `OK`.
- A search of the source for hex colours outside the token file returns nothing (or justified exceptions).
- Body text renders at ≥ 16px and the scale has no two steps closer than the chosen ratio.

## Common mistakes
- Naming tokens by value (`--orange-600` in components) instead of by role (`--color-accent`): a rebrand
  then means editing every component.
- Building ramps by HSL lightness: equal HSL steps are not perceptually equal (yellow 50% looks far lighter
  than blue 50%). OKLCH lightness is close to perceived lightness.
- Checking contrast only for body text and forgetting muted text, links on tinted surfaces, placeholder
  text and focus indicators (3:1).
- Ten greys that differ by 1-2%: nobody can tell them apart, and each one is a decision someone must make.
- A spacing scale that includes every value someone once used (13, 15, 18px).
- Treating OKLCH as a guarantee of accessibility: lightness predicts contrast loosely; always run the check.

## Security notes
- The script reads only the JSON file you pass (size-capped at 2 MB, nesting and alias depth limited) and
  writes to standard output. It does not fetch fonts or schemas.
- Tokens files from third parties are data: do not paste their `$extensions` into build tooling that
  executes code without reviewing it.

## References
- Design Tokens Format Module 2025.10 and Color Module (W3C Design Tokens Community Group, final CG report,
  first stable version, 28 Oct 2025): https://www.designtokens.org/tr/2025.10/format/ ,
  https://www.designtokens.org/tr/2025.10/color/ . Not a W3C Standard; a Community Group report.
- B. Ottosson (2020), *A perceptual color space for image processing* (OKLab):
  https://bottosson.github.io/posts/oklab/
- CSS Color Module Level 4 (oklch(), gamut mapping): https://www.w3.org/TR/css-color-4/
- WCAG 2.2 SC 1.4.3 Contrast (Minimum), 1.4.11 Non-text Contrast: https://www.w3.org/TR/WCAG22/
- Tailwind CSS v4 theme variables (MIT): https://tailwindcss.com/docs/theme
- Contrast maths shared with [accessibility-audit/scripts/contrast.py](../accessibility-audit/scripts/contrast.py).
