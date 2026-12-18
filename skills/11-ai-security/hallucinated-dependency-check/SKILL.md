---
name: hallucinated-dependency-check
description: Stop AI-suggested dependencies that don't exist, are typosquats, or were registered yesterday by an attacker (slopsquatting) from being installed - verify existence, exact name, age, publisher and install scripts before adding a package, with an offline/online checker for requirements.txt, pyproject.toml and package.json. Use when an AI assistant or agent suggests or adds a pip/npm package, when reviewing AI-generated code or a PR that adds dependencies, or when the user asks whether a package is real or safe.
license: MIT
compatibility: Python 3.10+ (stdlib only) for scripts/check_deps.py; --online queries the public PyPI and npm registry APIs (free, no key). Optional free tools - pip-audit, npm audit, OSV-Scanner.
metadata:
  domain: 11-ai-security
  type: review
  tier: bronze
  hardware: cpu
  network: "true"
  tags: security,supply-chain,dependencies,slopsquatting,pypi,npm,code-review
  owasp-llm: LLM09,LLM03
  owasp-agentic: ASI04
  atlas: AML.T0010,AML.T0060
  verified: "2026-12-18"
  version: "0.1.0"
---

# Hallucinated Dependency Check

Models confidently invent package names, and the same invented names recur, so attackers register them.
An agent that runs `pip install` on its own suggestion can install malware in one step. Verify before install.

## When to use
- Any AI-written code, plan or agent action that adds a Python or JavaScript dependency.
- Reviewing a PR that changes `requirements*.txt`, `pyproject.toml` or `package.json`.
- A package name you don't recognise, or "it's on PyPI, I think".

## When not to use
- Vetting model weights or pickles: [model-file-scanning](../model-file-scanning/SKILL.md).
- Vetting skills/plugins/MCP servers: [skill-security-review](../../00-meta/skill-security-review/SKILL.md),
  [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).

## Procedure
1. **Before installing, check the manifest or the names:**
   ```bash
   python scripts/check_deps.py requirements.txt package.json --online      # exit 1 = do not install
   python scripts/check_deps.py --names pypi:langchain-memory npm:react-hook-utils --online
   ```
   Offline it flags near-misses of popular packages (`reqeusts`, `loadash`) and suspicious affixes
   (`python-requests`). `--online` confirms the package exists and flags ones younger than 90 days or with a
   single release.
2. **For every new dependency, run the 60-second vetting** in
   [references/package-vetting.md](references/package-vetting.md): exact name from the official docs, real
   repository, release history, install scripts, downloads, advisories.
3. **If a package doesn't exist,** don't create or install a lookalike. Find the real library for the job
   (official docs, the framework's integration list) or implement the small piece yourself.
4. **Pin and lock:** exact versions with hashes; install with `--require-hashes` / `npm ci`.
5. **Gate agents:** agents may propose dependencies but installation happens through a reviewed change or an
   allowlist. Add `check_deps.py --online` to CI for manifest changes.
6. **Scan for known vulnerabilities** with `pip-audit` / `npm audit` / OSV-Scanner after locking.

## Verification
- `check_deps.py --online` exits 0 for the final manifests.
- Every new dependency has a named reason, a matching official source and a pinned version in the lockfile.
- CI blocks PRs that add missing or typosquatted packages.

## Common mistakes
- "It installed fine, so it's real": installation success is exactly what a squatter provides.
- Trusting the model's description of a package it may have invented.
- Adding `-python`/`-sdk` variants of a known library without checking the publisher.
- Letting an agent auto-run installs inside a dev environment that holds credentials.

## Security notes
`--online` sends package names (not code) to pypi.org and registry.npmjs.org; nothing else leaves the machine.
The script never installs or imports packages. The bundled popular-package list is a heuristic; a clean
offline result is not proof that a name is correct.

## References
- [references/package-vetting.md](references/package-vetting.md): vetting checklist, lockfiles, CI policy.
- Spracklen et al., *We Have a Package for You! A Comprehensive Analysis of Package Hallucinations by Code
  Generating LLMs* (2024); OWASP LLM09:2025 Misinformation; LLM03:2025 Supply Chain.
