"""Request guard for a LOCAL Streamable HTTP MCP server (standard library only, Python 3.10+).

Copy this file into your server and call `check_request()` before you parse the JSON-RPC body. It applies the
transport rules of the MCP specification (revision 2026-07-28) that matter most for a server on a developer
machine:

  * Host header must name the loopback address you bound to   -> 403  (DNS rebinding)
  * Origin header, when present, must be on your allowlist     -> 403  (spec: MUST validate Origin, 403 if invalid)
  * Authorization: Bearer <token> must match, compared in constant time -> 401 with a WWW-Authenticate challenge

Bind the listening socket to 127.0.0.1 (never 0.0.0.0) and generate the token at start-up
(`secrets.token_urlsafe(32)`), handing it to the client through its config or environment, never a URL.
A local token is a shared secret, not OAuth: for a remote server use OAuth 2.1 with audience-checked tokens.

Example with http.server:

    guard = LocalGuard(port=8765, token=os.environ["MY_MCP_TOKEN"])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            denied = guard.check_request(self.headers)
            if denied:
                status, headers = denied
                self.send_response(status)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                return
            ...  # parse and handle the JSON-RPC request

    ThreadingHTTPServer(("127.0.0.1", 8765), Handler).serve_forever()
"""

from __future__ import annotations

import hmac
from typing import Mapping, Optional, Tuple

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


class LocalGuard:
    def __init__(self, port: int, token: Optional[str], extra_origins: Tuple[str, ...] = (),
                 resource_metadata: Optional[str] = None) -> None:
        if not 0 < port < 65536:
            raise ValueError("port must be 1-65535")
        if token is not None and len(token) < 32:
            raise ValueError("use a random token of at least 32 characters (secrets.token_urlsafe(32))")
        self.token = token
        self.allowed_hosts = {f"{h}:{port}" for h in LOOPBACK_HOSTS}
        self.allowed_origins = {f"http://{h}:{port}" for h in LOOPBACK_HOSTS} | set(extra_origins)
        self.resource_metadata = resource_metadata

    def check_request(self, headers: Mapping[str, str]) -> Optional[Tuple[int, dict]]:
        """Return None if the request may proceed, else (HTTP status, response headers)."""
        host = (headers.get("Host") or "").strip().lower()
        if host not in self.allowed_hosts:
            return 403, {"Content-Length": "0"}
        origin = headers.get("Origin")
        if origin is not None and origin.strip().lower() not in self.allowed_origins:
            return 403, {"Content-Length": "0"}
        if self.token is None:
            return None
        auth = headers.get("Authorization") or ""
        scheme, _, presented = auth.partition(" ")
        if scheme.lower() != "bearer" or not hmac.compare_digest(presented.strip().encode(), self.token.encode()):
            challenge = "Bearer"
            if self.resource_metadata:
                challenge += f' resource_metadata="{self.resource_metadata}"'
            return 401, {"WWW-Authenticate": challenge, "Content-Length": "0"}
        return None
