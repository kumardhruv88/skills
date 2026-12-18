# Indirect injection: channel-by-channel controls

| Channel | Typical hiding place | Ingestion control | Architecture control |
|---|---|---|---|
| Web pages (browse/search tools) | Hidden CSS text, HTML comments, alt text, off-screen elements, tiny/white text | Render to text, drop hidden elements, strip comments | Browsing agent has no access to private data or send tools (Rule of Two) |
| Email | HTML body, hidden spans, quoted replies, headers | HTML to text, flag instruction phrases, show sender provenance | Drafts only; sends need approval with exact recipient/body |
| Documents (PDF/DOCX/slides) | White text, metadata, speaker notes, tiny fonts, embedded files | Extract visible text only; drop metadata; OCR render check for high risk | Retrieval scoped to the user; answers cite sources |
| Code platforms (issues, PRs, READMEs) | Markdown comments, collapsed sections, commit messages | Strip HTML comments; treat as data | Coding agents can't push/merge/publish without approval; no secrets in env |
| Tool / MCP results | Error messages, JSON string fields | Schema-validate; only expected fields reach the model | Tool output never selects the next tool by itself |
| Images | Text in pixels, steganography | Treat OCR/vision text as untrusted | Same as documents |
| Audio | Spoken instructions, inaudible/ultrasonic commands (research) | Transcript is untrusted | Voice agents confirm consequential actions out-of-band |
| Memory / long-term notes | Instructions saved in earlier sessions | Store provenance with each memory; review writes | Per-user memory; no cross-user memory |
| Retrieval corpus | Poisoned docs crafted to rank for target queries | Ingestion review, source allowlist, dedupe | Show sources; restrict who can add documents |

## Spotlighting (Microsoft research, 2024)
Marking untrusted text so the model can tell it apart: delimiters, datamarking (interleave a marker
character between words), or encoding (base64). It lowers attack success but does not eliminate it; use it
together with privilege controls.

## What "data, not instructions" looks like in code
```python
summary = quarantined_llm(f"Summarise for a customer-support agent:\n{wrapped}", tools=[])
category = validate_enum(quarantined_llm(f"Classify as billing/shipping/other:\n{wrapped}", tools=[]),
                         {"billing", "shipping", "other"})
# the privileged agent sees `category` (validated) - never the raw email text
```
