"""Tests for mcp-server-hardening (probe + local guard) and securing-your-coding-agent (config audit)."""

from __future__ import annotations

import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
HARD = REPO / "skills/11-ai-security/mcp-server-hardening"
CODING = REPO / "skills/11-ai-security/securing-your-coding-agent"


def load(rel_path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / rel_path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


probe = load("skills/11-ai-security/mcp-server-hardening/scripts/mcp_http_probe.py", "mcp_http_probe")
guard_mod = load("skills/11-ai-security/mcp-server-hardening/assets/local_http_guard.py", "local_http_guard")
aud = load("skills/11-ai-security/securing-your-coding-agent/scripts/agent_config_audit.py", "agent_config_audit")

GOOD_TOKEN = "tok-" + "s3cr3t" * 8   # test-only value, >= 32 chars


def run(main, argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


# ------------------------------------------------------------------ stub MCP servers

class _Stub(BaseHTTPRequestHandler):
    mode = "hardened"          # hardened | insecure | dev-guarded | auth-first | no-prm | well-known-only |
    #                            cross-host-prm | bad-prm | redirect
    guard = None
    seen_paths: list = []

    def log_message(self, *args):
        pass

    def _send(self, status, payload=None, headers=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _base(self):
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def do_GET(self):
        self.seen_paths.append(self.path)
        prm = {"resource": self._base() + "/mcp", "authorization_servers": ["https://auth.example.com"],
               "scopes_supported": ["mcp:read"]}
        if self.path == "/.well-known/oauth-protected-resource/mcp" and self.mode in ("hardened", "well-known-only"):
            return self._send(200, prm)
        if self.path == "/.well-known/oauth-protected-resource/mcp" and self.mode == "bad-prm":
            return self._send(200, {"resource": self._base() + "/mcp"})
        self._send(404, {})

    def do_POST(self):
        self.seen_paths.append(self.path)
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        ok = {"jsonrpc": "2.0", "id": 1, "result": {"supportedVersions": ["2026-07-28"], "capabilities": {}}}
        if self.mode == "insecure":
            return self._send(200, ok)
        if self.mode == "redirect":
            return self._send(302, None, {"Location": "/elsewhere"})
        if self.mode in ("hardened", "dev-guarded", "bad-prm"):
            denied = self.guard.check_request(self.headers)
            if denied:
                status, headers = denied
                return self._send(status, None, {k: v for k, v in headers.items() if k != "Content-Length"})
            return self._send(200, ok)
        authed = self.headers.get("Authorization") == f"Bearer {GOOD_TOKEN}"
        if self.mode == "auth-first":
            if not authed:
                return self._send(401, None, {"WWW-Authenticate": 'Bearer resource_metadata="'
                                              + self._base() + '/.well-known/oauth-protected-resource/mcp"'})
            if self.headers.get("Origin"):
                return self._send(403, None)
            return self._send(200, ok)
        challenge = {"no-prm": "Bearer", "well-known-only": 'Bearer realm="mcp"',
                     "cross-host-prm": 'Bearer resource_metadata="http://169.254.169.254/latest/meta-data/"'}[self.mode]
        if not authed:
            return self._send(401, None, {"WWW-Authenticate": challenge})
        if self.headers.get("Origin"):
            return self._send(403, None)
        return self._send(200, ok)


class ProbeTests(unittest.TestCase):
    def serve(self, mode):
        handler = type("H", (_Stub,), {"mode": mode, "seen_paths": []})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        if mode in ("hardened", "bad-prm"):
            handler.guard = guard_mod.LocalGuard(
                port, GOOD_TOKEN, resource_metadata=base + "/.well-known/oauth-protected-resource/mcp")
        elif mode == "dev-guarded":
            handler.guard = guard_mod.LocalGuard(port, None)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return base + "/mcp", handler

    def results(self, argv, env=None):
        with mock.patch.dict(os.environ, env or {}):
            rc, out, err = run(probe.main, argv + ["--json", "--timeout", "10"])
        data = json.loads(out) if out.strip() else {}
        return rc, {r["check"]: r for r in data.get("results", [])}, out, err

    def test_hardened_server_passes(self):
        url, _ = self.serve("hardened")
        rc, res, out, _ = self.results([url])
        self.assertEqual(rc, 0, out)
        self.assertEqual(res["no-auth"]["status"], "pass")
        self.assertEqual(res["invalid-token"]["status"], "pass")
        self.assertEqual(res["foreign-origin"]["status"], "pass")   # guard checks Origin before the token
        self.assertEqual(res["resource-metadata"]["status"], "pass")
        rc, _, _, _ = self.results([url, "--fail-on", "low"])
        self.assertEqual(rc, 0)

    def test_hardened_with_token_never_prints_it(self):
        url, _ = self.serve("hardened")
        rc, res, out, err = self.results([url, "--token-env", "PROBE_TOK"], {"PROBE_TOK": GOOD_TOKEN})
        self.assertEqual(rc, 0, out)
        self.assertEqual(res["foreign-origin"]["status"], "pass")
        self.assertNotIn(GOOD_TOKEN, out + err)
        with mock.patch.dict(os.environ, {"PROBE_TOK": GOOD_TOKEN}):
            _, text_out, text_err = run(probe.main, [url, "--token-env", "PROBE_TOK"])
        self.assertNotIn(GOOD_TOKEN, text_out + text_err)
        self.assertIn("PASS", text_out)

    def test_insecure_server_fails(self):
        url, _ = self.serve("insecure")
        rc, res, out, _ = self.results([url])
        self.assertEqual(rc, 1, out)
        self.assertEqual((res["no-auth"]["status"], res["no-auth"]["severity"]), ("fail", "high"))
        self.assertEqual(res["invalid-token"]["severity"], "high")
        self.assertEqual(res["foreign-origin"]["severity"], "high")   # loopback: DNS rebinding
        self.assertNotIn("resource-metadata", res)

    def test_expect_no_auth_still_requires_origin_check(self):
        url, _ = self.serve("insecure")
        rc, res, _, _ = self.results([url, "--expect-no-auth"])
        self.assertEqual(rc, 1)
        self.assertEqual(res["no-auth"]["status"], "info")
        self.assertEqual(res["invalid-token"]["status"], "info")
        self.assertEqual(res["foreign-origin"]["status"], "fail")
        url, _ = self.serve("dev-guarded")
        rc, res, out, _ = self.results([url, "--expect-no-auth"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(res["foreign-origin"]["status"], "pass")

    def test_auth_before_origin_is_inconclusive_without_token(self):
        url, _ = self.serve("auth-first")
        rc, res, _, _ = self.results([url])
        self.assertEqual(rc, 0)
        self.assertEqual(res["foreign-origin"]["status"], "info")
        rc, res, out, _ = self.results([url, "--token-env", "T"], {"T": GOOD_TOKEN})
        self.assertEqual(res["foreign-origin"]["status"], "pass", out)

    def test_missing_metadata_is_medium(self):
        url, _ = self.serve("no-prm")
        rc, res, _, _ = self.results([url])
        self.assertEqual(rc, 0)                                       # default --fail-on high
        self.assertEqual((res["resource-metadata"]["status"], res["resource-metadata"]["severity"]),
                         ("fail", "medium"))
        rc, _, _, _ = self.results([url, "--fail-on", "medium"])
        self.assertEqual(rc, 1)

    def test_well_known_fallback(self):
        url, handler = self.serve("well-known-only")
        rc, res, _, _ = self.results([url, "--fail-on", "medium"])
        self.assertEqual(rc, 0)
        self.assertEqual(res["resource-metadata"]["status"], "pass")
        self.assertIn("well-known", res["resource-metadata"]["detail"])
        self.assertIn("/.well-known/oauth-protected-resource/mcp", handler.seen_paths)

    def test_bad_metadata_document(self):
        url, _ = self.serve("bad-prm")
        _, res, _, _ = self.results([url])
        self.assertEqual(res["resource-metadata"]["severity"], "medium")
        self.assertIn("authorization_servers", res["resource-metadata"]["detail"])

    def test_cross_host_metadata_not_fetched(self):
        url, _ = self.serve("cross-host-prm")
        start = time.monotonic()
        rc, res, _, _ = self.results([url])
        self.assertLess(time.monotonic() - start, 8)                  # nothing was fetched from 169.254.169.254
        self.assertEqual(rc, 0)
        self.assertEqual(res["resource-metadata"]["status"], "info")
        self.assertIn("SSRF", res["resource-metadata"]["detail"])

    def test_redirects_not_followed(self):
        url, handler = self.serve("redirect")
        _, res, _, _ = self.results([url])
        self.assertIn("302", res["no-auth"]["detail"])
        self.assertNotIn("/elsewhere", handler.seen_paths)

    def test_legacy_initialize_body(self):
        body, headers = probe.mcp_body(legacy=True)
        self.assertEqual(json.loads(body)["method"], "initialize")
        self.assertEqual(headers["MCP-Protocol-Version"], "2025-11-25")
        body, headers = probe.mcp_body(legacy=False)
        self.assertEqual(json.loads(body)["method"], "server/discover")
        self.assertEqual(headers["Mcp-Method"], "server/discover")

    def test_transport_and_helpers(self):
        self.assertEqual(probe.check_transport("http://mcp.example.com/mcp").severity, "high")
        self.assertEqual(probe.check_transport("http://127.0.0.1:3000/mcp").status, "pass")
        self.assertEqual(probe.check_transport("http://[::1]:3000/mcp").status, "pass")
        self.assertEqual(probe.check_transport("https://mcp.example.com/mcp").status, "pass")
        bearer, params = probe.parse_challenge('Bearer resource_metadata="https://x/.well-known/a", scope="a b"')
        self.assertTrue(bearer)
        self.assertEqual(params["scope"], "a b")
        self.assertFalse(probe.parse_challenge('Basic realm="x"')[0])
        self.assertEqual(probe.well_known_urls("https://h.example/p/mcp"),
                         ["https://h.example/.well-known/oauth-protected-resource/p/mcp",
                          "https://h.example/.well-known/oauth-protected-resource"])
        self.assertEqual(probe.well_known_urls("https://h.example"),
                         ["https://h.example/.well-known/oauth-protected-resource"])

    def test_unreachable_and_usage_errors(self):
        self.assertEqual(run(probe.main, ["http://127.0.0.1:9/mcp", "--timeout", "2"])[0], 2)
        self.assertEqual(run(probe.main, ["file:///etc/passwd"])[0], 2)
        self.assertEqual(run(probe.main, ["https://user:pw@h.example/mcp"])[0], 2)
        self.assertEqual(run(probe.main, ["https://h.example/mcp", "--timeout", "0"])[0], 2)
        self.assertEqual(run(probe.main, [])[0], 2)
        with mock.patch.dict(os.environ, {"EMPTY_TOK": ""}):
            self.assertEqual(run(probe.main, ["https://h.example/mcp", "--token-env", "EMPTY_TOK"])[0], 2)


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.g = guard_mod.LocalGuard(8765, GOOD_TOKEN, resource_metadata="http://127.0.0.1:8765/.well-known/x")

    def test_rules(self):
        ok = {"Host": "127.0.0.1:8765", "Authorization": f"Bearer {GOOD_TOKEN}"}
        self.assertIsNone(self.g.check_request(ok))
        self.assertIsNone(self.g.check_request(dict(ok, Origin="http://localhost:8765")))
        self.assertEqual(self.g.check_request(dict(ok, Host="evil.example:8765"))[0], 403)
        self.assertEqual(self.g.check_request(dict(ok, Origin="http://evil.example"))[0], 403)
        status, headers = self.g.check_request({"Host": "127.0.0.1:8765"})
        self.assertEqual(status, 401)
        self.assertIn("resource_metadata=", headers["WWW-Authenticate"])
        self.assertEqual(self.g.check_request(dict(ok, Authorization="Bearer wrong"))[0], 401)
        self.assertEqual(self.g.check_request(dict(ok, Authorization=GOOD_TOKEN))[0], 401)

    def test_rejects_weak_config(self):
        with self.assertRaises(ValueError):
            guard_mod.LocalGuard(8765, "short")
        with self.assertRaises(ValueError):
            guard_mod.LocalGuard(0, None)


# ------------------------------------------------------------------ agent config audit

def write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def rules(self, project, home=None):
        return {(f.severity, f.rule) for f in aud.audit(project, home).findings}

    def test_fixture_findings(self):
        fixture = CODING / "evals/risky-project"
        rules = self.rules(fixture)
        for expected in [("high", "unrestricted-shell"), ("medium", "bypass-permissions"),
                         ("medium", "all-project-mcp-servers"), ("high", "literal-secret"),
                         ("medium", "unpinned-mcp-package"), ("high", "plaintext-remote-mcp"),
                         ("high", "codex-no-guardrails"), ("medium", "gemini-trusted-mcp"),
                         ("high", "gemini-shell-allowed"), ("medium", "broad-shell-allow"),
                         ("low", "webfetch-allowed")]:
            self.assertIn(expected, rules)
        rc, out, _ = run(aud.main, [str(fixture)])
        self.assertEqual(rc, 1)
        for secret in ("fake-openai-key", "fake-pat-not-a-real", "fake-search-key"):
            self.assertNotIn(secret, out)
        findings = aud.audit(fixture, None).findings
        unpinned = {f.where for f in findings if f.rule == "unpinned-mcp-package"}
        self.assertNotIn("mcpServers.github", unpinned)               # pinned @1.4.2
        self.assertNotIn("mcpServers.pinned", unpinned)               # cursor, pinned
        self.assertFalse([f for f in findings if f.file == "project:.cursor/mcp.json"])  # ${env:} is a reference

    def test_safe_settings_asset_is_clean(self):
        shutil.copy(CODING / "assets/claude-settings.safe.json", self.tmp / "settings.json")
        write(self.tmp, ".claude/settings.json", (self.tmp / "settings.json").read_text(encoding="utf-8"))
        write(self.tmp, ".env", "DB_PASSWORD=SUPERSECRETVALUE123\n")
        write(self.tmp, ".env.example", "DB_PASSWORD=\n")
        findings = aud.audit(self.tmp, None).findings
        self.assertEqual([(f.rule, f.file) for f in findings], [("secret-file-in-workspace", "project:.env")])
        rc, out, _ = run(aud.main, [str(self.tmp), "--fail-on", "medium"])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("SUPERSECRETVALUE", out)

    def test_env_file_without_deny(self):
        write(self.tmp, ".claude/settings.json", '{"permissions": {"allow": ["Bash(npm run test *)"]}}')
        write(self.tmp, ".env.local", "API_TOKEN=abc\n")
        rules = self.rules(self.tmp)
        self.assertIn(("medium", "secrets-not-denied"), rules)
        self.assertNotIn(("medium", "broad-shell-allow"), rules)
        write(self.tmp, ".claude/settings.local.json", '{"permissions": {"deny": ["Read(./.env.*)"]}}')
        self.assertNotIn(("medium", "secrets-not-denied"), self.rules(self.tmp))

    def test_no_claude_config_only_reports_presence(self):
        write(self.tmp, ".env", "X=1\n")
        write(self.tmp, "server.pem", "not a real key\n")
        self.assertEqual(self.rules(self.tmp), {("low", "secret-file-in-workspace")})

    def test_claude_allow_rules(self):
        cases = {"Bash(python *)": True, "Bash(python3:*)": True, "Bash(node -e *)": True, "Bash(npx *)": True,
                 "Bash(python -m pytest *)": False, "Bash(npm run lint)": False, "Bash(curl:*)": True,
                 "Bash(curl https://api.example.com/health)": False, "Bash(git push *)": True,
                 "Bash(git push)": True, "Bash(git status)": False, "PowerShell(Get-ChildItem *)": False}
        for rule, flagged in cases.items():
            a = aud.Auditor()
            a.claude_settings({"permissions": {"allow": [rule]}}, "t", user_file=False)
            self.assertEqual(any(f.rule == "broad-shell-allow" for f in a.findings), flagged, rule)
        for rule in ("Bash", "Bash(*)", "PowerShell", "PowerShell(*)"):
            a = aud.Auditor()
            a.claude_settings({"permissions": {"allow": [rule]}}, "t", user_file=False)
            self.assertEqual([f.severity for f in a.findings], ["high"], rule)

    def test_home_configs(self):
        home = self.tmp / "home"
        project = self.tmp / "proj"
        project.mkdir()
        write(home, ".claude/settings.json",
              '{"permissions": {"defaultMode": "bypassPermissions"}, "skipDangerousModePermissionPrompt": true}')
        write(home, ".claude.json", json.dumps({"projects": {"/x": {"mcpServers": {
            "gh": {"command": "npx", "args": ["-y", "gh-mcp@2.0.0"], "env": {"GITHUB_TOKEN": "fake-home-token-0000"}}}}},
            "mcpServers": {"remote": {"type": "http", "url": "http://10.0.0.5/mcp"}}}))
        write(home, ".codex/config.toml", 'approval_policy = "never"\nsandbox_mode = "workspace-write"\n')
        write(home, ".codex/yolo.config.toml", 'sandbox_mode = "danger-full-access"\n')
        rules = self.rules(project, home)
        for expected in [("high", "bypass-permissions"), ("medium", "skip-bypass-prompt"),
                         ("medium", "literal-secret"), ("high", "plaintext-remote-mcp"),
                         ("low", "codex-never-approve"), ("high", "codex-no-guardrails")]:
            self.assertIn(expected, rules)
        rc, out, _ = run(aud.main, [str(project), "--home", str(home), "--json"])
        self.assertEqual(rc, 1)
        self.assertNotIn("fake-home-token", out)
        self.assertIn("home:.codex/yolo.config.toml", json.loads(out)["files_scanned"])

    def test_codex_profiles_and_network(self):
        write(self.tmp, ".codex/config.toml",
              'approval_policy = "on-request"\n[profiles.ci]\napproval_policy = "never"\n'
              'sandbox_mode = "danger-full-access"\n[sandbox_workspace_write]\nnetwork_access = true\n')
        findings = aud.audit(self.tmp, None).findings
        self.assertIn(("codex-no-guardrails", "profiles.ci.approval_policy"), {(f.rule, f.where) for f in findings})
        self.assertIn("codex-sandbox-network", {f.rule for f in findings})

    def test_vscode_and_gemini(self):
        write(self.tmp, ".vscode/settings.json", '{\n  // comment\n  "chat.tools.global.autoApprove": true,\n}\n')
        write(self.tmp, ".vscode/mcp.json", '{"servers": {"x": {"command": "uvx", "args": ["mcp-x"]}}}')
        write(self.tmp, ".gemini/settings.json",
              '{"general": {"defaultApprovalMode": "auto_edit"}, "security": {"folderTrust": {"enabled": false}},'
              ' "tools": {"allowed": ["run_shell_command(git status)"]}}')
        rules = self.rules(self.tmp)
        self.assertIn(("high", "vscode-global-autoapprove"), rules)
        self.assertIn(("medium", "unpinned-mcp-package"), rules)
        self.assertIn(("low", "gemini-auto-edit"), rules)
        self.assertIn(("low", "gemini-folder-trust-off"), rules)
        self.assertNotIn(("high", "gemini-shell-allowed"), rules)    # prefixed command is scoped

    def test_unpinned_package(self):
        up = aud.unpinned_package
        self.assertEqual(up("npx", ["-y", "pkg"]), "pkg")
        self.assertIsNone(up("npx", ["-y", "pkg@1.2.3"]))
        self.assertIsNone(up("npx", ["-y", "@scope/pkg@1.0.0-beta.1"]))
        self.assertEqual(up("npx", ["-y", "pkg@latest"]), "pkg@latest")
        self.assertEqual(up("npx", ["-y", "pkg@^1.2.0"]), "pkg@^1.2.0")
        self.assertIsNone(up("npx", ["--package=pkg@2.0.0", "pkg-bin"]))
        self.assertIsNone(up(r"C:\Program Files\nodejs\npx.cmd", ["-y", "pkg@1.0.0"]))
        self.assertIsNone(up("npx", ["./local-server.js"]))
        self.assertIsNone(up("uvx", ["pkg==1.2.3"]))
        self.assertIsNone(up("uvx", ["--from", "pkg==1.2.3", "pkg-cmd"]))
        self.assertIsNone(up("uvx", ["mcp-server-fetch@2025.1.17"]))
        self.assertEqual(up("uvx", ["--python", "3.12", "pkg"]), "pkg")
        self.assertEqual(up("uvx", ["git+https://github.com/o/r"]), "git+https://github.com/o/r")
        self.assertIsNone(up("uvx", ["git+https://github.com/o/r@v1.0"]))
        self.assertEqual(up("pipx", ["run", "pkg"]), "pkg")
        self.assertEqual(up("pnpm", ["dlx", "pkg"]), "pkg")
        self.assertEqual(up("docker", ["run", "-i", "ghcr.io/o/img:latest"]), "ghcr.io/o/img:latest")
        self.assertIsNone(up("node", ["server.js"]))

    def test_literal_secret_heuristic(self):
        s = aud.is_literal_secret
        self.assertTrue(s("API_KEY", "abcdefgh12345"))
        self.assertTrue(s("Authorization", "Bearer abcdefgh12345"))
        self.assertFalse(s("Authorization", "Bearer ${TOKEN}"))
        self.assertFalse(s("API_TOKEN", "${env:API_TOKEN}"))
        self.assertFalse(s("API_TOKEN", "$API_TOKEN"))
        self.assertFalse(s("API_TOKEN", "<your-token>"))
        self.assertFalse(s("LOG_LEVEL", "debug-verbose"))
        self.assertFalse(s("API_KEY", "short"))

    def test_jsonc(self):
        text = '{\n "a": "http://x//y", // c\n /* b */ "b": [1, 2,],\n "c": "x,}",\n}'
        self.assertEqual(json.loads(aud.strip_jsonc(text)), {"a": "http://x//y", "b": [1, 2], "c": "x,}"})

    def test_mini_toml_matches_tomllib(self):
        text = (CODING / "evals/risky-project/.codex/config.toml").read_text(encoding="utf-8")
        text += ('\n[mcp_servers."quoted.name"]\ncommand = "npx" # trailing # comment\n'
                 "args = ['-y', \"a#b@1.0.0\"]\n[[things]]\nx = 1\n[[things]]\nx = 2\n"
                 'nested.key = "v"\nesc = "q\\"#"\n')
        mini = aud.mini_toml(text)
        self.assertEqual(mini["mcp_servers"]["search"]["args"], ["example-search-mcp"])
        self.assertEqual(mini["mcp_servers"]["quoted.name"]["args"], ["-y", "a#b@1.0.0"])
        self.assertEqual(mini["things"][1]["nested"]["key"], "v")
        self.assertEqual(mini["things"][1]["esc"], 'q"#')
        if aud._tomllib is not None:
            self.assertEqual(mini, aud._tomllib.loads(text))

    def test_python310_toml_fallback(self):
        fixture = CODING / "evals/risky-project"
        with mock.patch.object(aud, "_tomllib", None):
            rules = self.rules(fixture)
        self.assertIn(("high", "codex-no-guardrails"), rules)
        self.assertIn(("high", "literal-secret"), rules)

    def test_unparseable_and_usage(self):
        write(self.tmp, ".mcp.json", "{not json")
        self.assertEqual(self.rules(self.tmp), {("low", "unparseable-config")})
        self.assertEqual(run(aud.main, [str(self.tmp)])[0], 0)
        self.assertEqual(run(aud.main, [str(self.tmp / "missing")])[0], 2)
        self.assertEqual(run(aud.main, [str(self.tmp), "--home", str(self.tmp / "nope")])[0], 2)
        self.assertEqual(run(aud.main, ["--fail-on", "critical"])[0], 2)


if __name__ == "__main__":
    unittest.main()
