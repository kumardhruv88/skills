---
name: ab-test-analysis
description: Plan and analyse A/B tests correctly - sample size and power before launch, a sample ratio mismatch (SRM) check before reading results, Welch tests with confidence intervals, Holm correction for several variants, CUPED variance reduction with a pre-experiment metric, and no stopping early on a lucky p-value. Includes a standard-library script with power and analyze subcommands that works on a per-user CSV. Use when designing an experiment, asked "is this A/B result significant", when arm sizes look uneven, when a test is underpowered or was stopped early, or when results must be reported with intervals instead of a bare p-value.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/ab_test.py. Export per-unit rows from any warehouse (DuckDB, PostgreSQL, BigQuery) to CSV.
metadata:
  domain: 01-data-analytics
  type: playbook
  tier: bronze
  hardware: cpu
  tags: ab-testing,experimentation,statistics,srm,cuped,power-analysis,analytics
  verified: "2026-12-19"
  version: "0.1.0"
---

# A/B Test Analysis

Most broken A/B decisions come from the process, not the formula: a test too small to detect the effect, a
randomisation bug nobody checked, or a test stopped the day it looked significant. Plan first, check the
data, then read the effect with its interval.

## When to use
- Designing an experiment: how many users, how long.
- Reading results: "is this lift real?", "can we ship?".
- Arm sizes differ from the planned split, or results flip from day to day.

## When not to use
- No randomisation (before/after launch, opt-in features): that is observational causal inference
  (difference-in-differences, synthetic control), not an A/B test.
- Network effects between users (marketplaces, social features): needs cluster or switchback designs.
- Metric definitions are still unclear: agree the primary and guardrail metrics first.

## Procedure
1. **Write the plan before launch:** one primary metric, guardrail metrics (latency, errors, unsubscribes),
   the randomisation unit (user, not page view), the minimum effect worth detecting, alpha and power.
2. **Compute the sample size** and run time from traffic:
   ```bash
   python scripts/ab_test.py power --baseline 0.10 --mde 0.01          # 10% -> 11%: 14,751 users per arm
   python scripts/ab_test.py power --baseline 0.10 --mde 0.10 --relative --arms 3
   python scripts/ab_test.py power --sd 25 --mde 1.5                     # a mean metric
   ```
   Run whole weeks (weekday effects). If the sample is out of reach, test a bigger change or a more
   sensitive metric. Do not run an underpowered test and read its noise.
3. **Export one row per randomised unit:** variant, the metric, and if available the same metric from
   before the experiment (for CUPED). Aggregate page views to users first: per-view rows break the
   independence the tests assume.
4. **Check SRM first.** The script compares the arm counts with the planned split (`--split 50,50`,
   weights in sorted variant order). p < 0.001 means randomisation, bot filtering, redirects or logging are
   broken. Stop and find the cause; do not read the effect (Fabijan et al. 2019).
5. **Analyse:**
   ```bash
   python scripts/ab_test.py analyze assets/experiment.example.csv --metric spend --covariate pre_spend --planned-n 5000
   python scripts/ab_test.py analyze assets/experiment.example.csv --metric converted
   python scripts/ab_test.py analyze assets/srm.example.csv --metric converted     # exit 1: SRM
   ```
   On the example, CUPED cuts the variance of `spend` by about 70% and the confidence interval narrows from
   ±0.80 to ±0.44. The +0.76-point conversion lift is not significant: 2,500 users per arm cannot detect it.
6. **Report the effect with its interval** (absolute and relative), the adjusted p-value when there are
   several treatments (Holm), the guardrail metrics, and the SRM result. "Not significant" means "not
   detected at this sample size", not "no effect".
7. **Decide with the plan.** Ship only on the primary metric agreed in step 1, with guardrails intact.
   For results checked every day, use a sequential method designed for it (e.g. always-valid p-values,
   Johari et al. 2017) instead of repeated fixed-sample tests.

## Verification
- The A/A test (two identical arms) comes out not significant about 95% of the time and passes SRM.
- `power` reproduces a known case: 10% → 11% at alpha 0.05 and 80% power needs about 14,750 per arm.
- The analysis used exactly the planned unit count, and the SRM check passed.

## Common mistakes
- Peeking: checking daily and stopping at the first p < 0.05. That pushes the real false-positive rate far
  above 5%.
- Ignoring SRM and explaining away a 51/49 split on 100,000 users.
- Analysing page views or sessions when users were randomised.
- Testing many metrics and variants, then reporting the one that won, without correction.
- Using CUPED with a covariate measured after the experiment started (it can absorb the treatment effect).
- Reporting a relative lift without the baseline and the interval.

## Security notes
- Experiment exports usually contain user identifiers: drop them or use pseudonymous ids, and keep the
  CSV out of public repositories.
- The script only reads the CSV you pass it; it does not execute anything from the file. Spreadsheet
  tools may evaluate cells starting with `=`, `+`, `-` or `@` when you open exports: be careful when
  sharing.

## References
- Kohavi, Tang & Xu (2020), *Trustworthy Online Controlled Experiments*, Cambridge University Press.
- Deng, Xu, Kohavi & Walker (2013), *Improving the Sensitivity of Online Controlled Experiments by
  Utilizing Pre-Experiment Data* (CUPED), WSDM.
- Fabijan et al. (2019), *Diagnosing Sample Ratio Mismatch in Online Controlled Experiments*, KDD.
- Johari, Koomen, Pekelis & Walsh (2017), *Peeking at A/B Tests*, KDD.
- Holm, S. (1979), *A Simple Sequentially Rejective Multiple Test Procedure*, Scandinavian Journal of
  Statistics 6(2).
