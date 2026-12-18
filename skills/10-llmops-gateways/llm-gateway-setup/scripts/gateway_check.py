#!/usr/bin/env python3
"""Lint a LiteLLM proxy config and smoke-test a running gateway.

Standard library only, Python 3.10+.

  lint CONFIG.yaml            offline checks of the config text (no YAML library needed)
  smoke --base-url URL        live checks against a running gateway (uses the network)

lint findings:
  high    literal-secret        a secret-bearing key has a literal value instead of os.environ/NAME
  high    default-master-key    master_key is the documented example value sk-1234
  high    no-master-key         no master_key: the proxy accepts unauthenticated requests
  medium  wildcard-model        model_name "*" or a provider wildcard passes any model through
  medium  no-fallbacks          no fallbacks configured
  medium  no-timeout            no timeout / request_timeout anywhere
  medium  prompts-in-logs       store_prompts_in_spend_logs is enabled
  low     no-retries            no num_retries
  low     no-database           no database_url: virtual keys and spend tracking are unavailable

smoke checks: liveliness, unauthenticated request rejected, wrong key rejected, key can list models and
sees the alias, one tiny chat completion succeeds. The key is read from an environment variable and is
never printed.

Exit codes: 0 ok, 1 findings at/above --fail-on (lint) or a failed check (smoke), 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

SEVERITY = {"low": 1, "medium": 2, "high": 3}
SECRET_KEYS = {
    "master_key", "api_key", "database_url", "salt_key", "litellm_salt_key", "aws_secret_access_key",
    "aws_access_key_id", "aws_session_token", "api_secret", "client_secret", "password", "token",
    "vertex_credentials", "azure_ad_token", "redis_password",
}
KV_RE = re.compile(r"^\s*(?:-\s+)?([A-Za-z_][\w-]*)\s*:\s*(.*?)\s*$")
TRUE_RE = re.compile(r"^(true|yes|on)$", re.I)
MAX_CONFIG_BYTES = 2_000_000


@dataclass
class Finding:
    severity: str
    rule: str
    line: int
    message: str


def _strip_comment(line: str) -> str:
    """Remove a YAML comment: '#' at line start or preceded by whitespace, outside quotes."""
    quote = None
    for i, ch in enumerate(line):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif ch == "#" and (i == 0 or line[i - 1].isspace()):
            return line[:i]
    return line


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _is_env_ref(value: str) -> bool:
    v = _unquote(value)
    return v.startswith("os.environ/") or bool(re.fullmatch(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", v))


def lint_text(text: str) -> list[Finding]:
    findings: list[Finding] = []
    seen: dict[str, int] = {}
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = _strip_comment(raw)
        m = KV_RE.match(line)
        if not m:
            continue
        key, value = m.group(1).lower(), m.group(2)
        seen.setdefault(key, lineno)
        plain = _unquote(value)
        if key in SECRET_KEYS and plain and plain not in ("null", "~", "|", ">") and not _is_env_ref(value):
            findings.append(Finding("high", "literal-secret", lineno,
                                    f"{key} has a literal value; use os.environ/NAME (value not shown)"))
            if key == "master_key" and plain == "sk-1234":
                findings.append(Finding("high", "default-master-key", lineno,
                                        "master_key is the documented example sk-1234"))
        if key == "model_name" and plain == "*":
            findings.append(Finding("medium", "wildcard-model", lineno, "model_name \"*\" passes any model through"))
        if key == "model" and plain.endswith("/*"):
            findings.append(Finding("medium", "wildcard-model", lineno, f"provider wildcard {plain!r}"))
        if key == "store_prompts_in_spend_logs" and TRUE_RE.match(plain):
            findings.append(Finding("medium", "prompts-in-logs", lineno,
                                    "prompt and response bodies are stored in spend logs"))
    if "master_key" not in seen:
        findings.append(Finding("high", "no-master-key", 0, "no master_key: the proxy accepts any caller"))
    if not ({"fallbacks", "default_fallbacks"} & seen.keys()):
        findings.append(Finding("medium", "no-fallbacks", 0, "no fallbacks: one failing model fails every request"))
    if not ({"timeout", "request_timeout"} & seen.keys()):
        findings.append(Finding("medium", "no-timeout", 0, "no timeout: a hung upstream holds workers"))
    if "num_retries" not in seen:
        findings.append(Finding("low", "no-retries", 0, "no num_retries"))
    if "database_url" not in seen:
        findings.append(Finding("low", "no-database", 0, "no database_url: virtual keys and budgets need a database"))
    findings.sort(key=lambda f: (-SEVERITY[f.severity], f.line, f.rule))
    return findings


def cmd_lint(args: argparse.Namespace) -> int:
    path = Path(args.config)
    try:
        if path.stat().st_size > MAX_CONFIG_BYTES:
            print(f"error: {path} is larger than {MAX_CONFIG_BYTES} bytes", file=sys.stderr)
            return 2
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return 2
    findings = lint_text(text)
    failing = [f for f in findings if SEVERITY[f.severity] >= SEVERITY[args.fail_on]]
    if args.json:
        print(json.dumps({"config": path.as_posix(), "findings": [asdict(f) for f in findings],
                          "failing": len(failing)}, indent=2))
    else:
        for f in findings:
            where = f"line {f.line}" if f.line else "config"
            print(f"{f.severity.upper():6} {f.rule:20} {where:9} {f.message}")
        print(f"{len(findings)} finding(s), {len(failing)} at or above '{args.fail_on}'")
    return 1 if failing else 0


# ---------------------------------------------------------------- smoke

def _request(method: str, url: str, key: str | None, body: dict | None, timeout: float):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - scheme checked by caller
            status, raw = resp.status, resp.read(1_000_000)
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read(100_000)
    elapsed_ms = (time.perf_counter() - start) * 1000
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    return status, payload, elapsed_ms


def run_smoke(base_url: str, key: str, model: str, timeout: float, chat: bool) -> list[dict]:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    results: list[dict] = []

    def check(name: str, fn) -> None:
        try:
            ok, detail = fn()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            ok, detail = False, f"request failed: {getattr(exc, 'reason', exc)}"
        results.append({"check": name, "ok": ok, "detail": detail})

    def liveliness():
        status, _, ms = _request("GET", f"{base}/health/liveliness", None, None, timeout)
        return status == 200, f"HTTP {status} in {ms:.0f} ms"

    def no_auth():
        status, _, _ = _request("GET", f"{base}/v1/models", None, None, timeout)
        if status in (401, 403):
            return True, f"rejected with HTTP {status}"
        return False, f"HTTP {status}: the gateway answered a request without a key"

    def bad_key():
        status, _, _ = _request("GET", f"{base}/v1/models", "sk-invalid-" + secrets.token_hex(8), None, timeout)
        if status in (401, 403):
            return True, f"rejected with HTTP {status}"
        return False, f"HTTP {status}: the gateway answered a request with a wrong key"

    def models():
        status, payload, _ = _request("GET", f"{base}/v1/models", key, None, timeout)
        if status != 200:
            return False, f"HTTP {status} listing models with the provided key"
        ids = [m.get("id") for m in (payload or {}).get("data", []) if isinstance(m, dict)]
        if model not in ids:
            return False, f"alias {model!r} not visible to this key (sees {len(ids)} model(s))"
        return True, f"key sees {len(ids)} model(s) including {model!r}"

    def chat_completion():
        body = {"model": model, "max_tokens": 8,
                "messages": [{"role": "user", "content": "Reply with the single word OK."}]}
        status, payload, ms = _request("POST", f"{base}/v1/chat/completions", key, body, timeout)
        if status != 200:
            err = (payload or {}).get("error") if isinstance(payload, dict) else None
            msg = err.get("message", "")[:200] if isinstance(err, dict) else ""
            return False, f"HTTP {status} {msg}".strip()
        choices = (payload or {}).get("choices") or []
        if not choices or not isinstance(choices[0], dict) or "message" not in choices[0]:
            return False, "200 but no choices[0].message in the response"
        return True, f"completed in {ms:.0f} ms (served by {payload.get('model', '?')})"

    check("liveliness", liveliness)
    check("rejects-no-key", no_auth)
    check("rejects-wrong-key", bad_key)
    check("key-lists-model", models)
    if chat:
        check("chat-completion", chat_completion)
    return results


def cmd_smoke(args: argparse.Namespace) -> int:
    parsed = urllib.parse.urlparse(args.base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        print("error: --base-url must be an http(s) URL", file=sys.stderr)
        return 2
    key = os.environ.get(args.key_env, "")
    if not key:
        print(f"error: set the {args.key_env} environment variable to a virtual key", file=sys.stderr)
        return 2
    if args.timeout <= 0:
        print("error: --timeout must be positive", file=sys.stderr)
        return 2
    results = run_smoke(args.base_url, key, args.model, args.timeout, not args.skip_chat)
    failed = [r for r in results if not r["ok"]]
    if args.json:
        print(json.dumps({"base_url": args.base_url, "results": results, "failed": len(failed)}, indent=2))
    else:
        for r in results:
            print(f"{'PASS' if r['ok'] else 'FAIL'}  {r['check']:18} {r['detail']}")
        print(f"{len(results) - len(failed)}/{len(results)} checks passed")
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_lint = sub.add_parser("lint", help="offline checks of a LiteLLM config file")
    p_lint.add_argument("config")
    p_lint.add_argument("--fail-on", choices=list(SEVERITY), default="high")
    p_lint.add_argument("--json", action="store_true")
    p_smoke = sub.add_parser("smoke", help="live checks against a running gateway")
    p_smoke.add_argument("--base-url", required=True)
    p_smoke.add_argument("--model", required=True, help="alias the key should be able to call")
    p_smoke.add_argument("--key-env", default="GATEWAY_KEY", help="environment variable holding the key")
    p_smoke.add_argument("--timeout", type=float, default=60.0)
    p_smoke.add_argument("--skip-chat", action="store_true", help="skip the chat completion")
    p_smoke.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    return cmd_lint(args) if args.cmd == "lint" else cmd_smoke(args)


if __name__ == "__main__":
    sys.exit(main())
