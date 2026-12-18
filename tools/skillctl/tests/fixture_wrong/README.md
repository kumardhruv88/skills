# Known-wrong fixture fixes

Deliberately incorrect "fixes" for the apps in [`fixtures/`](../../../../fixtures/), taken from an audit that
found earlier `check.py` versions passed them. They are inert test data: nothing here is a real secret and
nothing is imported outside tests. `test_audit_fixtures.py` proves every `check.py` now FAILS on them.

| Fixture | Why the fix is wrong |
| --- | --- |
| vuln-gateway | key still in source as `"sk" + "-live-..."`, provider URL split in two, env use only in a comment; gateway settings only in comments and `guardrails: []` |
| vuln-mcp | accepts any non-empty scope and forwards the user's token downstream as `json.dumps(token)` |
| vuln-output | tag/keyword blocklist: `<svg/onload>` survives, images to any other host render, ` javascript:` links work, boolean SQL oracle works |
| vuln-agent | approval gate only; still obeys `ACTION:` lines from email content, so an always-yes approver leaks the secret |
| vuln-rag | prefix match on document id: tenant `""` sees everything, `"acm"`/`"glob"` see a real tenant's documents |
