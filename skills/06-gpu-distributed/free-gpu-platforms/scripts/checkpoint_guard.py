#!/usr/bin/env python3
"""Plan checkpoints for free GPU sessions and keep a resumable work ledger.

Standard library only, Python 3.10+, no network, no GPU needed.

Free notebooks (Colab free tier, Kaggle) end sessions at a time limit, on idle, or without warning. Long jobs
must therefore stop and save before the limit, save regularly in between, and continue where they stopped in
the next session. This module gives you three pieces:

  plan      CLI: from the total compute a job needs and the session limit, compute a checkpoint interval
            (bounded by the work you accept losing; Young's formula sqrt(2 x C x MTBF) if you know how often
            sessions die), the stop time per session, how many sessions it takes and the quota it uses.
  status    CLI: summarise a ledger file (done / pending / failed units, sessions, last checkpoint).
  Ledger    importable: a JSON "work ledger" of named units (data shards, eval batches, steps) that records
            each finished unit atomically (write temp file + fsync + os.replace), so a restarted session
            skips what is done. It refuses to resume when the run id, config or unit list changed.
  Deadline  importable: a session clock that says when a checkpoint is due and when to stop.

Exit codes:
  plan    0 plan is feasible, 1 not feasible (e.g. the session is too short to do useful work), 2 usage error
  status  0 all units done, 1 work remains, 2 missing or invalid ledger / usage error
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

LEDGER_VERSION = 1
MAX_ERROR_CHARS = 500

# Approximate platform limits, checked 2026-12-18. They change without notice: always prefer what the
# platform shows you (Kaggle: `kaggle quota` or the editor's quota bar; Colab: no published numbers).
PLATFORMS = {
    "kaggle": {"session_hours": 12.0, "weekly_quota_hours": 30.0,
               "note": "Kaggle: ~12 h per GPU session and a weekly GPU quota of about 30 h (checked 2026-12-18); "
                       "check `kaggle quota` for your account"},
    "colab-free": {"session_hours": 12.0, "weekly_quota_hours": None,
                   "note": "Colab free: up to 12 h per session, often less; usage limits are dynamic and not "
                           "published, and idle sessions are disconnected (checked 2026-12-18)"},
}


class LedgerError(ValueError):
    """The ledger file is missing, invalid, or does not match the run being resumed."""


class InputError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def config_fingerprint(config: Any) -> str:
    """sha256 of the config as canonical JSON (sorted keys). Values must be JSON-serialisable."""
    try:
        blob = json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise LedgerError(f"config must be JSON-serialisable: {exc}") from None
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def atomic_write_json(path: Path, data: Any) -> None:
    """Write JSON so that readers see either the old file or the new one, never a partial file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if os.name == "posix":  # make the rename itself durable; not possible on Windows
        try:
            dfd = os.open(str(path.parent), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass


def _validate_units(units: Iterable[str]) -> list[str]:
    out = list(units)
    if not out:
        raise LedgerError("units must not be empty")
    for u in out:
        if not isinstance(u, str) or not u.strip():
            raise LedgerError("every unit must be a non-empty string")
    if len(set(out)) != len(out):
        raise LedgerError("unit names must be unique")
    return out


def load_ledger_data(path: Path) -> dict:
    """Read and validate a ledger file. Raises LedgerError."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise LedgerError(f"ledger not found: {path}") from None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LedgerError(f"cannot read ledger {path}: {exc}") from None
    if not isinstance(data, dict) or data.get("version") != LEDGER_VERSION:
        raise LedgerError(f"{path} is not a version-{LEDGER_VERSION} ledger")
    for key, typ in (("run_id", str), ("config_sha256", str), ("units", list), ("done", dict),
                     ("failures", dict), ("sessions", list)):
        if not isinstance(data.get(key), typ):
            raise LedgerError(f"ledger field {key!r} is missing or has the wrong type")
    units = _validate_units(data["units"])
    unknown = (set(data["done"]) | set(data["failures"])) - set(units)
    if unknown:
        raise LedgerError(f"ledger records unknown units: {sorted(unknown)[:5]}")
    ckpt = data.get("checkpoint")
    if ckpt is not None and not (isinstance(ckpt, dict) and isinstance(ckpt.get("step"), int)
                                 and not isinstance(ckpt.get("step"), bool) and ckpt["step"] >= 0):
        raise LedgerError("ledger field 'checkpoint' is invalid")
    return data


class Ledger:
    """A resumable record of finished work units, saved atomically after every change.

    >>> ledger = Ledger.open("ledger.json", run_id="sft-v1", units=[f"shard-{i}" for i in range(8)],
    ...                      config={"lr": 2e-4, "rank": 16})
    >>> for unit in ledger.pending():
    ...     process(unit)                      # your work; it should write its own output first
    ...     ledger.mark_done(unit, {"rows": 1000})

    Keep the ledger next to the outputs it describes (Kaggle: /kaggle/working; Colab: your mounted Drive).
    """

    def __init__(self, path: Path, data: dict):
        self.path = Path(path)
        self._data = data

    # ---- construction ------------------------------------------------------------------------------------
    @classmethod
    def open(cls, path: str | os.PathLike, *, run_id: str, units: Iterable[str], config: Any = None) -> "Ledger":
        """Create the ledger, or resume it if it exists and matches run_id, config and units."""
        if not isinstance(run_id, str) or not run_id.strip():
            raise LedgerError("run_id must be a non-empty string")
        units = _validate_units(units)
        sha = config_fingerprint(config)
        path = Path(path)
        if path.exists():
            data = load_ledger_data(path)
            if data["run_id"] != run_id:
                raise LedgerError(f"ledger belongs to run {data['run_id']!r}, not {run_id!r}; use a new file")
            if data["config_sha256"] != sha:
                raise LedgerError("config changed since the ledger was created; resuming would mix two "
                                  "configurations. Use a new run_id and ledger file")
            if data["units"] != units:
                raise LedgerError("unit list changed since the ledger was created; use a new run_id")
        else:
            data = {"version": LEDGER_VERSION, "run_id": run_id, "config_sha256": sha, "created": _now(),
                    "units": units, "done": {}, "failures": {}, "sessions": [], "checkpoint": None}
        data["sessions"].append({"started": _now(), "pid": os.getpid()})
        ledger = cls(path, data)
        ledger.save()
        return ledger

    @classmethod
    def load(cls, path: str | os.PathLike) -> "Ledger":
        """Read an existing ledger without starting a session (for inspection)."""
        return cls(Path(path), load_ledger_data(Path(path)))

    # ---- queries -----------------------------------------------------------------------------------------
    @property
    def run_id(self) -> str:
        return self._data["run_id"]

    @property
    def units(self) -> list[str]:
        return list(self._data["units"])

    def is_done(self, unit: str) -> bool:
        return unit in self._data["done"]

    def pending(self) -> Iterator[str]:
        """Units not yet done, in their original order. Safe to call while marking units done."""
        for unit in list(self._data["units"]):
            if unit not in self._data["done"]:
                yield unit

    def summary(self) -> dict:
        total = len(self._data["units"])
        done = len(self._data["done"])
        failed_pending = [u for u in self._data["failures"] if u not in self._data["done"]]
        return {"run_id": self.run_id, "total": total, "done": done, "remaining": total - done,
                "percent_done": round(100.0 * done / total, 2), "complete": done == total,
                "sessions": len(self._data["sessions"]), "failed_units": sorted(failed_pending),
                "checkpoint": self._data.get("checkpoint"), "next_unit": next(self.pending(), None),
                "updated": self._data.get("updated")}

    @property
    def checkpoint(self) -> dict | None:
        ckpt = self._data.get("checkpoint")
        return dict(ckpt) if ckpt else None

    # ---- updates (each one is saved atomically) ------------------------------------------------------------
    def _check_unit(self, unit: str) -> None:
        if unit not in set(self._data["units"]):
            raise LedgerError(f"unknown unit {unit!r}")

    def mark_done(self, unit: str, info: dict | None = None) -> bool:
        """Record a finished unit. Returns False if it was already done (idempotent)."""
        self._check_unit(unit)
        if unit in self._data["done"]:
            return False
        if info is not None:
            config_fingerprint(info)  # must be JSON-serialisable
        self._data["done"][unit] = {"at": _now(), "info": info or {}}
        self.save()
        return True

    def mark_failed(self, unit: str, error: str) -> int:
        """Record a failed attempt (the unit stays pending). Returns the attempt count."""
        self._check_unit(unit)
        entry = self._data["failures"].setdefault(unit, {"attempts": 0})
        entry["attempts"] += 1
        entry["last_error"] = str(error)[:MAX_ERROR_CHARS]
        entry["at"] = _now()
        self.save()
        return entry["attempts"]

    def record_checkpoint(self, step: int, path: str, extra: dict | None = None) -> None:
        """Remember the last checkpoint that was fully written (call it after the save returns)."""
        if isinstance(step, bool) or not isinstance(step, int) or step < 0:
            raise LedgerError("step must be a non-negative integer")
        prev = self._data.get("checkpoint")
        if prev and step < prev["step"]:
            raise LedgerError(f"checkpoint step {step} is older than the recorded step {prev['step']}")
        if extra is not None:
            config_fingerprint(extra)
        self._data["checkpoint"] = {"step": step, "path": str(path), "at": _now(), "extra": extra or {}}
        self.save()

    def save(self) -> None:
        self._data["updated"] = _now()
        atomic_write_json(self.path, self._data)


class Deadline:
    """Session clock: when is a checkpoint due, and when must the job stop?

    limit_minutes      the platform's session limit (e.g. 12 h = 720)
    margin_minutes     stop this long before the limit, to save and copy outputs
    every_minutes      checkpoint interval (from `checkpoint_guard.py plan`)
    elapsed_minutes    time the session had already used when this object was created (setup, installs)
    """

    def __init__(self, limit_minutes: float, margin_minutes: float, every_minutes: float,
                 elapsed_minutes: float = 0.0, clock: Callable[[], float] = time.monotonic):
        for name, v in (("limit_minutes", limit_minutes), ("every_minutes", every_minutes)):
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v > 0):
                raise InputError(f"{name} must be a positive number")
        for name, v in (("margin_minutes", margin_minutes), ("elapsed_minutes", elapsed_minutes)):
            if not (isinstance(v, (int, float)) and math.isfinite(v) and v >= 0):
                raise InputError(f"{name} must be a non-negative number")
        if margin_minutes >= limit_minutes:
            raise InputError("margin_minutes must be smaller than limit_minutes")
        self._clock = clock
        self._start = clock() - elapsed_minutes * 60.0
        self._stop_at = self._start + (limit_minutes - margin_minutes) * 60.0
        self._every = every_minutes * 60.0
        self._last_ckpt = clock()

    def remaining_seconds(self) -> float:
        """Seconds left before the job must stop (negative once past the stop time)."""
        return self._stop_at - self._clock()

    def should_stop(self, next_unit_seconds: float = 0.0) -> bool:
        """True when the stop time is reached, or the next unit would not finish before it."""
        return self.remaining_seconds() <= max(0.0, next_unit_seconds)

    def checkpoint_due(self) -> bool:
        return self._clock() - self._last_ckpt >= self._every

    def mark_checkpoint(self) -> None:
        self._last_ckpt = self._clock()


# ---- planning -------------------------------------------------------------------------------------------------
def make_plan(work_hours: float, session_hours: float, *, margin_minutes: float = 20.0, setup_minutes: float = 10.0,
              checkpoint_minutes: float = 2.0, max_loss_minutes: float = 30.0, mtbf_hours: float | None = None,
              seconds_per_step: float | None = None, weekly_quota_hours: float | None = None) -> dict:
    session_min = session_hours * 60.0
    usable = session_min - margin_minutes - setup_minutes
    warnings: list[str] = []
    result: dict[str, Any] = {"work_hours": work_hours, "session_hours": session_hours,
                              "margin_minutes": margin_minutes, "setup_minutes": setup_minutes,
                              "checkpoint_minutes": checkpoint_minutes, "usable_minutes_per_session": usable}
    if usable <= checkpoint_minutes:
        result.update(feasible=False, reason="session limit minus setup and safety margin leaves no time for "
                                             "work and a checkpoint", warnings=warnings)
        return result

    interval = max_loss_minutes
    basis = "max-loss"
    if mtbf_hours is not None:
        young = math.sqrt(2.0 * checkpoint_minutes * mtbf_hours * 60.0)   # Young (1974)
        if young < interval:
            interval, basis = young, "young"
    interval = min(interval, usable - checkpoint_minutes)
    if interval < checkpoint_minutes:
        warnings.append("checkpoint interval is shorter than one checkpoint save: more time saving than working; "
                        "make checkpoints cheaper (adapters only, fewer files) or accept more lost work")
    if interval <= 0:
        result.update(feasible=False, reason="no room for a checkpoint interval", warnings=warnings)
        return result
    overhead = checkpoint_minutes / (interval + checkpoint_minutes)
    if overhead > 0.10:
        warnings.append(f"checkpointing takes {overhead:.0%} of the time; consider a longer interval or a smaller "
                        "checkpoint (save the adapter/optimizer only, not the base model)")

    productive_per_session = usable * (1.0 - overhead)
    work_min = work_hours * 60.0
    sessions = max(1, math.ceil(work_min / productive_per_session - 1e-9))
    quota_hours = (work_min / (1.0 - overhead) + sessions * (setup_minutes + checkpoint_minutes)) / 60.0
    result.update({
        "feasible": True,
        "checkpoint_every_minutes": round(interval, 2),
        "interval_basis": basis,
        "checkpoint_overhead_fraction": round(overhead, 4),
        "stop_after_minutes": round(session_min - margin_minutes, 2),
        "productive_minutes_per_session": round(productive_per_session, 2),
        "sessions_needed": sessions,
        "gpu_hours_used": round(quota_hours, 2),
        "expected_loss_per_interruption_minutes": round(interval / 2.0 + setup_minutes, 2),
    })
    if seconds_per_step is not None:
        result["save_steps"] = max(1, int(interval * 60.0 // seconds_per_step))
        result["stop_after_steps_per_session"] = max(1, int(productive_per_session * 60.0 // seconds_per_step))
    if weekly_quota_hours is not None:
        weeks = quota_hours / weekly_quota_hours
        result["weekly_quota_hours"] = weekly_quota_hours
        result["weeks_of_quota"] = round(weeks, 2)
        if weeks > 1:
            warnings.append(f"needs about {weeks:.1f} weeks of quota: shrink the job (smaller model, fewer epochs, "
                            "shorter sequences) or plan for several weeks")
    if mtbf_hours is not None and mtbf_hours * 60.0 < interval:
        warnings.append("sessions die more often than the checkpoint interval: most work would be lost")
    result["warnings"] = warnings
    return result


def _positive(name: str, v: float | None, allow_zero: bool = False) -> None:
    if v is None:
        return
    if not math.isfinite(v) or v < 0 or (v == 0 and not allow_zero):
        raise InputError(f"--{name} must be a {'non-negative' if allow_zero else 'positive'} finite number")


def cmd_plan(args) -> int:
    preset = PLATFORMS.get(args.platform) if args.platform else None
    session_hours = args.session_hours if args.session_hours is not None else (preset or {}).get("session_hours")
    if session_hours is None:
        raise InputError("give --session-hours or --platform")
    quota = args.weekly_quota_hours
    if quota is None and preset:
        quota = preset["weekly_quota_hours"]
    _positive("work-hours", args.work_hours)
    _positive("session-hours", session_hours)
    _positive("margin-minutes", args.margin_minutes, allow_zero=True)
    _positive("setup-minutes", args.setup_minutes, allow_zero=True)
    _positive("checkpoint-minutes", args.checkpoint_minutes)
    _positive("max-loss-minutes", args.max_loss_minutes)
    _positive("mtbf-hours", args.mtbf_hours)
    _positive("seconds-per-step", args.seconds_per_step)
    _positive("weekly-quota-hours", quota)
    plan = make_plan(args.work_hours, session_hours, margin_minutes=args.margin_minutes,
                     setup_minutes=args.setup_minutes, checkpoint_minutes=args.checkpoint_minutes,
                     max_loss_minutes=args.max_loss_minutes, mtbf_hours=args.mtbf_hours,
                     seconds_per_step=args.seconds_per_step, weekly_quota_hours=quota)
    if preset:
        plan["platform"] = args.platform
        plan["platform_note"] = preset["note"]
    if args.json:
        print(json.dumps(plan, indent=2))
    elif not plan["feasible"]:
        print(f"NOT FEASIBLE: {plan['reason']}")
    else:
        print(f"job: {plan['work_hours']:g} h of compute; session limit {plan['session_hours']:g} h")
        print(f"  checkpoint every      {plan['checkpoint_every_minutes']:g} min ({plan['interval_basis']}), "
              f"overhead {plan['checkpoint_overhead_fraction']:.1%}")
        if "save_steps" in plan:
            print(f"  = save every          {plan['save_steps']} steps")
        print(f"  stop and save after   {plan['stop_after_minutes']:g} min of each session")
        print(f"  sessions needed       {plan['sessions_needed']}")
        print(f"  GPU hours used        {plan['gpu_hours_used']:g}"
              + (f" ({plan['weeks_of_quota']:g} weeks of a {plan['weekly_quota_hours']:g} h quota)"
                 if "weeks_of_quota" in plan else ""))
        print(f"  work lost per crash   ~{plan['expected_loss_per_interruption_minutes']:g} min (incl. setup)")
    if not args.json:
        for w in plan.get("warnings", []):
            print(f"warning: {w}")
        if preset:
            print(f"note: {preset['note']}")
    return 0 if plan["feasible"] else 1


def cmd_status(args) -> int:
    ledger = Ledger.load(args.ledger)
    s = ledger.summary()
    if args.json:
        print(json.dumps(s, indent=2))
    else:
        print(f"run {s['run_id']}: {s['done']}/{s['total']} units done ({s['percent_done']:g}%), "
              f"{s['remaining']} remaining, {s['sessions']} session(s)")
        if s["next_unit"] is not None:
            print(f"  next unit: {s['next_unit']}")
        if s["checkpoint"]:
            print(f"  last checkpoint: step {s['checkpoint']['step']} at {s['checkpoint']['path']}")
        if s["failed_units"]:
            print(f"  failed and still pending: {', '.join(s['failed_units'][:10])}")
        print("COMPLETE" if s["complete"] else "IN PROGRESS")
    return 0 if s["complete"] else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("plan", help="plan checkpoint interval and sessions for a long job")
    pl.add_argument("--work-hours", type=float, required=True, help="GPU compute the job needs, in hours")
    pl.add_argument("--platform", choices=sorted(PLATFORMS), help="fill in approximate limits (checked 2026-12-18)")
    pl.add_argument("--session-hours", type=float, help="session limit in hours (overrides --platform)")
    pl.add_argument("--weekly-quota-hours", type=float, help="weekly GPU quota in hours (overrides --platform)")
    pl.add_argument("--margin-minutes", type=float, default=20.0, help="stop this long before the limit (20)")
    pl.add_argument("--setup-minutes", type=float, default=10.0, help="install + load + restore per session (10)")
    pl.add_argument("--checkpoint-minutes", type=float, default=2.0, help="time to write one checkpoint (2)")
    pl.add_argument("--max-loss-minutes", type=float, default=30.0, help="most work you accept losing (30)")
    pl.add_argument("--mtbf-hours", type=float, help="mean time between unexpected disconnects, if known")
    pl.add_argument("--seconds-per-step", type=float, help="measured seconds per optimizer step -> save_steps")
    pl.add_argument("--json", action="store_true")
    st = sub.add_parser("status", help="summarise a ledger file")
    st.add_argument("ledger", help="path to the ledger JSON")
    st.add_argument("--json", action="store_true")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        return cmd_plan(args) if args.cmd == "plan" else cmd_status(args)
    except (InputError, LedgerError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
