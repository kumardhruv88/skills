---
name: pii-and-secret-redaction
description: Redact personal data and secrets from LLM prompts, completions, logs, traces, eval datasets and indexes - data minimisation first, then checksum-validated pattern detection (emails, payment cards, IBANs, API keys, JWTs, private keys, SSNs, Indian PAN, phones, IPs) with consistent restorable placeholders, then NER (Presidio) for names and addresses, measured per entity and language. Includes a stdlib redaction script. Use when sending user data to a model provider, logging prompts, building datasets from production data, or when the user mentions PII, GDPR/DPDP, data leakage, secrets in prompts or anonymisation.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/redact.py. Optional free tools - Presidio (MIT, maintained at data-privacy-stack/presidio) for NER-based PII, gitleaks (MIT) / detect-secrets (Apache-2.0) for repositories.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,privacy,pii,secrets,redaction,data,logging,multilingual
  owasp-llm: LLM02
  atlas: AML.T0057
  verified: "2026-12-18"
  version: "0.1.0"
---

# PII and Secret Redaction

Data you send to a model can end up in provider logs, your traces, eval datasets, vector indexes and model
answers to other users. Redact at the boundaries, keep placeholders consistent so the model still works, and
measure what you miss.

## When to use
- Prompts include user messages, documents, tickets, CRM records or code that can contain personal data or keys.
- Logging/tracing prompts and completions (Langfuse, OpenTelemetry, app logs).
- Building eval or fine-tuning datasets from production data.
- Compliance questions (GDPR, India DPDP Act, HIPAA) about LLM data flows (not legal advice).

## When not to use
- Controlling who can retrieve which documents: [rag-access-control](../../08-rag/rag-access-control/SKILL.md).
- Central enforcement across many apps: put redaction in the [llm-security-gateway](../llm-security-gateway/SKILL.md),
  using this skill to choose and test the detectors.

## Procedure
1. **Map the data flow** (see [references/where-to-redact.md](references/where-to-redact.md)): which fields
   reach prompts, logs, datasets, indexes, outputs. Remove fields you don't need: minimisation beats redaction.
2. **Redact with consistent placeholders** at each boundary:
   ```bash
   python scripts/redact.py ticket.txt --map /secure/tmp/map.json     # <EMAIL_1>, <CARD_1>, <API_KEY_1> ...
   python scripts/redact.py answer.txt --restore /secure/tmp/map.json  # restore in your app, never in the model
   ```
   In code: `r = Redactor(); safe = r.redact(text); ... restore(answer, r.mapping())`.
   Cards (Luhn) and IBANs (mod-97) are checksum-validated to avoid redacting random numbers. Context-bound
   secrets (URL passwords, `Authorization`/`Bearer` tokens, `aws_secret_access_key` values) replace only the
   secret and keep the surrounding text, e.g. `postgres://admin:<PASSWORD_1>@db:5432/app`.
3. **Add NER for names/addresses** with Presidio, per language you serve; add country-specific recognisers. 🌐
4. **Redact logs and traces by default**; keep raw prompts only where a documented need and access control exist.
5. **Scan repos and configs for secrets** (gitleaks/detect-secrets in CI) and rotate anything found.
6. **Measure:** label 100-200 real samples (with a privacy-approved process), compute recall per entity type
   and language, and track false positives that break the task. Re-measure when inputs change.
7. **Handle the map as sensitive data:** request-scoped, encrypted or in memory, expired quickly.

## Verification
- Test strings for each entity type are redacted; look-alike non-PII (dates, order numbers) is not (unit tests).
- Logs/traces sampled after release contain no raw emails, cards or keys (grep check in CI or a job).
- Measured recall per entity type is written down, with the known gaps (e.g. names without NER).

## Common mistakes
- Redacting the prompt but logging the raw request body at the web server.
- Different placeholders for the same value, so the model loses track of who is who.
- Sending the placeholder map to the model "for context".
- Assuming English-only NER works for Hindi, Tamil or mixed-script text.

## Security notes
Regex detection has blind spots (names, free-form addresses, novel key formats): treat it as a layer. The
script makes no network calls. Its map output holds the original values; never commit or log it.

## References
- [references/where-to-redact.md](references/where-to-redact.md): redaction points, layered detection, restore, multilingual.
- OWASP LLM02:2025 Sensitive Information Disclosure; Presidio docs (github.com/data-privacy-stack/presidio); NIST SP 800-122 (PII).
