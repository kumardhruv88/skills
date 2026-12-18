---
name: mcp-server-hardening
description: Build and deploy your own MCP (Model Context Protocol) server securely, following the current MCP specification (revision 2026-07-28) - stdio vs Streamable HTTP, Origin validation and 127.0.0.1 binding against DNS rebinding, OAuth 2.1 with Protected Resource Metadata (RFC 9728) and a WWW-Authenticate challenge on 401, resource indicators (RFC 8707) and token audience checks, no token passthrough, confused-deputy defences for proxy servers, unguessable state handles, least-privilege scopes, input validation, rate limits, logging without secrets and sandboxing local servers. Includes a live probe for a Streamable HTTP endpoint and a stdlib request guard for local servers. Use when the user writes, deploys or exposes an MCP server, adds OAuth to one, or asks whether their MCP endpoint is locked down.
license: MIT
compatibility: Python 3.10+ (standard library only) for scripts/mcp_http_probe.py and assets/local_http_guard.py. The probe needs network access to the endpoint you test. Works on Windows, macOS and Linux.
metadata:
  domain: 11-ai-security
  type: playbook
  tier: bronze
  hardware: cpu
  tags: security,mcp,agents,oauth,authorization,dns-rebinding,server-hardening
  network: "true"
  owasp-llm: LLM06,LLM03
  owasp-agentic: ASI02,ASI03,ASI04
  verified: "2026-12-18"
  version: "0.1.0"
---

# MCP Server Hardening

Your MCP server is an API that a model drives. Anything that can reach it can call its tools, and the
model calling it may be following injected instructions. Harden it like any internet-facing API, plus the
MCP-specific rules below. This skill is for **people who build or run the server**. To vet someone else's
server before you connect it, use [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).

Spec baseline: MCP revision **2026-07-28** (modelcontextprotocol.io/specification/2026-07-28). That revision
made the protocol stateless: no `initialize` handshake, no `Mcp-Session-Id`, every request carries its own
version and capabilities. Servers that still serve 2025-11-25 clients must also follow that revision's rules
for sessions (see Security notes).

## When to use
- You are writing an MCP server, or exposing an existing one over HTTP.
- You are adding OAuth to an MCP server, or putting an MCP server in front of a third-party API.
- You run a local MCP server on a developer machine and want to know who else can reach it.
- Before launch and after every auth or transport change, to probe the live endpoint.

## When not to use
- Reviewing a third-party server or a client config (`mcp.json`): [mcp-server-security-audit](../mcp-server-security-audit/SKILL.md).
- Locking down the coding agent that uses MCP servers: [securing-your-coding-agent](../securing-your-coding-agent/SKILL.md).
- Threat-modelling the whole agent system: [agent-threat-model](../agent-threat-model/SKILL.md).

## Procedure

### 1. Pick the transport
| Server | Transport | Auth |
|---|---|---|
| Runs on the user's machine for one client | **stdio** (client launches it as a subprocess) | Credentials from the environment. The spec says stdio servers SHOULD NOT use the OAuth flow. |
| Shared, remote or multi-user | **Streamable HTTP** (one POST endpoint, e.g. `/mcp`) | OAuth 2.1 per the MCP Authorization spec |
| Local but must be HTTP | Streamable HTTP on `127.0.0.1` | Random bearer token or a Unix socket / IPC with restricted access |

stdio is the safest local choice: only the launching client can talk to it. The old HTTP+SSE transport
(2024-11-05) is deprecated; do not build new servers on it.

### 2. Streamable HTTP transport rules
- **Validate `Origin` on every request.** If it is present and not on your allowlist, return **403**. This
  stops DNS rebinding, where a web page in the user's browser talks to your local server.
- **Bind local servers to `127.0.0.1`**, never `0.0.0.0`. Also check the `Host` header against the loopback
  names you expect.
- **Authenticate every request**, even on localhost. [assets/local_http_guard.py](assets/local_http_guard.py)
  is a drop-in stdlib guard: Host and Origin allowlists (403) and a constant-time bearer check (401 with a
  `WWW-Authenticate` challenge).
- **Check mirrored headers against the body.** In 2026-07-28 clients send `MCP-Protocol-Version`, `Mcp-Method`
  and (for `tools/call`, `resources/read`, `prompts/get`) `Mcp-Name`. A server MUST reject a missing or
  mismatched header with `400` and JSON-RPC error `-32020` (`HeaderMismatch`). Otherwise a gateway can route or
  rate-limit on one value while your server executes another.
- Answer `GET`/`DELETE` on the endpoint with `405` if you only support 2026-07-28. Ignore any
  `Mcp-Session-Id` and never mint one.

### 3. OAuth 2.1 for remote servers
Your MCP server is an OAuth **resource server**. The authorization server (Keycloak, Authentik, Ory Hydra,
all free and open source, or your identity provider) issues tokens.
- **Protected Resource Metadata (RFC 9728) is mandatory.** Serve a JSON document with `resource` (your
  canonical server URI, e.g. `https://mcp.example.com/mcp`) and `authorization_servers` (at least one). Advertise
  it in the 401 challenge, at the well-known URI, or both. The spec requires at least one; clients use
  the challenge's URL when present and otherwise fall back to the well-known URIs (both is friendliest):
  ```http
  HTTP/1.1 401 Unauthorized
  WWW-Authenticate: Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource/mcp", scope="files:read"
  ```
  Well-known locations: `/.well-known/oauth-protected-resource/<endpoint path>`, then
  `/.well-known/oauth-protected-resource`.
- **Validate every token** per OAuth 2.1 section 5.2: signature, expiry, issuer, and **audience = this server**.
  Clients must send the RFC 8707 `resource` parameter, so tokens are minted for your canonical URI. Reject
  anything else: invalid or expired tokens get **401**; valid tokens with too little scope get **403** with
  `error="insufficient_scope"`, the needed `scope` and `resource_metadata`.
- **No token passthrough.** The spec says servers MUST NOT accept or transit tokens that were not issued for
  them. When a tool calls GitHub, Google or your own API, use the server's own credentials or an
  OAuth token exchange, never the client's bearer token.
- **Tokens only in the `Authorization` header**, never in a query string (they end up in logs).
- **Client registration:** support Client ID Metadata Documents (the recommended mechanism) or
  pre-registration. Dynamic Client Registration is deprecated as of 2026-07-28; if you still support it, the
  confused-deputy rules below are mandatory.
- **Least-privilege scopes.** Keep `scopes_supported` to the minimal baseline (e.g. `files:read`), challenge
  for more (`files:write`) only when a tool needs it (step-up), and avoid omnibus scopes like `*`,
  `all`, `admin`. Do not list `offline_access` in your challenge or metadata.

### 4. Proxy servers: the confused deputy
If your server fronts a third-party API with one **static client ID** at that API's authorization server,
an attacker can register their own MCP client and ride the user's existing consent cookie. The spec's
required mitigations (MCP proxy servers MUST):
- Keep a per-user registry of approved MCP `client_id`s and show **your own consent page** before
  redirecting to the third party. It must name the client, show the third-party scopes and the
  `redirect_uri`, have CSRF protection and refuse framing (`frame-ancestors` or `X-Frame-Options: DENY`).
- Match `redirect_uri` **exactly** against the registered value (no patterns or wildcards).
- Generate a random, single-use, short-lived `state`; store it only **after** consent is approved, and reject
  callbacks with a missing or mismatched `state`.
- Consent cookies: `__Host-` prefix, `Secure`, `HttpOnly`, `SameSite=Lax`, signed, bound to the `client_id`.

### 5. State handles instead of sessions
2026-07-28 has no protocol sessions. If a tool needs state across calls (a cart id, a job id), return a
handle from the tool and accept it back as an argument. Generate it with a CSPRNG (`secrets.token_urlsafe(32)`),
key stored state by `<user id from the verified token>:<handle>`, reject a handle presented by anyone else,
and expire it. Possession of a handle is never authentication.

### 6. Tool implementation
- Validate arguments against your `inputSchema` on the server; never trust the client to have done it.
- No shell strings from arguments (argv lists only); resolve file paths inside an allowed root and reject
  `..` and symlink escapes; allowlist outbound hosts and block private, loopback and link-local ranges
  (SSRF, including `169.254.169.254`).
- Treat everything you return as model input: do not echo untrusted web or document content as if it were
  an instruction (see [indirect-injection-defense](../indirect-injection-defense/SKILL.md)).
- Mark destructive tools with annotations (`destructiveHint`) and keep them out of read-only scopes. Clients
  treat annotations as untrusted hints, so enforce the rule on the server too.

### 7. Rate limits, logging, containment
- Rate-limit per token subject and per client id; cap request body size, tool run time and concurrent calls.
- Log who called which tool with which scopes, plus scope elevations, with a correlation id. **Never log**
  `Authorization` headers, tokens, refresh tokens or secret tool arguments.
- Run the server with only the access its tools need: its own service account, scoped downstream
  credentials, a container with a read-only root filesystem and egress allowlist (see
  [agent-sandboxing](../agent-sandboxing/SKILL.md)). For a local server, publish a pinned version and document
  the exact launch command so clients can show it before running it.

### 8. Probe the running endpoint
```bash
python scripts/mcp_http_probe.py https://mcp.example.com/mcp
python scripts/mcp_http_probe.py http://127.0.0.1:8765/mcp --token-env MY_MCP_TOKEN   # local, token-protected
python scripts/mcp_http_probe.py http://127.0.0.1:8765/mcp --expect-no-auth           # local dev without auth
```
It sends a harmless `server/discover` request (`--legacy` sends a 2025-11-25 `initialize` instead) and checks:

| Check | Expected | Fails when |
|---|---|---|
| `transport` | HTTPS, or HTTP on loopback | plain HTTP to another host (high) |
| `no-auth` | 401 with a `Bearer` challenge | 2xx without credentials (high, info with `--expect-no-auth`) |
| `invalid-token` | 401 | a random token is accepted (high) |
| `foreign-origin` | 403 | `Origin: http://evil.example` is accepted (high on loopback, medium elsewhere) |
| `resource-metadata` | JSON with `resource` and `authorization_servers` | missing, not JSON, non-HTTPS AS (medium) |

`--token-env NAME` supplies a valid token (from the environment, never printed) so the Origin check is not
masked by the auth check. Redirects are never followed, and a metadata URL on another host is not fetched
unless you pass `--allow-cross-host-metadata`. Exit codes: 0 clean, 1 findings at or above `--fail-on`
(default `high`), 2 usage error or unreachable. Use `--json` in CI.

## Verification
- `mcp_http_probe.py` exits 0 against staging and production (`--fail-on medium` for remote servers).
- Automated tests on your server: no token, wrong-audience token, expired token and a token for another
  resource all get 401; a token missing a scope gets 403 `insufficient_scope`; a request with a foreign
  `Origin` gets 403; a header/body mismatch gets 400 `-32020`.
- Downstream API logs show your server's own identity, never the end user's MCP token.
- `grep` your logs for `Bearer ` and `access_token`: no hits.
- A state handle created by user A is rejected when user B presents it.

## Common mistakes
- Binding a "local" HTTP server to `0.0.0.0`, or skipping Origin checks because "it's only localhost".
- Accepting any well-signed JWT from your identity provider without checking `aud`, so tokens for other apps work.
- Forwarding the user's token to a downstream API ("it's the same user anyway"): token passthrough.
- Putting the token in the URL (`?access_token=`), where proxies and logs keep it.
- Requesting or advertising every scope up front; one stolen token then opens every tool.
- Sequential or guessable state handles, or treating a handle as proof of identity.
- Testing only the happy path. Run the probe and the rejection tests above.

## Security notes
- The probe sends a handful of requests, one of them with a random fake bearer token. Run it only against
  servers you own or are authorised to test. It never prints tokens or response bodies.
- `local_http_guard.py` protects a local HTTP server against other local processes and web pages. A shared
  secret token is not OAuth: use the full authorization flow for remote, multi-user servers.
- Servers that also serve 2025-11-25 clients issue `Mcp-Session-Id` values for them: make those random,
  bind them to the authenticated user, and never use them for authentication (2025-11-25 Security Best
  Practices, "Session Hijacking").
- OAuth and transport rules do not stop prompt injection through tool results. Keep consequential tools
  behind client-side approval (see [human-approval-gates](../human-approval-gates/SKILL.md)).

## References
- [references/hardening-checklist.md](references/hardening-checklist.md): pre-launch checklist with spec citations.
- MCP specification 2026-07-28: Transports (Streamable HTTP), Authorization, Authorization Server Discovery,
  Security Best Practices (modelcontextprotocol.io).
- RFC 9728 (OAuth 2.0 Protected Resource Metadata), RFC 8707 (Resource Indicators), RFC 6750 (Bearer tokens),
  RFC 9700 (OAuth 2.0 Security Best Current Practice), OAuth 2.1 draft (draft-ietf-oauth-v2-1-13).
- OWASP Top 10 for LLM Applications 2025 (LLM06 Excessive Agency, LLM03 Supply Chain); OWASP Top 10 for
  Agentic Applications 2026 (ASI02, ASI03, ASI04).
