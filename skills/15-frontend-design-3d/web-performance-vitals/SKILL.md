---
name: web-performance-vitals
description: Measure and fix Core Web Vitals - LCP (good <= 2.5 s), INP (<= 200 ms) and CLS (<= 0.1) at the 75th percentile of real page loads - using free tools (Lighthouse CLI, PageSpeed Insights, the web-vitals JS library, Chrome DevTools Performance panel, CrUX), keeping lab and field data apart, and applying the fixes that move each metric (LCP image priority and preload, render-blocking CSS/fonts, code splitting and less JavaScript, long tasks, image dimensions and reserved space). Includes a standard-library script that reads a Lighthouse JSON report and/or a web-vitals JSONL field log, computes p75 per metric, rates good/needs-improvement/poor, ranks Lighthouse opportunities and fails a performance budget. Use when a site is slow, Lighthouse or PageSpeed scores are low, Search Console reports poor Core Web Vitals, or the user asks about LCP, INP, CLS, page speed or a performance budget in CI.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/vitals_report.py. Lighthouse CLI needs Node and Chrome (npx lighthouse, Apache-2.0); web-vitals (Apache-2.0) runs in the browser. PageSpeed Insights and CrUX are free Google services.
metadata:
  domain: 15-frontend-design-3d
  type: playbook
  tier: bronze
  hardware: cpu
  tags: frontend,performance,core-web-vitals,lighthouse,lcp,inp,cls,web-vitals
  verified: "2026-12-19"
  version: "0.1.0"
  requires: design-qa-in-browser
---

# Web Performance and Core Web Vitals

Users experience the **field**: real devices, networks and interactions. Lighthouse measures the **lab**:
one simulated load on one profile. Lab data finds causes; field data decides whether you are done. A page
"passes" Core Web Vitals when LCP, INP and CLS are all good at the 75th percentile of real page loads.

| Metric | Measures | Good | Needs improvement | Poor |
|---|---|---|---|---|
| LCP | Loading: largest image/text block rendered | ≤ 2.5 s | ≤ 4.0 s | > 4.0 s |
| INP | Responsiveness: worst-ish interaction latency | ≤ 200 ms | ≤ 500 ms | > 500 ms |
| CLS | Visual stability: unexpected layout shifts | ≤ 0.1 | ≤ 0.25 | > 0.25 |

Diagnostics (not Core Web Vitals): FCP ≤ 1.8 s, TTFB ≤ 0.8 s good; TBT (lab proxy for INP) ≤ 200 ms on
Lighthouse mobile scoring.

## When to use
- "The site is slow", a low Lighthouse/PageSpeed score, or Search Console flags poor URLs.
- Before launch, and in CI as a budget so regressions fail the build.
- After adding heavy features: images, fonts, third-party scripts, client-side frameworks.

## When not to use
- Backend/API latency with no page involved: profile the server.
- Next.js-specific bundle and caching work: use the framework's own tooling and docs alongside this skill.
- Layout breaking on phones (not slow): [responsive-and-mobile-layout](../responsive-and-mobile-layout/SKILL.md).
- 3D scene frame rate (WebGL draw calls, shaders): a GPU/scene profiling problem, not CWV.

## Inputs to gather first
1. The key URLs (home, top landing, product/article template), and mobile vs desktop traffic share.
2. Field data if any: CrUX via PageSpeed Insights (sites with enough traffic), Search Console CWV report,
   or your own web-vitals logs.
3. Constraints: framework, CDN, image pipeline, third-party scripts that cannot be removed.

## Procedure
1. **Get field data first.** PageSpeed Insights (https://pagespeed.web.dev) shows CrUX p75 for the URL and
   origin when Chrome has enough traffic. Otherwise collect your own with the web-vitals library:
   ```js
   import { onLCP, onINP, onCLS, onTTFB } from "web-vitals";
   const send = (m) => navigator.sendBeacon("/vitals", JSON.stringify(
     { name: m.name, value: m.value, rating: m.rating, navigationType: m.navigationType }));
   onLCP(send); onINP(send); onCLS(send); onTTFB(send);
   ```
   Store one JSON object per line (JSONL). Send no user identifiers.
2. **Run Lighthouse for a lab diagnosis** (mobile profile, several runs; scores vary between runs):
   ```bash
   npx lighthouse https://example.com --only-categories=performance --output=json --output-path=report.json --quiet --chrome-flags="--headless=new"
   ```
3. **Summarise and check the budget:**
   ```bash
   python scripts/vitals_report.py --lighthouse report.json --field vitals.jsonl
   python scripts/vitals_report.py --lighthouse assets/lighthouse.synthetic.json --field assets/field.synthetic.jsonl
   # synthetic example: field LCP p75 2.92 s (needs improvement) -> OVER BUDGET, exit 1
   python scripts/vitals_report.py --lighthouse report.json --budget LCP=2500,CLS=0.1,TBT=200,score=90
   ```
   The budget uses field p75 when the log has the metric, else the lab value. Lighthouse cannot measure
   INP in a page-load run; use field INP, and TBT as its lab proxy.
4. **Fix the worst metric with the matching playbook**, guided by the ranked opportunities:

   | Metric | Find the cause | Fixes, most effective first |
   |---|---|---|
   | LCP | DevTools Performance panel: LCP element and its phases (TTFB, resource load delay, load time, render delay) | Make the LCP image discoverable in HTML (no JS/CSS background lazy-load); `fetchpriority="high"` on it; never `loading="lazy"` on the LCP image; preload late-discovered images/fonts; cut render-blocking CSS/JS (inline critical CSS, `defer`); compress and size images (AVIF/WebP, `srcset`); fix slow TTFB (CDN, caching) |
   | INP | Performance panel or web-vitals attribution build: which interaction, which long task | Break up long tasks (> 50 ms) and yield to the main thread; ship less JavaScript (code splitting, remove unused libraries, defer third parties); avoid layout thrashing; show feedback first, then do the work |
   | CLS | Performance panel "Layout shifts" track; Lighthouse "layout shift culprits" | `width`/`height` or `aspect-ratio` on images, videos, iframes, ads; reserve space for late content; no inserting content above existing content; `font-display: optional` or metric-matched fallback fonts; animate `transform`, not `top`/`height` |

5. **Re-measure**: lab right away (median of 3-5 runs); field after the change has reached real users
   (CrUX is a 28-day rolling window, so expect weeks, not hours).
6. **Guard in CI**: run Lighthouse on key templates and fail on `vitals_report.py --budget ...` (exit 1).
   Keep the budget at or below the "good" thresholds and tighten it as you improve.

## Verification
- Field p75 for LCP, INP and CLS are all "good" on mobile for the key templates (or the plan names the
  remaining gap and its fix).
- `vitals_report.py` exits 0 with the agreed budget on the final Lighthouse report.
- The LCP element is identified, discoverable in the initial HTML, not lazy-loaded, and has priority.
- No unsized images/iframes remain (Lighthouse `unsized-images` passes).

## Common mistakes
- Chasing the Lighthouse score while real users (field p75) are fine, or the reverse: declaring victory
  from a desktop lab run while mobile field data is poor.
- Averages instead of p75: the mean hides the slow quarter of users.
- `loading="lazy"` on the hero image (delays LCP), or preloading everything (nothing is prioritised).
- Treating TBT as INP. TBT is a lab proxy; INP comes from real interactions.
- One Lighthouse run on a fast laptop: always use the mobile profile and several runs.
- Testing in a logged-in, extension-heavy browser profile: use a clean profile or headless.
- Fixing CLS with `min-height` guesses on content that varies; reserve the actual size or use aspect-ratio.

## Security notes
- Vitals beacons should carry metrics only: no user ids, emails, full URLs with query tokens. Strip query
  strings before logging URLs.
- The script reads only the files you pass (Lighthouse JSON capped at 64 MB, JSONL lines at 64 KB), never
  fetches anything, and refuses reports with a `runtimeError`.
- PageSpeed Insights/CrUX API keys belong in environment variables or CI secrets, never in the repo.

## References
- Core Web Vitals and thresholds: https://web.dev/articles/vitals ,
  https://web.dev/articles/defining-core-web-vitals-thresholds
- web-vitals library (Apache-2.0; thresholds LCP 2500/4000, INP 200/500, CLS 0.1/0.25, FCP 1800/3000,
  TTFB 800/1800): https://github.com/GoogleChrome/web-vitals
- Lighthouse (Apache-2.0) result format: https://github.com/GoogleChrome/lighthouse/blob/main/docs/understanding-results.md ;
  audit `metricSavings` and deprecated `details.overallSavingsMs`: `types/lhr/audit-result.d.ts`,
  `types/lhr/audit-details.d.ts` in the same repo.
- Lighthouse TBT scoring: https://developer.chrome.com/docs/lighthouse/performance/lighthouse-total-blocking-time
- Optimize LCP / INP / CLS guides: https://web.dev/articles/optimize-lcp , https://web.dev/articles/optimize-inp ,
  https://web.dev/articles/optimize-cls
- Chrome UX Report (CrUX): https://developer.chrome.com/docs/crux
