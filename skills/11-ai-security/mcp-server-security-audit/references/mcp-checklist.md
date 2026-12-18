# MCP server review checklist

## Provenance and supply chain (ASI04, LLM03)
- [ ] Publisher identified; repository and licence reviewed; maintained in the last 6 months.
- [ ] Launch command pinned to an exact version or image digest (no `-y` latest, no `:latest`).
- [ ] No install-time scripts that fetch and run remote code.
- [ ] Dependencies scanned (e.g. `pip-audit`, `npm audit`, OSV-Scanner, all free).

## What the server says to the model (LLM01, ASI01)
- [ ] Tool names, descriptions, parameter descriptions and annotations read in full (exported JSON).
- [ ] No hidden Unicode, HTML-ish tags, instructions aimed at the model, references to other tools or files.
- [ ] Tool definitions pinned; drift check runs before use (rug-pull defence).
- [ ] Tool *results* treated as data; the client shows them to the user where they matter.
- [ ] No two servers expose the same tool name (shadowing).

## Authentication and authorisation (ASI03) - remote servers
- [ ] OAuth 2.1 authorisation code + PKCE; no implicit flow; HTTPS only.
- [ ] Access tokens validated: signature, expiry, **audience is this server**, required scopes per tool.
- [ ] **No token passthrough:** the server never forwards the client's token to other APIs; it uses its own
      credentials or a token-exchange flow for downstream calls.
- [ ] Confused deputy: if the server proxies to a third-party authorisation server with a static client id,
      it obtains per-client user consent before redirecting.
- [ ] Session ids are random, bound to the user, and never used as authentication.
- [ ] Tokens short-lived; refresh tokens rotated; least-privilege scopes requested.

## Exposure - local servers
- [ ] Prefer stdio. HTTP transport binds to 127.0.0.1, not 0.0.0.0.
- [ ] Validates `Origin`/`Host` headers (DNS rebinding) and requires auth even on localhost.

## Implementation (ASI05, LLM05)
- [ ] No shell strings built from tool arguments; argv lists only; paths resolved inside an allowed root.
- [ ] Outbound URLs allowlisted; private/link-local ranges blocked (SSRF).
- [ ] Input validated against the declared schema server-side.
- [ ] Errors don't echo secrets; logs don't store tokens.

## Containment
- [ ] Runs in a container/sandbox: read-only root FS, allowlisted mounts, egress allowlist, no host secrets.
- [ ] Tokens given to the server are scoped to exactly what its tools need.
- [ ] Not loaded in the same agent profile as untrusted-input servers if it holds sensitive access.
- [ ] Consequential tools require approval in the client.

## Verdict template
| Server | Version/digest | Verdict | Conditions | Lockfile sha256 | Reviewer | Date |
|---|---|---|---|---|---|---|
