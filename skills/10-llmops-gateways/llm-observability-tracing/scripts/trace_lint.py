#!/usr/bin/env python3
"""Lint exported LLM traces against the OpenTelemetry GenAI semantic conventions, and find leaked data.

Standard library only, Python 3.10+, no network.

Input (auto-detected per line, JSON Lines or one JSON document):
  * OTLP JSON, e.g. the OpenTelemetry Collector file exporter: {"resourceSpans": [...]} per line
  * flat spans: {"name": "...", "attributes": {"gen_ai.operation.name": "chat", ...}, "status": "error"}

A span is a GenAI span when it has any gen_ai.* attribute. Findings:
  high    secret-in-span        an attribute value looks like an API key, token or private key
  medium  pii-in-span           an attribute value contains an email address, card number (Luhn) or US SSN
  medium  missing-operation     no gen_ai.operation.name
  medium  missing-model         inference span without gen_ai.request.model
  medium  missing-provider      inference span without gen_ai.provider.name (or the deprecated gen_ai.system)
  medium  missing-usage         successful inference span without gen_ai.usage.input_tokens/output_tokens
  medium  bad-usage             a token count is not a non-negative integer
  low     deprecated-attribute  gen_ai.system, gen_ai.usage.prompt_tokens/completion_tokens, gen_ai.prompt/completion
  low     content-captured      prompt/response content is recorded (needs a retention policy)

Values are never printed: findings name the span, attribute and pattern only.
Exit codes: 0 ok, 1 findings at/above --fail-on, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

SEVERITY = {"low": 1, "medium": 2, "high": 3}
INFERENCE_OPS = {"chat", "text_completion", "generate_content", "embeddings"}
CONTENT_ATTRS = {"gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions",
                 "gen_ai.prompt", "gen_ai.completion", "gen_ai.tool.call.arguments", "gen_ai.tool.call.result"}
DEPRECATED = {
    "gen_ai.system": "gen_ai.provider.name",
    "gen_ai.usage.prompt_tokens": "gen_ai.usage.input_tokens",
    "gen_ai.usage.completion_tokens": "gen_ai.usage.output_tokens",
    "gen_ai.prompt": "gen_ai.input.messages",
    "gen_ai.completion": "gen_ai.output.messages",
}
MAX_VALUE_CHARS = 100_000
MAX_LINE_BYTES = 50_000_000

SECRET_PATTERNS = [
    ("api-key-sk", re.compile(r"\bsk-[A-Za-z0-9_-]{20,200}")),
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{22,255})")),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,200}")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")),
    ("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{20,500}=*")),
]
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}\b")
CARD_RE = re.compile(r"(?<![\d-])\d(?:[ -]?\d){12,18}(?![\d-])")
SSN_RE = re.compile(r"(?<!\d)(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}(?!\d)")


@dataclass
class Finding:
    severity: str
    rule: str
    span: str
    detail: str


@dataclass
class Span:
    name: str
    attributes: dict
    error: bool


def _otlp_value(v):
    if not isinstance(v, dict):
        return v
    if "stringValue" in v:
        return v["stringValue"]
    if "intValue" in v:  # OTLP JSON encodes 64-bit ints as strings
        try:
            return int(v["intValue"])
        except (TypeError, ValueError):
            return v["intValue"]
    if "doubleValue" in v:
        return v["doubleValue"]
    if "boolValue" in v:
        return v["boolValue"]
    if "arrayValue" in v:
        return [_otlp_value(x) for x in (v["arrayValue"] or {}).get("values", [])]
    if "kvlistValue" in v:
        return {kv.get("key"): _otlp_value(kv.get("value")) for kv in (v["kvlistValue"] or {}).get("values", [])}
    if "bytesValue" in v:
        return v["bytesValue"]
    return None


def _otlp_spans(doc: dict) -> list[Span]:
    spans = []
    for rs in doc.get("resourceSpans") or []:
        for ss in (rs or {}).get("scopeSpans") or (rs or {}).get("instrumentationLibrarySpans") or []:
            for sp in (ss or {}).get("spans") or []:
                attrs = {a.get("key"): _otlp_value(a.get("value")) for a in sp.get("attributes") or []
                         if isinstance(a, dict)}
                code = (sp.get("status") or {}).get("code")
                spans.append(Span(str(sp.get("name", "?")), attrs, code in (2, "STATUS_CODE_ERROR")))
    return spans


def _flat_span(doc: dict) -> Span:
    attrs = doc.get("attributes")
    if not isinstance(attrs, dict):
        raise ValueError("flat span needs an 'attributes' object")
    status = doc.get("status")
    error = (isinstance(status, str) and status.lower() == "error") or \
        (isinstance(status, dict) and status.get("code") in (2, "STATUS_CODE_ERROR", "ERROR", "error"))
    return Span(str(doc.get("name", "?")), attrs, bool(error))


def parse(text: str) -> list[Span]:
    stripped = text.strip()
    if not stripped:
        return []
    docs = []
    try:
        whole = json.loads(stripped)
        docs = whole if isinstance(whole, list) else [whole]
    except json.JSONDecodeError:
        for lineno, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                docs.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"line {lineno}: invalid JSON ({exc.msg})") from None
    spans: list[Span] = []
    for doc in docs:
        if not isinstance(doc, dict):
            raise ValueError("each record must be a JSON object")
        if "resourceSpans" in doc:
            spans.extend(_otlp_spans(doc))
        else:
            spans.append(_flat_span(doc))
    return spans


def _luhn_ok(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2 == 1:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _strings(value, depth: int = 0):
    if depth > 20:
        return
    if isinstance(value, str):
        yield value[:MAX_VALUE_CHARS]
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, depth + 1)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v, depth + 1)


def leak_findings(span: Span) -> list[Finding]:
    out = []
    for key, value in span.attributes.items():
        secret_hits, pii_hits = set(), set()
        for s in _strings(value):
            for label, rx in SECRET_PATTERNS:
                if rx.search(s):
                    secret_hits.add(label)
            if EMAIL_RE.search(s):
                pii_hits.add("email")
            if SSN_RE.search(s):
                pii_hits.add("us-ssn")
            for m in CARD_RE.finditer(s):
                digits = re.sub(r"\D", "", m.group())
                if 13 <= len(digits) <= 19 and _luhn_ok(digits):
                    pii_hits.add("card-number")
                    break
        if secret_hits:
            out.append(Finding("high", "secret-in-span", span.name, f"{key}: {', '.join(sorted(secret_hits))}"))
        if pii_hits:
            out.append(Finding("medium", "pii-in-span", span.name, f"{key}: {', '.join(sorted(pii_hits))}"))
    return out


def _is_count(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def schema_findings(span: Span) -> list[Finding]:
    a, name, out = span.attributes, span.name, []
    op = a.get("gen_ai.operation.name")
    if not op:
        out.append(Finding("medium", "missing-operation", name, "no gen_ai.operation.name"))
    inference = op in INFERENCE_OPS
    if inference and not a.get("gen_ai.provider.name") and not a.get("gen_ai.system"):
        out.append(Finding("medium", "missing-provider", name, "no gen_ai.provider.name"))
    for old, new in DEPRECATED.items():
        if old in a:
            out.append(Finding("low", "deprecated-attribute", name, f"{old} -> use {new}"))
    if inference and not a.get("gen_ai.request.model"):
        out.append(Finding("medium", "missing-model", name, "no gen_ai.request.model"))
    usage_keys = ["gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens",
                  "gen_ai.usage.prompt_tokens", "gen_ai.usage.completion_tokens"]
    for k in usage_keys:
        if k in a and not _is_count(a[k]):
            out.append(Finding("medium", "bad-usage", name, f"{k} is not a non-negative integer"))
    if inference and not span.error:
        has_in = "gen_ai.usage.input_tokens" in a or "gen_ai.usage.prompt_tokens" in a
        has_out = "gen_ai.usage.output_tokens" in a or "gen_ai.usage.completion_tokens" in a
        missing = [k for k, ok in (("input_tokens", has_in), ("output_tokens", has_out or op == "embeddings"))
                   if not ok]
        if missing:
            out.append(Finding("medium", "missing-usage", name, "no gen_ai.usage." + " / ".join(missing)))
    content = sorted(CONTENT_ATTRS & a.keys())
    if content:
        out.append(Finding("low", "content-captured", name, ", ".join(content)))
    return out


def lint(spans: list[Span]) -> tuple[list[Finding], dict]:
    findings: list[Finding] = []
    genai = [s for s in spans if any(str(k).startswith("gen_ai.") for k in s.attributes)]
    for s in spans:
        findings.extend(leak_findings(s))
    for s in genai:
        findings.extend(schema_findings(s))
    inference = [s for s in genai if s.attributes.get("gen_ai.operation.name") in INFERENCE_OPS]
    complete = 0
    for s in inference:
        rules = {f.rule for f in schema_findings(s)}
        if not rules & {"missing-model", "missing-provider", "missing-usage", "bad-usage"}:
            complete += 1
    summary = {
        "spans": len(spans),
        "genai_spans": len(genai),
        "inference_spans": len(inference),
        "inference_complete": complete,
        "by_rule": dict(Counter(f.rule for f in findings)),
    }
    findings.sort(key=lambda f: (-SEVERITY[f.severity], f.rule, f.span))
    return findings, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("traces", help="OTLP JSON / JSON Lines file of spans")
    parser.add_argument("--fail-on", choices=list(SEVERITY), default="high")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    path = Path(args.traces)
    try:
        if path.stat().st_size > MAX_LINE_BYTES:
            print(f"error: {path} is larger than {MAX_LINE_BYTES} bytes; split it", file=sys.stderr)
            return 2
        spans = parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"error: {path}: {exc}", file=sys.stderr)
        return 2
    if not spans:
        print(f"error: {path} contains no spans", file=sys.stderr)
        return 2
    findings, summary = lint(spans)
    failing = [f for f in findings if SEVERITY[f.severity] >= SEVERITY[args.fail_on]]
    if args.json:
        print(json.dumps({"summary": summary, "findings": [asdict(f) for f in findings],
                          "failing": len(failing)}, indent=2))
    else:
        for f in findings:
            print(f"{f.severity.upper():6} {f.rule:21} {f.span[:40]:40} {f.detail}")
        print(f"{summary['spans']} span(s), {summary['genai_spans']} GenAI, "
              f"{summary['inference_complete']}/{summary['inference_spans']} inference spans complete "
              f"(model, provider, usage)")
        print(f"{len(findings)} finding(s), {len(failing)} at or above '{args.fail_on}'")
    return 1 if failing else 0


if __name__ == "__main__":
    sys.exit(main())
