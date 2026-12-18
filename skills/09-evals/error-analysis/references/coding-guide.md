# Coding guide: notes, taxonomy, agreement, sampling

## Open coding: writing the note
- One note per failing trace, on the **first** thing that went wrong. Later errors usually follow from it.
- Specific and checkable: what happened vs what should have happened.
  - Good: "Quoted a 60-day window; electronics policy is 30 days."
  - Good: "User asked for a human twice; no `create_handoff` call."
  - Bad: "Bad answer.", "Hallucination.", "Not helpful."
- Record `pass`/`fail` for every trace you read, including passes: the denominator matters.
- Do not invent categories yet. If you catch yourself writing a category name, write the observation instead.

## Axial coding: from notes to a taxonomy
1. Read all notes; group the ones with the same cause and the same fix.
2. Name each group with a short, specific id (`wrong-refund-window`, `missed-handoff`). Avoid `accuracy`,
   `quality`, `other` (keep `other` under ~10% of failures; if larger, split it).
3. Write a definition, an inclusion rule, an exclusion rule and one example trace id per mode.
4. Re-label every note with the mode id. Notes that fit nothing stay unlabeled and are reviewed next round.
5. Assign severity: `critical` (harm, legal, money, safety, missed escalation), `high` (wrong answer a user
   acts on), `medium` (recoverable, extra turns), `low` (style).
6. Count. Priority = rate × mean severity (1–4). Fix the top modes first.

## Cohen's kappa
For two annotators labelling the same n items:

- observed agreement `po` = share of items where they agree,
- expected agreement `pe` = sum over categories of (share of A's labels in the category × share of B's),
- `kappa = (po - pe) / (1 - pe)`.

Worked example (the classic 2 × 2): both "fail" 20, A fail / B pass 5, A pass / B fail 10, both "pass" 15
(n = 50). `po = 35/50 = 0.70`; A says fail 25/50, B says fail 30/50, so `pe = 0.5 × 0.6 + 0.5 × 0.4 = 0.50`;
`kappa = (0.70 - 0.50) / 0.50 = 0.40`.

The script reports kappa on pass/fail and, per failure mode, on "this trace has mode m" (present/absent).
Rough reading (Landis & Koch 1977): 0.41–0.60 moderate, 0.61–0.80 substantial, above 0.80 almost perfect.
Kappa is unstable for rare modes: with 20 double-labelled traces and one positive, one disagreement swings
it widely. Read the disagreements, not just the number. Kappa is undefined (reported as n/a) when both
annotators put every item in one category.

## Wilson interval for a mode rate
For k traces with the mode out of n reviewed, the 95% Wilson score interval is
`(p + z²/2n ± z·sqrt(p(1-p)/n + z²/4n²)) / (1 + z²/n)` with `z = 1.96`, `p = k/n`. It behaves well for small
counts where the normal approximation gives negative lower bounds (e.g. 2/60 → 0.01–0.11).

## Sampling
- **Random**: unbiased frequencies; required for any rate you report.
- **Stratified** (`sample --by route`): every route/language/segment appears; proportional allocation with a
  floor (`--min-per-stratum`) for rare strata. Weights = population share / sample share; multiply per-stratum
  rates by population shares to estimate overall rates.
- **Edge cases**: thumbs-down, escalations, errors, long conversations, new features. Review them in a
  separate batch and do not mix them into frequency estimates.
- **Fresh batches**: `--exclude` the already-reviewed ids and change `--seed` for each new round.

## Saturation
Plot new failure modes per batch (the report's curve). When two consecutive batches (default 10 traces each)
add nothing new, the taxonomy has saturated for this version of the system. Any significant change (model,
prompt, retrieval, tools, user base) resets it.

## References
- Cohen, J. (1960), *A Coefficient of Agreement for Nominal Scales*, Educational and Psychological
  Measurement 20(1):37–46.
- Landis, J. R. & Koch, G. G. (1977), *The Measurement of Observer Agreement for Categorical Data*,
  Biometrics 33(1):159–174.
- Wilson, E. B. (1927), *Probable Inference, the Law of Succession, and Statistical Inference*, JASA 22(158).
- Strauss, A. & Corbin, J. (1990), *Basics of Qualitative Research*, Sage.
- Hamel Husain & Shreya Shankar, *AI Evals: Everything You Need to Know*, https://hamel.dev/blog/posts/evals-faq/
