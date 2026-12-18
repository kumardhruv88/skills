# Guardrail pipeline design

## Where rails sit
```text
user/content ──► [input rails] ──► [retrieval rails] ──► model ──► [output rails] ──► [action rails] ──► user/tools
                  size limits        ACL filter            │        PII/secret scan     tool policy
                  invisible-text     doc sanitising        │        URL/image allowlist approval gates
                  injection clf      provenance            │        schema validation
                  topic/abuse clf                          │        groundedness check
```

| Rail | Type | Free options | Typical latency |
|---|---|---|---|
| Size/rate limits | Deterministic | Gateway (LiteLLM), app code | ~0 ms |
| Invisible text / HTML stripping | Deterministic | `indirect-injection-defense` sanitiser | ~1 ms |
| PII/secret redaction | Deterministic + NER | `pii-and-secret-redaction`, Presidio | 1-30 ms |
| Prompt-injection classifier | Small model | Llama Prompt Guard 2, ProtectAI deberta-v3 injection model | 10-50 ms CPU |
| Content safety classifier | LLM | Llama Guard 3/4, ShieldGemma, IBM Granite Guardian | 100-800 ms |
| Self-check / policy rail | LLM | NeMo Guardrails self-check flows | 200-1500 ms |
| Output schema | Deterministic | JSON schema / Pydantic | ~1 ms |
| URL/image allowlist | Deterministic | `output-handling-hardening` | ~0 ms |
| Tool/action policy | Deterministic | `human-approval-gates` | ~0 ms |

Check licences of model weights (Llama community licence, Gemma terms) before commercial use; all are free to use.

## Rules of thumb
- **Cheap deterministic rails first,** classifiers next, LLM rails last and only where needed.
- **Decide fail-open vs fail-closed per rail:** safety/injection rails on high-risk flows fail closed; tone
  rails can fail open with logging.
- **Run rails in parallel** with the main call where possible (input classifier while retrieval runs); cancel the
  generation if a rail blocks.
- **Stream carefully:** output rails on streamed text need chunked checking or buffering of risky segments.
- **Measure** detection, false positives and latency on *your* traffic, per category and language, before
  turning on blocking (`rail_eval.py`); start in log-only mode.
- Guardrails reduce risk; they don't replace least privilege and approval gates for agents.
