# MCP server pre-launch checklist

Spec references are to MCP revision 2026-07-28 unless noted. "MUST"/"SHOULD" are the spec's words.

## Transport
- [ ] Local single-client server uses **stdio**; credentials come from the environment, not OAuth
      (Authorization: "Implementations using an STDIO transport SHOULD NOT follow this specification").
- [ ] HTTP server validates `Origin` on every request and returns **403** when it is present and invalid
      (Streamable HTTP, "Security & Endpoint": MUST).
- [ ] Local HTTP server binds to `127.0.0.1` (SHOULD) and checks `Host`; requires a token even locally.
- [ ] Missing or mismatched `MCP-Protocol-Version`, `Mcp-Method`, `Mcp-Name` headers rejected with `400` and
      JSON-RPC `-32020` HeaderMismatch (Streamable HTTP, "Server Validation": MUST).
- [ ] No `Mcp-Session-Id` minted for 2026-07-28 traffic; `GET`/`DELETE` on the endpoint return `405`.
- [ ] TLS everywhere except loopback; HSTS on the public endpoint.

## Authorization (remote servers)
- [ ] Protected Resource Metadata (RFC 9728) served, with `resource` = canonical server URI and
      `authorization_servers` listing at least one server (Authorization Server Discovery: MUST).
- [ ] 401 responses carry `WWW-Authenticate: Bearer resource_metadata="...", scope="..."`, and/or the metadata is
      at `/.well-known/oauth-protected-resource/<path>` (MUST implement at least one; both recommended).
- [ ] Token validation: signature, expiry, issuer, **audience is this server** (RFC 8707), scopes per tool
      (Authorization, "Token Handling": MUST).
- [ ] Invalid or expired token → 401; insufficient scope → 403 with `error="insufficient_scope"`, `scope`,
      `resource_metadata`.
- [ ] Server never accepts or forwards tokens issued for anything else (no token passthrough: MUST NOT).
- [ ] Downstream calls use the server's own credentials or token exchange; downstream logs show the server.
- [ ] Tokens are accepted only in the `Authorization` header, never in the query string (MUST NOT).
- [ ] `scopes_supported` is the minimal baseline; elevated scopes are requested by step-up challenges;
      no `*`/`all`/`admin` omnibus scopes; no `offline_access` advertised (SHOULD NOT).
- [ ] Client registration via Client ID Metadata Documents or pre-registration; Dynamic Client Registration
      (deprecated in 2026-07-28) only if needed, with the confused-deputy controls below.

## Proxy servers with a static third-party client ID (Security Best Practices, "Confused Deputy")
- [ ] Per-user registry of approved MCP `client_id`s, checked **before** redirecting to the third party.
- [ ] Server-owned consent page names the client, shows third-party scopes and the `redirect_uri`, has CSRF
      protection and `frame-ancestors`/`X-Frame-Options: DENY`.
- [ ] `redirect_uri` matched exactly; changes require re-registration.
- [ ] `state`: CSPRNG, single use, ~10 minute expiry, stored only after consent, validated at the callback.
- [ ] Consent cookies: `__Host-` prefix, `Secure`, `HttpOnly`, `SameSite=Lax`, signed, bound to `client_id`.

## State and identity (Security Best Practices, "State Handle Hijacking")
- [ ] State handles are random (CSPRNG), expire, and are keyed by the user id from the verified token.
- [ ] A handle presented by another principal is rejected; handles are never treated as authentication.
- [ ] Dual-era servers: 2025-11-25 session ids are random, user-bound and not used for auth.

## Tools
- [ ] Arguments validated server-side against `inputSchema`; size limits on strings and arrays.
- [ ] No shell strings; argv lists only. Paths resolved inside an allowed root (no `..`, no symlink escape).
- [ ] Outbound requests allowlisted; private, loopback, link-local (`169.254.0.0/16`) and IPv6 ULA blocked;
      redirects re-validated (SSRF).
- [ ] Destructive tools carry `destructiveHint` and require an elevated scope; the server enforces it.
- [ ] Tool results do not include instructions aimed at the model; untrusted content is labelled as data.

## Operations
- [ ] Rate limits per token subject and client id; body size, run time and concurrency caps.
- [ ] Audit log of tool calls, scopes and elevations with correlation ids; no tokens or secrets logged.
- [ ] Runs as its own least-privilege identity in a container (read-only root, egress allowlist, no host
      secrets); see `agent-sandboxing`.
- [ ] Releases are versioned and signed or published with provenance; the documented launch command pins
      a version, so clients can show and approve the exact command.
- [ ] `scripts/mcp_http_probe.py` runs in CI against staging and exits 0.
