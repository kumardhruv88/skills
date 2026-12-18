#!/usr/bin/env python3
"""Byte-level BPE tokenizer: train, encode, decode, save/load, and multilingual fertility checks.

Standard library only, Python 3.10+, no network. Educational but correct:

  * Byte-level: text is UTF-8 bytes, the base vocabulary is the 256 byte values, so any string can be
    encoded and there is never an unknown token. decode(encode(text)) == text for every valid string.
  * Pre-tokenisation: text is first split into chunks (words, numbers, punctuation, whitespace) and merges
    never cross a chunk boundary. The pattern is a SIMPLIFIED version of the GPT-4 (cl100k) split pattern,
    written for Python's built-in `re`, which has no \\p{L}/\\p{N} classes: letters are `[^\\W\\d_]` plus
    Unicode combining marks (so Devanagari vowel signs stay inside their word), numbers are split into
    runs of 1-3 digits. It is close to, not identical to, tiktoken's pattern.
  * Training: classic BPE (Sennrich et al. 2016) on chunk counts with incremental pair counts. Ties are
    broken by the smallest pair of ids, so training is deterministic.
  * Special tokens get the ids after the merges. By default encode() treats them as plain text, so text
    from users cannot inject control tokens; pass --allow-special for trusted text only.

Subcommands:
  train      corpus.txt --vocab-size 1000 --out tok.json [--special "<|endoftext|>"]
  encode     --tokenizer tok.json --text "..." | --file f.txt
  decode     --tokenizer tok.json --ids "72 101 ..."
  fertility  --tokenizer tok.json samples.tsv|samples.jsonl  (rows: lang, text)

Exit codes: 0 ok, 1 finding (fertility: a language above the threshold; decode: bytes that are not valid
UTF-8 on their own), 2 usage or input error.
"""

from __future__ import annotations

import argparse
import functools
import heapq
import json
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

FORMAT = "aiforge-bpe"
FORMAT_VERSION = 1
PATTERN_NAME = "gpt4-simplified-v1"
MAX_VOCAB = 200_000
MAX_SPECIALS = 256
MAX_SPECIAL_LEN = 64
MAX_TOKENIZER_BYTES = 64 * 1024 * 1024
MAX_SAMPLES_BYTES = 20 * 1024 * 1024
MAX_SAMPLES = 200_000
CACHE_SIZE = 65_536
LANG_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")


class InputError(ValueError):
    pass


# --------------------------------------------------------------------------------------------- pre-tokeniser
@functools.lru_cache(maxsize=1)
def _mark_class() -> str:
    """Character-class body for Unicode combining marks (categories Mn, Mc, Me)."""
    ranges, start, prev = [], None, None
    for cp in range(sys.maxunicode + 1):
        if unicodedata.category(chr(cp))[0] == "M":
            if start is None:
                start = cp
            prev = cp
        elif start is not None:
            ranges.append((start, prev))
            start = None
    if start is not None:
        ranges.append((start, prev))
    esc = lambda cp: f"\\U{cp:08x}"  # noqa: E731
    return "".join(esc(a) if a == b else f"{esc(a)}-{esc(b)}" for a, b in ranges)


@functools.lru_cache(maxsize=1)
def split_pattern() -> re.Pattern:
    """Simplified GPT-4-style split pattern for Python `re` (no \\p classes)."""
    m = _mark_class()
    letter = rf"(?:[^\W\d_]|[{m}])"          # letters (Unicode-aware \w minus digits/_) + combining marks
    other = rf"(?:[^\s\w{m}]|_)"             # not letter, digit, mark or whitespace (punctuation, emoji, ...)
    return re.compile(
        r"'(?i:[sdmt]|ll|ve|re)"             # English contractions
        rf"|(?:[^\r\n\w{m}]|_)?{letter}+"    # a word, with at most one leading space/punctuation char
        r"|\d{1,3}"                          # numbers in runs of 1-3 digits
        rf"| ?{other}+[\r\n]*"               # punctuation / symbols
        r"|\s*[\r\n]+"                       # newlines (with preceding whitespace)
        r"|\s+(?!\S)"                        # trailing whitespace, leaving one space for the next word
        r"|\s+"
    )


def pretokenize(text: str) -> list[str]:
    return split_pattern().findall(text)


# ----------------------------------------------------------------------------------------------- core BPE
def _merge(ids: list[int], pair: tuple[int, int], new_id: int) -> list[int]:
    out, i, n = [], 0, len(ids)
    a, b = pair
    while i < n:
        if i < n - 1 and ids[i] == a and ids[i + 1] == b:
            out.append(new_id)
            i += 2
        else:
            out.append(ids[i])
            i += 1
    return out


def _utf8(text: str) -> bytes:
    if not isinstance(text, str):
        raise InputError("text must be a string")
    try:
        return text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise InputError(f"text is not valid Unicode (lone surrogate at index {exc.start})") from None


def _check_specials(specials: list[str]) -> list[str]:
    if len(specials) > MAX_SPECIALS:
        raise InputError(f"at most {MAX_SPECIALS} special tokens")
    if len(set(specials)) != len(specials):
        raise InputError("special tokens must be unique")
    for s in specials:
        if not isinstance(s, str) or not s or len(s) > MAX_SPECIAL_LEN or s != s.strip():
            raise InputError(f"special token must be 1-{MAX_SPECIAL_LEN} chars without surrounding whitespace: {s!r}")
        _utf8(s)
    return list(specials)


def _strip_specials(text: str, specials: list[str]) -> list[str]:
    if not specials:
        return [text]
    pat = "|".join(re.escape(s) for s in sorted(specials, key=len, reverse=True))
    return re.split(pat, text)


def train_merges(text: str, num_merges: int, min_frequency: int = 2,
                 specials: list[str] | None = None) -> list[tuple[int, int]]:
    """Learn up to `num_merges` merges. Deterministic: ties go to the smallest (left id, right id)."""
    counts: Counter = Counter()
    for part in _strip_specials(text, specials or []):   # special strings never become merges
        counts.update(pretokenize(part))
    words = [list(_utf8(chunk)) for chunk in counts]
    freqs = list(counts.values())
    pair_counts: dict[tuple[int, int], int] = defaultdict(int)
    where: dict[tuple[int, int], set[int]] = defaultdict(set)
    for i, w in enumerate(words):
        for p in zip(w, w[1:]):
            pair_counts[p] += freqs[i]
            where[p].add(i)
    heap = [(-c, p) for p, c in pair_counts.items()]
    heapq.heapify(heap)
    merges: list[tuple[int, int]] = []
    while len(merges) < num_merges and heap:
        neg, pair = heapq.heappop(heap)
        count = pair_counts.get(pair, 0)
        if count <= 0 or count != -neg:      # stale heap entry; a fresher one exists or the pair is gone
            continue
        if count < min_frequency:
            break
        new_id = 256 + len(merges)
        merges.append(pair)
        changed: set[tuple[int, int]] = set()
        for i in sorted(where.pop(pair, ())):
            w, f = words[i], freqs[i]
            new = _merge(w, pair, new_id)
            if len(new) == len(w):
                continue
            for q in zip(w, w[1:]):
                pair_counts[q] -= f
                changed.add(q)
            for q in zip(new, new[1:]):
                pair_counts[q] += f
                where[q].add(i)
                changed.add(q)
            words[i] = new
        pair_counts.pop(pair, None)
        changed.discard(pair)
        for q in sorted(changed):
            c = pair_counts.get(q, 0)
            if c > 0:
                heapq.heappush(heap, (-c, q))
            else:
                pair_counts.pop(q, None)
                where.pop(q, None)
    return merges


class Tokenizer:
    def __init__(self, merges: list[tuple[int, int]], specials: list[str] | None = None):
        self.merges = [tuple(m) for m in merges]
        self.specials = _check_specials(list(specials or []))
        self.ranks = {pair: r for r, pair in enumerate(self.merges)}
        if len(self.ranks) != len(self.merges):
            raise InputError("duplicate merge")
        self.vocab: list[bytes] = [bytes([i]) for i in range(256)]
        for r, (a, b) in enumerate(self.merges):
            if not (0 <= a < 256 + r and 0 <= b < 256 + r):
                raise InputError(f"merge {r} refers to an id that does not exist yet: {(a, b)}")
            self.vocab.append(self.vocab[a] + self.vocab[b])
        self.special_ids = {s: 256 + len(self.merges) + k for k, s in enumerate(self.specials)}
        self.id_to_special = {i: s for s, i in self.special_ids.items()}
        self._cache: dict[str, list[int]] = {}
        self.unicode_version: str | None = None

    @property
    def vocab_size(self) -> int:
        return 256 + len(self.merges) + len(self.specials)

    @classmethod
    def train(cls, text: str, vocab_size: int, specials: list[str] | None = None,
              min_frequency: int = 2) -> "Tokenizer":
        specials = _check_specials(list(specials or []))
        num_merges = vocab_size - 256 - len(specials)
        if num_merges < 0:
            raise InputError(f"vocab size must be at least 256 + {len(specials)} special tokens")
        _utf8(text)
        return cls(train_merges(text, num_merges, min_frequency, specials), specials)

    def _encode_chunk(self, chunk: str) -> list[int]:
        cached = self._cache.get(chunk)
        if cached is not None:
            return cached
        ids = list(chunk.encode("utf-8"))
        while len(ids) >= 2:
            best = min(zip(ids, ids[1:]), key=lambda p: self.ranks.get(p, len(self.ranks)))
            rank = self.ranks.get(best)
            if rank is None:
                break
            ids = _merge(ids, best, 256 + rank)
        if len(self._cache) >= CACHE_SIZE:
            self._cache.clear()
        self._cache[chunk] = ids
        return ids

    def encode(self, text: str, allow_special: bool = False) -> list[int]:
        _utf8(text)
        out: list[int] = []
        if allow_special and self.specials:
            pat = "(" + "|".join(re.escape(s) for s in sorted(self.specials, key=len, reverse=True)) + ")"
            parts = re.split(pat, text)
        else:
            parts = [text]
        for k, part in enumerate(parts):
            if k % 2 == 1:                       # captured special token
                out.append(self.special_ids[part])
                continue
            for chunk in pretokenize(part):
                out.extend(self._encode_chunk(chunk))
        return out

    def decode_bytes(self, ids: list[int]) -> bytes:
        parts = []
        for i in ids:
            if isinstance(i, bool) or not isinstance(i, int):
                raise InputError(f"token id must be an integer: {i!r}")
            if 0 <= i < len(self.vocab):
                parts.append(self.vocab[i])
            elif i in self.id_to_special:
                parts.append(self.id_to_special[i].encode("utf-8"))
            else:
                raise InputError(f"unknown token id {i} (vocab size {self.vocab_size})")
        return b"".join(parts)

    def decode(self, ids: list[int]) -> str:
        """Decode to text. Bytes that are not valid UTF-8 on their own (a slice that cuts a character)
        become U+FFFD; use decode_bytes() to keep them exactly."""
        return self.decode_bytes(ids).decode("utf-8", errors="replace")

    def token_bytes(self, i: int) -> bytes:
        return self.decode_bytes([i])

    # ------------------------------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        return {"format": FORMAT, "version": FORMAT_VERSION, "pattern": PATTERN_NAME,
                "unicode_version": unicodedata.unidata_version,
                "merges": [list(m) for m in self.merges], "special_tokens": self.specials}

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=True) + "\n", encoding="utf-8",
                              newline="\n")

    @classmethod
    def from_dict(cls, d: dict) -> "Tokenizer":
        if not isinstance(d, dict) or d.get("format") != FORMAT:
            raise InputError(f"not an {FORMAT} tokenizer file")
        if d.get("version") != FORMAT_VERSION:
            raise InputError(f"unsupported tokenizer version {d.get('version')!r}")
        if d.get("pattern") != PATTERN_NAME:   # never load a regex from a file: fixed, known pattern only
            raise InputError(f"unsupported pre-tokeniser pattern {d.get('pattern')!r}")
        merges, specials = d.get("merges"), d.get("special_tokens", [])
        if not isinstance(merges, list) or len(merges) > MAX_VOCAB:
            raise InputError(f"merges must be a list of at most {MAX_VOCAB} pairs")
        if not isinstance(specials, list):
            raise InputError("special_tokens must be a list")
        pairs = []
        for m in merges:
            if (not isinstance(m, list) or len(m) != 2
                    or any(isinstance(x, bool) or not isinstance(x, int) for x in m)):
                raise InputError(f"bad merge entry {m!r}")
            pairs.append((m[0], m[1]))
        return cls(pairs, specials)

    @classmethod
    def load(cls, path: str | Path) -> "Tokenizer":
        p = Path(path)
        try:
            if p.stat().st_size > MAX_TOKENIZER_BYTES:
                raise InputError(f"tokenizer file is larger than {MAX_TOKENIZER_BYTES} bytes")
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InputError(f"cannot read tokenizer {path}: {exc}") from None
        tok = cls.from_dict(d)
        tok.unicode_version = d.get("unicode_version")
        return tok


# ------------------------------------------------------------------------------------------------ fertility
def read_samples(path: str) -> list[tuple[str, str]]:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_SAMPLES_BYTES:
            raise InputError(f"samples file is larger than {MAX_SAMPLES_BYTES} bytes")
        text = p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read samples {path}: {exc}") from None
    rows: list[tuple[str, str]] = []
    is_jsonl = p.suffix.lower() in (".jsonl", ".json")
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if is_jsonl:
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise InputError(f"line {n}: invalid JSON ({exc.msg})") from None
            if not isinstance(obj, dict) or not isinstance(obj.get("lang"), str) \
                    or not isinstance(obj.get("text"), str):
                raise InputError(f"line {n}: need string fields 'lang' and 'text'")
            lang, sample = obj["lang"], obj["text"]
        else:
            if "\t" not in line:
                raise InputError(f"line {n}: expected 'lang<TAB>text'")
            lang, sample = line.split("\t", 1)
            if n == 1 and lang.strip().lower() == "lang" and sample.strip().lower() == "text":
                continue                         # header row
        lang = lang.strip()
        if not LANG_RE.fullmatch(lang):
            raise InputError(f"line {n}: language code must match [A-Za-z0-9_-]{{1,32}}, got {lang[:40]!r}")
        if not sample.strip():
            raise InputError(f"line {n}: empty text")
        rows.append((lang, sample))
        if len(rows) > MAX_SAMPLES:
            raise InputError(f"more than {MAX_SAMPLES} samples")
    if not rows:
        raise InputError("no samples")
    return rows


def fertility(tok: Tokenizer, rows: list[tuple[str, str]], metric: str = "parity",
              threshold: float = 2.0) -> dict:
    stats: dict[str, dict] = {}
    for lang, text in rows:
        s = stats.setdefault(lang, {"samples": 0, "tokens": 0, "words": 0, "chars": 0, "bytes": 0})
        s["samples"] += 1
        s["tokens"] += len(tok.encode(text))
        s["words"] += len(text.split())
        s["chars"] += sum(1 for ch in text if not ch.isspace())
        s["bytes"] += len(text.encode("utf-8"))
    notes = []
    if metric == "parity":
        counts = {s["samples"] for s in stats.values()}
        if len(counts) != 1:
            raise InputError("parity needs the same number of samples per language (parallel translations); "
                             "use --metric tokens-per-word or tokens-per-char for non-parallel text")
    for lang, s in stats.items():
        s["tokens_per_word"] = s["tokens"] / s["words"]
        s["tokens_per_char"] = s["tokens"] / s["chars"]
        s["bytes_per_token"] = s["bytes"] / s["tokens"]
        if s["chars"] / s["words"] > 8:
            s["words_unreliable"] = True
            notes.append(f"{lang}: few spaces (e.g. Chinese, Japanese, Thai): tokens per word is not meaningful")
    key = {"parity": "tokens", "tokens-per-word": "tokens_per_word", "tokens-per-char": "tokens_per_char"}[metric]
    best_lang = min(stats, key=lambda k: (stats[k][key], k))
    best = stats[best_lang][key]
    flagged = []
    for lang in sorted(stats):
        s = stats[lang]
        s["ratio"] = s[key] / best
        s["flagged"] = s["ratio"] > threshold
        if s["flagged"]:
            flagged.append(lang)
    if metric == "tokens-per-char":
        notes.append("tokens per character compares scripts with different information per character "
                     "(one Han character is often a whole word); prefer parity on parallel text")
    return {"metric": metric, "best_language": best_lang, "threshold": threshold,
            "languages": {k: stats[k] for k in sorted(stats)}, "flagged": flagged, "notes": notes}


# -------------------------------------------------------------------------------------------------- CLI
def _emit(text: str) -> None:
    try:
        print(text)
    except UnicodeEncodeError:  # e.g. a Windows console code page that cannot show the script
        sys.stdout.flush()
        sys.stdout.buffer.write((text + "\n").encode("utf-8"))
        sys.stdout.flush()


def _read_text(path: str, max_bytes: int) -> str:
    p = Path(path)
    try:
        if p.stat().st_size > max_bytes:
            raise InputError(f"{path} is larger than --max-bytes {max_bytes}; sample it, or use Hugging Face "
                             "tokenizers / SentencePiece for large corpora")
        with open(p, encoding="utf-8", newline="") as fh:   # keep \r\n exactly
            return fh.read()
    except UnicodeDecodeError as exc:
        raise InputError(f"{path} is not valid UTF-8 (byte {exc.start}); fix the encoding first") from None
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc}") from None


def _parse_ids(s: str) -> list[int]:
    try:
        ids = [int(x) for x in re.split(r"[\s,]+", s.strip().strip("[]")) if x]
    except ValueError:
        raise InputError("--ids must be integers separated by spaces or commas") from None
    if len(ids) > 10_000_000:
        raise InputError("too many ids")
    return ids


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("train", help="train a tokenizer on a UTF-8 text file")
    t.add_argument("input")
    t.add_argument("--vocab-size", type=int, required=True, help="total ids: 256 bytes + merges + specials")
    t.add_argument("--out", required=True, help="output JSON path")
    t.add_argument("--special", action="append", default=[], help="special token, e.g. <|endoftext|>")
    t.add_argument("--min-frequency", type=int, default=2, help="stop when the best pair is rarer than this")
    t.add_argument("--max-bytes", type=int, default=50_000_000)
    t.add_argument("--json", action="store_true")
    e = sub.add_parser("encode", help="text to token ids")
    e.add_argument("--tokenizer", required=True)
    g = e.add_mutually_exclusive_group(required=True)
    g.add_argument("--text")
    g.add_argument("--file")
    e.add_argument("--allow-special", action="store_true", help="map special-token strings to their ids "
                   "(trusted text only)")
    e.add_argument("--max-bytes", type=int, default=50_000_000)
    e.add_argument("--json", action="store_true")
    d = sub.add_parser("decode", help="token ids to text")
    d.add_argument("--tokenizer", required=True)
    d.add_argument("--ids", required=True, help='e.g. "72 101 108" or "[72, 101]"')
    d.add_argument("--json", action="store_true")
    f = sub.add_parser("fertility", help="tokens per word / char per language, and the ratio to the best")
    f.add_argument("--tokenizer", required=True)
    f.add_argument("samples", help=".tsv (lang<TAB>text) or .jsonl ({\"lang\", \"text\"})")
    f.add_argument("--metric", choices=["parity", "tokens-per-word", "tokens-per-char"], default="parity",
                   help="parity: total tokens on parallel text (same sentences in every language)")
    f.add_argument("--threshold", type=float, default=2.0, help="flag languages above this ratio to the best")
    f.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.cmd == "train":
            if not 256 <= args.vocab_size <= MAX_VOCAB:
                raise InputError(f"--vocab-size must be between 256 and {MAX_VOCAB}")
            if args.min_frequency < 1 or args.max_bytes < 1:
                raise InputError("--min-frequency and --max-bytes must be positive")
            text = _read_text(args.input, args.max_bytes)
            tok = Tokenizer.train(text, args.vocab_size, args.special, args.min_frequency)
            tok.save(args.out)
            n_tokens = len(tok.encode(text))
            n_bytes = len(text.encode("utf-8"))
            result = {"out": args.out, "vocab_size": tok.vocab_size, "merges": len(tok.merges),
                      "requested_vocab_size": args.vocab_size, "special_tokens": tok.special_ids,
                      "training_bytes": n_bytes, "training_tokens": n_tokens,
                      "bytes_per_token": n_bytes / n_tokens if n_tokens else 0.0}
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print(f"trained {len(tok.merges)} merges -> vocab size {tok.vocab_size} -> {args.out}")
                if tok.vocab_size < args.vocab_size:
                    print(f"note: stopped early, no pair occurs {args.min_frequency}+ times; more data needed "
                          f"for vocab size {args.vocab_size}")
                print(f"training text: {n_bytes} bytes -> {n_tokens} tokens "
                      f"({result['bytes_per_token']:.2f} bytes/token)")
            return 0
        tok = Tokenizer.load(args.tokenizer)
        if tok.unicode_version not in (None, unicodedata.unidata_version):
            print(f"note: tokenizer saved with Unicode {tok.unicode_version}, this Python has "
                  f"{unicodedata.unidata_version}; pre-tokenisation of new combining marks may differ",
                  file=sys.stderr)
        if args.cmd == "encode":
            text = args.text if args.text is not None else _read_text(args.file, args.max_bytes)
            ids = tok.encode(text, allow_special=args.allow_special)
            if args.json:
                print(json.dumps({"ids": ids, "count": len(ids)}))
            else:
                print(" ".join(map(str, ids)))
            return 0
        if args.cmd == "decode":
            raw = tok.decode_bytes(_parse_ids(args.ids))
            try:
                text, valid = raw.decode("utf-8"), True
            except UnicodeDecodeError:
                text, valid = raw.decode("utf-8", errors="replace"), False
            if args.json:
                print(json.dumps({"text": text, "valid_utf8": valid, "bytes_hex": raw.hex()}))
            else:
                _emit(text)
                if not valid:
                    print("note: these ids cut a multi-byte character; invalid bytes shown as U+FFFD",
                          file=sys.stderr)
            return 0 if valid else 1
        # fertility
        if not (math.isfinite(args.threshold) and args.threshold > 1.0):
            raise InputError("--threshold must be a finite number above 1")
        res = fertility(tok, read_samples(args.samples), args.metric, args.threshold)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"metric: {res['metric']} (ratio to best language: {res['best_language']})")
            print(f"{'lang':12} {'samples':>7} {'tokens':>8} {'tok/word':>9} {'tok/char':>9} {'bytes/tok':>9} "
                  f"{'ratio':>6}")
            for lang, s in res["languages"].items():
                tpw = f"{s['tokens_per_word']:9.2f}" + ("*" if s.get("words_unreliable") else " ")
                _emit(f"{lang:12} {s['samples']:7d} {s['tokens']:8d} {tpw}{s['tokens_per_char']:9.2f} "
                      f"{s['bytes_per_token']:9.2f} {s['ratio']:6.2f}" + ("  FLAG" if s["flagged"] else ""))
            for note in dict.fromkeys(res["notes"]):
                _emit(f"note: {note}")
            if res["flagged"]:
                print(f"{len(res['flagged'])} language(s) above {args.threshold:g}x the best: "
                      f"{', '.join(res['flagged'])}")
        return 1 if res["flagged"] else 0
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
