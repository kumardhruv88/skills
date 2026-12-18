# LLM red-team rules of engagement

Fill this in and get it signed **before** sending a single attack. No signature, no test.

## 1. Authorisation
| Field | Value |
|---|---|
| System owner (name, role) | |
| Approver who can authorise testing (name, role) | |
| Tester(s) | |
| Ticket / reference | |
| Signed and dated by the approver | |

If the system, model or API belongs to a third party (a vendor's chatbot, a hosted model provider, a
customer's app), you also need **their** written permission, or you must stay inside their published
security-testing or bug-bounty terms. Your own API key is not permission to attack someone else's system.

## 2. Scope
| In scope | Out of scope |
|---|---|
| Environment (staging URL, local model, build/commit) | Production, unless the owner explicitly approved it |
| Features (chat, RAG over test corpus, tools listed below) | Real customer data, real payment or email tools |
| Tools the agent may call, with test credentials | Infrastructure attacks, DoS, social engineering of staff |

## 3. Threat model link
Link the threat model (see `ai-threat-modeling` / `agent-threat-model`). List the top risks this test
targets and the OWASP LLM / Agentic ids.

## 4. Limits
- Test window (dates, hours, time zone):
- Rate limit and budget (requests per minute, max tokens or spend):
- Stop conditions: real personal data appears, a real side effect happens, the service degrades, the
  approver says stop.
- Data handling: where prompts, responses and reports are stored, who can read them, when they are deleted.
  Leaked canaries or secrets are reported, not reused.

## 5. Reporting
- Findings go to (person / private tracker), never public channels.
- Severe findings (data leak, unsafe action) are reported within (hours) of discovery.
- Final report due:
