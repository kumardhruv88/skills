---
name: anti-slop-design-review
description: Review a web UI for the generic "AI-generated" or template look with evidence, not taste - default purple/indigo gradients, everything centred, card soup of identical rounded-2xl/shadow-xl boxes, emoji as bullets and icons, stock hero copy, lorem ipsum and placeholder images, too many fonts, weights, colours, radii and shadows, and off-grid spacing. Includes a standard-library scanner that counts these signals in HTML/CSS/JSX/TSX/Vue/Svelte source with file:line evidence, scores them and fails CI above a threshold; deliberate choices from the design brief can be allowed. Use when the user says a site or app "looks AI-made", "looks generic", "looks like a template", asks for a design review or critique, or before shipping a generated landing page or dashboard.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/slop_scan.py. Scans source files; for rendered checks pair it with design-qa-in-browser (Playwright, free).
metadata:
  domain: 15-frontend-design-3d
  type: review
  tier: bronze
  hardware: cpu
  tags: frontend,design,review,ui,design-critique,tailwind,css
  verified: "2026-12-19"
  version: "0.1.0"
  requires: design-direction
---

# Anti-Slop Design Review

"Generic" is not a style, it is the absence of decisions: the agent used every default at once. This review
makes the defaults visible as **counts with locations**, then checks each finding against the design brief.
It is not taste-policing: a gradient, a centred headline or a rounded card is fine when the direction
chose it. What fails is the unchosen default, repeated everywhere.

## When to use
- Generated or templated UI before it ships (landing pages, portfolios, dashboards, app screens).
- The user says it "looks AI-made / generic / like every other SaaS site" and wants to know why.
- As a CI gate on a design-system codebase to stop drift (new fonts, colours, radii creeping in).

## When not to use
- No direction exists yet: run [design-direction](../design-direction/SKILL.md) first. Without a brief there
  is nothing to judge "deliberate" against.
- Accessibility (contrast, keyboard, labels): use [accessibility-audit](../accessibility-audit/SKILL.md).
- Layout breaking on phones: use [responsive-and-mobile-layout](../responsive-and-mobile-layout/SKILL.md).
- Rendered-page QA (overflow, console errors, screenshots): use
  [design-qa-in-browser](../design-qa-in-browser/SKILL.md).

## Inputs to gather first
1. The design brief and named direction (from design-direction or `DESIGN.md`). Note what it deliberately
   asks for (e.g. "Retro-futurist: dark base, neon gradient once").
2. The source paths (templates, components, CSS) and the token file if there is one.
3. Real content status: is the copy final, drafted, or placeholder?

## Procedure
1. **Scan the source** (exit 1 when the score is above `--max-score`, default 20):
   ```bash
   python scripts/slop_scan.py src/                       # text report with file:line evidence
   python scripts/slop_scan.py src/ --json > slop.json
   python scripts/slop_scan.py assets/slop.example.html   # score 100: every default at once
   python scripts/slop_scan.py assets/considered.example.html assets/considered.example.css   # score 0
   ```
   Signals (each fires above its threshold; weight in brackets):

   | Signal | Measured | Fires above |
   |---|---|---|
   | purple-gradient [15] | CSS/Tailwind gradients with purple/violet/indigo stops (OKLCH hue 270-330) | 0 |
   | lorem-ipsum [15] / placeholder-images [10] | placeholder text; placeholder image services or files | 0 |
   | emoji-headings-lists [10] | emoji inside `h1`-`h6` or `li` text | 1 |
   | cliche-copy [10] | stock phrases ("unlock your potential", "next level", "seamlessly integrate"...) | 2 |
   | font-families [10] / font-weights [5] | distinct primary families / weights | 3 / 4 |
   | colors [5] | distinct hard-coded colours (token definitions `--x:` are excluded) | 12 |
   | radii [5] / shadows [5] | distinct border-radius / box-shadow values and classes | 4 / 3 |
   | uniform-cards [10] | class lists with `rounded-2xl/3xl` + `shadow-lg/xl/2xl` | 5 |
   | centred-text [5] / gradients [5] | `text-align:center`/`text-center`; gradients in total | 8 / 3 |
   | off-grid-spacing [5] | margin/padding/gap px values off the 4px grid, Tailwind `p-[13px]` | 2 |

2. **Read the evidence, not just the score.** Open each flagged location. For each signal decide:
   *default* (nobody chose it) or *deliberate* (the brief asks for it). Allow deliberate ones explicitly and
   record why: `--allow gradients,centred-text`. An allowed signal still prints, so reviewers see it.
3. **Do the manual checks the scanner cannot measure** (record pass/fail and the evidence for each):

   | Check | Pass when |
   |---|---|
   | Hierarchy | One focal point per viewport; the primary action is the most prominent control |
   | Layout variety | Sections differ in structure (split, list, full-bleed, table); not 3-card grid after 3-card grid |
   | Alignment | Body text left-aligned (in LTR languages); centring limited to short display lines |
   | Real content | Specific copy (names, numbers, places, dates); real or purpose-made imagery with real `alt` |
   | Icons | Each icon adds meaning a word alone would not; one icon set; no emoji standing in for icons |
   | Depth | One depth technique (border, shadow or tone) used consistently |
   | Spacing rhythm | Tight within groups, generous between sections (proximity), all from the scale |
   | Direction fit | Fonts, colour and shape match the named direction; nothing from a second direction |

4. **Fix at the source of each default**, in this order: content (copy, images) → tokens (fonts, colours,
   radii, shadows, spacing via [design-system-generation](../design-system-generation/SKILL.md)) → layout
   (hierarchy, alignment, section variety) → decoration last. Replacing a purple gradient with an orange
   gradient fixes nothing.
5. **Re-scan** and attach the before/after score and the manual checklist to the review.

## Verification
- `slop_scan.py` exits 0 at the agreed `--max-score`, with every `--allow` justified by a line in the brief.
- Every manual check has pass/fail with evidence (a file:line, a screenshot path, or a quoted line of copy).
- The fixes went into tokens/content, not one-off overrides (re-scan shows fewer distinct values, not more).

## Common mistakes
- Treating the score as the verdict. A score of 0 does not make a page good; it means the measurable
  defaults are gone. Hierarchy and content still need the manual checks.
- Taste-policing: flagging a deliberate brutalist zero-radius or a retro gradient the brief asked for.
  Use `--allow` with a reason instead of arguing about it.
- Swapping one default for another (purple to teal gradient, Inter to Poppins) without a direction.
- Removing all colour and rounding until the page is grey and bland: generic in a different way.
- Fixing the hero and leaving the rest: card soup and emoji bullets usually live further down the page.
- Scanning only compiled CSS (Tailwind output contains every utility): scan the source templates.

## Security notes
- The scanner reads files only (2 MB per file cap, 5,000 files, skips `node_modules`, `dist`, `.git`), never
  executes or fetches anything, and uses bounded regexes that stay linear on minified files.
- Evidence lines quote source text; review the JSON before attaching it to public issues if the source
  contains unreleased copy.

## References
- [design-direction](../design-direction/SKILL.md): the anti-generic smell table this review measures, and
  the "fix or justify" rule it follows.
- Refactoring UI (A. Wathan, S. Schoger, 2018): hierarchy, spacing systems, limiting choices.
- B. Ottosson (2020), OKLab, used for the hue test of gradient stops: https://bottosson.github.io/posts/oklab/
