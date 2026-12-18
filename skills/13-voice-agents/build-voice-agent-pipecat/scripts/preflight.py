#!/usr/bin/env python3
"""Preflight checks for the local Pipecat voice bot, before you open the browser.

Checks:
  1. Python version is supported by pipecat-ai (3.11+).
  2. pipecat-ai is installed, and reports its version (the bot was written for 1.19.x).
  3. The optional extras the bot imports are importable (faster_whisper, kokoro_onnx, aiortc, onnxruntime).
  4. Ollama answers at OLLAMA_BASE_URL and the OLLAMA_MODEL has been pulled.
  5. The runner port (default 7860) is free on localhost.

Usage:
    python preflight.py [--ollama-url http://localhost:11434/v1] [--model llama3.2:3b] [--port 7860] [--json]

Only contacts the Ollama URL you give it (localhost by default). Exit 0 if every check passes, 1 otherwise.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import json
import os
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

EXTRAS = {
    "faster_whisper": "pipecat-ai[whisper]",
    "kokoro_onnx": "pipecat-ai[kokoro]",
    "aiortc": "pipecat-ai[webrtc]",
    "onnxruntime": "pipecat-ai[silero]",
}
TESTED_MAJOR_MINOR = (1, 19)


def check_python(version=sys.version_info) -> dict:
    ok = tuple(version[:2]) >= (3, 11)
    return {"check": "python", "ok": ok, "detail": f"{version[0]}.{version[1]}" + ("" if ok else " (need 3.11+)")}


def check_pipecat() -> dict:
    try:
        ver = importlib.metadata.version("pipecat-ai")
    except importlib.metadata.PackageNotFoundError:
        return {"check": "pipecat-ai", "ok": False, "detail": "not installed: pip install -r requirements.txt"}
    parts = ver.split(".")
    try:
        major_minor = (int(parts[0]), int(parts[1]))
    except (ValueError, IndexError):
        major_minor = None
    note = "" if major_minor == TESTED_MAJOR_MINOR else f" (bot written for {TESTED_MAJOR_MINOR[0]}.{TESTED_MAJOR_MINOR[1]}.x; check the changelog)"
    return {"check": "pipecat-ai", "ok": True, "detail": ver + note}


def check_extras(find_spec=importlib.util.find_spec) -> list[dict]:
    out = []
    for module, extra in EXTRAS.items():
        ok = find_spec(module) is not None
        out.append({"check": f"import {module}", "ok": ok, "detail": "ok" if ok else f"missing: install {extra}"})
    return out


def _ollama_root(base_url: str) -> str:
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"not an http(s) URL: {base_url!r}")
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[: -len("/v1")]
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def model_matches(wanted: str, available: list[str]) -> bool:
    """Ollama lists 'llama3.2:3b'; a bare name means ':latest'."""
    want = wanted if ":" in wanted else wanted + ":latest"
    return want in available or wanted in available


def check_ollama(base_url: str, model: str, opener=urllib.request.urlopen, timeout: float = 3.0) -> list[dict]:
    try:
        root = _ollama_root(base_url)
    except ValueError as exc:
        return [{"check": "ollama", "ok": False, "detail": str(exc)}]
    try:
        with opener(root + "/api/tags", timeout=timeout) as resp:  # scan:allow network-in-script local Ollama health check
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return [{"check": "ollama", "ok": False,
                 "detail": f"no answer at {root} ({exc}); start it with `ollama serve`"}]
    names = [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)]
    found = model_matches(model, names)
    return [{"check": "ollama", "ok": True, "detail": f"up at {root}, {len(names)} model(s)"},
            {"check": f"model {model}", "ok": found,
             "detail": "pulled" if found else f"not pulled: run `ollama pull {model}`"}]


def check_port(port: int, host: str = "127.0.0.1") -> dict:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        in_use = s.connect_ex((host, port)) == 0
    return {"check": f"port {port}", "ok": not in_use,
            "detail": "free" if not in_use else "in use: stop the other process or run with --port"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"))
    parser.add_argument("--model", default=os.getenv("OLLAMA_MODEL", "llama3.2:3b"))
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    results = [check_python(), check_pipecat(), *check_extras(), *check_ollama(args.ollama_url, args.model),
               check_port(args.port)]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"[{'ok' if r['ok'] else 'FAIL':>4}] {r['check']}: {r['detail']}")
        print("ready: python assets/bot.py, then open http://localhost:%d" % args.port if all(r["ok"] for r in results)
              else "fix the FAIL lines above, then run preflight again")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
