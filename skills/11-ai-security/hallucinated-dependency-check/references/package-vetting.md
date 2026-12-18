# Package vetting checklist (60 seconds per new dependency)

Research (e.g. Spracklen et al., 2024, *We Have a Package for You!*) found that code-generating models
recommend non-existent packages at measurable rates, and many hallucinated names **repeat** across prompts.
Attackers register those names ("slopsquatting"), so the hallucination becomes malware.

| Check | How (free) | Red flag |
|---|---|---|
| Exists in the registry | `pip index versions <pkg>`, `npm view <pkg>`, or `check_deps.py --online` | Not found |
| Name exactly right | Compare with docs/README of the project you meant | One letter off, extra `-python`, `-sdk`, `-official` |
| Age and history | PyPI "Release history", `npm view <pkg> time` | First release days ago; one release |
| Publisher / repo | Project links to a real repo with matching name and activity | No repo, repo doesn't mention the package |
| Install scripts | npm `scripts.preinstall/postinstall`; Python `setup.py` with network/subprocess | Install hooks that download or run code |
| Popularity | pypistats.org, npm weekly downloads | Near zero downloads for a "standard" library |
| Known vulnerabilities | `pip-audit`, `npm audit`, OSV-Scanner | Open critical advisories |

## Lockfiles and policy
- Commit lockfiles (`requirements.txt` with hashes via `pip-compile --generate-hashes`, `package-lock.json`,
  `uv.lock`, `poetry.lock`) and install with `--require-hashes` / `npm ci`.
- In CI, run `check_deps.py --online` on changed manifest files in PRs, and block on `not-found`/`typosquat`.
- For agents: allow installs only from an approved list or through a reviewed PR; never let an agent run
  `pip install`/`npm install` for a package it just suggested without the checks above.
