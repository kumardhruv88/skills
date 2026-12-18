# How Agentic Coding IDEs Work (Skills, MCP, Tools, Hooks)

A practical mental model for contributors. You need it to write skills that agents actually use well.

## 1. The agent loop

```
 ┌─────────────────────────────────────────────────────────────┐
 │ context = system prompt + tool definitions + skill index     │
 │         + project memory (CLAUDE.md / AGENTS.md) + user msg  │
 └──────────────┬──────────────────────────────────────────────┘
                ▼
        model decides: answer, or call a tool
                ▼
   tool call (read file, edit, run shell, search, MCP tool, load skill)
                ▼
   tool result appended to context  ──► loop until the task is done
```

The model is stateless between calls. Everything it "knows" about your project is in that context window,
and that window is limited. **Context is the scarce resource.** Skills exist to spend it wisely.

## 2. The building blocks

| Block | What it is | When it loads | Example |
|---|---|---|---|
| **System prompt** | Vendor instructions | Always | Agent behaviour rules |
| **Project memory** | `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` | Always (for that project) | "Use pnpm; run tests with X" |
| **Tools** | Functions the model can call | Definitions always; results on call | Read, Edit, Bash, WebFetch |
| **MCP servers** | External processes exposing tools/resources/prompts via the Model Context Protocol (stdio or HTTP) | Tool definitions at start-up | GitHub, Postgres, browser, our skill-discovery server |
| **Skills** | Folders with `SKILL.md` + optional scripts/references | **Index always; body only when relevant** | `rag-golden-dataset` |
| **Subagents** | Separate agent instances with their own context | On delegation | "explore the codebase", "review" |
| **Hooks** | Scripts the *harness* runs on events (before/after tool use, on stop) | On event, deterministic | Block `rm -rf`, run a formatter after edits |
| **Plugins** | Bundles of skills + commands + hooks + MCP config | Installed once | A marketplace package |

### Skills vs MCP vs hooks: when to use which
- **Skill**: *knowledge and procedure* ("how to triage a NaN loss"). Cheap; loaded on demand; works offline.
- **MCP server**: *capability*, i.e. access to something the agent can't otherwise reach (a database, an
  API, a browser).
- **Hook**: *guarantee*, i.e. something that must always happen regardless of what the model decides
  (security policy, formatting). Hooks are deterministic; skills are advisory.

## 3. Progressive disclosure (why skill descriptions matter)

```
start-up:   name + description of EVERY installed skill  (~100 tokens each)
on match:   full SKILL.md body                           (≤ ~5k tokens)
on demand:  references/*.md, scripts/ output             (only what's needed)
```

Consequences for authors:
- The **description is the trigger**. If it doesn't contain the words a user would say, the skill never loads.
- Keep the body lean. Move long tables to `references/`.
- Prefer scripts for deterministic work. Running a script costs only its output, not its source.

## 4. Where skills live per agent (typical)

| Agent | Project scope | User scope |
|---|---|---|
| Claude Code | `.claude/skills/` | `~/.claude/skills/` |
| Codex CLI | `.codex/skills/` or `.agents/skills/` | `~/.codex/skills/` |
| Gemini CLI | `.gemini/skills/` | `~/.gemini/skills/` |
| Cursor / Copilot / OpenCode / others | Varies; many read `.agents/skills/` | Varies |

Paths change between versions. Our installer keeps the mapping in one place, and `npx skills` handles ~40
agents.

## 5. MCP in one page

- **Protocol**: JSON-RPC between a *client* (the agent) and a *server*.
- **Server exposes**: `tools` (callable functions), `resources` (readable data), `prompts` (templates).
- **Transports**: `stdio` (local process) or streamable HTTP (remote; use OAuth).
- **Security** (see 🛡 `mcp-server-security-audit`): tool descriptions are *text the model reads*, so a
  malicious server can inject instructions (tool poisoning). Pin versions, review descriptions, scope tokens,
  and never pass a user's token through to another service.

Minimal Python MCP server (official SDK, free):
```python
from mcp.server.fastmcp import FastMCP
mcp = FastMCP("skills-discovery")

@mcp.tool()
def search_skills(query: str) -> list[str]:
    """Search installed skills by keyword."""
    ...

if __name__ == "__main__":
    mcp.run()  # stdio
```

## 6. Security model of an agentic IDE (why we care)

The agent can read your files, run commands and call the network, and it reads untrusted text (web pages,
issues, dependencies, MCP tool descriptions, skills). That is the **lethal trifecta** in one tool. Run agents
with least privilege, in a devcontainer or sandbox for untrusted repos, with secrets kept out of the
environment, and install only vetted skills and MCP servers. See
`skills/11-ai-security/securing-your-coding-agent`.

## 7. Exercises for new contributors
1. Install one skill from this repo and confirm your agent loads it (ask a matching question).
2. Write a 20-line skill with a deliberately vague description; watch it fail to trigger; fix the description.
3. Build the minimal MCP server above and connect it to your agent.
4. Add a hook that blocks a dangerous command and test it.
