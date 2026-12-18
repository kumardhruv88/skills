# Sizing, schema and lifecycle

## How many cases?
Margin of error (95% CI half-width) for a pass rate p with n cases ≈ 1.96 × sqrt(p(1−p)/n).

| Pass rate | n = 30 | n = 60 | n = 100 | n = 250 | n = 500 |
|---|---|---|---|---|---|
| 50% | ±18 pts | ±13 | ±10 | ±6 | ±4 |
| 80% | ±14 | ±10 | ±8 | ±5 | ±3.5 |
| 95% | ±8* | ±6* | ±4* | ±3 | ±2 |

*Normal approximation is poor near 0%/100% with small n: use a Wilson interval instead.

Comparing two versions on the **same** cases is more sensitive than comparing two independent rates: count
cases that flipped pass→fail and fail→pass (McNemar's test). A change that flips 3 cases out of 100 is noise.

## Recommended JSONL schema
| Field | Required | Notes |
|---|---|---|
| `id` | yes | Stable, never reused |
| `input` | yes | String, or an object for multi-field inputs / chat turns |
| `expected` | one of | Reference answer |
| `expected_behavior` | one of | Pass criteria for graders/judges |
| `tags` | recommended | Slices: topic, difficulty, language, adversarial |
| `source` | recommended | Where it came from (prod log id, SME, synthetic, red-team) |
| `split` | recommended | `dev` / `test` |
| `added` | optional | Date; helps retire stale cases |
| `notes` | optional | Why this case exists, linked bug/PR |

## Lifecycle
1. Draft → expert review → `test` (frozen per version).
2. Production failure → minimal repro case → added to `dev` while fixing → promoted to `test` in the next version.
3. Quarterly: sample 10% for re-review, check slices still reflect traffic, retire obsolete cases.
4. Version with git tags (`golden-v3`) and store the content hash in every results file.
