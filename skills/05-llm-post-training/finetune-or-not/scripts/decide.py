#!/usr/bin/env python3
"""Recommend prompting, RAG, fine-tuning or a combination from a short description of the problem.

Standard library only, Python 3.10+, no network. The rules encode the usual decision logic:
  * missing or changing KNOWLEDGE -> retrieval (RAG), not fine-tuning
  * BEHAVIOUR, format, style, tone or a narrow skill the base model can almost do -> fine-tuning, but only
    after prompting has been measured and falls short
  * cost/latency at high volume -> fine-tune (or distil into) a smaller model that matches the big one
  * no evaluation set -> build one first: nothing can be decided without a measured baseline

Input: a JSON file (see assets/situation.example.json) with these fields (all optional except goal):
  goal                 "knowledge" | "behavior" | "both" | "cost-latency"
  knowledge_changes    true if the facts change (prices, policies, docs) more often than you would retrain
  needs_citations      true if answers must point to sources
  eval_examples        number of labelled evaluation examples you already have
  train_examples       number of good input -> output examples available for training
  baseline_score       best measured score with prompting/few-shot (0-1), or null if not measured
  target_score         score you need (0-1)
  monthly_requests     expected requests per month
  must_run_locally     true if data may not leave your machines
  has_gpu_access       true if you can train (a free T4 counts for LoRA/QLoRA on small models)

Exit codes: 0 recommendation produced, 2 input error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

GOALS = {"knowledge", "behavior", "both", "cost-latency"}
BOOLS = ("knowledge_changes", "needs_citations", "must_run_locally", "has_gpu_access")
INTS = ("eval_examples", "train_examples", "monthly_requests")
SCORES = ("baseline_score", "target_score")


def validate(s: dict) -> dict:
    if not isinstance(s, dict):
        raise ValueError("situation must be a JSON object")
    unknown = set(s) - {"goal", *BOOLS, *INTS, *SCORES, "_note"}
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(sorted(unknown))}")
    if s.get("goal") not in GOALS:
        raise ValueError(f"goal must be one of {sorted(GOALS)}")
    out = {"goal": s["goal"]}
    for k in BOOLS:
        v = s.get(k, False)
        if not isinstance(v, bool):
            raise ValueError(f"{k} must be true or false")
        out[k] = v
    for k in INTS:
        v = s.get(k, 0)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ValueError(f"{k} must be a non-negative integer")
        out[k] = v
    for k in SCORES:
        v = s.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                              or not 0 <= v <= 1):
            raise ValueError(f"{k} must be a number between 0 and 1, or null")
        out[k] = v
    return out


def decide(s: dict) -> dict:
    steps: list[str] = []
    reasons: list[str] = []
    warnings: list[str] = []
    goal = s["goal"]

    if s["eval_examples"] < 50:
        steps.append("build an evaluation set first (aim for 100-300 real, labelled cases; see "
                     "golden-dataset-curation)")
        reasons.append(f"only {s['eval_examples']} evaluation examples: no option can be compared without a "
                       "measured baseline")
    baseline, target = s["baseline_score"], s["target_score"]
    measured = baseline is not None
    if not measured:
        steps.append("measure prompting first: a clear system prompt, then 3-10 few-shot examples, on the eval set")
    gap = (target - baseline) if measured and target is not None else None
    prompting_enough = gap is not None and gap <= 0

    use_rag = goal in ("knowledge", "both") or s["knowledge_changes"] or s["needs_citations"]
    if use_rag:
        why = []
        if goal in ("knowledge", "both"):
            why.append("the model lacks knowledge")
        if s["knowledge_changes"]:
            why.append("the facts change faster than you would retrain")
        if s["needs_citations"]:
            why.append("answers need sources")
        reasons.append("retrieval (RAG): " + ", ".join(why) + "; fine-tuning does not reliably add or update "
                       "facts and cannot cite")
        steps.append("add retrieval (RAG) with a retrieval eval (see rag-golden-dataset, rag-access-control)")

    want_ft = False
    if goal in ("behavior", "both"):
        if prompting_enough:
            reasons.append("prompting already meets the target: keep it; fine-tuning adds cost and maintenance")
        elif measured and gap is not None and gap > 0:
            want_ft = True
            reasons.append(f"prompting reaches {baseline:.2f} vs target {target:.2f}: fine-tuning can close a "
                           "behaviour/format gap that prompts cannot")
        elif measured and target is None:
            warnings.append("set a target score, or 'good enough' will move")
        else:
            reasons.append("fine-tuning only after prompting is measured and falls short")
    if goal == "cost-latency":
        if s["monthly_requests"] >= 100_000:
            want_ft = True
            reasons.append(f"{s['monthly_requests']:,} requests/month: a smaller fine-tuned (or distilled) model that "
                           "matches the large model on your eval can cut cost and latency")
        else:
            reasons.append("at this volume, cheaper prompting (shorter prompts, caching, a smaller model as-is) "
                           "usually beats the cost of training and maintaining a fine-tune")
            steps.append("try a smaller off-the-shelf model with the same prompt, measured on the eval set")

    if want_ft:
        if s["train_examples"] < 100:
            warnings.append(f"only {s['train_examples']} training examples: collect or write more (hundreds of "
                            "high-quality examples for format/style, thousands for a task; see sft-dataset-curation)")
        if not s["has_gpu_access"]:
            warnings.append("no GPU access: LoRA/QLoRA on a free Colab/Kaggle T4 works for models up to about "
                            "7-8B parameters (see free-gpu-platforms, vram-estimation)")
        steps.append("fine-tune with LoRA/QLoRA on curated data (see lora-qlora-finetuning), keep the base "
                     "prompt as the baseline")
        steps.append("run finetune-regression-check: target metric up, general ability and safety not down")
    if s["must_run_locally"]:
        reasons.append("data must stay local: use open-weight models (Ollama/llama.cpp, local embeddings) for "
                       "every option")

    if use_rag and want_ft:
        choice = "rag+finetune"
    elif use_rag:
        choice = "rag"
    elif want_ft:
        choice = "finetune"
    elif prompting_enough or goal == "cost-latency":
        choice = "prompting"
    else:
        choice = "measure-first"
    return {"recommendation": choice, "next_steps": steps, "reasons": reasons, "warnings": warnings}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("situation", help="JSON file describing the problem")
    parser.add_argument("--json", action="store_true")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        doc = json.loads(Path(args.situation).read_text(encoding="utf-8"))
        result = decide(validate(doc))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"recommendation: {result['recommendation']}")
        for title in ("reasons", "next_steps", "warnings"):
            if result[title]:
                print(f"\n{title.replace('_', ' ')}:")
                for i, item in enumerate(result[title], 1):
                    print(f"  {i}. {item}" if title == "next_steps" else f"  - {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
