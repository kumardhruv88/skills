#!/usr/bin/env python3
"""Benchmark a local LLM server: time to first token, tokens per second, end-to-end latency, p50/p95.

Standard library only, Python 3.10+. Talks to ONE server you name, on loopback by default:

  --api openai   POST {base-url}/chat/completions with stream=true (llama-server, Ollama /v1, vLLM,
                 SGLang, LM Studio ...). Reads Server-Sent Events ("data: {...}" lines, "data: [DONE]").
                 Output tokens come from the final usage chunk (stream_options.include_usage), else from
                 llama.cpp's "timings.predicted_n", else from the number of content chunks (marked approx).
  --api ollama   POST {base-url}/api/generate with stream=true. Reads newline-delimited JSON; the final
                 object ("done": true) carries eval_count and eval_duration (nanoseconds), so the server's
                 own decode rate is eval_count / eval_duration x 1e9.

Measured per request (client clock): TTFT = first non-empty token text; decode tokens/s = (tokens - 1) /
(last token time - first token time); e2e latency. Summary: p50/p95 of each, and aggregate output
tokens/s over the wall-clock time of the run. A warm-up request (not counted) loads the model first.

Safety: refuses hosts that are not loopback (127.0.0.0/8, ::1, localhost) unless --allow-remote; ignores
HTTP(S)_PROXY settings and does not follow redirects, so requests cannot leave the machine by accident. An
API key is read from the environment variable named by --api-key-env and never printed.

Exit codes: 0 all requests succeeded, 1 any request failed, 2 usage error.
"""

from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

MAX_LINE = 1024 * 1024          # one SSE/NDJSON line
MAX_BODY = 16 * 1024 * 1024     # one streamed response
MAX_REQUESTS = 1000
MAX_CONCURRENCY = 64
MAX_TOKENS = 32768
DEFAULT_PROMPT = "Write a short paragraph about the history of the bicycle."


class UsageError(ValueError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # a redirect becomes an HTTPError instead of a request to another host


OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())


@dataclass
class Result:
    ok: bool
    error: str = ""
    ttft_s: float | None = None
    e2e_s: float | None = None
    output_tokens: int | None = None
    tokens_source: str = ""
    decode_tps: float | None = None
    server_decode_tps: float | None = None
    prompt_tokens: int | None = None
    extra: dict = field(default_factory=dict)


def is_loopback_host(host: str) -> bool:
    host = (host or "").strip("[]").lower()
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_url(url: str, allow_remote: bool) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise UsageError("--base-url must be an http:// or https:// URL with a host")
    if parsed.username or parsed.password:
        raise UsageError("do not put credentials in --base-url; use --api-key-env")
    if not allow_remote and not is_loopback_host(parsed.hostname):
        raise UsageError(f"refusing non-loopback host {parsed.hostname!r}; pass --allow-remote for a server you "
                         "own and are allowed to load-test")
    return url.rstrip("/")


def percentile(values: list[float], q: float) -> float | None:
    """Linear interpolation between closest ranks (the numpy default)."""
    if not values:
        return None
    xs = sorted(values)
    pos = (len(xs) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def iter_lines(resp):
    total = 0
    while True:
        line = resp.readline(MAX_LINE + 1)
        if not line:
            return
        total += len(line)
        if len(line) > MAX_LINE or total > MAX_BODY:
            raise ValueError("response too large")
        yield line.decode("utf-8", errors="replace").strip()


def _post(url: str, payload: dict, headers: dict, timeout: float):
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    return OPENER.open(req, timeout=timeout)


def _finish(res: Result, start: float, first: float | None, last: float | None, chunks: int) -> Result:
    end = time.perf_counter()
    res.e2e_s = end - start
    if first is None:
        res.ok, res.error = False, "no tokens received"
        return res
    res.ttft_s = first - start
    if res.output_tokens is None:
        res.output_tokens, res.tokens_source = chunks, "chunks (approx)"
    if res.output_tokens and res.output_tokens > 1 and last is not None and last > first:
        res.decode_tps = (res.output_tokens - 1) / (last - first)
    return res


def bench_openai(base: str, model: str, prompt: str, max_tokens: int, headers: dict, timeout: float) -> Result:
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": max_tokens,
               "temperature": 0, "stream": True, "stream_options": {"include_usage": True}}
    res = Result(ok=True)
    start = time.perf_counter()
    first = last = None
    chunks = 0
    with _post(base + "/chat/completions", payload, headers, timeout) as resp:
        for line in iter_lines(resp):
            if not line.startswith("data:"):
                continue                      # blank lines, comments (": ping"), event: lines
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                raise ValueError("malformed SSE data line") from None
            if not isinstance(obj, dict):
                continue
            if "error" in obj:
                raise ValueError("server sent an error event")
            choices = obj.get("choices")
            for choice in choices if isinstance(choices, list) else []:
                delta = choice.get("delta") if isinstance(choice, dict) else None
                if not isinstance(delta, dict):
                    continue
                text = delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning")
                if isinstance(text, str) and text:
                    now = time.perf_counter()
                    first = first if first is not None else now
                    last = now
                    chunks += 1
            usage = obj.get("usage")
            if isinstance(usage, dict) and isinstance(usage.get("completion_tokens"), int):
                res.output_tokens, res.tokens_source = usage["completion_tokens"], "usage"
                if isinstance(usage.get("prompt_tokens"), int):
                    res.prompt_tokens = usage["prompt_tokens"]
            timings = obj.get("timings")
            if isinstance(timings, dict):
                if res.tokens_source != "usage" and isinstance(timings.get("predicted_n"), int):
                    res.output_tokens, res.tokens_source = timings["predicted_n"], "timings"
                tps = timings.get("predicted_per_second")
                if isinstance(tps, (int, float)) and not isinstance(tps, bool) and math.isfinite(tps):
                    res.server_decode_tps = float(tps)
    return _finish(res, start, first, last, chunks)


def bench_ollama(base: str, model: str, prompt: str, max_tokens: int, headers: dict, timeout: float) -> Result:
    payload = {"model": model, "prompt": prompt, "stream": True,
               "options": {"num_predict": max_tokens, "temperature": 0}}
    res = Result(ok=True)
    start = time.perf_counter()
    first = last = None
    chunks = 0
    with _post(base + "/api/generate", payload, headers, timeout) as resp:
        for line in iter_lines(resp):
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                raise ValueError("malformed NDJSON line") from None
            if not isinstance(obj, dict):
                continue
            if obj.get("error"):
                raise ValueError("server returned an error object")
            text = obj.get("response") or obj.get("thinking")   # thinking models stream "thinking" first
            if isinstance(text, str) and text:
                now = time.perf_counter()
                first = first if first is not None else now
                last = now
                chunks += 1
            if obj.get("done") is True:
                ec, ed = obj.get("eval_count"), obj.get("eval_duration")
                if isinstance(ec, int) and not isinstance(ec, bool):
                    res.output_tokens, res.tokens_source = ec, "eval_count"
                    if isinstance(ed, int) and not isinstance(ed, bool) and ed > 0:
                        res.server_decode_tps = ec / ed * 1e9
                pc = obj.get("prompt_eval_count")
                if isinstance(pc, int) and not isinstance(pc, bool):
                    res.prompt_tokens = pc
                ld = obj.get("load_duration")
                if isinstance(ld, int) and not isinstance(ld, bool):
                    res.extra["load_s"] = ld / 1e9
                break
    return _finish(res, start, first, last, chunks)


def one(fn, *args) -> Result:
    try:
        return fn(*args)
    except urllib.error.HTTPError as exc:
        return Result(ok=False, error=f"HTTP {exc.code}")
    except (urllib.error.URLError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return Result(ok=False, error=f"request failed: {type(reason).__name__}")
    except http.client.HTTPException as exc:
        return Result(ok=False, error=f"bad HTTP response: {type(exc).__name__}")
    except ValueError as exc:
        return Result(ok=False, error=str(exc))


def summarise(results: list[Result], wall_s: float) -> dict:
    ok = [r for r in results if r.ok]

    def stats(values):
        vals = [v for v in values if v is not None]
        return {"p50": percentile(vals, 50), "p95": percentile(vals, 95), "n": len(vals)}

    tokens = sum(r.output_tokens or 0 for r in ok)
    return {"requests": len(results), "ok": len(ok), "failed": len(results) - len(ok),
            "ttft_s": stats([r.ttft_s for r in ok]), "e2e_s": stats([r.e2e_s for r in ok]),
            "decode_tps": stats([r.decode_tps for r in ok]),
            "server_decode_tps": stats([r.server_decode_tps for r in ok]),
            "output_tokens": tokens, "wall_s": wall_s,
            "aggregate_output_tps": tokens / wall_s if wall_s > 0 else None,
            "token_sources": sorted({r.tokens_source for r in ok if r.tokens_source}),
            "errors": sorted({r.error for r in results if not r.ok})}


def _fmt(v, unit="", digits=2):
    return "n/a" if v is None else f"{v:.{digits}f}{unit}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--api", choices=["openai", "ollama"], default="openai")
    p.add_argument("--base-url", help="default: http://127.0.0.1:11434/v1 (openai) or http://127.0.0.1:11434 "
                                      "(ollama); llama-server: http://127.0.0.1:PORT/v1")
    p.add_argument("--model", required=True)
    p.add_argument("--prompt", default=DEFAULT_PROMPT)
    p.add_argument("--max-tokens", type=int, default=128)
    p.add_argument("--requests", type=int, default=5, help="measured requests (default 5)")
    p.add_argument("--concurrency", type=int, default=1, help="requests in flight at once (default 1)")
    p.add_argument("--warmup", type=int, default=1, help="unmeasured requests first, to load the model")
    p.add_argument("--timeout", type=float, default=300.0, help="seconds per request")
    p.add_argument("--api-key-env", help="name of an environment variable holding a bearer token")
    p.add_argument("--allow-remote", action="store_true", help="allow a non-loopback host you own")
    p.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        base = args.base_url or ("http://127.0.0.1:11434/v1" if args.api == "openai" else "http://127.0.0.1:11434")
        base = check_url(base, args.allow_remote)
        if not args.model.strip():
            raise UsageError("--model is empty")
        if not args.prompt.strip() or len(args.prompt) > 100_000:
            raise UsageError("--prompt must be 1-100000 characters")
        if not 0 < args.max_tokens <= MAX_TOKENS:
            raise UsageError(f"--max-tokens must be between 1 and {MAX_TOKENS}")
        if not 0 < args.requests <= MAX_REQUESTS:
            raise UsageError(f"--requests must be between 1 and {MAX_REQUESTS}")
        if not 0 < args.concurrency <= MAX_CONCURRENCY:
            raise UsageError(f"--concurrency must be between 1 and {MAX_CONCURRENCY}")
        if not 0 <= args.warmup <= 10:
            raise UsageError("--warmup must be between 0 and 10")
        if not math.isfinite(args.timeout) or not 0 < args.timeout <= 3600:
            raise UsageError("--timeout must be between 0 and 3600 seconds")
        headers = {}
        if args.api_key_env:
            key = os.environ.get(args.api_key_env, "")
            if not key:
                raise UsageError(f"environment variable {args.api_key_env} is empty or unset")
            headers["Authorization"] = f"Bearer {key}"
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    fn = bench_openai if args.api == "openai" else bench_ollama
    call = (base, args.model, args.prompt, args.max_tokens, headers, args.timeout)
    warm = [one(fn, *call) for _ in range(args.warmup)]
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        results = list(pool.map(lambda _: one(fn, *call), range(args.requests)))
    wall = time.perf_counter() - start
    summary = summarise(results, wall)
    summary.update({"api": args.api, "model": args.model, "concurrency": args.concurrency,
                    "max_tokens": args.max_tokens, "warmup_failed": sum(not r.ok for r in warm)})
    if args.json:
        print(json.dumps({"summary": summary, "results": [asdict(r) for r in results]}, indent=2))
    else:
        print(f"{args.api} model={args.model} requests={summary['requests']} concurrency={args.concurrency} "
              f"max_tokens={args.max_tokens}")
        print(f"  ok {summary['ok']}, failed {summary['failed']}"
              + (f" ({'; '.join(summary['errors'])})" if summary["errors"] else ""))
        for key, label, unit in (("ttft_s", "TTFT", " s"), ("e2e_s", "latency", " s"),
                                 ("decode_tps", "decode (client)", " tok/s"),
                                 ("server_decode_tps", "decode (server)", " tok/s")):
            st = summary[key]
            print(f"  {label:16} p50 {_fmt(st['p50'], unit)}  p95 {_fmt(st['p95'], unit)}  (n={st['n']})")
        print(f"  aggregate output {_fmt(summary['aggregate_output_tps'], ' tok/s')} over {summary['wall_s']:.2f} s; "
              f"token counts from {', '.join(summary['token_sources']) or 'n/a'}")
        if summary["warmup_failed"]:
            print("  warning: the warm-up request failed")
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
