# Threat catalogue for AI systems

Walk every component in your data flow through the matching rows. IDs: OWASP LLM Top 10 2025 (`LLM`),
OWASP Agentic Top 10 2026 (`ASI`), MITRE ATLAS (`AML.T`). ATLAS IDs change between releases; check
atlas.mitre.org for the current names.

## Inputs (anything the model reads)
| Threat | Example | IDs | Strong controls |
|---|---|---|---|
| Direct prompt injection | User talks the model out of its rules | LLM01, AML.T0051, AML.T0054 | Don't rely on rules for security; least privilege; output checks |
| Indirect prompt injection | Instructions hidden in a web page, PDF, email, ticket, tool result, image alt text, invisible Unicode | LLM01, ASI01, AML.T0051 | Treat retrieved content as data; privilege separation; approval gates for consequential actions |
| Context/memory poisoning | Attacker plants text in long-term memory or a shared knowledge base | ASI06, LLM04 | Provenance on memory writes; per-user memory; review writes |
| RAG poisoning | Malicious doc ranks high for targeted queries | LLM04, LLM08, AML.T0070 | Source allowlists, ingestion review, provenance shown to users |

## Model and supply chain
| Threat | Example | IDs | Strong controls |
|---|---|---|---|
| Malicious model file | Pickle checkpoint runs code on load | LLM03, ASI04, AML.T0010 | safetensors only; scan pickles; pin hashes |
| Backdoored / poisoned model | Trigger phrase flips behaviour | LLM04, AML.T0018, AML.T0020 | Trusted sources; evals with trigger probes |
| Malicious skill/plugin/MCP server | Tool description carries hidden instructions | ASI04, LLM03 | Vet before install; pin tool descriptions; detect drift |
| Hallucinated packages | Model suggests a non-existent package an attacker registered | LLM09, LLM03 | Verify packages exist and are reputable before installing |

## Data
| Threat | Example | IDs | Strong controls |
|---|---|---|---|
| Cross-tenant leakage | Retriever returns another customer's docs | LLM02, LLM08 | ACL filter **before** ranking; deny by default |
| PII/secret disclosure | Model repeats a key from context or training data | LLM02 | Don't put secrets in context; redact; output scanning |
| System prompt leakage | User extracts hidden instructions | LLM07 | Put nothing secret in prompts; enforce rules in code |
| Exfiltration via rendering | Markdown image URL carries data to an attacker server | LLM02, LLM05, AML.T0077 | Image host allowlist; CSP; no auto-loading remote images |

## Outputs (where model text goes)
| Threat | Example | IDs | Strong controls |
|---|---|---|---|
| XSS / HTML injection | Model output rendered as raw HTML | LLM05 | Escape; sanitise; CSP |
| SQL/shell/code injection | Model-built query or command executed | LLM05, ASI05 | Parameterised queries; no shell; sandbox code execution |
| Misinformation acted on | Confident wrong answer used for a decision | LLM09, ASI09 | Citations; confidence signalling; human review for high-stakes |

## Agency (tools, actions, identity)
| Threat | Example | IDs | Strong controls |
|---|---|---|---|
| Excessive agency | Agent has delete/send/pay tools it never needs | LLM06, ASI02 | Remove tools; narrow scopes; read-only by default |
| Tool misuse | Valid tool used for a harmful purpose (send to attacker) | ASI02 | Argument allowlists; approval gates; rate limits |
| Identity/privilege abuse | Agent acts with a service account broader than the user | ASI03 | Act on behalf of the user with their permissions; short-lived scoped tokens |
| Confused deputy / token passthrough | MCP server forwards a user token to another API | ASI03 | Validate token audience; use own credentials downstream |
| Unexpected code execution | Agent writes and runs code from untrusted input | ASI05 | Sandbox (container, no network, no secrets) |
| Inter-agent trust | One agent's output treated as trusted instructions by another | ASI07 | Authenticate agents; treat peer output as data |
| Cascading failures | One bad step propagates through a pipeline | ASI08 | Validation between steps; circuit breakers |
| Over-trust by humans | Users rubber-stamp approval prompts | ASI09 | Clear, specific approval text; limit approval frequency |
| Rogue agent | Agent pursues goals outside its mandate | ASI10 | Monitoring; kill switch; bounded autonomy |

## Availability and cost
| Threat | Example | IDs | Strong controls |
|---|---|---|---|
| Denial of wallet | Huge prompts, loops, retries | LLM10, AML.T0034 | Token caps; budgets; rate limits per key; loop limits |
| Model DoS | Expensive inputs exhaust GPUs | LLM10, AML.T0029 | Input size limits; queueing; timeouts |

## Rating guide
Likelihood: 1 = needs insider or rare conditions; 2 = needs some skill or access; 3 = anyone who can send text.
Impact: 1 = annoyance; 2 = data from one user or limited money; 3 = cross-user data, money, code execution,
external actions. Score = L × I. 6–9 high, 3–4 medium, 1–2 low.
