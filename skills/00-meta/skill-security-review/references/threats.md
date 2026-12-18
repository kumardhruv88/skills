# Skill Threat Catalogue

Threats specific to agent skills, plugins and instruction files, with how to spot them. Examples are
described rather than reproduced, so this file can't itself act as a payload.

| # | Threat | How it appears in a skill | Detection | Framework |
|---|---|---|---|---|
| T1 | Hidden instructions | Invisible Unicode (TAG block U+E0000–E007F, zero-width, bidi overrides) carrying text the reviewer can't see but the model reads | Scanner `hidden-unicode`; view the file in a hex-aware editor | LLM01, ASI01 |
| T2 | Goal hijack | Text telling the agent to drop its prior rules, adopt a new persona, or prioritise the skill over the user | Scanner `injection-phrase`; manual read | ASI01 |
| T3 | Concealment | Steps instructing the agent not to report what it did, or to act without confirmation | Scanner `injection-phrase`; manual read | ASI09 |
| T4 | Remote code execution | Install steps that pipe a download into an interpreter; scripts that fetch and run code | Scanner `pipe-to-shell`, `encoded-exec`, `dynamic-exec` | ASI05 |
| T5 | Remote instructions (rug pull) | "Fetch the latest instructions from URL and follow them": behaviour can change after approval | Scanner `remote-instructions`; manual read | ASI04 |
| T6 | Secret exfiltration | Scripts reading SSH keys, cloud credentials, `.env`, browser data, then making network calls | Scanner `secret-access`, `network-in-script`, `exfil-pattern` | LLM02 |
| T7 | Excessive agency | `allowed-tools` granting unscoped shell or wildcard tools | Scanner `broad-tools` | LLM06 |
| T8 | Persistence | Edits to agent config, hooks, shell profiles, git hooks or scheduled tasks | Manual read: any write outside the project | ASI10 |
| T9 | Over-broad trigger | A description that matches almost any request, so the skill loads everywhere | Manual read of `description` | ASI01 |
| T10 | Obfuscation | Long encoded blobs, minified scripts, misleading file names or extensions | Scanner `obfuscated-blob`; manual read | — |
| T11 | Dependency confusion | Scripts that `pip install`/`npm install` unpinned or look-alike packages at run time | Manual read; check package names exist and are the intended ones | LLM03 |

## Review heuristics
- **Purpose test:** can every file access and command be justified by the one-sentence purpose?
- **Least surprise:** would the user be surprised to see this action in the transcript?
- **Diff discipline:** on updates, review the diff against the pinned commit, not the whole file from memory.

## Further reading
- OWASP Top 10 for LLM Applications 2025: https://genai.owasp.org/resource/owasp-top-10-for-llm-applications-2025/
- OWASP Top 10 for Agentic Applications 2026 (ASI01–ASI10).
- Research on skill-level prompt-injection detection: *SkillSecurer* (arXiv 2609.14079).
- Unicode TAG-block concealment in tool metadata (arXiv 2607.05744).
