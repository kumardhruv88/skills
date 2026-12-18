# ADR-0001: Follow the open Agent Skills specification

- Status: Accepted
- Date: 2026-12-18

## Context
Agents differ (Claude Code, Codex CLI, Gemini CLI, Cursor, Copilot, OpenCode…), but most now read the
open `SKILL.md` format defined at agentskills.io. Installer tooling (`npx skills`) targets the same format.

## Decision
Every skill is a spec-compliant folder: `name` equals the folder name, `description` is ≤ 1024 chars, and
project data goes only in the optional `metadata` map. Project-only additions (`evals/`) are extra folders
that agents ignore.

## Consequences
- One skill works in every compatible agent without conversion.
- We cannot use agent-specific frontmatter keys in the core skill. Agent-specific extras, if ever needed,
  go in generated adapters, not in the source.
- The linter enforces the spec in CI.
