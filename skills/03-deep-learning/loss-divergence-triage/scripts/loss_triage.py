#!/usr/bin/env python3
"""Find what went wrong in a training loss curve: NaN/Inf, spikes, divergence, plateaus, overfitting.

Standard library only, Python 3.10+, no network.

Input (auto-detected):
  * JSON Lines, one record per logged step: {"step": 10, "loss": 2.31, "grad_norm": 1.2, "lr": 3e-4,
    "eval_loss": 2.4}  (grad_norm, lr, eval_loss optional; "learning_rate" is accepted for lr)
  * a Hugging Face Trainer trainer_state.json ({"log_history": [...]})
NaN/Inf may appear as the JSON tokens NaN / Infinity or as strings "nan" / "inf".

Findings (each with the step where it starts):
  nonfinite        first NaN/Inf loss or grad norm (and whether the grad norm blew up first)
  spike            loss far above the median of the last 5 points, measured in step-to-step noise units
  divergence       loss trends upward over the recent window and ends well above its best value
  plateau          no meaningful improvement over the last part of training
  uniform-guess    loss stays near ln(vocab size): the model predicts a uniform distribution (--vocab-size)
  overfitting      eval loss rising while train loss keeps falling

Exit codes: 0 no blocking problem, 1 nonfinite or divergence found, 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

MAX_BYTES = 200_000_000


@dataclass
class Point:
    step: int
    loss: float | None
    grad_norm: float | None
    lr: float | None
    eval_loss: float | None


@dataclass
class Finding:
    kind: str
    step: int
    detail: str
    blocking: bool


def _val(v, where: str) -> float | None:
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError(f"{where}: boolean is not a number")
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str) and v.strip().lower() in ("nan", "inf", "+inf", "-inf", "infinity", "-infinity"):
        return float(v.strip().lower().replace("infinity", "inf"))
    raise ValueError(f"{where}: {v!r} is not a number")


def _point(rec: dict, where: str) -> Point | None:
    step = rec.get("step", rec.get("global_step"))
    if isinstance(step, bool) or not isinstance(step, int) or step < 0:
        raise ValueError(f"{where}: step must be a non-negative integer")
    loss = _val(rec.get("loss", rec.get("train_loss") if "train_runtime" not in rec else None), f"{where}.loss")
    p = Point(step, loss, _val(rec.get("grad_norm"), f"{where}.grad_norm"),
              _val(rec.get("lr", rec.get("learning_rate")), f"{where}.lr"),
              _val(rec.get("eval_loss"), f"{where}.eval_loss"))
    if p.loss is None and p.eval_loss is None:
        return None  # e.g. a summary row
    return p


def parse(text: str) -> list[Point]:
    stripped = text.strip()
    if not stripped:
        return []
    records: list[tuple[dict, str]] = []
    try:
        whole = json.loads(stripped)
    except json.JSONDecodeError:
        whole = None
    if isinstance(whole, dict) and isinstance(whole.get("log_history"), list):
        records = [(r, f"log_history[{i}]") for i, r in enumerate(whole["log_history"])]
    elif isinstance(whole, list):
        records = [(r, f"item {i}") for i, r in enumerate(whole)]
    elif isinstance(whole, dict) and "step" in whole:
        records = [(whole, "record")]
    else:
        for lineno, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            try:
                records.append((json.loads(line), f"line {lineno}"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"line {lineno}: invalid JSON ({exc.msg})") from None
    points = []
    for rec, where in records:
        if not isinstance(rec, dict):
            raise ValueError(f"{where}: expected an object")
        p = _point(rec, where)
        if p:
            points.append(p)
    points.sort(key=lambda p: p.step)
    return points


def _median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _slope(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx if sxx else 0.0


def analyse(points: list[Point], window: int, spike_z: float, vocab: int | None) -> tuple[list[Finding], dict]:
    findings: list[Finding] = []
    train = [p for p in points if p.loss is not None]
    if len(train) < 5:
        raise ValueError(f"need at least 5 training-loss points, got {len(train)}")

    # 1. first non-finite value
    first_bad = next((p for p in train if not math.isfinite(p.loss)
                      or (p.grad_norm is not None and not math.isfinite(p.grad_norm))), None)
    if first_bad:
        what = "loss" if not math.isfinite(first_bad.loss) else "grad_norm"
        before = [p for p in train if p.step < first_bad.step and p.grad_norm is not None
                  and math.isfinite(p.grad_norm)]
        detail = f"first non-finite {what} at step {first_bad.step}"
        if len(before) >= 6:
            recent = [p.grad_norm for p in before[-3:]]
            base = _median([p.grad_norm for p in before[:-3]])
            if base > 0 and max(recent) > 10 * base:
                detail += f"; grad norm rose to {max(recent):.3g} (median {base:.3g}) just before: explosion"
        if first_bad.lr is not None:
            detail += f"; lr at that step {first_bad.lr:.3g}"
        findings.append(Finding("nonfinite", first_bad.step, detail, True))
    finite = [p for p in train if math.isfinite(p.loss) and (first_bad is None or p.step < first_bad.step)]
    if len(finite) < 5:
        return findings, {"points": len(train), "finite_points": len(finite)}

    losses = [p.loss for p in finite]
    # 2. spikes: distance from the median of the last 5 points, in units of the step-to-step noise.
    #    Noise comes from the MAD of successive differences, so a falling trend does not inflate it.
    spikes = []
    for i in range(window, len(finite)):
        hist = losses[i - window:i]
        diffs = [b - a for a, b in zip(hist, hist[1:])]
        md = _median(diffs)
        local = _median(hist[-5:]) + 3 * _median(diffs[-5:])   # last-5 median lags a trend: project it
        sigma = 1.4826 * _median([abs(d - md) for d in diffs]) / math.sqrt(2) or 1e-12
        if (losses[i] - local) / sigma > spike_z and losses[i] > local * 1.03:
            spikes.append((finite[i], losses[i], local))
    for p, val, med in spikes[:5]:
        gn = f", grad norm {p.grad_norm:.3g}" if p.grad_norm is not None else ""
        findings.append(Finding("spike", p.step, f"loss {val:.4g} vs expected ~{med:.4g}{gn}", False))
    if len(spikes) > 5:
        findings.append(Finding("spike", spikes[5][0].step, f"{len(spikes) - 5} more spike(s)", False))

    # 3. divergence: last window trends up and ends well above the best loss
    tail = finite[-window:] if len(finite) >= window else finite
    best = min(losses)
    best_step = finite[losses.index(best)].step
    end = _median([p.loss for p in tail[-max(3, len(tail) // 4):]])
    up = _slope([float(p.step) for p in tail], [p.loss for p in tail])
    if up > 0 and end > best + max(0.1 * abs(best), 0.05) and finite[-1].step > best_step:
        detail = f"loss rose from best {best:.4g} (step {best_step}) to ~{end:.4g}"
        lrs = [(p.step, p.lr) for p in finite if p.lr is not None]
        if lrs:
            peak_step, peak_lr = max(lrs, key=lambda t: t[1])
            interval = _median([b.step - a.step for a, b in zip(finite, finite[1:])]) or 1
            if abs(peak_step - best_step) <= window * interval:
                detail += f"; started near the learning-rate peak ({peak_lr:.3g} at step {peak_step})"
        findings.append(Finding("divergence", best_step, detail, True))
        # spikes after the turning point are part of the divergence, not separate events
        findings = [f for f in findings if not (f.kind == "spike" and f.step > best_step)]

    # 4. plateau: last third improves by < 1% over its start (only when not diverging)
    if not any(f.kind == "divergence" for f in findings) and len(finite) >= 3 * 5:
        third = finite[len(finite) * 2 // 3:]
        start = _median([p.loss for p in third[:5]])
        stop = _median([p.loss for p in third[-5:]])
        if start > 0 and (start - stop) / start < 0.01:
            findings.append(Finding("plateau", third[0].step,
                                    f"loss ~{start:.4g} -> ~{stop:.4g} over the last third of training", False))

    # 5. uniform guess for language models
    if vocab:
        ln_v = math.log(vocab)
        late = finite[len(finite) // 2:]
        if late and all(abs(p.loss - ln_v) < 0.05 * ln_v for p in late):
            findings.append(Finding("uniform-guess", late[0].step,
                                    f"loss stays near ln({vocab}) = {ln_v:.3f}: the model is not learning "
                                    "(check labels/shift, masking, lr, frozen params)", True))

    # 6. overfitting: eval loss rises over its last points while train loss falls
    evals = [p for p in points if p.eval_loss is not None and math.isfinite(p.eval_loss)]
    if len(evals) >= 4:
        best_eval = min(evals, key=lambda p: p.eval_loss)
        last = evals[-1]
        train_after = [p.loss for p in finite if p.step >= best_eval.step]
        if (last.step > best_eval.step and last.eval_loss > best_eval.eval_loss * 1.03 and len(train_after) >= 2
                and train_after[-1] < train_after[0]):
            findings.append(Finding("overfitting", best_eval.step,
                                    f"eval loss best {best_eval.eval_loss:.4g} at step {best_eval.step}, now "
                                    f"{last.eval_loss:.4g} while train loss keeps falling", False))

    summary = {"points": len(train), "finite_points": len(finite), "first_loss": losses[0],
               "best_loss": best, "best_step": best_step, "last_loss": losses[-1]}
    return findings, summary


ACTIONS = {
    "nonfinite": ["re-run from the last good checkpoint with anomaly logging (torch.autograd.set_detect_anomaly "
                  "for a few steps; it is slow)", "clip gradients (clip_grad_norm_ 1.0) and log the grad norm",
                  "fp16: use GradScaler or switch to bf16; check for log(0), division by zero, sqrt of negatives",
                  "lower the peak learning rate or lengthen warm-up; check the data batch at that step"],
    "spike": ["inspect the batches at the spike steps (bad or extreme samples, very long sequences)",
              "clip gradients; lower the learning rate or raise Adam epsilon / beta2 < 0.999 for instability",
              "occasional spikes that recover are normal; repeated or growing ones are not"],
    "divergence": ["lower the peak learning rate (often 2-3x) and/or lengthen warm-up",
                   "resume from the checkpoint before the rise, skip the offending data, re-run",
                   "check the LR schedule actually decays (a restart or a misconfigured scheduler)"],
    "plateau": ["check the learning rate is not decayed to ~0 too early, and that parameters are trainable",
                "overfit one batch: if it cannot reach ~0 loss, there is a bug (see training-sanity-checks)",
                "more data/capacity or a different lr; plateaus near the data's entropy floor are expected"],
    "uniform-guess": ["verify labels: shifted correctly, padding masked with -100, not all ignored",
                      "verify gradients flow: requires_grad, optimizer has the params, lr > 0",
                      "run the overfit-one-batch test (training-sanity-checks)"],
    "overfitting": ["stop or pick the checkpoint at the best eval loss", "more/augmented data, regularisation, "
                    "fewer epochs; for fine-tuning: lower lr, fewer epochs, LoRA with smaller rank"],
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("log", help="JSON Lines training log or trainer_state.json")
    parser.add_argument("--window", type=int, default=20, help="points in the trailing window (default 20)")
    parser.add_argument("--spike-z", type=float, default=6.0, help="robust z-score for a spike (default 6)")
    parser.add_argument("--vocab-size", type=int, help="language models: flags loss stuck at ln(vocab)")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.window < 5:
            raise ValueError("--window must be at least 5")
        if not math.isfinite(args.spike_z) or args.spike_z <= 0:
            raise ValueError("--spike-z must be positive")
        if args.vocab_size is not None and args.vocab_size < 2:
            raise ValueError("--vocab-size must be at least 2")
        path = Path(args.log)
        if path.stat().st_size > MAX_BYTES:
            raise ValueError(f"{path} is larger than {MAX_BYTES} bytes")
        points = parse(path.read_text(encoding="utf-8"))
        findings, summary = analyse(points, args.window, args.spike_z, args.vocab_size)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    kinds = []
    for f in findings:
        if f.kind not in kinds:
            kinds.append(f.kind)
    actions = {k: ACTIONS[k] for k in kinds}
    if args.json:
        print(json.dumps({"summary": summary, "findings": [asdict(f) for f in findings], "actions": actions},
                         indent=2, allow_nan=False, default=str))
    else:
        if "best_loss" in summary:
            print(f"{summary['points']} points; loss {summary['first_loss']:.4g} -> best {summary['best_loss']:.4g} "
                  f"(step {summary['best_step']}) -> last {summary['last_loss']:.4g}")
        if not findings:
            print("no problems found")
        for f in findings:
            print(f"{'BLOCK' if f.blocking else 'warn ':5} {f.kind:13} step {f.step:<8} {f.detail}")
        for k, acts in actions.items():
            print(f"\n{k}:")
            for a in acts:
                print(f"  - {a}")
    return 1 if any(f.blocking for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
