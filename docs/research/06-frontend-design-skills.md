# 06 — Frontend Design & 3D Skills Landscape

> Snapshot: **2026-12-18** (GitHub search API). Frontend design is the **most crowded** skill category on
> GitHub, with dozens of repos solving the same problem ("AI-generated UI looks generic") in incompatible
> ways and **with no evidence of which works best**. That makes it a prime consolidation target.

## 1. Top repos

| Repo | ★ | Licence | Approach | Consolidation status |
|---|---|---|---|---|
| nextlevelbuilder/ui-ux-pro-max-skill | 165K | MIT | Design-intelligence database + design-system generator, multi-framework | ✅ can adapt with attribution |
| Leonxlnx/taste-skill | 131K | MIT | Art direction, layout, copywriting; checks result in a browser | ✅ can adapt with attribution |
| zarazhangrui/frontend-slides | 35K | MIT | Web slide decks | Out of scope (slides) |
| anthropics/skills → `frontend-design` | (209K repo) | Apache-2.0 (per-skill LICENSE.txt) | Bold aesthetic direction, anti-generic guidance | ✅ can adapt with attribution + NOTICE |
| vercel-labs/agent-skills (web-design-guidelines, react-best-practices) | 36K | No top-level licence file found | Engineering rules, performance | 🔗 link only until a licence is confirmed |
| dickwu/apple-design-skill | 8.8K | MIT | HIG-based design review | ✅ |
| nateherkai/scroll-craft | 6.5K | MIT | Scroll-driven immersive sites | ✅ |
| CloudAI-X/threejs-skills | 5.4K | MIT | Current three.js r186 / R3F APIs + common-mistakes lists | ✅ |
| oil-oil/oil-ui | 4.7K | MIT | Explores distinct design directions | ✅ |
| erkamyaman/unslop-anything | 4.5K | MIT | Finds "AI-generated look" problems | ✅ |
| majidmanzarpour/threejs-game-skills | 3.9K | MIT | Three.js browser games | Partial (3D perf) |
| iart-ai/motion-skills | 3.3K | MIT | 56 motion-graphics skills | ✅ motion subset |
| plugin87/ux-ui-agent-skills | 3.3K | MIT | Design-system skills | ✅ |
| wilwaldon/Claude-Code-Frontend-Design-Toolkit | 1.5K | **None** | Collection of tips | 🔗 link only (no licence = all rights reserved) |
| superdesigndev/superdesign-skill | 1.2K | MIT | Skill backed by the superdesign.dev service | ❌ depends on an external service (not free/local) |
| kwakseongjae/oh-my-design | 677 | MIT | 500+ design systems | ✅ reference data |
| edisonmbli/refactoring-ui-skill | 619 | NOASSERTION | Derived from a copyrighted book | ❌ excluded (copyright risk) |
| gamedev-skills/awesome-gamedev-agent-skills | 16K | Apache-2.0 | Game dev | Out of scope |

## 2. What the market shows

1. **Huge demand.** The two top design skills have a combined ~300K stars, more than most AI repos.
2. **Same problem, many answers.** Taste and art direction, design-system generation, anti-slop review, HIG
   review, and framework rules all overlap.
3. **No measurement.** None of these repos publishes a reproducible benchmark showing its skill beats no skill
   or beats another skill. Demos are curated screenshots.
4. **3D is version-sensitive.** three.js changed many APIs between r160 and r186. Skills that pin versions and
   list outdated patterns (CloudAI-X) are the useful kind.
5. **AI-product UI is missing.** Nobody covers the interfaces *AI apps* need: streaming chat, RAG citations,
   agent approval dialogs, voice-agent UI, or safe rendering of LLM output (an XSS vector, OWASP LLM05).

## 3. Our strategy: consolidate, then prove

- **Consolidate** the best MIT/Apache skills into one coherent `15-frontend-design-3d` pack: de-duplicated,
  one voice, one format, with attribution (see [ADR-0005](../adr/0005-consolidation-and-attribution.md)).
- **Prove it** with the **Design Arena**: the same website briefs are built with no skill, with each upstream
  skill, and with our merged skill, then scored by free, objective tools (see
  [domains/frontend-and-3d.md](../domains/frontend-and-3d.md)).
- **Add the missing layer**: AI-product UI skills that connect to our RAG, security and voice domains.

## Sources

- GitHub search API, 2026-12-18 (queries: frontend design skill, ui ux skill claude, frontend skills agent,
  threejs skills, design system skill)
- READMEs: ui-ux-pro-max-skill, taste-skill, CloudAI-X/threejs-skills, superdesign-skill (fetched 2026-12-18)
- Licence files: raw.githubusercontent.com `LICENSE` checks, 2026-12-18
