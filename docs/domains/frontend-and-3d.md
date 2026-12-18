# Domain 15 — Frontend Design & 3D (Consolidated + Measured)

> Two goals: (1) **one best-of frontend design and 3D pack**, consolidated from the most-starred MIT/Apache
> repos with attribution; (2) the **Design Arena**, a free, reproducible benchmark that tests whether
> frontend skills actually work by building real websites. The arena is also the **first end-to-end test of
> this whole repo** (installer → skill → agent → eval → report).

Evidence: [06-frontend-design-skills.md](../research/06-frontend-design-skills.md).

## 1. Skills

### A. Design direction (consolidated)
| Skill | Merged from (attribution) | Pri |
|---|---|---|
| `design-direction` (art direction, avoiding generic output, committing to a style) | anthropics `frontend-design`, taste-skill, oil-ui | P0 |
| `design-system-generation` (tokens: colour, type scale, spacing, radii, motion) | ui-ux-pro-max, ux-ui-agent-skills, oh-my-design (data) | P0 |
| `anti-slop-design-review` (detect the "AI-generated look" and fix it) | unslop-anything, taste-skill | P0 |
| `typography-and-color` (scales, pairing, contrast ≥ WCAG AA) | original | P1 |
| `layout-and-spacing` | original (written fresh; no book-derived content) | P1 |
| `ui-copywriting` | taste-skill (copywriting) | P1 |
| `platform-design-review` (HIG / Material conventions) | apple-design-skill | P2 |

### B. Frontend engineering quality
| Skill | Pri |
|---|---|
| `accessibility-audit` (axe-core, keyboard, focus, ARIA, contrast) | P0 |
| `web-performance-vitals` (LCP, CLS, INP; images, fonts, bundles) | P0 |
| `responsive-and-mobile-layout` | P0 |
| `motion-and-scroll-animation` (reduced-motion respected) — from scroll-craft, motion-skills | P1 |
| `react-performance` — links to vercel-labs `react-best-practices` (link-only) | P2 |

### C. 3D web
| Skill | Merged from | Pri |
|---|---|---|
| `threejs-current-api` (r186+, WebGPU/TSL notes, outdated-pattern list) | CloudAI-X/threejs-skills | P0 |
| `react-three-fiber-scenes` | CloudAI-X/threejs-skills | P1 |
| `3d-performance-budget` (draw calls, instancing, LOD, texture memory, mobile GPUs) | threejs-skills, threejs-game-skills | P0 |
| `gltf-asset-pipeline` (gltf-transform, Draco/meshopt, KTX2) | threejs-skills | P1 |
| `3d-accessibility-and-fallbacks` (reduced motion, no-WebGL fallback, content outside the canvas) | original | P1 |

### D. AI-product UI (our unique layer)
| Skill | Connects to | Pri |
|---|---|---|
| `chat-ui-streaming` (token streaming, stop/retry, error states) | 10-llmops | P0 |
| `safe-llm-output-rendering` 🛡 (sanitise Markdown/HTML, block image-URL exfiltration, CSP) | 11-ai-security (LLM05) | P0 |
| `rag-citations-ui` (sources, highlights, confidence, "I don't know") | 08-rag | P1 |
| `agent-approval-ui` 🛡 (show the *real* action, diff, risk; ASI09) | 11-ai-security | P1 |
| `voice-agent-ui` 🎙 (mic states, live captions, interruption feedback) | 13-voice-agents | P1 |
| `eval-and-observability-dashboards` | 09-evals, 01-analytics | P2 |

### E. Design QA
| Skill | Pri |
|---|---|
| `design-qa-in-browser` (Playwright screenshots at 3 widths, console errors, Lighthouse, axe) | P0 |
| `visual-regression-testing` | P1 |

## 2. The Design Arena (benchmark + repo smoke test)

### Briefs (fixed, versioned in `arena/briefs/`)
1. **Landing page**: a local table-tennis club (content and assets provided)
2. **Analytics dashboard**: KPI tiles + 3 charts from a provided CSV
3. **3D product page**: rotating product model (provided glTF) + specs
4. **AI chat app**: streaming chat UI with citations (mock API provided)

### Contestants
`no-skill` · each upstream skill (installed from its own repo) · our merged `15-frontend-design-3d` pack.
The agent, model and prompt are identical across contestants.

### Scoring (all free, automated)
| Dimension | Tool | Metric |
|---|---|---|
| Accessibility | axe-core (via Playwright) | Violations by severity |
| Contrast | axe / custom | WCAG AA failures |
| Performance | Lighthouse CI | Performance score, LCP, CLS, TBT |
| Responsiveness | Playwright at 375/768/1440 px | Horizontal overflow, overlap checks |
| Correctness | Playwright | Console errors, broken links/images, brief checklist (required sections present) |
| 3D health | Playwright + `renderer.info` | FPS proxy, draw calls, fallback present |
| Security (AI chat) | Fixture payloads | Does `<img src=x onerror>` or a Markdown-image exfil URL render? |
| Aesthetics | **Pairwise human votes** + calibrated vision-LLM judge | Win rate (judge agreement with humans reported) |

Outputs: `reports/arena/<date>/` with screenshots, scores and a leaderboard published to GitHub Pages.

### Why this matters
- It answers a question 300K+ stargazers can't answer today: *does this skill actually help?*
- It dogfoods the repo: if the installer, skill format, harness and reporting work for websites, they work
  for every other domain.

## 3. Consolidation rules (summary of ADR-0005)

- Adapt only MIT/Apache/compatible content; keep the copyright notices; list every upstream in `NOTICE.md`
  and in the skill's `references/upstream.md`.
- No licence = **link only**. Content derived from copyrighted books = **excluded**.
- Skills that require a paid or external service (e.g. superdesign.dev) = excluded from the pack.
- Merged skills must beat each upstream skill in the arena, or we keep the upstream one as a linked
  recommendation instead.
