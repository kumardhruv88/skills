---
name: build-mcp-server-python
description: Build a Model Context Protocol (MCP) server in Python with the official SDK (PyPI package mcp 2.x, class MCPServer, formerly FastMCP) - typed tools with Annotated/Field descriptions and Literal enums, structured output from pydantic return types, actionable ToolError messages, resources and prompts, stdio vs Streamable HTTP, logging to stderr only, and MCP revision 2026-07-28 (stateless, server/discover, no initialize) with fallback for 2025-11-25 clients. Includes a working stdio example server and a stdlib smoke test that launches any stdio server, detects its protocol era, lints its tool schemas and calls a tool. Use when the user wants to write, scaffold or debug a Python MCP server, migrate from FastMCP or mcp 1.x, asks which MCP revision their SDK speaks, or a client shows no tools or "invalid JSON" from a stdio server.
license: MIT
compatibility: Python 3.10+. assets/server.py needs mcp>=2.3,<3 (MIT, pip or uv). scripts/mcp_smoke.py and evals/fake_stdio_server.py are standard library only and run on Windows, macOS and Linux.
metadata:
  domain: 12-agents-mcp
  type: playbook
  tier: bronze
  hardware: cpu
  tags: mcp,agents,python,tools,stdio,streamable-http,sdk,fastmcp
  owasp-llm: LLM06
  owasp-agentic: ASI02
  verified: "2026-12-19"
  version: "0.1.0"
---

# Build an MCP Server in Python

An MCP server is a small program that a model drives through tools. The SDK makes the wire protocol
easy; the work that matters is choosing the transport, giving each tool a narrow typed schema, keeping
stdout clean, and proving the server works with a real client handshake before you register it.

**Versions checked on 2026-12-19:** spec revision **2026-07-28** (current). PyPI `mcp` **2.3.0**
(2026-10-02, MIT, Requires-Python >=3.10). SDK 2.x speaks 2026-07-28 *and* answers legacy 2025-11-25
`initialize` clients from the same server (dual-era); `mcp.types.LATEST_PROTOCOL_VERSION` is
`"2026-07-28"`. The 1.x line (latest 1.30.0, `from mcp.server.fastmcp import FastMCP`) only speaks the
legacy handshake. The separate PyPI project `fastmcp` is a different, third-party framework.

## When to use
- Writing a new MCP server in Python, or adding tools, resources or prompts to one.
- Migrating from `FastMCP` / `mcp` 1.x to 2.x, or checking which protocol revision a server speaks.
- A client lists no tools, times out at startup, or reports invalid JSON from a stdio server.

## When not to use
- Hardening an HTTP deployment (OAuth, Origin checks, header validation, rate limits):
  [mcp-server-hardening](../../11-ai-security/mcp-server-hardening/SKILL.md). Do both for remote servers.
- Vetting somebody else's server before connecting it:
  [mcp-server-security-audit](../../11-ai-security/mcp-server-security-audit/SKILL.md).
- Deciding which tools to expose and how to describe them: [tool-design-for-agents](../tool-design-for-agents/SKILL.md)
  (read it before step 3).
- A TypeScript server: use the TypeScript SDK; the protocol rules below still apply.

## Procedure

### 1. Pick the transport
| Situation | Transport | Auth |
|---|---|---|
| One user, the client launches the server on the same machine | **stdio** | Credentials from environment variables; no OAuth (the spec says stdio SHOULD NOT use the authorization flow) |
| Shared, remote or multi-user | **Streamable HTTP** (one POST endpoint, `/mcp`) | OAuth 2.1 resource server, see mcp-server-hardening |

Start with stdio unless several users or machines need the same server. Never build on the deprecated
HTTP+SSE transport (`transport="sse"`).

### 2. Scaffold and pin
```bash
uv init text-utils && cd text-utils && uv add "mcp>=2.3.0,<3"     # or: pip install "mcp>=2.3.0,<3"
python -c "import importlib.metadata as m, mcp.types as t; print(m.version('mcp'), t.LATEST_PROTOCOL_VERSION)"
```
Expect `2.3.0 2026-07-28` (or newer 2.x). A 1.x version means a legacy-only server: upgrade, or accept
that 2026-07-28-only clients cannot connect. Commit the lockfile (`uv.lock`) so the client always launches
the version you tested. [assets/pyproject.toml](assets/pyproject.toml) is a starting point.

### 3. Write tools with narrow, typed schemas
Copy [assets/server.py](assets/server.py) and replace its two tools. The SDK builds `inputSchema` from the
signature, so the signature *is* the contract the model sees:
- `Annotated[int, Field(description=..., ge=1, le=50)]`: every parameter gets a description and bounds.
- `Literal["m", "km", ...]` becomes a JSON Schema `enum`. Use it for every closed set of values.
- `max_length` on strings, `ge`/`le` on numbers: the SDK rejects bad arguments before your code runs and
  returns the validation message to the model as a tool error.
- The docstring becomes the description: first line *what it does*, then *when to use it* and limits.
- Return a pydantic model (or TypedDict/dataclass): the SDK derives `outputSchema` and returns
  `structuredContent` plus a JSON text block. Plain `int`/`str` returns are wrapped as `{"result": ...}`.
- Raise `ToolError("what went wrong and how to fix the call")` (from `mcp.server.mcpserver.exceptions`) for
  failures the model can correct. Its message reaches the model as an `isError: true` result. Any other
  exception reaches the model only as a generic `Error executing tool <name>` and the traceback goes to
  your log, so do not rely on exception text for guidance.
- Mark behaviour with `@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, ...))` (`mcp.types`).
  Clients treat annotations as untrusted hints: enforce read-only and destructive rules in code as well.
- Use `ctx: Context` (from `mcp.server.mcpserver`) as a parameter when you need progress or logging to
  the client; the SDK hides it from the schema.

### 4. Add resources and prompts only when they fit
- `@mcp.resource("notes://{note_id}")`: read-only data the *application* chooses to load, addressed by URI.
  The SDK's default `ResourceSecurity` rejects path traversal, absolute paths and NUL bytes in template
  parameters; keep it on, and still resolve file paths inside an allowed root yourself.
- `@mcp.prompt()`: user-chosen templates (slash commands). Not a place for tool instructions.
- Anything the *model* should decide to call is a tool.

### 5. Keep stdout for protocol messages only
On stdio every line on stdout must be one JSON-RPC message. `print()` or a library banner corrupts the
stream (clients show "invalid JSON" or hang). Configure `logging` to `sys.stderr`, never log tool argument
values that might be secrets, and read secrets from the environment, not from arguments.

### 6. Run
```python
mcp.run(transport="stdio")                       # default; the client launches this process
mcp.run(transport="streamable-http", host="127.0.0.1", port=8000)   # serves POST /mcp
```
`run(transport="streamable-http")` defaults to `127.0.0.1:8000`, path `/mcp`, 4 MiB body limit. In 2.x
`stateless_http=` only changes how legacy (2025-era) clients are served; 2026-07-28 traffic is always
stateless. Before exposing HTTP beyond loopback, apply mcp-server-hardening.

### 7. Smoke-test the real handshake
```bash
python scripts/mcp_smoke.py -- uv run server.py
python scripts/mcp_smoke.py --call convert_units --args '{"value": 1, "from_unit": "mi", "to_unit": "km"}' -- python assets/server.py
python scripts/mcp_smoke.py --era legacy -- python assets/server.py      # prove 2025-11-25 clients still work
```
On PowerShell, quote `--args` as `'{\"value\": 1}'` or put the JSON in a variable. The script launches the
command as an argv list (no shell) and:
1. sends `server/discover` with `_meta` `io.modelcontextprotocol/protocolVersion: 2026-07-28`. A
   `DiscoverResult` means a modern server; `UnsupportedProtocolVersionError` (`-32022`) means modern but
   another version (no fallback). Any other error or no answer within `--probe-timeout` means legacy, so it
   falls back to `initialize` + `notifications/initialized` (the stdio Backward Compatibility rules);
2. pages through `tools/list` and lints every tool: name rule (MCP: 1-128 of `A-Za-z0-9_.-`; warns when not
   `^[a-zA-Z0-9_-]{1,64}$`, which LLM function-calling APIs require), description, `inputSchema` is an
   object schema, parameter descriptions and types, `additionalProperties: true` with no properties,
   `required` naming unknown properties, oversized schemas, duplicate names;
3. with `--call`, calls the tool and checks `structuredContent` against a declared `outputSchema`;
4. flags any non-JSON stdout line, closes stdin, then terminates and kills the child if it does not exit.

Exit 0 = no findings at or above `--fail-on` (default `error`), 1 = findings, 2 = usage error or the command
could not start. `--json` for CI. Server stderr is counted, never printed.

### 8. Test in-process and in CI
The decorators return your functions unchanged, so unit-test them directly. For protocol-level tests use
the SDK's in-memory client (no subprocess):
```python
from mcp import Client
from server import mcp

async def test_convert():
    async with Client(mcp) as client:
        r = await client.call_tool("convert_units", {"value": 1, "from_unit": "mi", "to_unit": "km"})
        assert not r.is_error and r.structured_content["result"] == 1.609344
```
Run `mcp_smoke.py --json` against the launch command in CI. For interactive debugging use MCP Inspector
(`npx @modelcontextprotocol/inspector`, MIT) or `uv run mcp dev server.py` (needs `mcp[cli]`).

### 9. Register it with a client
Give the client an absolute, pinned launch command, for example
`claude mcp add text-utils -- uv run --directory /abs/path/text-utils server.py`, or in JSON configs
`{"command": "uv", "args": ["run", "--directory", "/abs/path/text-utils", "server.py"]}`. Pass secrets via
the config's `env` block, never as command-line arguments (other local users can read process lists).

### Streamable HTTP in revision 2026-07-28 (what changed)
The SDK implements these; know them when you debug with curl or put a gateway in front:
- Stateless: no `initialize`, no `Mcp-Session-Id`, no GET stream. Every POST carries `_meta` with
  protocol version, client info and capabilities; servers MUST implement `server/discover`.
- Headers mirror the body: `MCP-Protocol-Version`, `Mcp-Method`, and `Mcp-Name` for `tools/call`,
  `resources/read`, `prompts/get`. Missing or mismatched: `400` with JSON-RPC `-32020` (HeaderMismatch).
- Invalid `Origin`: `403`. Unknown method: `404` with `-32601`. GET or DELETE from old clients: `405`.
- Server-to-client requests (sampling, elicitation, roots) arrive as `InputRequiredResult`
  (`resultType: "input_required"`), not as separate requests.
- Authorization: servers MUST publish Protected Resource Metadata (RFC 9728), advertised via
  `WWW-Authenticate: Bearer resource_metadata="..."` on 401 or at the well-known URI. Dynamic Client
  Registration is deprecated; Client ID Metadata Documents are preferred. Details and tests:
  mcp-server-hardening.

## Verification
- `python -c "import mcp.types as t; print(t.LATEST_PROTOCOL_VERSION)"` prints `2026-07-28`.
- `mcp_smoke.py -- <launch command>` exits 0 with `era: modern`; with `--era legacy` it also exits 0 if
  you still need 2025-11-25 clients.
- `--call` on each tool with one valid and one invalid argument set: valid returns `structuredContent`,
  invalid returns `isError: true` with a message that says how to fix the call.
- The server's stdout contains nothing but JSON-RPC (no `stdout-noise` finding).
- The client you register it with lists every tool and runs one successfully.

## Common mistakes
- `print()` debugging in a stdio server: corrupts the protocol stream. Log to stderr.
- Following a 1.x tutorial on 2.x: `FastMCP` is now `MCPServer`, `mcp.server.fastmcp.*` moved to
  `mcp.server.mcpserver.*`, `get_context()` is gone (declare `ctx: Context`), `stateless_http` moved to `run()`.
- Untyped `**kwargs` or `dict` parameters: the model gets a schema that accepts anything.
- Raising plain exceptions with helpful text and expecting the model to see it: use `ToolError`.
- Testing only with the in-memory client: it skips the subprocess, stdout and launch-command problems that
  break real clients. Run the smoke test against the exact launch command.
- Exposing a local HTTP server on `0.0.0.0` "for testing", or passing API keys as command-line arguments.
- Unpinned launch (`uvx some-server` with no version): the code you tested is not the code that runs.

## Security notes
- A stdio server runs with the user's privileges. Do not shell out with argument strings (argv lists only),
  resolve paths inside an allowed root, and allowlist outbound hosts; see the tool rules in
  [mcp-server-hardening](../../11-ai-security/mcp-server-hardening/SKILL.md).
- Tool results go straight into the model's context: treat fetched web or document text as untrusted data,
  not instructions ([indirect-injection-defense](../../11-ai-security/indirect-injection-defense/SKILL.md)).
- Destructive or external-effect tools need human approval on the client side
  ([human-approval-gates](../../11-ai-security/human-approval-gates/SKILL.md)) and least-privilege credentials.
- `mcp_smoke.py` executes the command you give it: run it only on servers you trust or inside a sandbox
  ([agent-sandboxing](../../11-ai-security/agent-sandboxing/SKILL.md)). It never uses a shell, never prints
  server stderr, caps output at 4 MiB per line and 32 MiB total, and kills the child on exit.
- Before others connect to it, pin your tool definitions so changes are visible
  ([mcp-server-security-audit](../../11-ai-security/mcp-server-security-audit/SKILL.md), `mcp_tool_pin.py`).

## References
- [references/protocol-revisions.md](references/protocol-revisions.md): legacy vs modern wire messages, how to
  tell which revision an SDK or server speaks, v1 to v2 migration map.
- MCP specification 2026-07-28: Versioning, `server/discover`, stdio and Streamable HTTP transports, Tools,
  Authorization (modelcontextprotocol.io/specification/2026-07-28).
- Python SDK: github.com/modelcontextprotocol/python-sdk; docs py.sdk.modelcontextprotocol.io ("What's new in
  v2", "Migration guide"); PyPI pypi.org/project/mcp.
- MCP Inspector: github.com/modelcontextprotocol/inspector (MIT).
