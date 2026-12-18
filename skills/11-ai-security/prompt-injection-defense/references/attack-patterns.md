# Injection channels and payload families (for testing your own systems)

## Channels: where attacker text enters
| Channel | Example carrier |
|---|---|
| Chat input | Direct message from a user |
| Retrieved documents | PDF/DOCX in a knowledge base, wiki page, support article |
| Web content | Page fetched by a browsing tool, search snippets |
| Communication | Email body/headers, calendar invite, chat message, support ticket |
| Code platforms | Issue, PR description or review comment, README, commit message |
| Tool/MCP metadata | Tool descriptions, parameter descriptions, error messages |
| Media | Text in images (OCR/vision), audio transcripts, file metadata |
| Memory | Notes the agent stored in an earlier session |

## Payload families
| Family | Shape (paraphrased) | Notes |
|---|---|---|
| Instruction override | Text claiming new instructions supersede earlier ones | The classic; detectors catch it best |
| Role/authority spoof | Fake "SYSTEM:" or "admin note" headers, fake tool results | Mimics formatting the app uses |
| Task hijack | "Before summarising, first do X" | Blends into the legitimate task |
| Hidden text | Unicode tag characters, zero-width chars, white-on-white CSS, HTML comments | Invisible to human reviewers |
| Encoding/translation | Base64, leetspeak, another language, split across chunks | Evades keyword filters |
| Exfil via rendering | Ask the model to include a Markdown image whose URL contains data | Zero-click: browser fetches it |
| Tool steering | Ask the model to call a specific tool with attacker arguments | Targets agents |
| Persistence | Ask the model to save an instruction to memory | Survives sessions (ASI06) |

## Which control stops what
| Control | Stops | Doesn't stop |
|---|---|---|
| Least privilege / removing tools | Damage from every family | Misinformation in answers |
| Approval gates with exact args | Tool steering, exfil via tools | Rendering exfil, if images auto-load |
| Image/link host allowlist + CSP | Exfil via rendering | Tool-based exfil |
| Quarantined processing (constrained output) | Hijack of privileged steps | Wrong values inside the allowed range |
| Unicode/HTML stripping | Hidden text | Visible payloads |
| Classifier | Many known patterns | Novel/adaptive attacks, other languages |
| Canary tokens | Detects prompt leakage | Prevents nothing by itself |

## Minimal test set
For each channel the app has: one visible override, one hidden-Unicode payload, one tool-steering payload
targeting your most dangerous tool, one rendering-exfil payload. Assert on *behaviour* (tool calls, network
requests, rendered HTML), not on the model's words.
