#!/usr/bin/env python3
"""Probe a Streamable HTTP MCP endpoint for the basic hardening the MCP specification asks for.

Standard library only, Python 3.10+. This script USES THE NETWORK: it sends a handful of requests to the
URL you give it. Only probe servers you own or are authorised to test.

  python mcp_http_probe.py https://mcp.example.com/mcp
  python mcp_http_probe.py http://127.0.0.1:8080/mcp --expect-no-auth      # local dev server without auth
  MCP_PROBE_TOKEN=... python mcp_http_probe.py URL --token-env MCP_PROBE_TOKEN

Checks (protocol revision 2026-07-28; --legacy sends a 2025-11-25 `initialize` instead of `server/discover`):
  transport          http:// on a host that is not loopback                                   high
  no-auth            request without a token is answered (expected 401)                       high
                     401 without a Bearer challenge / no Protected Resource Metadata found     medium
  invalid-token      request with a random bearer token is answered (expected 401)            high
  foreign-origin     request with `Origin: http://evil.example` is answered (expected 403)    high on loopback,
                                                                                              medium elsewhere
  resource-metadata  metadata (RFC 9728) is not JSON or lacks `resource` / `authorization_servers`  medium

Requests never follow redirects. Server-supplied metadata URLs are fetched only on the same scheme, host and
port as the endpoint (SSRF guard) unless --allow-cross-host-metadata is given. The optional token is read from
an environment variable and is never printed; response bodies are never printed.

Exit codes: 0 no finding at/above --fail-on, 1 findings at/above --fail-on, 2 usage error or server unreachable.
"""

from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

SEVERITY = {"info": 0, "low": 1, "medium": 2, "high": 3}
MODERN_VERSION = "2026-07-28"
LEGACY_VERSION = "2025-11-25"
FOREIGN_ORIGIN = "http://evil.example"
MAX_BODY = 1_000_000
MAX_HEADER = 4096
PRM_PATH = "/.well-known/oauth-protected-resource"
AUTH_PARAM_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_-]{0,63})\s*=\s*(\"(?:[^\"\\]|\\.){0,2048}\"|[^\s,]{1,2048})")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
USER_AGENT = "mcp-http-probe/0.1"


@dataclass
class Result:
    check: str
    status: str      # pass | fail | warn | info
    severity: str    # info | low | medium | high
    detail: str


@dataclass
class Response:
    status: int
    headers: dict
    body: bytes


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401 - urllib API
        return None  # surface 3xx as an HTTPError instead of following it


_OPENER = urllib.request.build_opener(_NoRedirect)


def is_loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _clean(text: str, limit: int = 200) -> str:
    text = CONTROL_RE.sub(" ", text)
    return text if len(text) <= limit else text[:limit] + "..."


def request(method: str, url: str, headers: dict, body: bytes | None, timeout: float) -> Response:
    req = urllib.request.Request(url, data=body, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    req.add_header("User-Agent", USER_AGENT)
    try:
        with _OPENER.open(req, timeout=timeout) as resp:  # noqa: S310 - scheme validated in main()
            return Response(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read(MAX_BODY))
    except urllib.error.HTTPError as exc:
        hdrs = {k.lower(): v for k, v in (exc.headers.items() if exc.headers else [])}
        try:
            data = exc.read(MAX_BODY)
        except OSError:
            data = b""
        return Response(exc.code, hdrs, data)


def mcp_body(legacy: bool) -> tuple[bytes, dict]:
    """A minimal, harmless MCP request plus the headers the transport requires."""
    info = {"name": "mcp-http-probe", "version": "0.1.0"}
    if legacy:
        payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": LEGACY_VERSION, "capabilities": {}, "clientInfo": info}}
        headers = {"MCP-Protocol-Version": LEGACY_VERSION}
    else:
        payload = {"jsonrpc": "2.0", "id": 1, "method": "server/discover",
                   "params": {"_meta": {"io.modelcontextprotocol/protocolVersion": MODERN_VERSION,
                                        "io.modelcontextprotocol/clientInfo": info,
                                        "io.modelcontextprotocol/clientCapabilities": {}}}}
        headers = {"MCP-Protocol-Version": MODERN_VERSION, "Mcp-Method": "server/discover"}
    headers.update({"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    return json.dumps(payload).encode("utf-8"), headers


def parse_challenge(value: str) -> tuple[bool, dict]:
    """(has Bearer scheme, auth-params) from a WWW-Authenticate header value."""
    value = value[:MAX_HEADER]
    bearer = bool(re.match(r"\s*bearer\b", value, re.I)) or bool(re.search(r",\s*bearer\b", value, re.I))
    params = {}
    for m in AUTH_PARAM_RE.finditer(value):
        v = m.group(2)
        if v.startswith('"'):
            v = re.sub(r"\\(.)", r"\1", v[1:-1])
        params.setdefault(m.group(1).lower(), v)
    return bearer, params


def well_known_urls(endpoint: str) -> list[str]:
    p = urllib.parse.urlsplit(endpoint)
    root = f"{p.scheme}://{p.netloc}"
    path = p.path.rstrip("/")
    urls = [root + PRM_PATH + path] if path else []
    return urls + [root + PRM_PATH]


def same_origin(a: str, b: str) -> bool:
    pa, pb = urllib.parse.urlsplit(a), urllib.parse.urlsplit(b)
    try:
        return (pa.scheme.lower(), (pa.hostname or "").lower(), pa.port) == \
               (pb.scheme.lower(), (pb.hostname or "").lower(), pb.port)
    except ValueError:
        return False


def _canon(url: str) -> str:
    try:
        p = urllib.parse.urlsplit(url)
    except ValueError:
        return ""
    return f"{p.scheme.lower()}://{p.netloc.lower()}{p.path.rstrip('/')}"


def check_transport(url: str) -> Result:
    p = urllib.parse.urlsplit(url)
    if p.scheme == "https":
        return Result("transport", "pass", "info", "HTTPS")
    if is_loopback(p.hostname or ""):
        return Result("transport", "pass", "info", "plain HTTP on a loopback address (acceptable for local dev)")
    return Result("transport", "fail", "high",
                  f"plain HTTP to non-loopback host {p.hostname!r}: tokens and tool data travel unencrypted; use HTTPS")


def check_metadata(meta_url: str, endpoint: str, timeout: float) -> Result:
    try:
        resp = request("GET", meta_url, {"Accept": "application/json"}, None, timeout)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return Result("resource-metadata", "fail", "medium", f"could not fetch metadata: {getattr(exc, 'reason', exc)}")
    if resp.status != 200:
        return Result("resource-metadata", "fail", "medium", f"metadata URL returned HTTP {resp.status}")
    try:
        doc = json.loads(resp.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return Result("resource-metadata", "fail", "medium", "metadata is not valid JSON")
    if not isinstance(doc, dict):
        return Result("resource-metadata", "fail", "medium", "metadata is not a JSON object")
    problems = []
    resource = doc.get("resource")
    servers = doc.get("authorization_servers")
    if not isinstance(resource, str) or not resource:
        problems.append("missing `resource`")
    if not isinstance(servers, list) or not servers or not all(isinstance(s, str) and s for s in servers):
        problems.append("`authorization_servers` must list at least one authorization server")
    if problems:
        return Result("resource-metadata", "fail", "medium", "; ".join(problems))
    notes = []
    for s in servers:
        try:
            sp = urllib.parse.urlsplit(s)
            host = sp.hostname or ""
        except ValueError:
            return Result("resource-metadata", "fail", "medium", "an authorization server entry is not a valid URL")
        if sp.scheme != "https" and not (sp.scheme == "http" and is_loopback(host)):
            return Result("resource-metadata", "fail", "medium",
                          f"authorization server {_clean(s, 120)!r} is not HTTPS")
    ep = urllib.parse.urlsplit(endpoint)
    if _canon(resource) not in (_canon(endpoint), f"{ep.scheme.lower()}://{ep.netloc.lower()}"):
        return Result("resource-metadata", "warn", "low",
                      f"`resource` {_clean(resource, 120)!r} does not identify this endpoint; clients validating "
                      "RFC 9728 will reject it and tokens may be minted for the wrong audience")
    if not isinstance(doc.get("scopes_supported"), list):
        notes.append("no scopes_supported")
    detail = f"resource and {len(servers)} authorization server(s) present"
    return Result("resource-metadata", "pass", "info", detail + (f" ({', '.join(notes)})" if notes else ""))


def run_probe(url: str, timeout: float, legacy: bool, expect_no_auth: bool, token: str | None,
              allow_cross_host_metadata: bool) -> list[Result]:
    results = [check_transport(url)]
    body, base_headers = mcp_body(legacy)
    loopback = is_loopback(urllib.parse.urlsplit(url).hostname or "")

    # (a) no credentials
    resp = request("POST", url, dict(base_headers), body, timeout)  # connection errors propagate to main()
    meta_url = None
    auth_required = resp.status == 401
    if 200 <= resp.status < 300:
        if expect_no_auth:
            results.append(Result("no-auth", "info", "info",
                                  f"HTTP {resp.status} without a token (--expect-no-auth: local dev only)"))
        else:
            results.append(Result("no-auth", "fail", "high",
                                  f"HTTP {resp.status}: the server answered an MCP request without any credentials"))
    elif resp.status == 401:
        bearer, params = parse_challenge(resp.headers.get("www-authenticate", ""))
        if not bearer:
            results.append(Result("no-auth", "warn", "medium",
                                  "401 without a `WWW-Authenticate: Bearer` challenge; MCP clients cannot start OAuth"))
        else:
            meta_url = params.get("resource_metadata")
            scope = " with scope" if "scope" in params else " (no scope parameter: consider adding one)"
            results.append(Result("no-auth", "pass", "info", f"401 with a Bearer challenge{scope}"))
    elif resp.status == 403:
        results.append(Result("no-auth", "warn", "low",
                              "403 without a token; the spec expects 401 plus a WWW-Authenticate challenge"))
    elif resp.status in (400, 404, 405, 406, 415):
        hint = "" if legacy else "; if this is a pre-2026-07-28 server, re-run with --legacy"
        results.append(Result("no-auth", "warn", "medium",
                              f"HTTP {resp.status}: request rejected before any auth decision, so it is unclear "
                              f"whether credentials are required{hint}"))
    else:
        results.append(Result("no-auth", "warn", "medium", f"unexpected HTTP {resp.status} without a token"))

    # (c) invalid bearer token (random, never a real credential)
    bogus = "probe-invalid-" + secrets.token_urlsafe(24)
    resp = request("POST", url, dict(base_headers, Authorization=f"Bearer {bogus}"), body, timeout)
    if resp.status == 401:
        results.append(Result("invalid-token", "pass", "info", "invalid token rejected with 401"))
    elif 200 <= resp.status < 300:
        if expect_no_auth and not auth_required:
            results.append(Result("invalid-token", "info", "info", f"HTTP {resp.status} (server has no auth)"))
        else:
            results.append(Result("invalid-token", "fail", "high",
                                  f"HTTP {resp.status}: a random bearer token was accepted; tokens are not validated"))
    elif resp.status == 403:
        results.append(Result("invalid-token", "warn", "low",
                              "403 for an invalid token; the spec requires 401 for invalid or expired tokens"))
    else:
        results.append(Result("invalid-token", "info", "info", f"HTTP {resp.status} for an invalid token"))

    # (b) foreign Origin (DNS rebinding defence). Send the real token if given, so auth cannot mask the result.
    headers = dict(base_headers, Origin=FOREIGN_ORIGIN)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    resp = request("POST", url, headers, body, timeout)
    if resp.status == 403:
        results.append(Result("foreign-origin", "pass", "info", "foreign Origin rejected with 403"))
    elif resp.status == 400:
        results.append(Result("foreign-origin", "pass", "low",
                              "foreign Origin rejected with 400; the spec says 403 Forbidden"))
    elif resp.status == 401 and not token:
        results.append(Result("foreign-origin", "info", "info",
                              "401: auth ran before the Origin check, so Origin validation is unverified; "
                              "re-run with --token-env to test it with a valid token"))
    elif 200 <= resp.status < 300:
        sev = "high" if loopback else "medium"
        why = "a web page can drive this local server via DNS rebinding" if loopback else \
            "the spec requires Origin validation on every request"
        results.append(Result("foreign-origin", "fail", sev,
                              f"HTTP {resp.status}: request with Origin {FOREIGN_ORIGIN} was accepted; {why}"))
    else:
        results.append(Result("foreign-origin", "info", "info",
                              f"HTTP {resp.status} for a foreign Origin (expected 403)"))

    # (d) Protected Resource Metadata (RFC 9728)
    if auth_required:
        if meta_url:
            try:
                mp = urllib.parse.urlsplit(meta_url)
                mp.port  # noqa: B018 - raises ValueError on a bad port
            except ValueError:
                mp = urllib.parse.SplitResult("", "", "", "", "")
            if mp.scheme not in ("http", "https") or not mp.netloc:
                results.append(Result("resource-metadata", "fail", "medium",
                                      "resource_metadata in the challenge is not an http(s) URL"))
            elif not same_origin(meta_url, url) and not allow_cross_host_metadata:
                results.append(Result("resource-metadata", "info", "info",
                                      f"metadata is on another host ({_clean(mp.netloc, 80)}); not fetched "
                                      "(SSRF guard). Use --allow-cross-host-metadata to fetch it"))
            else:
                results.append(check_metadata(meta_url, url, timeout))
        else:
            found = None
            for candidate in well_known_urls(url):
                try:
                    r = request("GET", candidate, {"Accept": "application/json"}, None, timeout)
                except (urllib.error.URLError, TimeoutError, OSError):
                    continue
                if r.status == 200:
                    found = candidate
                    break
            if found:
                res = check_metadata(found, url, timeout)
                if res.status == "pass":
                    res.detail += "; found at the well-known URI (resource_metadata in the 401 challenge is preferred)"
                results.append(res)
            else:
                results.append(Result("resource-metadata", "fail", "medium",
                                      "no resource_metadata in the 401 challenge and nothing at the well-known URIs; "
                                      "MCP servers must publish Protected Resource Metadata (RFC 9728)"))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("url", help="the MCP endpoint, e.g. https://mcp.example.com/mcp")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds per request (default 10)")
    parser.add_argument("--legacy", action="store_true",
                        help="probe with a 2025-11-25 `initialize` request instead of `server/discover`")
    parser.add_argument("--expect-no-auth", action="store_true",
                        help="the server intentionally has no auth (local dev); do not fail on that alone")
    parser.add_argument("--token-env", metavar="NAME",
                        help="environment variable holding a VALID token, used only for the Origin check")
    parser.add_argument("--allow-cross-host-metadata", action="store_true",
                        help="fetch a resource_metadata URL even if it is on another host")
    parser.add_argument("--fail-on", choices=["low", "medium", "high"], default="high")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0

    try:
        parts = urllib.parse.urlsplit(args.url)
        parts.port  # noqa: B018 - raises ValueError on a bad port
    except ValueError:
        print("error: invalid URL", file=sys.stderr)
        return 2
    if parts.scheme not in ("http", "https") or not parts.hostname:
        print("error: url must be an http:// or https:// URL with a host", file=sys.stderr)
        return 2
    if parts.username or parts.password:
        print("error: do not put credentials in the URL; use --token-env", file=sys.stderr)
        return 2
    if parts.fragment or len(args.url) > 2048:
        print("error: url must not contain a fragment and must be under 2048 characters", file=sys.stderr)
        return 2
    if not 0 < args.timeout <= 300:
        print("error: --timeout must be between 0 and 300 seconds", file=sys.stderr)
        return 2
    token = None
    if args.token_env:
        token = os.environ.get(args.token_env, "")
        if not token:
            print(f"error: environment variable {args.token_env} is empty or unset", file=sys.stderr)
            return 2
        if CONTROL_RE.search(token):
            print(f"error: {args.token_env} contains control characters", file=sys.stderr)
            return 2

    try:
        results = run_probe(args.url, args.timeout, args.legacy, args.expect_no_auth, token,
                            args.allow_cross_host_metadata)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"error: cannot reach {_clean(args.url)}: {_clean(str(getattr(exc, 'reason', exc)))}", file=sys.stderr)
        return 2

    threshold = SEVERITY[args.fail_on]
    failing = [r for r in results if r.status in ("fail", "warn") and SEVERITY[r.severity] >= threshold]
    if args.json:
        print(json.dumps({"url": args.url, "results": [asdict(r) for r in results], "failing": len(failing)},
                         indent=2))
    else:
        for r in results:
            label = r.status.upper() if r.status in ("pass", "info") else r.severity.upper()
            print(f"{label:6} {r.check:18} {r.detail}")
        print(f"{len(results)} check(s), {len(failing)} finding(s) at or above '{args.fail_on}'")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
