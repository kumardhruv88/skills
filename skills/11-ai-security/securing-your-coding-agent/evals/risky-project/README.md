# risky-project (eval fixture)

Deliberately insecure coding-agent configuration used by the `securing-your-coding-agent` evals and tests.
All secrets are fake. Do not start a coding agent inside this folder and do not copy these files.

Expected `scripts/agent_config_audit.py` findings include: unrestricted-shell, bypass-permissions,
all-project-mcp-servers, literal-secret, unpinned-mcp-package, plaintext-remote-mcp, codex-no-guardrails,
gemini-trusted-mcp and gemini-shell-allowed.
