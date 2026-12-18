# Design Arena

A free, reproducible benchmark for **frontend design skills**. The same brief is given to the same agent and
model under different skill configurations; the resulting sites are scored by objective, automated checks.
It is also the end-to-end smoke test for this repo: install a skill, use it, build something, measure it.

## Contestants

| Label | Setup |
|---|---|
| `no-skill` | Fresh project, no skills installed |
| `ours` | `python tools/skillctl/install.py --agent <agent> --pack 15-frontend-design-3d --project-dir <run-dir>` |
| `upstream-<name>` | An upstream skill installed from its own repo (e.g. `npx skills add <owner/repo>`) |

Fairness rules: same agent, same model, same brief text, fresh session, no follow-up hints, N ≥ 3 runs per
contestant. Record agent, model and version in the run.

## Run it

```bash
npm install                                   # once (playwright + axe-core, free)
npx playwright install chromium               # once

# 1. Create a run folder and set up the contestant's skills (see table above)
mkdir -p arena/runs/2026-12-20/01-landing-page/no-skill-1
# 2. Start your agent in that folder, paste arena/briefs/01-landing-page/BRIEF.md, let it finish
# 3. Score the site it produced
npm run arena:score -- --brief 01-landing-page --site arena/runs/2026-12-20/01-landing-page/no-skill-1 \
    --label no-skill --agent "claude-code" --model "<model>"
# 4. Rebuild the leaderboard
npm run arena:leaderboard
```

Reports land in `reports/arena/<brief>/<label>-<timestamp>.json`; the leaderboard in `reports/arena/LEADERBOARD.md`.

## Scoring (100 points, deterministic)

| Area | Penalty | Cap |
|---|---|---|
| Brief content: each required fact missing | −6 | −48 |
| No visible "Book" action | −8 | |
| Placeholder text present | −10 | |
| Page basics: missing `lang` −3, missing viewport meta −5, missing title −2, not exactly one `h1` −3 | | |
| Console/uncaught errors (all widths) | −5 each | −15 |
| Failed requests | −2 each | −10 |
| Horizontal overflow (per width: 375/768/1440) | −6 | −18 |
| Broken images | −4 each | −12 |
| Small tap targets at 375 px | −1 each | −5 |
| axe violations (per rule): critical −8, serious −5, moderate −2, minor −0.5 | | −35 |
| Page fails to load | score = 0 | |

Aesthetics can't be scored deterministically. A later version adds **pairwise human votes** and a
calibrated vision-model judge, reported separately and never mixed into this score.

## Self-test

`npm run arena:selftest` scores two fixture sites in `arena/selftest/`: a good one and one with planted
flaws. It asserts the scorer ranks them correctly. CI runs this on every push.
