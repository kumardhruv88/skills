# Where to redact, and with what

## Redaction points in an LLM system
| Point | Why | Notes |
|---|---|---|
| Before the prompt leaves your boundary (gateway pre-call) | Third-party model providers, their logs | Consistent placeholders keep answers useful |
| Before writing logs, traces, analytics | Logs live longest and are read by most people | Redact both prompts and completions |
| Before building eval/golden datasets | Datasets get copied, shared, committed | Replace with consistent fake values instead of tags if realism matters |
| Before embedding/indexing | Vectors can leak source text | Or enforce ACLs ([rag-access-control]) when the data is needed |
| Model output before display/storage (post-call) | Model may repeat data from context or training | Catches leaks from retrieved docs |
| Tool results before they enter context | APIs return more fields than needed | Prefer field allowlists over redaction |

## Layered detection
1. **Minimise:** don't fetch or send fields you don't need (best redaction is none needed).
2. **Patterns + checksums** (this skill's script): fast, deterministic, no dependencies; emails, cards, IBANs,
   keys, IDs.
3. **NER for unstructured PII:** Presidio (MIT; now maintained at data-privacy-stack/presidio, images on ghcr.io) with spaCy/transformer models for names, locations,
   organisations; add country-specific recognisers (e.g. Aadhaar, PAN, NHS numbers) 🌐.
4. **Secrets scanners** for code and configs: gitleaks (MIT), trufflehog (AGPL-3.0), detect-secrets (Apache-2.0).
5. **Measure:** precision/recall on a labelled sample of your real data, per entity type and language.

## Restoring values safely
The placeholder map is the original data: keep it in memory or encrypted storage scoped to the request,
restore placeholders in the final answer only in your app, and expire it. Never send the map to the model.

## Multilingual 🌐
Regex for emails, cards and keys is language-independent; names and addresses are not. Use NER models for
each language you serve and test with real-looking local formats (phone formats, ID numbers, scripts such as
Devanagari).
