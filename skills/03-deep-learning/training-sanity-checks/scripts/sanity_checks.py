#!/usr/bin/env python3
"""Pre-flight sanity checks for a PyTorch training setup, before you spend GPU hours.

The checks themselves are plain Python (standard library, Python 3.10+) so they are testable anywhere;
`run_torch_checks` applies them to a real model and batch when PyTorch is installed.

  1. initial loss       cross-entropy at init should be about ln(num_classes) (or ln(vocab) for LMs)
  2. overfit one batch  the same batch, many steps: loss must fall close to zero
  3. gradient flow      after one backward pass every trainable parameter has a finite, non-zero gradient
  4. input/label check  labels in range, not all ignored, no NaN/Inf in inputs (torch harness)

CLI (no PyTorch needed), on numbers you collected:
  init-loss --loss 10.9 --classes 50257
  overfit   --losses losses.json            (JSON list of the per-step losses on one batch)
  grads     --grads grads.json              ({"param.name": grad_norm or null, ...})
Exit codes: 0 pass, 1 a check failed, 2 usage or input error.

In code (needs torch):
  from sanity_checks import run_torch_checks
  report = run_torch_checks(model, batch, loss_fn, lambda p: torch.optim.AdamW(p, lr=1e-3), num_classes=...)
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    hints: list = field(default_factory=list)


def check_init_loss(loss: float, num_classes: int, rel_tol: float = 0.25) -> Check:
    """Cross-entropy at initialisation should be close to ln(C) for a model that predicts ~uniformly."""
    if not math.isfinite(loss):
        return Check("initial-loss", False, f"initial loss is {loss}",
                     ["check inputs for NaN/Inf and the loss function inputs (logits, not probabilities)"])
    expected = math.log(num_classes)
    ok = abs(loss - expected) <= rel_tol * expected
    detail = f"initial loss {loss:.4g}, expected ~ln({num_classes}) = {expected:.4g}"
    hints = []
    if not ok and loss > expected:
        hints = ["loss far above ln(C): output layer initialised too large, logits scaled up, or the loss gets "
                 "probabilities/log-probabilities instead of logits",
                 "language models: check the output head init (small std) and that no softmax is applied twice"]
    elif not ok:
        hints = ["loss far below ln(C) at init: labels may leak into the inputs (e.g. targets not shifted for "
                 "next-token prediction), or the task is trivial / mostly ignored labels"]
    return Check("initial-loss", ok, detail, hints)


def check_overfit(losses: list[float], target_ratio: float = 0.05, abs_target: float = 0.1) -> Check:
    """On one fixed batch, loss should drop to near zero: below abs_target or below target_ratio x start."""
    if len(losses) < 10:
        return Check("overfit-one-batch", False, f"need at least 10 steps, got {len(losses)}",
                     ["run 100-300 steps on the same batch"])
    if not all(math.isfinite(x) for x in losses):
        first = next(i for i, x in enumerate(losses) if not math.isfinite(x))
        return Check("overfit-one-batch", False, f"loss became non-finite at step {first}",
                     ["lower the learning rate; check for log(0)/division by zero; see loss-divergence-triage"])
    start, best, end = losses[0], min(losses), losses[-1]
    ok = end <= max(abs_target, target_ratio * start)
    detail = f"loss {start:.4g} -> {end:.4g} (best {best:.4g}) over {len(losses)} steps"
    hints = []
    if not ok:
        if best <= max(abs_target, target_ratio * start):
            hints.append("it reached a low loss and then rose: the learning rate is too high")
        elif start - end < 0.1 * start:
            hints += ["loss barely moves: parameters frozen or missing from the optimizer, lr too low or zero, "
                      "gradients detached (.detach(), .item(), numpy round-trips, torch.no_grad left on)",
                      "check model.train() and that optimizer.step() and zero_grad() are both called"]
        else:
            hints += ["loss falls but not to zero: train longer on the batch, raise lr, disable dropout/"
                      "augmentation/weight decay for this test, or the model is too small for even one batch",
                      "labels may be inconsistent within the batch (wrong pairing of inputs and labels)"]
    return Check("overfit-one-batch", ok, detail, hints)


def check_grads(grads: dict, explode_ratio: float = 1e3) -> Check:
    """grads maps trainable parameter name -> gradient norm (None if the parameter got no gradient)."""
    if not grads:
        return Check("gradient-flow", False, "no trainable parameters", ["check requires_grad / freezing logic"])
    missing = sorted(n for n, g in grads.items() if g is None)
    nonfinite = sorted(n for n, g in grads.items() if g is not None and not math.isfinite(g))
    zero = sorted(n for n, g in grads.items() if g is not None and math.isfinite(g) and g == 0.0)
    finite = [g for g in grads.values() if g is not None and math.isfinite(g) and g > 0]
    big = []
    if finite:
        med = sorted(finite)[len(finite) // 2]
        big = sorted(n for n, g in grads.items() if g is not None and math.isfinite(g) and g > explode_ratio * med)
    ok = not (missing or nonfinite or zero or big)
    parts = [f"{len(grads)} trainable parameter tensors"]
    hints = []
    if missing:
        parts.append(f"{len(missing)} without a gradient (e.g. {', '.join(missing[:3])})")
        hints.append("no gradient: the parameter is not used in the forward pass for this batch, the graph is "
                     "cut (.detach(), .data, numpy), or it belongs to an unused branch/head")
    if zero:
        parts.append(f"{len(zero)} with an all-zero gradient (e.g. {', '.join(zero[:3])})")
        hints.append("zero gradient: dead ReLUs, a mask that removes everything, or a multiplication by zero")
    if nonfinite:
        parts.append(f"{len(nonfinite)} with NaN/Inf gradients (e.g. {', '.join(nonfinite[:3])})")
        hints.append("non-finite gradient: numerical issue in the forward pass; see loss-divergence-triage")
    if big:
        parts.append(f"{len(big)} with gradients >{explode_ratio:g}x the median (e.g. {', '.join(big[:3])})")
        hints.append("very uneven gradients: check initialisation and normalisation of those layers")
    return Check("gradient-flow", ok, "; ".join(parts), hints)


def run_torch_checks(model, batch, loss_fn, make_optimizer, num_classes: int | None = None,
                     overfit_steps: int = 200, ignore_index: int = -100) -> list[Check]:
    """Run all checks on a real model. `batch` is (inputs, labels); loss_fn(model, inputs, labels) -> loss."""
    import copy

    import torch  # imported here so the rest of the module works without PyTorch

    inputs, labels = batch
    checks: list[Check] = []
    tensors = [t for t in (inputs if isinstance(inputs, (list, tuple)) else [inputs]) if torch.is_tensor(t)]
    bad_inputs = [i for i, t in enumerate(tensors) if t.is_floating_point() and not torch.isfinite(t).all()]
    label_detail = "labels ok"
    label_ok = True
    if torch.is_tensor(labels) and not labels.is_floating_point():
        valid = labels[labels != ignore_index]
        if valid.numel() == 0:
            label_ok, label_detail = False, "every label is ignore_index: nothing to learn from this batch"
        elif num_classes is not None and (valid.min() < 0 or valid.max() >= num_classes):
            label_ok = False
            label_detail = f"labels outside [0, {num_classes}): min {int(valid.min())}, max {int(valid.max())}"
    checks.append(Check("inputs-and-labels", label_ok and not bad_inputs,
                        label_detail + (f"; non-finite values in input tensor(s) {bad_inputs}" if bad_inputs else ""),
                        [] if label_ok and not bad_inputs else ["fix the data pipeline before training"]))

    work = copy.deepcopy(model)
    work.train()
    loss = loss_fn(work, inputs, labels)
    if num_classes:
        checks.append(check_init_loss(float(loss.detach()), num_classes))
    loss.backward()
    grads = {n: (None if p.grad is None else float(p.grad.detach().norm()))
             for n, p in work.named_parameters() if p.requires_grad}
    checks.append(check_grads(grads))

    work = copy.deepcopy(model)
    work.train()
    opt = make_optimizer([p for p in work.parameters() if p.requires_grad])
    losses = []
    for _ in range(overfit_steps):
        opt.zero_grad(set_to_none=True)
        step_loss = loss_fn(work, inputs, labels)
        step_loss.backward()
        opt.step()
        losses.append(float(step_loss.detach()))
    checks.append(check_overfit(losses))
    return checks


def _load_json(path: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from None


def _number(v, where: str, allow_none: bool = False):
    if v is None and allow_none:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError(f"{where}: expected a number")
    return float(v)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p1 = sub.add_parser("init-loss", help="compare the initial loss with ln(classes)")
    p1.add_argument("--loss", type=float, required=True)
    p1.add_argument("--classes", type=int, required=True, help="number of classes or vocabulary size")
    p1.add_argument("--tolerance", type=float, default=0.25, help="relative tolerance (default 0.25)")
    p2 = sub.add_parser("overfit", help="judge an overfit-one-batch run")
    p2.add_argument("--losses", required=True, help="JSON list of per-step losses on one batch")
    p3 = sub.add_parser("grads", help="judge gradient flow after one backward pass")
    p3.add_argument("--grads", required=True, help='JSON object {"param": grad_norm or null}')
    for p in (p1, p2, p3):
        p.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.cmd == "init-loss":
            if args.classes < 2:
                raise ValueError("--classes must be at least 2")
            if not math.isfinite(args.tolerance) or args.tolerance <= 0:
                raise ValueError("--tolerance must be positive")
            result = check_init_loss(args.loss, args.classes, args.tolerance)
        elif args.cmd == "overfit":
            data = _load_json(args.losses)
            if not isinstance(data, list):
                raise ValueError("losses must be a JSON list")
            result = check_overfit([_number(x, f"losses[{i}]") for i, x in enumerate(data)])
        else:
            data = _load_json(args.grads)
            if not isinstance(data, dict):
                raise ValueError("grads must be a JSON object")
            result = check_grads({str(k): _number(v, f"grads[{k!r}]", allow_none=True) for k, v in data.items()})
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(asdict(result), indent=2))
    else:
        print(f"{'PASS' if result.ok else 'FAIL'}  {result.name}: {result.detail}")
        for h in result.hints:
            print(f"  - {h}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
