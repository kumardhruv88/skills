#!/usr/bin/env python3
"""Reference request-admission limiter for LLM apps, a replay simulator and a policy linter.

Standard library only, Python 3.10+, no network. Three ways to use it:

  python limits_sim.py simulate --policy policy.json --log requests.jsonl [--json]
      [--per FIELD] [--max-admitted-tokens N] [--max-admitted-requests N] [--must-admit FIELD=VALUE ...]
  python limits_sim.py lint --policy policy.json [--fail-on high|medium|low] [--json]
  from limits_sim import Limiter, load_policy      # in an app (thread-safe, injectable clock)

policy (JSON; keys starting with "_" are comments; unknown keys are errors):
  {"request": {"max_input_chars": 32000, "max_input_tokens": 8000, "max_output_tokens": 1024,
               "on_oversized_output": "clamp", "chars_per_token_estimate": 4},
   "scopes": [{"name": "user", "field": "user", "required": true,
               "requests_per_min": 20, "burst_requests": 10, "tokens_per_min": 40000, "burst_tokens": 20000,
               "max_concurrent": 2, "tokens_per_day": 500000}],
   "global": {"requests_per_min": 600, "tokens_per_min": 600000, "max_concurrent": 64, "tokens_per_day": 50000000}}

  Rates are token buckets: capacity = burst (default: the per-minute rate), refilled continuously at rate/60
  per second. A request is charged input tokens + its effective max_tokens (worst case) when admitted; release
  with the real output token count refunds the unused part. tokens_per_day uses fixed 86400 s windows of the
  clock (UTC days in the simulator). Each scope is keyed by the request field it names; "global" is one shared
  key. Checks run per request (input size, output cap), then for each scope in order and global last:
  quota, concurrency, rate, token-rate. Nothing is consumed unless every check passes.

request log (JSON Lines; '#' lines ignored), one request per line:
  {"ts": "2026-12-01T10:00:00Z", "user": "alice", "ip": "192.0.2.10", "input_tokens": 600,
   "max_tokens": 512, "duration_ms": 2500, "output_tokens": 300}
  ts is ISO 8601 or seconds (number), not mixed. input_tokens, or input_chars (then tokens are ESTIMATED as
  ceil(chars / chars_per_token_estimate) and counted as estimates in the report). max_tokens, duration_ms
  (how long the request holds a concurrency slot; default 0) and output_tokens are optional.

Exit codes: 0 ok, 1 an assertion failed (simulate) or findings at/above --fail-on (lint), 2 input error.
"""

from __future__ import annotations

import argparse
import heapq
import json
import math
import re
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Callable, Mapping

MAX_POLICY_BYTES = 1_000_000
MAX_LOG_BYTES = 200_000_000
MAX_SCOPES = 16
MAX_VALUE_LEN = 256
DAY_S = 86400
WINDOW_S = 60
REASONS = ("unidentified", "input-size", "output-cap", "quota", "concurrency", "rate", "token-rate")
SEVERITIES = {"high": 3, "medium": 2, "low": 1}
LIMIT_KEYS = ("requests_per_min", "burst_requests", "tokens_per_min", "burst_tokens", "max_concurrent",
              "tokens_per_day")
SCOPE_KEYS = {"name", "field", "required", *LIMIT_KEYS}
REQUEST_KEYS = {"max_input_chars", "max_input_tokens", "max_output_tokens", "on_oversized_output",
                "chars_per_token_estimate"}
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


class InputError(ValueError):
    pass


# ---------------------------------------------------------------------------------------------- validation
def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _pos_num(v, where: str) -> Fraction:
    if not _is_num(v) or not math.isfinite(v) or v <= 0:
        raise InputError(f"{where}: must be a finite positive number")
    return Fraction(v) if isinstance(v, int) else Fraction(str(v))


def _pos_int(v, where: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v <= 0:
        raise InputError(f"{where}: must be a positive integer")
    return v


def _nonneg_int(v, where: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise InputError(f"{where}: must be a non-negative integer")
    return v


def _nonneg_num(v, where: str) -> Fraction:
    if not _is_num(v) or not math.isfinite(v) or v < 0:
        raise InputError(f"{where}: must be a finite non-negative number")
    return Fraction(v) if isinstance(v, int) else Fraction(str(v))


def _check_keys(doc: dict, allowed: set, where: str) -> None:
    unknown = sorted(k for k in doc if not (isinstance(k, str) and k.startswith("_")) and k not in allowed)
    if unknown:
        raise InputError(f"{where}: unknown key(s) {', '.join(map(str, unknown))} "
                         f"(allowed: {', '.join(sorted(allowed))})")


# ---------------------------------------------------------------------------------------------- policy
@dataclass(frozen=True)
class ScopeLimits:
    name: str
    field: str | None  # None = global (one shared key)
    required: bool = True
    requests_per_min: Fraction | None = None
    burst_requests: Fraction | None = None
    tokens_per_min: Fraction | None = None
    burst_tokens: Fraction | None = None
    max_concurrent: int | None = None
    tokens_per_day: int | None = None

    @property
    def is_global(self) -> bool:
        return self.field is None

    def has_limits(self) -> bool:
        return any(getattr(self, k) is not None for k in ("requests_per_min", "tokens_per_min",
                                                          "max_concurrent", "tokens_per_day"))


@dataclass(frozen=True)
class Policy:
    scopes: tuple  # identity scopes in order, then the global scope if configured
    max_input_chars: int | None = None
    max_input_tokens: int | None = None
    max_output_tokens: int | None = None
    on_oversized_output: str = "clamp"
    chars_per_token: Fraction = Fraction(4)

    @property
    def identity_scopes(self) -> list:
        return [s for s in self.scopes if not s.is_global]

    @property
    def global_scope(self):
        return next((s for s in self.scopes if s.is_global), None)


def _parse_limits(doc: dict, where: str) -> dict:
    out = {}
    if "requests_per_min" in doc:
        out["requests_per_min"] = _pos_num(doc["requests_per_min"], f"{where}.requests_per_min")
    if "tokens_per_min" in doc:
        out["tokens_per_min"] = _pos_num(doc["tokens_per_min"], f"{where}.tokens_per_min")
    if "burst_requests" in doc:
        if "requests_per_min" not in doc:
            raise InputError(f"{where}.burst_requests needs requests_per_min")
        out["burst_requests"] = _pos_num(doc["burst_requests"], f"{where}.burst_requests")
        if out["burst_requests"] < 1:
            raise InputError(f"{where}.burst_requests must be >= 1 (otherwise nothing is ever admitted)")
    elif "requests_per_min" in doc:
        out["burst_requests"] = max(out["requests_per_min"], Fraction(1))
    if "burst_tokens" in doc:
        if "tokens_per_min" not in doc:
            raise InputError(f"{where}.burst_tokens needs tokens_per_min")
        out["burst_tokens"] = _pos_num(doc["burst_tokens"], f"{where}.burst_tokens")
    elif "tokens_per_min" in doc:
        out["burst_tokens"] = out["tokens_per_min"]
    if "max_concurrent" in doc:
        out["max_concurrent"] = _pos_int(doc["max_concurrent"], f"{where}.max_concurrent")
    if "tokens_per_day" in doc:
        out["tokens_per_day"] = _pos_int(doc["tokens_per_day"], f"{where}.tokens_per_day")
    return out


def load_policy(doc) -> Policy:
    """Validate a policy document (already parsed JSON) and return a Policy. Raises InputError."""
    if not isinstance(doc, dict):
        raise InputError("policy must be a JSON object")
    _check_keys(doc, {"scopes", "global", "request"}, "policy")
    req = doc.get("request", {})
    if not isinstance(req, dict):
        raise InputError("policy.request must be an object")
    _check_keys(req, REQUEST_KEYS, "policy.request")
    kwargs = {}
    for key in ("max_input_chars", "max_input_tokens", "max_output_tokens"):
        if key in req:
            kwargs[key] = _pos_int(req[key], f"policy.request.{key}")
    mode = req.get("on_oversized_output", "clamp")
    if mode not in ("clamp", "reject"):
        raise InputError("policy.request.on_oversized_output must be 'clamp' or 'reject'")
    kwargs["on_oversized_output"] = mode
    if "chars_per_token_estimate" in req:
        kwargs["chars_per_token"] = _pos_num(req["chars_per_token_estimate"],
                                             "policy.request.chars_per_token_estimate")

    scopes_doc = doc.get("scopes", [])
    if not isinstance(scopes_doc, list):
        raise InputError("policy.scopes must be a list")
    if len(scopes_doc) > MAX_SCOPES:
        raise InputError(f"policy.scopes: at most {MAX_SCOPES} scopes")
    scopes, names = [], set()
    for i, s in enumerate(scopes_doc):
        where = f"policy.scopes[{i}]"
        if not isinstance(s, dict):
            raise InputError(f"{where}: must be an object")
        _check_keys(s, SCOPE_KEYS, where)
        name, fld = s.get("name"), s.get("field")
        if not isinstance(name, str) or not NAME_RE.match(name) or name == "global":
            raise InputError(f"{where}.name: lowercase letters, digits, '_' or '-', at most 32 chars, not 'global'")
        if name in names:
            raise InputError(f"{where}.name: duplicate scope {name!r}")
        names.add(name)
        if not isinstance(fld, str) or not fld or len(fld) > 64:
            raise InputError(f"{where}.field: must be a non-empty string (the request field to key on)")
        required = s.get("required", True)
        if not isinstance(required, bool):
            raise InputError(f"{where}.required must be true or false")
        scopes.append(ScopeLimits(name=name, field=fld, required=required, **_parse_limits(s, where)))
    if "global" in doc:
        g = doc["global"]
        if not isinstance(g, dict):
            raise InputError("policy.global must be an object")
        _check_keys(g, set(LIMIT_KEYS), "policy.global")
        scopes.append(ScopeLimits(name="global", field=None, **_parse_limits(g, "policy.global")))
    return Policy(scopes=tuple(scopes), **kwargs)


# ---------------------------------------------------------------------------------------------- limiter
class _State:
    __slots__ = ("req_level", "tok_level", "updated", "inflight", "window", "used")

    def __init__(self, lim: ScopeLimits, now: Fraction):
        self.req_level = lim.burst_requests or Fraction(0)
        self.tok_level = lim.burst_tokens or Fraction(0)
        self.updated = now
        self.inflight = 0
        self.window = math.floor(now / DAY_S)
        self.used = 0

    def refill(self, lim: ScopeLimits, now: Fraction) -> None:
        elapsed = now - self.updated
        if elapsed > 0:  # a clock that goes backwards refills nothing
            if lim.requests_per_min is not None:
                self.req_level = min(lim.burst_requests, self.req_level + elapsed * lim.requests_per_min / 60)
            if lim.tokens_per_min is not None:
                self.tok_level = min(lim.burst_tokens, self.tok_level + elapsed * lim.tokens_per_min / 60)
            self.updated = now
        window = math.floor(now / DAY_S)
        if window > self.window:
            self.window, self.used = window, 0

    def is_idle(self, lim: ScopeLimits, now: Fraction) -> bool:
        return (self.inflight == 0
                and (lim.burst_requests is None or self.req_level >= lim.burst_requests)
                and (lim.burst_tokens is None or self.tok_level >= lim.burst_tokens)
                and (lim.tokens_per_day is None or self.used == 0 or math.floor(now / DAY_S) > self.window))


@dataclass
class Decision:
    admitted: bool
    reason: str | None = None          # one of REASONS when rejected
    scope: str | None = None           # scope that rejected ("request" for per-request checks)
    max_tokens: int | None = None      # effective max_tokens to send to the model (None = uncapped)
    clamped: bool = False              # max_tokens was missing or above the cap and was set to the cap
    input_tokens: int = 0
    estimated: bool = False            # input_tokens estimated from characters
    cost: int = 0                      # tokens reserved: input + effective max_tokens
    retry_after_s: float | None = None
    keys: tuple = ()                   # (scope index, value) charged, for release()
    window: int = 0
    released: bool = field(default=False, repr=False)


class Limiter:
    """In-process admission limiter. Thread-safe. One instance per process: for several replicas, enforce the
    same limits in a shared store (Redis) or at the gateway; this class is the reference semantics.

    tokens_per_day uses fixed 86400 s windows of the injected clock. With the default time.monotonic those
    windows are not calendar days; pass clock=time.time for UTC days (refill ignores backward clock jumps)."""

    def __init__(self, policy: Policy | dict, clock: Callable[[], float] = time.monotonic):
        self.policy = policy if isinstance(policy, Policy) else load_policy(policy)
        self._clock = clock
        self._lock = threading.Lock()
        self._states: dict = {}

    def _now(self) -> Fraction:
        now = self._clock()
        if not (_is_num(now) or isinstance(now, Fraction)) or not math.isfinite(now):
            raise InputError("clock must return a finite number")
        return Fraction(now)

    def _keys(self, fields: Mapping) -> tuple[list, Decision | None]:
        keys = []
        for i, sc in enumerate(self.policy.scopes):
            if sc.is_global:
                keys.append((i, "*"))
                continue
            v = fields.get(sc.field)
            if v is None or v == "":
                if sc.required:
                    return keys, Decision(False, "unidentified", sc.name)
                continue
            if isinstance(v, bool) or not isinstance(v, (str, int)):
                raise InputError(f"field {sc.field!r} must be a string or integer")
            v = str(v)
            if len(v) > MAX_VALUE_LEN:
                raise InputError(f"field {sc.field!r} is longer than {MAX_VALUE_LEN} chars")
            keys.append((i, v))
        return keys, None

    def acquire(self, fields: Mapping, *, input_tokens: int | None = None, input_chars: int | None = None,
                max_tokens: int | None = None) -> Decision:
        """Decide whether to admit one model call. On admission, call release() when it finishes."""
        if not isinstance(fields, Mapping):
            raise InputError("fields must be a mapping of request fields")
        p = self.policy
        if input_chars is not None:
            _nonneg_int(input_chars, "input_chars")
        if input_tokens is not None:
            _nonneg_int(input_tokens, "input_tokens")
        elif input_chars is None:
            raise InputError("need input_tokens or input_chars")
        if max_tokens is not None:
            _nonneg_int(max_tokens, "max_tokens")
        estimated = input_tokens is None
        tokens = input_tokens if not estimated else math.ceil(Fraction(input_chars) / p.chars_per_token)
        with self._lock:
            keys, bad = self._keys(fields)
            if bad:
                return bad
            base = {"input_tokens": tokens, "estimated": estimated}
            if (p.max_input_chars is not None and input_chars is not None and input_chars > p.max_input_chars) \
                    or (p.max_input_tokens is not None and tokens > p.max_input_tokens):
                return Decision(False, "input-size", "request", **base)
            clamped, effective = False, max_tokens
            if p.max_output_tokens is not None:
                if max_tokens is None:
                    clamped, effective = True, p.max_output_tokens
                elif max_tokens > p.max_output_tokens:
                    if p.on_oversized_output == "reject":
                        return Decision(False, "output-cap", "request", **base)
                    clamped, effective = True, p.max_output_tokens
            cost = tokens + (effective or 0)
            now = self._now()
            states = []
            for i, v in keys:
                lim = p.scopes[i]
                st = self._states.get((i, v))
                if st is None:
                    st = self._states[(i, v)] = _State(lim, now)
                st.refill(lim, now)
                states.append((lim, st))
            for lim, st in states:
                reject = None
                if lim.tokens_per_day is not None and st.used + cost > lim.tokens_per_day:
                    retry = (st.window + 1) * DAY_S - now if cost <= lim.tokens_per_day else None
                    reject = ("quota", retry)
                elif lim.max_concurrent is not None and st.inflight >= lim.max_concurrent:
                    reject = ("concurrency", None)
                elif lim.requests_per_min is not None and st.req_level < 1:
                    reject = ("rate", (1 - st.req_level) * 60 / lim.requests_per_min)
                elif lim.tokens_per_min is not None and st.tok_level < cost:
                    retry = ((cost - st.tok_level) * 60 / lim.tokens_per_min) if cost <= lim.burst_tokens else None
                    reject = ("token-rate", retry)
                if reject:
                    retry_s = None if reject[1] is None else float(reject[1])
                    return Decision(False, reject[0], lim.name, effective, clamped, cost=cost,
                                    retry_after_s=retry_s, **base)
            for lim, st in states:
                st.inflight += 1
                st.used += cost
                if lim.requests_per_min is not None:
                    st.req_level -= 1
                if lim.tokens_per_min is not None:
                    st.tok_level -= cost
            return Decision(True, None, None, effective, clamped, cost=cost, keys=tuple(keys),
                            window=math.floor(now / DAY_S), **base)

    def release(self, decision: Decision, output_tokens: int | None = None) -> None:
        """Free the concurrency slot. With output_tokens, refund unused reserved output tokens (or charge the
        excess when output was uncapped). Safe to call twice; ignores rejected decisions."""
        if output_tokens is not None:
            _nonneg_int(output_tokens, "output_tokens")
        with self._lock:
            if not decision.admitted or decision.released:
                return
            decision.released = True
            delta = 0 if output_tokens is None else output_tokens - (decision.max_tokens or 0)
            if decision.max_tokens is not None:
                delta = min(delta, 0)  # a capped call cannot use more than its cap
            now = self._now()
            for i, v in decision.keys:
                st = self._states.get((i, v))
                if st is None:
                    continue
                lim = self.policy.scopes[i]
                st.refill(lim, now)
                st.inflight = max(0, st.inflight - 1)
                if delta:
                    if lim.tokens_per_min is not None:
                        st.tok_level = min(lim.burst_tokens, st.tok_level - delta)
                    if st.window == decision.window:
                        st.used = max(0, st.used + delta)

    def prune(self) -> int:
        """Drop state for keys that are back to a fresh state (bounded memory under rotating identities)."""
        with self._lock:
            now = self._now()
            drop = []
            for (i, v), st in self._states.items():
                lim = self.policy.scopes[i]
                st.refill(lim, now)
                if st.is_idle(lim, now):
                    drop.append((i, v))
            for k in drop:
                del self._states[k]
            return len(drop)


# ---------------------------------------------------------------------------------------------- simulator
@dataclass
class Event:
    line: int
    t: Fraction
    ts: str
    fields: dict
    input_tokens: int | None
    input_chars: int | None
    max_tokens: int | None
    duration: Fraction
    output_tokens: int | None


def _iso_seconds(value: str, where: str) -> Fraction:
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise InputError(f"{where}: ts {value!r} is not ISO 8601") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = dt - EPOCH
    return Fraction(delta.days * DAY_S + delta.seconds) + Fraction(delta.microseconds, 1_000_000)


def observed_fields(policy: Policy, extra=()) -> list[str]:
    """Request fields the simulator reports and asserts on: every scope field, then any extra fields."""
    out = []
    for f in [s.field for s in policy.identity_scopes] + list(extra):
        if f not in out:
            out.append(f)
    return out


def parse_log(text: str, policy: Policy, extra_fields=()) -> list[Event]:
    fields_wanted = observed_fields(policy, extra_fields)
    events, kind = [], None
    for lineno, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        where = f"log line {lineno}"
        try:
            doc = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InputError(f"{where}: invalid JSON ({exc.msg})") from None
        if not isinstance(doc, dict):
            raise InputError(f"{where}: expected a JSON object")
        ts = doc.get("ts")
        this_kind = "iso" if isinstance(ts, str) else "num" if _is_num(ts) else None
        if this_kind is None:
            raise InputError(f"{where}: ts must be an ISO 8601 string or a number of seconds")
        if kind is not None and this_kind != kind:
            raise InputError(f"{where}: do not mix ISO and numeric ts in one log")
        kind = this_kind
        t = _iso_seconds(ts, where) if this_kind == "iso" else _nonneg_num(ts, f"{where}: ts")
        fields = {}
        for f in fields_wanted:
            v = doc.get(f)
            if v is None:
                continue
            if isinstance(v, bool) or not isinstance(v, (str, int)):
                raise InputError(f"{where}: {f} must be a string or integer")
            if len(str(v)) > MAX_VALUE_LEN:
                raise InputError(f"{where}: {f} is longer than {MAX_VALUE_LEN} chars")
            fields[f] = str(v)
        it, ic = doc.get("input_tokens"), doc.get("input_chars")
        if it is None and ic is None:
            raise InputError(f"{where}: need input_tokens or input_chars")

        def opt_int(key):
            v = doc.get(key)
            return None if v is None else _nonneg_int(v, f"{where}: {key}")
        dur = doc.get("duration_ms")
        events.append(Event(lineno, t, ts if isinstance(ts, str) else str(ts), fields,
                            opt_int("input_tokens"), opt_int("input_chars"), opt_int("max_tokens"),
                            Fraction(0) if dur is None else _nonneg_num(dur, f"{where}: duration_ms") / 1000,
                            opt_int("output_tokens")))
    events.sort(key=lambda e: (e.t, e.line))
    return events


class _Stat:
    __slots__ = ("requests", "admitted", "rejected", "clamped", "admitted_tokens", "inflight", "peak_concurrent",
                 "window", "window_tokens", "peak_rpm", "peak_tpm")

    def __init__(self):
        self.requests = self.admitted = self.clamped = self.admitted_tokens = 0
        self.rejected: dict = {}
        self.inflight = self.peak_concurrent = self.window_tokens = self.peak_rpm = self.peak_tpm = 0
        self.window: deque = deque()

    def admit(self, t: Fraction, cost: int) -> None:
        self.admitted += 1
        self.admitted_tokens += cost
        self.inflight += 1
        self.peak_concurrent = max(self.peak_concurrent, self.inflight)
        self.window.append((t, cost))
        self.window_tokens += cost
        while t - self.window[0][0] >= WINDOW_S:
            self.window_tokens -= self.window.popleft()[1]
        self.peak_rpm = max(self.peak_rpm, len(self.window))
        self.peak_tpm = max(self.peak_tpm, self.window_tokens)

    def as_dict(self) -> dict:
        return {"requests": self.requests, "admitted": self.admitted,
                "rejected": sum(self.rejected.values()),
                "rejected_by_reason": {r: self.rejected[r] for r in REASONS if r in self.rejected},
                "output_clamped": self.clamped, "admitted_tokens": self.admitted_tokens,
                "peak_concurrent": self.peak_concurrent, "peak_requests_per_min": self.peak_rpm,
                "peak_tokens_per_min": self.peak_tpm}


def simulate(policy: Policy, events: list[Event], top: int = 5, extra_fields=()) -> dict:
    """Replay events (sorted by parse_log) through a fresh Limiter on a simulated clock."""
    now = [Fraction(0)]
    lim = Limiter(policy, clock=lambda: now[0])
    observe = observed_fields(policy, extra_fields)
    stats: dict = {}
    fstats: dict = {}
    totals = _Stat()
    by_reason: dict = {}
    by_scope: dict = {}
    estimated = no_duration = 0
    heap: list = []

    def finish(until):
        while heap and (until is None or heap[0][0] <= until):
            end, _, dec, out, sts = heapq.heappop(heap)
            now[0] = max(now[0], end)
            lim.release(dec, out)
            for st in sts:
                st.inflight -= 1

    for ev in events:
        finish(ev.t)
        now[0] = max(now[0], ev.t)
        d = lim.acquire(ev.fields, input_tokens=ev.input_tokens, input_chars=ev.input_chars,
                        max_tokens=ev.max_tokens)
        sts = [totals]
        for sc in policy.scopes:
            value = "*" if sc.is_global else ev.fields.get(sc.field, "(missing)")
            sts.append(stats.setdefault((sc.name, value), _Stat()))
        for f in observe:
            sts.append(fstats.setdefault((f, ev.fields.get(f, "(missing)")), _Stat()))
        estimated += ev.input_tokens is None
        if ev.duration == 0:
            no_duration += 1
        for st in sts:
            st.requests += 1
            st.clamped += d.clamped and d.admitted
            if d.admitted:
                st.admit(ev.t, d.cost)
            else:
                st.rejected[d.reason] = st.rejected.get(d.reason, 0) + 1
        if d.admitted:
            heapq.heappush(heap, (ev.t + ev.duration, ev.line, d, ev.output_tokens, sts))
        else:
            by_reason[d.reason] = by_reason.get(d.reason, 0) + 1
            by_scope[d.scope] = by_scope.get(d.scope, 0) + 1
        finish(ev.t)  # zero-duration requests release at once
    finish(None)

    def table(source, names):
        out = {}
        for name in names:
            rows = {v: s.as_dict() for (n, v), s in source.items() if n == name}
            out[name] = dict(sorted(rows.items(), key=lambda kv: (-kv[1]["admitted_tokens"], kv[0])))
        return out
    by_field = table(fstats, observe)
    ident = [(f, v, row) for f, rows in by_field.items() for v, row in rows.items()]
    offenders = sorted((x for x in ident if x[2]["rejected"]),
                       key=lambda x: (-x[2]["rejected"], -x[2]["admitted_tokens"], x[0], x[1]))[:top]
    consumers = sorted(ident, key=lambda x: (-x[2]["admitted_tokens"], x[0], x[1]))[:top]
    return {
        "requests": totals.requests, "admitted": totals.admitted, "rejected": sum(by_reason.values()),
        "rejected_by_reason": {r: by_reason[r] for r in REASONS if r in by_reason},
        "rejected_by_scope": dict(sorted(by_scope.items())),
        "output_clamped": totals.clamped, "admitted_tokens": totals.admitted_tokens,
        "estimated_input_requests": estimated, "requests_without_duration": no_duration,
        "first_ts": events[0].ts if events else None, "last_ts": events[-1].ts if events else None,
        "scopes": table(stats, [sc.name for sc in policy.scopes]),
        "scope_fields": [sc.field for sc in policy.identity_scopes],
        "by_field": by_field,
        "top_offenders": [{"field": n, "value": v, "rejected": s["rejected"],
                           "rejected_by_reason": s["rejected_by_reason"], "admitted": s["admitted"],
                           "admitted_tokens": s["admitted_tokens"]} for n, v, s in offenders],
        "top_consumers": [{"field": n, "value": v, "admitted": s["admitted"],
                           "admitted_tokens": s["admitted_tokens"]} for n, v, s in consumers],
    }


def check_assertions(report: dict, max_tokens: int | None, max_requests: int | None,
                     must_admit: list) -> list[str]:
    """Budgets per observed field value (each user, key, ip...): what the policy let through, worst case."""
    failures = []
    for fld, rows in report["by_field"].items():
        for value, row in rows.items():
            if max_tokens is not None and row["admitted_tokens"] > max_tokens:
                failures.append(f"{fld}={value} admitted {row['admitted_tokens']:,} tokens (limit {max_tokens:,})")
            if max_requests is not None and row["admitted"] > max_requests:
                failures.append(f"{fld}={value} admitted {row['admitted']:,} requests (limit {max_requests:,})")
    for fld, value in must_admit:
        row = report["by_field"][fld][value]
        if row["rejected"]:
            failures.append(f"{fld}={value} had {row['rejected']} rejected request(s) "
                            f"({_reasons(row['rejected_by_reason'])})")
    return failures


# ---------------------------------------------------------------------------------------------- lint
@dataclass(frozen=True)
class Finding:
    severity: str
    rule: str
    message: str


def lint_policy(p: Policy) -> list[Finding]:
    out: list[Finding] = []

    def add(sev, rule, msg):
        out.append(Finding(sev, rule, msg))

    ident, glob = p.identity_scopes, p.global_scope
    if not ident:
        add("high", "no-identity-scope",
            "only global limits: one client can use the whole capacity and deny service to everyone"
            if glob else "no scopes and no global limits: nothing bounds consumption")
    if p.max_input_chars is None and p.max_input_tokens is None:
        add("high", "no-input-cap", "no max_input_chars or max_input_tokens: one huge prompt can fill the context")
    elif p.max_input_chars is None:
        add("low", "no-char-cap", "add max_input_chars to reject oversized bodies before tokenizing them")
    if p.max_output_tokens is None:
        add("high", "no-output-cap", "no max_output_tokens: callers choose their own output length (and cost)")
    for sc in ident:
        if sc.requests_per_min is None and sc.tokens_per_min is None:
            add("high", "no-scope-rate", f"scope {sc.name!r} has no requests_per_min or tokens_per_min")
        if not sc.required:
            add("medium", "optional-scope",
                f"scope {sc.name!r} is optional: requests without {sc.field!r} skip its limits")
    if ident and all(sc.tokens_per_min is None for sc in ident):
        add("medium", "no-token-rate",
            "no per-scope tokens_per_min: a request-rate limit alone lets few huge requests through")
    if all(sc.max_concurrent is None for sc in p.scopes):
        add("medium", "no-concurrency", "no max_concurrent: slow or long requests can pile up without bound")
    if ident and all(sc.tokens_per_day is None for sc in ident):
        add("medium", "no-quota", "no per-scope tokens_per_day: slow, steady abuse under the rate limit is unbounded")
    if glob is None or not glob.has_limits():
        add("low", "no-global", "no global limits: many identities (or fake accounts) together are unbounded")

    max_in = p.max_input_tokens
    if max_in is None and p.max_input_chars is not None:
        max_in = math.ceil(Fraction(p.max_input_chars) / p.chars_per_token)
    biggest = max_in + p.max_output_tokens if max_in is not None and p.max_output_tokens is not None else None
    for sc in p.scopes:
        if biggest is not None and sc.burst_tokens is not None and biggest > sc.burst_tokens:
            add("high", "request-exceeds-token-burst",
                f"{sc.name}: the largest allowed request ({biggest:,} tokens) exceeds burst_tokens "
                f"({_num(sc.burst_tokens)}) and can never be admitted")
        if biggest is not None and sc.tokens_per_day is not None and biggest > sc.tokens_per_day:
            add("medium", "request-exceeds-quota",
                f"{sc.name}: the largest allowed request ({biggest:,} tokens) exceeds tokens_per_day")
        if sc.burst_tokens is not None and sc.tokens_per_day is not None and sc.burst_tokens > sc.tokens_per_day:
            add("low", "burst-exceeds-quota", f"{sc.name}: burst_tokens is larger than tokens_per_day")
    if glob is not None:
        for sc in ident:
            for key in ("requests_per_min", "tokens_per_min", "max_concurrent", "tokens_per_day"):
                mine, total = getattr(sc, key), getattr(glob, key)
                if mine is not None and total is not None and mine >= total:
                    add("medium", "scope-exceeds-global",
                        f"one {sc.name} may use all of the global {key} ({_num(mine)} >= {_num(total)})")
    order = {"high": 0, "medium": 1, "low": 2}
    return sorted(out, key=lambda f: (order[f.severity], f.rule, f.message))


# ---------------------------------------------------------------------------------------------- output
def _num(v) -> str:
    if isinstance(v, Fraction):
        return f"{v.numerator:,}" if v.denominator == 1 else f"{float(v):,.3f}"
    return f"{v:,}"


def _show(value: str, width: int = 32) -> str:
    s = "".join(c if c.isprintable() else "?" for c in value)
    return s if len(s) <= width else s[:width - 3] + "..."


def _reasons(d: dict) -> str:
    return ", ".join(f"{k} {n}" for k, n in d.items()) or "-"


def print_sim(rep: dict, failures: list, checked: bool) -> None:
    print(f"replayed {rep['requests']:,} request(s) from {rep['first_ts']} to {rep['last_ts']}")
    print(f"admitted {rep['admitted']:,}, rejected {rep['rejected']:,}, output clamped {rep['output_clamped']:,}, "
          f"admitted tokens {rep['admitted_tokens']:,} (input + effective max_tokens)")
    print(f"rejected by reason: {_reasons(rep['rejected_by_reason'])}")
    print(f"rejected by scope:  {_reasons(rep['rejected_by_scope'])}")
    if rep["estimated_input_requests"]:
        print(f"note: {rep['estimated_input_requests']:,} request(s) had no input_tokens; their input tokens are "
              f"ESTIMATES from characters")
    if rep["requests_without_duration"]:
        print(f"note: {rep['requests_without_duration']:,} request(s) had no duration_ms and held no "
              f"concurrency slot")
    sections = [(f"scope {n}", rows) for n, rows in rep["scopes"].items()]
    sections += [(f"field {f}", rows) for f, rows in rep["by_field"].items() if f not in rep["scope_fields"]]
    for title, rows in sections:
        print(f"\n{title}:")
        print(f"  {'value':32} {'req':>6} {'admit':>6} {'reject':>6} {'clamp':>5} {'adm tokens':>11} "
              f"{'peak rpm':>8} {'peak tpm':>9} {'peak conc':>9}  rejections")
        for value, r in rows.items():
            print(f"  {_show(value):32} {r['requests']:>6} {r['admitted']:>6} {r['rejected']:>6} "
                  f"{r['output_clamped']:>5} {r['admitted_tokens']:>11,} {r['peak_requests_per_min']:>8} "
                  f"{r['peak_tokens_per_min']:>9,} {r['peak_concurrent']:>9}  {_reasons(r['rejected_by_reason'])}")
    if rep["top_offenders"]:
        print("\ntop offenders (most rejections):")
        for o in rep["top_offenders"]:
            print(f"  {o['field']}={_show(o['value'])}: {o['rejected']} rejected ({_reasons(o['rejected_by_reason'])}),"
                  f" {o['admitted']} admitted, {o['admitted_tokens']:,} tokens")
    if rep["top_consumers"]:
        print("\ntop consumers (admitted tokens; slow extraction or abuse stays under the rate limits):")
        for o in rep["top_consumers"]:
            print(f"  {o['field']}={_show(o['value'])}: {o['admitted']} admitted, {o['admitted_tokens']:,} tokens")
    if checked:
        print("\nassertions: " + ("FAIL" if failures else "ok"))
        for f in failures:
            print(f"  FAIL {_show(f, 200)}")


def _read(path: str, what: str, cap: int) -> str:
    p = Path(path)
    try:
        if p.stat().st_size > cap:
            raise InputError(f"{what} {path} is larger than {cap:,} bytes")
        return p.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read {what} {path}: {exc}") from None


def read_policy(path: str) -> Policy:
    try:
        doc = json.loads(_read(path, "policy", MAX_POLICY_BYTES))
    except json.JSONDecodeError as exc:
        raise InputError(f"policy {path}: invalid JSON ({exc.msg})") from None
    return load_policy(doc)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sim = sub.add_parser("simulate", help="replay a request log through the policy")
    sim.add_argument("--policy", required=True)
    sim.add_argument("--log", required=True, help="request log, JSON Lines")
    sim.add_argument("--per", action="append", default=[], metavar="FIELD",
                     help="also report and assert per value of this log field (scope fields are always included)")
    sim.add_argument("--max-admitted-tokens", type=int, metavar="N",
                     help="fail if any single field value (user, key, ip...) gets more than N tokens admitted "
                          "(input + effective max_tokens)")
    sim.add_argument("--max-admitted-requests", type=int, metavar="N",
                     help="fail if any single field value gets more than N requests admitted")
    sim.add_argument("--must-admit", action="append", default=[], metavar="FIELD=VALUE",
                     help="fail if any request with this field value is rejected (repeatable)")
    sim.add_argument("--top", type=int, default=5)
    sim.add_argument("--json", action="store_true")
    lint = sub.add_parser("lint", help="flag missing or inconsistent limits")
    lint.add_argument("--policy", required=True)
    lint.add_argument("--fail-on", choices=list(SEVERITIES), default="medium")
    lint.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        policy = read_policy(args.policy)
        if args.cmd == "lint":
            findings = lint_policy(policy)
            failing = [f for f in findings if SEVERITIES[f.severity] >= SEVERITIES[args.fail_on]]
            if args.json:
                print(json.dumps({"findings": [f.__dict__ for f in findings], "failing": len(failing)}, indent=2))
            else:
                for f in findings:
                    print(f"{f.severity.upper():6} {f.rule}: {f.message}")
                print(f"{len(findings)} finding(s), {len(failing)} at or above {args.fail_on}")
            return 1 if failing else 0
        for opt in ("max_admitted_tokens", "max_admitted_requests"):
            if getattr(args, opt) is not None and getattr(args, opt) < 0:
                raise InputError(f"--{opt.replace('_', '-')} must be >= 0")
        if args.top < 0:
            raise InputError("--top must be >= 0")
        for f in args.per:
            if not f or len(f) > 64:
                raise InputError("--per needs a field name of 1-64 characters")
        observe = observed_fields(policy, args.per)
        asserting = args.must_admit or args.max_admitted_tokens is not None or args.max_admitted_requests is not None
        if asserting and not observe:
            raise InputError("assertions need per-identity fields: the policy has no scopes, so add --per FIELD")
        must = []
        for item in args.must_admit:
            fld, sep, value = item.partition("=")
            if not sep or not value or fld not in observe:
                raise InputError(f"--must-admit {item!r}: use FIELD=VALUE with a field from "
                                 f"{', '.join(observe) or '--per'}")
            must.append((fld, value))
        events = parse_log(_read(args.log, "log", MAX_LOG_BYTES), policy, args.per)
        if not events:
            raise InputError("no requests in the log")
        rep = simulate(policy, events, args.top, args.per)
        for fld, value in must:
            if value not in rep["by_field"][fld]:
                raise InputError(f"--must-admit {fld}={value}: no such value in the log")
        failures = check_assertions(rep, args.max_admitted_tokens, args.max_admitted_requests, must)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    checked = bool(asserting)
    if args.json:
        print(json.dumps({**rep, "assertions": {"checked": checked, "failures": failures}}, indent=2))
    else:
        print_sim(rep, failures, checked)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
