---
name: design-direction
description: Choose and commit to a deliberate visual direction (purpose, tone, type, colour, layout, motion) BEFORE writing UI code, then turn it into design tokens, so websites and apps don't look generic or "AI-generated". Use when the user asks to build or redesign a landing page, website, portfolio, dashboard or app UI, says it "looks generic/boring/AI-made", or wants it to look professional, premium or distinctive.
license: MIT
compatibility: Framework-agnostic (HTML/CSS, React, Vue, Svelte, Tailwind). No paid tools.
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: frontend,design,ui,typography,color,layout,design-tokens
  verified: "2026-12-18"
  version: "0.1.0"
---

# Design Direction

Generic UI comes from **unmade decisions**: the agent falls back to the statistical average (centred hero,
three feature cards, purple gradient, default font). The fix is to decide the direction explicitly, write
it down as tokens, and build against it.

## When to use
- Starting any new page, site, portfolio, dashboard or app screen.
- Redesigning UI that "looks generic", "looks AI-made", "looks like a template".
- Before generating components, so every component shares one system.

## When not to use
- The project already has a design system or brand guide: follow it, and use this skill only to fill gaps.
- Pure accessibility fixes: use [accessibility-audit](../accessibility-audit/SKILL.md).
- Checking a finished page in a real browser: use [design-qa-in-browser](../design-qa-in-browser/SKILL.md).

## Inputs to gather first
1. **Purpose**: the one action a visitor should take (book, buy, sign up, read, compare).
2. **Audience and context**: who, on which device (assume mobile first unless told otherwise), in what mood.
3. **Real content**: actual headings, copy, data, images. Ask for them, or draft realistic copy. Never
   design around lorem ipsum.
4. **Constraints**: brand colours/logo, framework, performance budget, accessibility requirements.

## Procedure
1. **Write a one-paragraph design brief** (keep it in the response or a `DESIGN.md`): purpose, audience,
   tone in 3 adjectives (e.g. "warm, energetic, local"), and the primary action.
2. **Pick ONE direction and name it.** Choose from [references/directions.md](references/directions.md) or
   define your own. A direction is a coherent set of choices, not a mood word. Commit to it; mixing two
   directions produces the generic middle.
3. **Define tokens before components:**

   | Token group | Decide | Rule of thumb |
   |---|---|---|
   | Type | Display + body font pair, modular scale (e.g. 1.25 or 1.333), weights | Max 2 families; body ≥ 16px; line-height 1.4–1.6 for body, ~1.1 for display |
   | Colour | Background, surface, text, muted text, 1 accent, semantic (success/warn/error) | One dominant accent used sparingly; text contrast ≥ 4.5:1 (check with the contrast script in accessibility-audit) |
   | Space | 4- or 8-based scale | Use generous section spacing; group related items tightly (proximity) |
   | Shape | Radius scale, border style, shadow style | Pick one personality: sharp, soft or pill. Don't mix |
   | Motion | Duration (150–300ms UI), easing, what animates | Animate meaning (state change), not decoration; honour `prefers-reduced-motion` |

   Emit them as CSS custom properties (or Tailwind theme config) in one file.
4. **Compose the layout with hierarchy:**
   - One focal point per viewport. The primary action is the most prominent interactive element.
   - Order sections by the visitor's questions (what is it → why care → how it works → proof → act).
   - Break the grid deliberately (asymmetry, overlap, a full-bleed image) at most once or twice per page.
   - Design mobile layout first; then enhance for wider screens.
5. **Run the anti-generic check** and fix every "yes" unless the brief justifies it:

   | Smell | Fix |
   |---|---|
   | Purple/blue gradient hero with centred text | Use the direction's palette; consider left-aligned or split layouts |
   | Three identical feature cards with icons | Vary emphasis; lead with the strongest point; use real visuals |
   | Emoji used as icons | Use a consistent icon set or none |
   | Everything centred | Left-align body text; centre only short display lines |
   | Default system/Inter font with no pairing intent | Choose fonts for the tone; pair display with body |
   | Vague copy ("Unlock your potential") | Concrete, specific copy from the brief |
   | Glassmorphism, glows or shadows everywhere | Use one depth technique, consistently |
   | Same spacing between everything | Tight within groups, generous between sections |

6. **Build components from tokens only.** No hard-coded colours or font sizes outside the token file.
7. **Hand off to QA**: run [design-qa-in-browser](../design-qa-in-browser/SKILL.md) and
   [accessibility-audit](../accessibility-audit/SKILL.md) before calling the work done.

## Verification
- A named direction and a token file exist; components reference tokens (search the code for stray hex
  colours or px font sizes outside the token file).
- Every anti-generic smell is fixed or explicitly justified.
- Body text contrast ≥ 4.5:1 and large text ≥ 3:1.
- The page passes design-qa-in-browser at 375, 768 and 1440 px with no horizontal overflow.

## Common mistakes
- Picking fonts and colours per component, so there is no system.
- Choosing a direction, then diluting it with "safe" defaults halfway through.
- Designing desktop first, then squeezing it onto mobile.
- Letting decoration (gradients, blobs, glows) substitute for hierarchy and real content.
- Low-contrast "elegant" grey text that fails WCAG.

## References
- [references/directions.md](references/directions.md): a library of named directions with token starting
  points.
- [references/upstream.md](references/upstream.md): influences and attribution.
