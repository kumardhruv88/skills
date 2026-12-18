#!/usr/bin/env python3
"""Audit RAG chunks for the defects that silently hurt retrieval, and chunk Markdown with a structure-aware baseline.

Subcommands
  audit  chunks.jsonl   one JSON object per line: {"id", "doc_id", "text", "metadata": {...}}
           python chunk_audit.py audit chunks.jsonl --target-tokens 400 \
                  --require metadata.section_path,metadata.tenant_id,metadata.acl_principals
         Reports:
           - size distribution in characters and APPROXIMATE tokens (chars/4 and a word-piece estimate; real
             tokenizers differ by model and language, so use these for shape, not for exact limits)
           - too_small / too_large chunks against the target (defaults: target/4 and target*2)
           - mid_sentence_start / mid_sentence_end, trailing_heading, orphan_heading (chunk is only a heading)
           - broken_table (pipe-table rows without their header separator: the table was split),
             split_code_block (odd number of ``` fences)
           - duplicate (same normalised text) and near_duplicate (word 5-shingle Jaccard >= --near-dup)
           - extraction artefacts: hyphenation across line breaks, repeated header/footer lines across a
             document's chunks, ligature / replacement / mojibake characters, non-printable character ratio
           - missing_metadata (fields named with --require, dotted paths), duplicate_id, empty
         Exit 1 when any error-class issue is present (missing_metadata, duplicate_id, empty, broken_table,
         split_code_block) or the share of chunks with any issue exceeds --max-issue-rate.

  chunk  doc.md         reference structure-aware recursive chunker (Markdown or plain text):
           python chunk_audit.py chunk doc.md --doc-id handbook --target-tokens 300 --overlap-tokens 40 \
                  --meta-json '{"tenant_id": "acme", "acl_principals": ["group:staff"]}' --out chunks.jsonl
         Headings -> paragraphs -> sentences -> words. Never splits inside a fenced code block; tables are
         kept whole, or split by rows with the header repeated when larger than the maximum. Sentence-level
         overlap inside a section only. Each chunk keeps its heading path in metadata.section_path and a
         contextual header in metadata.context_header (prepend it to the text with --prepend-header).

Exit codes: 0 = ok, 1 = audit found problems, 2 = usage/input error. Python 3.10+, standard library only.
No network access; input files are only read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

MAX_FILE_BYTES = 200 * 1024 * 1024
MAX_LINE_BYTES = 4 * 1024 * 1024
MAX_CHUNKS = 500_000
MAX_DOC_BYTES = 50 * 1024 * 1024
MAX_EXAMPLES = 20
BUCKET_CAP = 500  # skip near-dup candidate buckets larger than this (boilerplate; exact dups caught separately)

ERROR_ISSUES = ("missing_metadata", "duplicate_id", "empty", "broken_table", "split_code_block")
TOKEN_NOTE = ("token counts are approximate: chars/4 and a word-piece heuristic; check real limits with the "
              "embedding model's own tokenizer")


class InputError(ValueError):
    pass


# ---------------------------------------------------------------- token estimates

_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af"
TOKEN_RE = re.compile(rf"([{_CJK}])|(\w+)|([^\w\s])")


def wordpiece_estimate(text: str) -> int:
    """Rough sub-word count: short ASCII words ~1 piece, long ones ~len/4, non-ASCII words ~len/3, CJK 1/char."""
    n = 0
    for cjk, word, punct in TOKEN_RE.findall(text):
        if cjk or punct:
            n += 1
        elif word.isascii():
            n += 1 if len(word) <= 6 else math.ceil(len(word) / 4)
        else:
            n += max(1, math.ceil(len(word) / 3))
    return n


def chars4_estimate(text: str) -> int:
    return math.ceil(len(text) / 4)


def est_tokens(text: str) -> int:
    return wordpiece_estimate(text)


# ---------------------------------------------------------------- shared Markdown patterns

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
HEADING_RE = re.compile(r"^ {0,3}(#{1,6})[ \t]+(\S.*)$")
NUMBERED_HEADING_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){0,4}\.?[ \t]+[A-Z]")
TABLE_ROW_RE = re.compile(r"^\s*\|")
TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
LIST_RE = re.compile(r"^\s*(?:[-*+]|\d{1,3}[.)])\s+")
HYPHEN_RE = re.compile(r"[^\W\d_]{2}-\n[ \t]{0,8}[a-z]{2}")
MOJIBAKE_RE = re.compile(r"Ã[\x80-\xbf]|â€|Â[\s\xa0]")
SENT_END = set(".!?。！？…:;\"'”’)]»`")
LIGATURES = set("\ufb00\ufb01\ufb02\ufb03\ufb04\ufb05\ufb06")
ALLOWED_CF = {"\u200c", "\u200d"}  # ZWNJ / ZWJ are legitimate in several scripts


def heading_title(line: str) -> str | None:
    if len(line) > 300:
        return None
    m = HEADING_RE.match(line)
    if not m:
        return None
    return m.group(2).rstrip().rstrip("#").rstrip() or None


# ---------------------------------------------------------------- audit: loading

def _is_str(v) -> bool:
    return isinstance(v, str)


def _reject_constant(c: str):
    raise InputError(f"non-finite number {c} is not allowed")


def load_chunks(path: str) -> list[dict]:
    p = Path(path)
    try:
        size = p.stat().st_size
    except OSError as e:
        raise InputError(f"{path}: {e.strerror or e}") from None
    if size > MAX_FILE_BYTES:
        raise InputError(f"{path}: larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
    chunks = []
    with p.open(encoding="utf-8-sig", newline="") as f:
        for lineno, raw in enumerate(f, 1):
            if len(raw) > MAX_LINE_BYTES:
                raise InputError(f"{path}:{lineno}: line longer than {MAX_LINE_BYTES} characters")
            raw = raw.strip()
            if not raw:
                continue
            if len(chunks) >= MAX_CHUNKS:
                raise InputError(f"{path}: more than {MAX_CHUNKS} chunks")
            try:
                obj = json.loads(raw, parse_constant=_reject_constant)
            except (json.JSONDecodeError, ValueError) as e:
                if isinstance(e, InputError):
                    raise InputError(f"{path}:{lineno}: {e}") from None
                raise InputError(f"{path}:{lineno}: invalid JSON ({getattr(e, 'msg', e)})") from None
            if not isinstance(obj, dict):
                raise InputError(f"{path}:{lineno}: each line must be a JSON object")
            for key in ("id", "doc_id"):
                if not _is_str(obj.get(key)) or not obj[key].strip():
                    raise InputError(f"{path}:{lineno}: {key!r} must be a non-empty string")
            if not _is_str(obj.get("text")):
                raise InputError(f"{path}:{lineno}: 'text' must be a string")
            meta = obj.get("metadata", {})
            if meta is None:
                meta = {}
            if not isinstance(meta, dict):
                raise InputError(f"{path}:{lineno}: 'metadata' must be an object")
            obj["metadata"] = meta
            obj["_line"] = lineno
            chunks.append(obj)
    if not chunks:
        raise InputError(f"{path}: no chunks")
    return chunks


def get_path(obj: dict, dotted: str):
    cur = obj
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


# ---------------------------------------------------------------- audit: checks

def _lines(text: str) -> list[str]:
    return [ln for ln in text.splitlines() if ln.strip()]


def _is_heading_line(line: str) -> bool:
    s = line.strip()
    if heading_title(s):
        return True
    return bool(NUMBERED_HEADING_RE.match(s)) and len(s.split()) <= 10 and s[-1] not in ".!?"


def structural_issues(text: str) -> list[str]:
    out = []
    lines = _lines(text)
    if not lines:
        return out
    fences = sum(1 for ln in text.splitlines() if FENCE_RE.match(ln))
    if fences % 2:
        out.append("split_code_block")
    if all(_is_heading_line(ln) for ln in lines) and len(lines) <= 3:
        out.append("orphan_heading")
        return out
    # tables: every run of pipe rows needs a header separator row
    run, runs = [], []
    for ln in text.splitlines():
        if TABLE_ROW_RE.match(ln):
            run.append(ln)
        elif run:
            runs.append(run)
            run = []
    if run:
        runs.append(run)
    if any(not any(TABLE_SEP_RE.match(r) for r in rr) for rr in runs):
        out.append("broken_table")
    first, last = lines[0].strip(), lines[-1].strip()
    special_first = (_is_heading_line(first) or TABLE_ROW_RE.match(first) or FENCE_RE.match(first)
                     or LIST_RE.match(first))
    if not special_first:
        c = first[0]
        if (c.isalpha() and c.islower()) or c in ",;)]}":
            out.append("mid_sentence_start")
    if _is_heading_line(last):
        out.append("trailing_heading")
    elif not (TABLE_ROW_RE.match(last) or FENCE_RE.match(last) or LIST_RE.match(last) or last[-1] in SENT_END):
        out.append("mid_sentence_end")
    return out


def artefact_issues(text: str, max_nonprintable: float) -> list[str]:
    out = []
    if HYPHEN_RE.search(text):
        out.append("hyphenation_artifact")
    if any(ch in LIGATURES for ch in text) or "\ufffd" in text or MOJIBAKE_RE.search(text):
        out.append("encoding_artifact")
    if text:
        bad = 0
        for ch in text:
            if ch in "\n\r\t":
                continue
            cat = unicodedata.category(ch)
            if cat in ("Cc", "Co", "Cs", "Cn") or (cat == "Cf" and ch not in ALLOWED_CF):
                bad += 1
        if bad / len(text) > max_nonprintable:
            out.append("nonprintable_chars")
    return out


WORD_RE = re.compile(r"\w+")


def shingles(text: str, n: int = 5) -> frozenset:
    words = WORD_RE.findall(text.lower())
    if not words:
        return frozenset()
    if len(words) < n:
        grams = [" ".join(words)]
    else:
        grams = [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]
    return frozenset(int.from_bytes(hashlib.blake2b(g.encode("utf-8"), digest_size=8).digest(), "big")
                     for g in grams)


def find_duplicates(chunks: list[dict], threshold: float, k: int = 4):
    exact, near = [], []
    seen: dict[str, str] = {}
    sets, index = [], defaultdict(list)
    for i, c in enumerate(chunks):
        norm = " ".join(c["text"].lower().split())
        if not norm:
            sets.append(frozenset())
            continue
        h = hashlib.sha1(norm.encode("utf-8")).hexdigest()
        if h in seen:
            exact.append((seen[h], c["id"]))
            sets.append(frozenset())  # already reported as exact
            continue
        seen[h] = c["id"]
        s = shingles(c["text"])
        sets.append(s)
        for v in sorted(s)[:k]:
            index[v].append(i)
    pairs = set()
    for members in index.values():
        if len(members) < 2 or len(members) > BUCKET_CAP:
            continue
        for a in range(len(members)):
            for b in range(a + 1, len(members)):
                pairs.add((members[a], members[b]))
    for a, b in sorted(pairs):
        sa, sb = sets[a], sets[b]
        if not sa or not sb:
            continue
        j = len(sa & sb) / len(sa | sb)
        if j >= threshold:
            near.append((chunks[a]["id"], chunks[b]["id"], round(j, 3)))
    return exact, near


def boilerplate_lines(chunks: list[dict], min_share: float) -> dict[str, list[str]]:
    """Short lines (digits normalised) that repeat across many chunks of one document: page headers/footers."""
    by_doc = defaultdict(list)
    for c in chunks:
        by_doc[c["doc_id"]].append(c)
    found: dict[str, list[str]] = {}
    for doc, cs in by_doc.items():
        if len(cs) < 3:
            continue
        counts: Counter = Counter()
        for c in cs:
            ctx = str(c["metadata"].get("context_header", "")).strip().lower()
            keys = set()
            for ln in _lines(c["text"]):
                s = ln.strip()
                if len(s) > 100 or _is_heading_line(s) or TABLE_ROW_RE.match(s) or FENCE_RE.match(s):
                    continue
                if sum(ch.isalpha() for ch in s) < 3 or s.lower() == ctx:
                    continue
                keys.add(re.sub(r"\d+", "#", " ".join(s.lower().split())))
            counts.update(keys)
        need = max(3, math.ceil(min_share * len(cs)))
        lines = sorted(k for k, n in counts.items() if n >= need)
        if lines:
            found[doc] = lines
    return found


def percentiles(values: list[int]) -> dict:
    v = sorted(values)

    def q(p):
        return v[min(len(v) - 1, max(0, math.ceil(p * len(v)) - 1))]
    return {"min": v[0], "p10": q(0.10), "p50": q(0.50), "p90": q(0.90), "max": v[-1],
            "mean": round(sum(v) / len(v), 1)}


def audit(chunks: list[dict], target: int, min_tokens: int, max_tokens: int, require: list[str],
          near_dup: float, max_nonprintable: float, boiler_share: float, max_issue_rate: float) -> dict:
    issues: dict[str, list[str]] = defaultdict(list)
    per_chunk: dict[str, set] = defaultdict(set)

    def flag(name, cid):
        if name not in per_chunk[cid]:
            per_chunk[cid].add(name)
            issues[name].append(cid)

    ids = Counter(c["id"] for c in chunks)
    wp, c4, chars = [], [], []
    for c in chunks:
        cid, text = c["id"], c["text"]
        if ids[cid] > 1:
            flag("duplicate_id", cid)
        missing = [r for r in require if get_path(c, r) in (None, "", [], {})]
        if missing:
            flag("missing_metadata", cid)
        if not text.strip():
            flag("empty", cid)
            continue
        t = wordpiece_estimate(text)
        wp.append(t)
        c4.append(chars4_estimate(text))
        chars.append(len(text))
        if t < min_tokens:
            flag("too_small", cid)
        if t > max_tokens:
            flag("too_large", cid)
        for name in structural_issues(text) + artefact_issues(text, max_nonprintable):
            flag(name, cid)
    exact, near = find_duplicates(chunks, near_dup)
    for _, b in exact:
        flag("duplicate", b)
    for _, b, _ in near:
        flag("near_duplicate", b)
    boiler = boilerplate_lines(chunks, boiler_share)
    if boiler:
        for c in chunks:
            lines = boiler.get(c["doc_id"])
            if lines:
                norm = {re.sub(r"\d+", "#", " ".join(ln.strip().lower().split())) for ln in _lines(c["text"])}
                if norm & set(lines):
                    flag("repeated_header_footer", c["id"])
    with_issue = sum(1 for c in {c["id"] for c in chunks} if per_chunk.get(c))
    n = len({c["id"] for c in chunks})
    rate = with_issue / n
    errors = {k: len(v) for k, v in issues.items() if k in ERROR_ISSUES}
    ok = not errors and rate <= max_issue_rate
    return {
        "chunks": len(chunks), "docs": len({c["doc_id"] for c in chunks}),
        "settings": {"target_tokens": target, "min_tokens": min_tokens, "max_tokens": max_tokens,
                     "require": require, "near_dup_jaccard": near_dup, "max_issue_rate": max_issue_rate},
        "token_estimate_note": TOKEN_NOTE,
        "sizes": ({"tokens_wordpiece_est": percentiles(wp), "tokens_chars_div4": percentiles(c4),
                   "chars": percentiles(chars)} if wp else {}),
        "issues": {k: len(v) for k, v in sorted(issues.items())},
        "examples": {k: v[:MAX_EXAMPLES] for k, v in sorted(issues.items())},
        "duplicate_pairs": [list(p) for p in exact[:50]],
        "near_duplicate_pairs": [list(p) for p in near[:50]],
        "repeated_lines": boiler,
        "chunks_with_issues": with_issue, "issue_rate": round(rate, 4),
        "error_issues": errors, "pass": ok,
    }


def render_audit(r: dict) -> str:
    out = [f"{r['chunks']} chunks from {r['docs']} document(s). Note: {r['token_estimate_note']}."]
    s = r["sizes"]
    if s:
        for k in ("tokens_wordpiece_est", "tokens_chars_div4", "chars"):
            d = s[k]
            out.append(f"  {k:22} min {d['min']:>6}  p10 {d['p10']:>6}  p50 {d['p50']:>6}  "
                       f"p90 {d['p90']:>6}  max {d['max']:>6}  mean {d['mean']:>8}")
    st = r["settings"]
    out.append(f"Target {st['target_tokens']} tokens (too small < {st['min_tokens']}, too large > {st['max_tokens']}).")
    if r["issues"]:
        out.append("Issues (chunk count, examples):")
        for k, v in r["issues"].items():
            tag = "ERROR" if k in ERROR_ISSUES else "warn "
            out.append(f"  {tag} {k:24} {v:>6}  {', '.join(r['examples'][k][:5])}")
    else:
        out.append("No issues found.")
    for doc, lines in r["repeated_lines"].items():
        out.append(f"Repeated lines in {doc} (likely page headers/footers): {'; '.join(lines[:5])}")
    for a, b, j in r["near_duplicate_pairs"][:10]:
        out.append(f"Near-duplicate: {a} ~ {b} (Jaccard {j})")
    out.append(f"{r['chunks_with_issues']} chunk(s) with issues ({r['issue_rate']:.1%}, limit "
               f"{st['max_issue_rate']:.1%}). {'PASS' if r['pass'] else 'FAIL'}")
    return "\n".join(out)


# ---------------------------------------------------------------- chunker

ABBREV = {"e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr.", "prof.", "fig.", "no.", "approx.", "cf.",
          "st.", "inc.", "ltd.", "jr.", "sr."}
SENT_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])")


def split_sentences(text: str) -> list[str]:
    parts = [p for p in SENT_SPLIT_RE.split(text) if p and p.strip()]
    out: list[str] = []
    for p in parts:
        if out:
            prev_last = out[-1].split()[-1].lower() if out[-1].split() else ""
            if prev_last in ABBREV or re.fullmatch(r"[A-Za-z]\.", prev_last):
                out[-1] = out[-1] + " " + p.strip()
                continue
        out.append(p.strip())
    return out


def split_words(text: str, size: int) -> list[str]:
    words, out, cur, cur_t = text.split(), [], [], 0
    for w in words:
        t = wordpiece_estimate(w)
        if cur and cur_t + t > size:
            out.append(" ".join(cur))
            cur, cur_t = [], 0
        cur.append(w)
        cur_t += t
    if cur:
        out.append(" ".join(cur))
    return out


def parse_blocks(text: str) -> tuple[str | None, list[dict]]:
    """Blocks with kind code/table/para, line span and the heading path they sit under."""
    lines = text.splitlines()
    blocks, path, title = [], [], None
    i, para, para_start = 0, [], 0

    def flush_para(end):
        nonlocal para
        if para:
            blocks.append({"kind": "para", "text": "\n".join(para), "start": para_start, "end": end,
                           "path": [t for _, t in path]})
            para = []

    while i < len(lines):
        line = lines[i]
        m = FENCE_RE.match(line)
        if m:
            flush_para(i)
            marker = m.group(1)
            j = i + 1
            while j < len(lines):
                m2 = FENCE_RE.match(lines[j])
                if m2 and m2.group(1)[0] == marker[0] and len(m2.group(1)) >= len(marker) \
                        and not lines[j].strip()[len(m2.group(1)):].strip():
                    break
                j += 1
            end = min(j, len(lines) - 1)
            blocks.append({"kind": "code", "text": "\n".join(lines[i:end + 1]), "start": i + 1, "end": end + 1,
                           "path": [t for _, t in path]})
            i = end + 1
            continue
        h = heading_title(line)
        if h:
            flush_para(i)
            level = len(line.strip()) - len(line.strip().lstrip("#"))
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, h))
            if level == 1 and title is None:
                title = h
            i += 1
            continue
        if TABLE_ROW_RE.match(line):
            flush_para(i)
            j = i
            while j < len(lines) and TABLE_ROW_RE.match(lines[j]):
                j += 1
            blocks.append({"kind": "table", "text": "\n".join(lines[i:j]), "start": i + 1, "end": j,
                           "path": [t for _, t in path]})
            i = j
            continue
        if not line.strip():
            flush_para(i)
            i += 1
            continue
        if not para:
            para_start = i + 1
        para.append(line)
        i += 1
    flush_para(len(lines))
    return title, blocks


def block_units(b: dict, target: int, max_tokens: int) -> list[dict]:
    """Split one block into packable units. sep = joiner placed before the unit when it follows another."""
    t = est_tokens(b["text"])
    base = {"start": b["start"], "end": b["end"], "kind": "prose" if b["kind"] == "para" else b["kind"]}
    if b["kind"] == "code" or t <= target:
        return [dict(base, text=b["text"], tokens=t, sep="\n\n")]
    if b["kind"] == "table":
        if t <= max_tokens:
            return [dict(base, text=b["text"], tokens=t, sep="\n\n")]
        rows = b["text"].split("\n")
        head = rows[:2] if len(rows) > 1 and TABLE_SEP_RE.match(rows[1]) else rows[:1]
        body = rows[len(head):]
        units, cur = [], []
        head_t = est_tokens("\n".join(head))
        for r in body:
            if cur and head_t + est_tokens("\n".join(cur + [r])) > target:
                units.append("\n".join(head + cur))
                cur = []
            cur.append(r)
        if cur:
            units.append("\n".join(head + cur))
        return [dict(base, text=u, tokens=est_tokens(u), sep="\n\n") for u in units]
    lines = b["text"].split("\n")
    if len(lines) > 1 and all(LIST_RE.match(ln) or ln.startswith((" ", "\t")) for ln in lines):
        pieces, sep = lines, "\n"
    else:
        pieces, sep = split_sentences(b["text"]), " "
    units = []
    for k, p in enumerate(pieces):
        subs = [p] if est_tokens(p) <= target else split_words(p, target)
        for m, s in enumerate(subs):
            units.append(dict(base, text=s, tokens=est_tokens(s), sep="\n\n" if (k == 0 and m == 0) else sep,
                              kind="prose"))
    return units


def join_units(units: list[dict]) -> str:
    out = ""
    for k, u in enumerate(units):
        out += (u["sep"] if k else "") + u["text"]
    return out


def chunk_document(text: str, doc_id: str, target: int, overlap: int, min_tokens: int, max_tokens: int,
                   user_meta: dict, prepend_header: bool) -> list[dict]:
    title, blocks = parse_blocks(text)
    sections: list[tuple[list[str], list[dict]]] = []
    for b in blocks:
        if sections and sections[-1][0] == b["path"]:
            sections[-1][1].append(b)
        else:
            sections.append((b["path"], [b]))
    chunks_out = []
    for path, sblocks in sections:
        units = [u for b in sblocks for u in block_units(b, target, max_tokens)]
        packs: list[tuple[list[dict], int]] = []  # (units, number of leading overlap units)
        cur, n_ov, cur_t = [], 0, 0
        for u in units:
            if cur and cur_t + u["tokens"] > target and len(cur) > n_ov:
                packs.append((cur, n_ov))
                ov = []
                if overlap > 0 and u["kind"] == "prose":
                    acc = 0
                    for prev in reversed(cur):
                        if prev["kind"] != "prose" or acc + prev["tokens"] > overlap:
                            break
                        ov.insert(0, prev)
                        acc += prev["tokens"]
                    if acc + u["tokens"] > target:
                        ov = []
                cur, n_ov = [dict(x, sep=(x["sep"] if k else "\n\n")) for k, x in enumerate(ov)], len(ov)
                cur_t = sum(x["tokens"] for x in cur)
            cur.append(u)
            cur_t += u["tokens"]
        if cur and len(cur) > n_ov:
            packs.append((cur, n_ov))
        # merge a too-small tail into the previous chunk of the same section
        if len(packs) >= 2:
            tail, tail_ov = packs[-1]
            prev, prev_ov = packs[-2]
            tail_new = tail[tail_ov:]
            if sum(x["tokens"] for x in tail) < min_tokens and \
                    sum(x["tokens"] for x in prev + tail_new) <= max_tokens:
                packs[-2:] = [(prev + tail_new, prev_ov)]
        for us, _ in packs:
            body = join_units(us)
            header = " > ".join(([title] if title and (not path or path[0] != title) else []) + path) \
                or (title or doc_id)
            text_out = f"{header}\n\n{body}" if prepend_header else body
            meta = dict(user_meta)
            meta.update({"doc_id": doc_id, "section_path": path, "context_header": header,
                         "chunk_index": len(chunks_out), "start_line": min(x["start"] for x in us),
                         "end_line": max(x["end"] for x in us), "tokens_est": est_tokens(text_out),
                         "chars": len(text_out), "has_code": any(x["kind"] == "code" for x in us),
                         "has_table": any(x["kind"] == "table" for x in us),
                         "oversize": est_tokens(text_out) > max_tokens})
            chunks_out.append({"id": f"{doc_id}#{len(chunks_out):04d}", "doc_id": doc_id, "text": text_out,
                               "metadata": meta})
    return chunks_out


# ---------------------------------------------------------------- CLI

def _pos_int(v: int, flag: str, allow_zero: bool = False) -> int:
    if isinstance(v, bool) or v < (0 if allow_zero else 1):
        raise InputError(f"{flag} must be {'>= 0' if allow_zero else '> 0'}")
    return v


def _frac(v: float, flag: str) -> float:
    if not math.isfinite(v) or not 0 <= v <= 1:
        raise InputError(f"{flag} must be between 0 and 1")
    return v


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit RAG chunks (JSONL) or chunk Markdown with a structure-aware "
                                             "baseline. Token counts are approximate.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    au = sub.add_parser("audit", help="audit a chunks JSONL file")
    au.add_argument("chunks")
    au.add_argument("--target-tokens", type=int, default=400)
    au.add_argument("--min-tokens", type=int, help="default target/4")
    au.add_argument("--max-tokens", type=int, help="default target*2")
    au.add_argument("--require", default="", help="comma-separated required fields, dotted paths "
                                                  "(e.g. metadata.section_path,metadata.acl_principals)")
    au.add_argument("--near-dup", type=float, default=0.85, help="shingle Jaccard threshold (default 0.85)")
    au.add_argument("--max-nonprintable", type=float, default=0.005)
    au.add_argument("--boilerplate-share", type=float, default=0.3,
                    help="a short line in at least this share of a document's chunks is a header/footer")
    au.add_argument("--max-issue-rate", type=float, default=0.05)
    au.add_argument("--json", action="store_true")
    ch = sub.add_parser("chunk", help="chunk a Markdown or plain-text file")
    ch.add_argument("doc")
    ch.add_argument("--doc-id", required=True)
    ch.add_argument("--target-tokens", type=int, default=400)
    ch.add_argument("--overlap-tokens", type=int, default=50)
    ch.add_argument("--min-tokens", type=int, help="default target/4")
    ch.add_argument("--max-tokens", type=int, help="default target*2")
    ch.add_argument("--meta-json", default="{}", help="JSON object merged into every chunk's metadata "
                                                     "(tenant_id, acl_principals, source_version, ...)")
    ch.add_argument("--meta-file", help="JSON file with the metadata object (instead of --meta-json; easier on "
                                       "Windows PowerShell, which mangles quotes in arguments)")
    ch.add_argument("--prepend-header", action="store_true", help="prefix each chunk's text with its context header")
    ch.add_argument("--out", help="output JSONL (default stdout)")
    ch.add_argument("--json", action="store_true", help="print a JSON summary instead of the chunks (needs --out)")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 0 if e.code == 0 else 2
    try:
        target = _pos_int(a.target_tokens, "--target-tokens")
        min_t = _pos_int(a.min_tokens, "--min-tokens") if a.min_tokens is not None else max(1, target // 4)
        max_t = _pos_int(a.max_tokens, "--max-tokens") if a.max_tokens is not None else target * 2
        if not min_t <= target <= max_t:
            raise InputError("need --min-tokens <= --target-tokens <= --max-tokens")
        if a.cmd == "audit":
            require = [r.strip() for r in a.require.split(",") if r.strip()]
            for r in require:
                if not re.fullmatch(r"[A-Za-z0-9_\-]+(?:\.[A-Za-z0-9_\-]+){0,5}", r):
                    raise InputError(f"--require: bad field path {r!r}")
            near = _frac(a.near_dup, "--near-dup")
            if near == 0:
                raise InputError("--near-dup must be > 0")
            r = audit(load_chunks(a.chunks), target, min_t, max_t, require, near,
                      _frac(a.max_nonprintable, "--max-nonprintable"),
                      _frac(a.boilerplate_share, "--boilerplate-share"), _frac(a.max_issue_rate, "--max-issue-rate"))
            print(json.dumps(r, indent=2, ensure_ascii=False) if a.json else render_audit(r))
            return 0 if r["pass"] else 1
        overlap = _pos_int(a.overlap_tokens, "--overlap-tokens", allow_zero=True)
        if overlap >= target:
            raise InputError("--overlap-tokens must be smaller than --target-tokens")
        src, raw_meta = "--meta-json", a.meta_json
        if a.meta_file:
            if a.meta_json != "{}":
                raise InputError("use either --meta-json or --meta-file")
            src = "--meta-file"
            try:
                raw_meta = Path(a.meta_file).read_text(encoding="utf-8-sig")[:1_000_000]
            except (OSError, UnicodeDecodeError) as e:
                raise InputError(f"--meta-file: {getattr(e, 'strerror', None) or e}") from None
        try:
            meta = json.loads(raw_meta, parse_constant=_reject_constant)
        except json.JSONDecodeError as e:
            raise InputError(f"{src}: invalid JSON ({e.msg})") from None
        if not isinstance(meta, dict):
            raise InputError(f"{src} must be a JSON object")
        if not a.doc_id.strip() or len(a.doc_id) > 200:
            raise InputError("--doc-id must be 1-200 characters")
        p = Path(a.doc)
        try:
            if p.stat().st_size > MAX_DOC_BYTES:
                raise InputError(f"{a.doc}: larger than {MAX_DOC_BYTES // (1024 * 1024)} MB")
            text = p.read_text(encoding="utf-8-sig")
        except OSError as e:
            raise InputError(f"{a.doc}: {e.strerror or e}") from None
        except UnicodeDecodeError:
            raise InputError(f"{a.doc}: not UTF-8 text (convert PDFs/Office files with a parser first)") from None
        chunks = chunk_document(text, a.doc_id, target, overlap, min_t, max_t, meta, a.prepend_header)
        lines = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in chunks)
        if a.out:
            Path(a.out).write_text(lines, encoding="utf-8", newline="\n")
            toks = [c["metadata"]["tokens_est"] for c in chunks]
            summary = {"doc_id": a.doc_id, "chunks": len(chunks), "out": a.out,
                       "tokens_wordpiece_est": percentiles(toks) if toks else {},
                       "oversize": sum(c["metadata"]["oversize"] for c in chunks), "token_estimate_note": TOKEN_NOTE}
            print(json.dumps(summary, indent=2) if a.json else
                  f"{len(chunks)} chunks written to {a.out} ({summary['oversize']} oversize). {TOKEN_NOTE}.")
        else:
            if a.json:
                raise InputError("--json needs --out")
            sys.stdout.write(lines)
        return 0
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
