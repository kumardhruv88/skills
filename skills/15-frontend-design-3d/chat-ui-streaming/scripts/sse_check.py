#!/usr/bin/env python3
"""Validate a captured Server-Sent Events stream against the WHATWG HTML "Server-sent events" parsing rules.

    curl -N https://your-api.example/stream > capture.sse      # capture once (any tool)
    python sse_check.py capture.sse                             # report events and problems
    python sse_check.py capture.sse --openai --json             # also check OpenAI-style data: [DONE] streams

Parsing follows the spec's "interpreting an event stream" algorithm:
  * UTF-8 only; one leading BOM is stripped; lines end in CRLF, LF or CR.
  * blank line -> dispatch; ':' first -> comment; 'field: value' splits on the first colon and drops ONE
    leading space from the value; a line with no colon is a field name with an empty value.
  * data appends value + LF (multi-line data joins with LF; the final LF is removed on dispatch);
    event sets the type (default "message"); id sets the last event ID unless it contains NUL;
    retry is used only if it is all ASCII digits; any other field is ignored.
  * an empty data buffer dispatches nothing; an event with no blank line before end of stream is discarded.

Problems reported:
  error    invalid UTF-8, retry not ASCII digits, id containing NUL, event lost at end of stream,
           (--openai) data that is not JSON, events after [DONE], missing [DONE]
  warning  unknown field names (ignored by browsers: often a typo or indentation), mixed line endings,
           field lines with leading whitespace, events with event/id but no data (never dispatched)

Exit codes: 0 = clean (warnings allowed unless --strict), 1 = errors, 2 = usage/input error.
Python 3.10+, standard library only, no network.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024
MAX_ISSUES = 200
MAX_EVENTS_LISTED = 50
KNOWN = {"event", "data", "id", "retry"}
LINE_RE = re.compile(r"\r\n|\r|\n")


class InputError(ValueError):
    pass


def split_lines(text: str) -> tuple[list[str], bool, set[str]]:
    """Return (lines, ended_with_terminator, terminator kinds)."""
    lines, kinds, pos = [], set(), 0
    for m in LINE_RE.finditer(text):
        lines.append(text[pos:m.start()])
        kinds.add(m.group())
        pos = m.end()
    tail = text[pos:]
    if tail:
        lines.append(tail)
    return lines, not tail, kinds


def parse(raw: bytes, openai: bool = False) -> dict:
    issues: list[dict] = []

    def issue(level: str, line: int, msg: str) -> None:
        if len(issues) < MAX_ISSUES:
            issues.append({"level": level, "line": line, "message": msg})

    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        issue("error", 0, f"not valid UTF-8 at byte {e.start} (SSE streams must be UTF-8); decoded with replacement")
        text = raw.decode("utf-8", errors="replace")
    lines, _terminated, kinds = split_lines(text)
    if len(kinds) > 1:
        issue("warning", 0, f"mixed line endings {sorted(repr(k) for k in kinds)}; valid but suggests a proxy "
                            "or concatenation bug")

    events, comments, retry, last_id = [], 0, None, ""
    data_buf, type_buf, started, has_fields = "", "", None, False
    done_at = None

    def dispatch(line_no: int) -> None:
        nonlocal data_buf, type_buf, started, has_fields, done_at
        if data_buf == "":
            if has_fields:
                issue("warning", started or line_no, "event block with no data field: browsers dispatch nothing")
        else:
            data = data_buf[:-1] if data_buf.endswith("\n") else data_buf
            ev = {"type": type_buf or "message", "data": data, "id": last_id, "line": started}
            events.append(ev)
            if openai:
                if done_at is not None:
                    issue("error", started, "event after data: [DONE]")
                if data.strip() == "[DONE]":
                    done_at = started
                else:
                    try:
                        json.loads(data)
                    except json.JSONDecodeError as e:
                        issue("error", started, f"data is not JSON ({e.msg}); a chunk may be split across events")
        data_buf, type_buf, started, has_fields = "", "", None, False

    for n, line in enumerate(lines, 1):
        if line == "":
            dispatch(n)
            continue
        if line.startswith(":"):
            comments += 1
            continue
        name, sep, value = line.partition(":")
        if sep and value.startswith(" "):
            value = value[1:]
        if started is None:
            started = n
        has_fields = True
        if name == "data":
            data_buf += value + "\n"
        elif name == "event":
            type_buf = value
        elif name == "id":
            if "\x00" in value:
                issue("error", n, "id contains NUL: the field is ignored")
            else:
                last_id = value
        elif name == "retry":
            if value.isascii() and value.isdigit():
                retry = int(value)
            else:
                issue("error", n, f"retry {value[:40]!r} is not ASCII digits: ignored")
        else:
            stripped = name.strip()
            if stripped in KNOWN:
                issue("warning", n, f"field {name!r} has surrounding whitespace: browsers ignore it")
            elif name.lower() in KNOWN:
                issue("warning", n, f"field {name!r}: names are case-sensitive, ignored")
            else:
                issue("warning", n, f"unknown field {name[:40]!r}: ignored")

    if data_buf:
        issue("error", len(lines), "stream ends without a blank line: the last event is discarded by browsers")
    if openai and done_at is None:
        issue("error", len(lines), "no data: [DONE] terminator (stream truncated or not OpenAI-style)")

    errors = sum(i["level"] == "error" for i in issues)
    warnings = sum(i["level"] == "warning" for i in issues)
    return {"lines": len(lines), "events": len(events), "comments": comments, "retry_ms": retry,
            "last_event_id": last_id, "done_seen": done_at is not None,
            "event_types": sorted({e["type"] for e in events}),
            "multiline_data_events": sum("\n" in e["data"] for e in events),
            "errors": errors, "warnings": warnings, "issues": issues,
            "events_sample": events[:MAX_EVENTS_LISTED]}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Validate a captured text/event-stream against the WHATWG SSE rules.")
    ap.add_argument("file", help="captured stream ('-' for stdin)")
    ap.add_argument("--openai", action="store_true", help="expect JSON data events terminated by data: [DONE]")
    ap.add_argument("--strict", action="store_true", help="warnings also give exit 1")
    ap.add_argument("--json", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        if a.file == "-":
            raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        else:
            p = Path(a.file)
            if not p.is_file():
                raise InputError(f"not found: {a.file}")
            with p.open("rb") as fh:
                raw = fh.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise InputError(f"input exceeds {MAX_BYTES} bytes")
        if not raw:
            raise InputError("empty input")
    except (InputError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    r = parse(raw, openai=a.openai)
    failed = r["errors"] > 0 or (a.strict and r["warnings"] > 0)
    r["pass"] = not failed
    if a.json:
        print(json.dumps(r, indent=2))
    else:
        print(f"{r['lines']} lines, {r['events']} events ({', '.join(r['event_types']) or 'none'}), "
              f"{r['comments']} comments, {r['multiline_data_events']} multi-line data, retry={r['retry_ms']}, "
              f"last id={r['last_event_id']!r}" + (f", [DONE] seen={r['done_seen']}" if a.openai else ""))
        for e in r["events_sample"][:10]:
            preview = e["data"].replace("\n", "\\n")
            print(f"  line {e['line']}: {e['type']}: {preview[:70]}")
        for i in r["issues"]:
            print(f"  {i['level'].upper():7} line {i['line']}: {i['message']}")
        print("PASS" if not failed else "FAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
