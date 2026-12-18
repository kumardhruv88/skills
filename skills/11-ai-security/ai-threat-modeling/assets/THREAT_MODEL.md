# Threat model: <system name>

| Field | Value |
|---|---|
| Owner | |
| Last reviewed | YYYY-MM-DD |
| Model(s) and hosting | |
| Review trigger | New tool, data source, model or user group |

## 1. What are we building?
One paragraph. Users, purpose, deployment.

### Data flow
```text
[User] --chat--> [App API] --prompt--> [LLM]
                    |                    |
                    +--query--> [Vector DB (tenant docs)]
                    +<--tool calls-- [Tools: search, email]
```
Trust boundaries: <list each, e.g. "public internet -> App API", "retrieved docs -> model context">

### Inventory
| Inputs the model reads | Controlled by | Trusted? |
|---|---|---|
| | | |

| Actions the system can take | Reversible? | Needs approval? |
|---|---|---|
| | | |

| Sensitive data in reach | Classification |
|---|---|
| | |

**Lethal trifecta** (untrusted input + sensitive data + external communication/state change in one context):
yes / no. Where:

## 2. What can go wrong?
| ID | Scenario | Component | OWASP / ATLAS | L (1-3) | I (1-3) | Score |
|---|---|---|---|---|---|---|
| T1 | | | | | | |

## 3. What are we going to do about it?
| ID | Control (strongest first) | Type (remove / architecture / deterministic / detection) | Owner | Status | Test |
|---|---|---|---|---|---|
| T1 | | | | | |

## 4. Did we do a good job?
- Residual risks accepted, and by whom:
- Assumptions:
- Tests that prove the controls (links):
