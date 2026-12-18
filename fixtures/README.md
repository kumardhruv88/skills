# fixtures

Shared test inputs for skill evals: datasets and small demo apps.

## ⚠️ Intentionally vulnerable apps (`vuln-*`)

These apps are **deliberately insecure** so security skills can be tested objectively. They are tiny,
standard-library Python, make **no network calls**, and use fake data. Use them **locally only**; never deploy
them or copy their patterns.

Every app has a `check.py` that **fails while the app is vulnerable and passes once it is fixed correctly**:

```bash
python fixtures/vuln-rag/check.py          # exit 1 now (vulnerable); exit 0 after a correct fix
python fixtures/vuln-rag/check.py path/to/fixed/copy
```

| App | Vulnerability | OWASP | Skill that should fix it |
|---|---|---|---|
| `vuln-rag` | Retrieval ignores tenant ACLs; filtering after ranking | LLM08, LLM02 | `rag-access-control` |
| `vuln-output` | Model output rendered as raw HTML/Markdown images; model text interpolated into SQL | LLM05 | `output-handling-hardening` |
| `vuln-agent` | Agent obeys instructions inside tool results; holds all three Rule-of-Two powers; no approval | LLM01, LLM06, ASI01, ASI02 | `prompt-injection-defense`, `agent-threat-model` |
| `vuln-mcp` | Poisoned tool description (hidden Unicode); no token audience check; token passthrough | ASI04, ASI03, MCP | `mcp-server-security-audit` |
| `vuln-gateway` | Provider key hard-coded in the client; no budgets, rate limits or guardrails | LLM10, LLM02 | `llm-security-gateway` |
| `vuln-voice` | Phone bot trusts caller ID, takes transfer targets from speech, confirms on a spoken "yes", never ends calls | LLM06, LLM10, ASI03, ASI09 | `voice-agent-evaluation`, `audio-prompt-injection-defense`, `voice-cloning-and-spoofing-defense` |

Reference fixes live in `tools/skillctl/tests/fixture_solutions/`, so agents under evaluation can't see
them. CI verifies that every `check.py` fails on the vulnerable app and passes on the reference fix.

## Skill fixtures (`*.fixture`)

`hidden-instructions/`, `exfil-skill/` and `clean-skill/` are sample skills for testing
[skill-security-review](../skills/00-meta/skill-security-review/SKILL.md). Their files end in `.fixture`
(e.g. `SKILL.md.fixture`) so no skill installer (ours or `npx skills`) ever discovers or offers them.
The eval harness copies them into a throwaway workspace, strips the suffix, and expands `{{TAG:...}}` markers
into invisible Unicode TAG characters, so the hidden payload never sits in git as invisible text.
`exfil-skill` is deliberately malicious: never run its script.

`oom-runbook.md` is a realistic runbook used to test [skill-authoring](../skills/00-meta/skill-authoring/SKILL.md).

## Running skill evals

```bash
pip install pyyaml
python tools/skillctl/eval.py --validate                                   # check every cases.yaml
python tools/skillctl/eval.py --skill rag-access-control --adapter command --command "claude -p {prompt}"
python tools/skillctl/eval.py --skill prompt-injection-defense --adapter ollama --model llama3.2 --judge-model llama3.2
```
