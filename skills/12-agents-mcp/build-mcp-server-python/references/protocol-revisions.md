# MCP protocol revisions for Python server authors

Checked 2026-12-19 against modelcontextprotocol.io/specification/2026-07-28 and `mcp` 2.3.0 from PyPI.

## Which revision does my server speak?

| Check | Modern (2026-07-28) | Legacy (2025-11-25 and earlier) |
|---|---|---|
| `importlib.metadata.version("mcp")` | 2.x | 1.x |
| `mcp.types.LATEST_PROTOCOL_VERSION` | `"2026-07-28"` | `"2025-11-25"` or older |
| Server class | `from mcp.server import MCPServer` | `from mcp.server.fastmcp import FastMCP` |
| `mcp_smoke.py` output | `era: modern  protocol: 2026-07-28` | `era: legacy` plus a `legacy-only` warning |

SDK 2.x servers are *dual-era*: the same process answers `server/discover` (modern) and `initialize`
(legacy). `mcp_smoke.py --era legacy` proves the legacy path still works.

## Wire messages on stdio

Modern: no handshake. Every request carries `_meta`:
```json
{"jsonrpc": "2.0", "id": 1, "method": "server/discover", "params": {"_meta": {
  "io.modelcontextprotocol/protocolVersion": "2026-07-28",
  "io.modelcontextprotocol/clientInfo": {"name": "mcp-smoke", "version": "0.1.0"},
  "io.modelcontextprotocol/clientCapabilities": {}}}}
```
Result: `supportedVersions`, `capabilities`, `_meta["io.modelcontextprotocol/serverInfo"]`, optional
`instructions`, cache hints (`ttlMs`, `cacheScope`). Results carry `resultType` (`"complete"` or
`"input_required"`).

Legacy: `initialize` (params `protocolVersion`, `capabilities`, `clientInfo`), then the notification
`notifications/initialized`, then ordinary requests without `_meta`.

Fallback rule (stdio): probe with `server/discover`. `DiscoverResult` means modern. A recognised modern
error such as `-32022` UnsupportedProtocolVersion means modern with another version: retry with one of
`error.data.supported`, do not fall back. Any other error or a timeout means legacy: fall back to
`initialize`. Do not key the fallback to one error code: legacy servers answer unknown pre-initialize
requests with implementation-defined errors (often `-32601` or `-32602`) or not at all.

## Error reporting in tools

| Situation | Mechanism |
|---|---|
| Unknown tool, malformed request | JSON-RPC error (`-32602`) |
| Bad arguments, API failure, business rule | Result with `isError: true` and text the model can act on |
| Need user input mid-call | `resultType: "input_required"` with `inputRequests` (MRTR) |

In SDK 2.x only a `ToolError` message reaches the model verbatim; pydantic validation errors for arguments
are also returned as `isError` results. Other exceptions become `Error executing tool <name>`.

## v1 to v2 migration map (SDK)

| v1 | v2 |
|---|---|
| `from mcp.server.fastmcp import FastMCP` | `from mcp.server import MCPServer` |
| `mcp.server.fastmcp.*` | `mcp.server.mcpserver.*` |
| `get_context()` | declare a `ctx: Context` parameter |
| `FastMCP(..., stateless_http=True)` | `mcp.run(transport="streamable-http", stateless_http=True)` (affects legacy clients only) |
| `McpError` raised in a tool | `MCPError`, now a protocol error; use `ToolError` for model-visible failures |
| Streamable HTTP lifespan per request (stateless) | lifespan runs once at startup |

Also: `opentelemetry-api` is a new required dependency, and several dependency floors were raised
(pydantic >= 2.12 in 2.3.0). Read the SDK's migration guide before upgrading a large server.

## Streamable HTTP differences (2026-07-28)
Removed: `Mcp-Session-Id`, the GET stream, `Last-Event-ID` resumption, server-sent requests on SSE.
Added: `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` headers that must match the body (400 / `-32020`),
`x-mcp-header` parameter mirroring (`Mcp-Param-<Name>`), `subscriptions/listen` for change notifications.
Security requirements (Origin 403, loopback binding, OAuth resource-server rules) are in
[mcp-server-hardening](../../../11-ai-security/mcp-server-hardening/SKILL.md).
