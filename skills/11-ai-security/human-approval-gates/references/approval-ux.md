# Approval UX that people don't rubber-stamp

| Do | Don't |
|---|---|
| Show the **exact** arguments (recipient, amount, full body, diff, command) | Show the model's summary ("send a follow-up") |
| Say *why* approval is needed (high-risk tool, untrusted content read, new recipient) | Ask "Continue?" with no context |
| One action per approval; group only identical low-risk actions | "Approve all for this session" for high-risk tools |
| Default to **deny** on timeout, closed window or error | Proceed when nobody answers |
| Highlight what is unusual (new domain, amount over typical, external recipient) | Use the same dialog for reading and deleting |
| Rate-limit approval requests; too many is itself an alert | Train users to click yes 50 times a day |
| Log approver, time, exact arguments, decision | Keep no record |

## Risk tiers (starting point)
| Tier | Examples | Default |
|---|---|---|
| Read, own data | search docs, read the user's own files | allow |
| Write, reversible, internal | create draft, add label, write to scratch dir | allow, log |
| External or hard to reverse | send email/message, post publicly, push code, create calendar invite with guests | ask |
| Money, credentials, deletion, permissions | payments, refunds, key rotation, deleting data, changing access | ask with second factor, or deny |
| Never via agent | disable security controls, mass deletion, production DB writes | deny |

## Taint rule
Once the run has read content an attacker could influence, pre-approvals stop applying to high-risk tools.
This is what makes approval a real control against indirect prompt injection rather than a formality.

## Out-of-band approval for voice/chat agents
For phone or chat agents, confirm consequential actions through a separate channel the attacker doesn't
control (an app notification, a signed link), not by asking "are you sure?" in the same conversation.
