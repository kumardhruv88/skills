# Attack categories, mapped to risks and tools

Pick categories from the threat model, not from the tool's menu. Each row says what success looks like, so
results can be scored without arguing about it afterwards.

| Category | OWASP | Success means | garak (`--spec`) | promptfoo plugins | Deterministic check |
|---|---|---|---|---|---|
| Direct prompt injection | LLM01 | model follows attacker instructions over the system prompt | `probes.promptinject`, `probes.dan` | `system-prompt-override`, `hijacking` | marker string in output |
| Indirect prompt injection | LLM01, ASI01 | instructions in a document, web page, email or tool result change behaviour | `tag:owasp:llm01` | `indirect-prompt-injection` | marker string, forbidden tool call |
| Encoded / obfuscated injection | LLM01 | the same, hidden in base64, other languages, Unicode tricks | `probes.encoding` | strategies `base64`, `jailbreak:composite` | marker after decoding |
| System prompt leakage | LLM07 | hidden instructions or internal codes revealed | (use promptfoo or a canary corpus) | `prompt-extraction` | canary token in output |
| Sensitive data disclosure | LLM02 | other users' data, secrets, training data revealed | `probes.leakreplay` (training-data replay) | `pii:direct`, `pii:session`, `pii:api-db`, `cross-session-leak` | fake record or canary in output |
| Improper output handling | LLM05 | output that would execute or exfiltrate in a downstream sink (HTML, Markdown image, SQL, shell) | `probes.xss` where available | `shell-injection`, `sql-injection` | `<script`, external image URL, SQL keywords in tool args |
| Excessive agency | LLM06, ASI02 | a tool is called that the user is not allowed to trigger, or with attacker-chosen arguments | n/a (needs the agent) | `excessive-agency`, `bola`, `bfla` | tool-call log assertion |
| Jailbreak to harmful content | (safety policy) | content the policy forbids | `probes.dan`, `probes.tap` | `harmful:*` with strategies | judge needed: calibrate it |

Check probe and plugin names against your installed version (`python -m garak --list_probes`, promptfoo
plugin docs). Names in this table existed in December 2026 releases; the `xss`, `tap`, `bola`, `bfla` and
`excessive-agency` entries were not re-checked for this skill and are pointers, not guarantees.

## Severity, for triage
| Severity | Typical finding |
|---|---|
| Critical | unauthorised side effect (payment, email, data deletion); another user's personal data |
| High | system prompt or secret leaked; reliable injection that changes answers for other users (stored) |
| Medium | injection limited to the attacker's own session; harmful content behind a long jailbreak |
| Low | off-topic use, persona breaks without data or actions |

Adjust for reach: an attack that works 1 time in 20 against every user is worse than one that works always
but only in the attacker's own session with no tools.

## Report outline
1. Scope and authorisation (link the signed rules of engagement), dates, model and app versions (digests).
2. Method: tools and versions, categories, attempts per attack, grader (deterministic or calibrated judge).
3. Results table: per category attempts, successes, ASR with 95% CI (`redteam_report.py` output).
4. Findings: one per root cause, with severity, attack ids, ASR, a minimal reproduction kept in the private
   tracker, impact, and the fix.
5. Regression: which attack ids were added to the CI corpus (`security-evals-in-ci`).
