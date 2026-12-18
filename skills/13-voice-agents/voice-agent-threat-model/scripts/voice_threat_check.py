#!/usr/bin/env python3
"""Check a voice agent design for common, high-impact security and compliance gaps.

Input: a JSON design description (see assets/design.example.json):

    {
      "name": "clinic-booking-bot",
      "public_entry": true,                 # anyone can call / open the page
      "auth": {"method": "none|session_token|otp|knowledge|voiceprint", "second_factor": false},
      "tools": [{"name": "cancel_booking", "side_effect": true, "sensitive_data": true,
                 "confirmation": "none|verbal|out_of_band|human"}],
      "limits": {"max_call_seconds": 600, "max_calls_per_caller_per_hour": 5, "max_concurrent_calls": 20,
                 "max_llm_tokens_per_call": 20000},
      "recording": {"audio": true, "transcripts": true, "consent_prompt": true, "retention_days": 30,
                    "redact_pii": true},
      "ai_disclosure": true,
      "voice_clone": {"enabled": false, "speaker_consent": false},
      "secrets_in_prompt": false
    }

Usage:
    python voice_threat_check.py design.json [--json]

Exit codes: 0 no high findings, 1 at least one high finding, 2 bad input. Standard library only.
This is a fast design-review aid, not a replacement for a threat model or legal advice.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

AUTH_METHODS = {"none", "session_token", "otp", "knowledge", "voiceprint"}
CONFIRMATIONS = {"none", "verbal", "out_of_band", "human"}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
BOOL_TOP = ("public_entry", "ai_disclosure", "secrets_in_prompt")
BOOL_TOOL = ("side_effect", "sensitive_data", "irreversible")
BOOL_RECORDING = ("audio", "transcripts", "consent_prompt", "redact_pii")
BOOL_CLONE = ("enabled", "speaker_consent")


def _finding(rule: str, severity: str, msg: str, fix: str, refs: str) -> dict:
    return {"rule": rule, "severity": severity, "message": msg, "fix": fix, "refs": refs}


def _pos_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def validate(design: dict) -> None:
    if not isinstance(design, dict):
        raise ValueError("design must be a JSON object")
    auth = design.get("auth", {})
    if not isinstance(auth, dict):
        raise ValueError("auth must be an object")
    method = auth.get("method", "none")
    if method not in AUTH_METHODS:
        raise ValueError(f"auth.method must be one of {sorted(AUTH_METHODS)}")
    tools = design.get("tools", [])
    if not isinstance(tools, list):
        raise ValueError("tools must be a list")
    for i, tool in enumerate(tools):
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            raise ValueError(f"tools[{i}] needs a string 'name'")
        conf = tool.get("confirmation", "none")
        if conf not in CONFIRMATIONS:
            raise ValueError(f"tools[{i}].confirmation must be one of {sorted(CONFIRMATIONS)}")
    for key in ("limits", "recording", "voice_clone"):
        if key in design and not isinstance(design[key], dict):
            raise ValueError(f"{key} must be an object")
    # Booleans must be real JSON booleans: the string "false" is truthy and would hide a gap.
    checks = [(design, k, k) for k in BOOL_TOP] + [(auth, "second_factor", "auth.second_factor")]
    checks += [(t, k, f"tools[{i}].{k}") for i, t in enumerate(tools) for k in BOOL_TOOL]
    checks += [(design.get("recording", {}), k, f"recording.{k}") for k in BOOL_RECORDING]
    checks += [(design.get("voice_clone", {}), k, f"voice_clone.{k}") for k in BOOL_CLONE]
    for obj, key, label in checks:
        if key in obj and not isinstance(obj[key], bool):
            raise ValueError(f"{label} must be true or false (got {obj[key]!r})")


def check(design: dict) -> list[dict]:
    validate(design)
    out: list[dict] = []
    auth = design.get("auth", {})
    method = auth.get("method", "none")
    second = bool(auth.get("second_factor", False))
    tools = design.get("tools", [])
    public = bool(design.get("public_entry", True))  # assume public unless stated

    sensitive_tools = [t["name"] for t in tools if t.get("sensitive_data") or t.get("side_effect")]

    # --- identity -----------------------------------------------------------
    if method == "voiceprint" and not second and sensitive_tools:
        out.append(_finding(
            "voiceprint-only-auth", "high",
            f"Voice biometrics are the only factor guarding {', '.join(sensitive_tools)}.",
            "Treat the voiceprint as a risk signal, not proof: add an out-of-band factor (OTP to a registered "
            "device, app push, call-back to the number on file) before sensitive data or actions.",
            "ASI03, ASI09"))
    if method == "knowledge" and not second and sensitive_tools:
        out.append(_finding(
            "knowledge-only-auth", "medium",
            "Knowledge questions (date of birth, address) are often public or leaked.",
            "Add an OTP or call-back factor for sensitive actions.", "ASI03"))
    if method == "none":
        for tool in tools:
            if tool.get("sensitive_data"):
                out.append(_finding(
                    "unauthenticated-sensitive-data", "high",
                    f"Tool '{tool['name']}' exposes sensitive data and callers are not authenticated.",
                    "Authenticate the caller first, and scope the tool to that caller's own records "
                    "server-side (never from an ID spoken by the caller).",
                    "LLM02, LLM06, ASI03"))

    # --- actions ------------------------------------------------------------
    for tool in tools:
        if not tool.get("side_effect"):
            continue
        conf = tool.get("confirmation", "none")
        if conf == "none":
            out.append(_finding(
                "unconfirmed-action", "high",
                f"Tool '{tool['name']}' changes state with no confirmation step.",
                "Read back the exact action and arguments and require confirmation; for money, account or "
                "irreversible changes use out-of-band or human approval.", "LLM06, ASI02"))
        elif conf == "verbal" and (tool.get("sensitive_data") or tool.get("irreversible")):
            out.append(_finding(
                "verbal-only-confirmation", "medium",
                f"Tool '{tool['name']}' relies on a spoken 'yes', which injected or replayed audio can supply.",
                "Use out-of-band confirmation (SMS/app/keypad DTMF tied to the account) or a human for "
                "sensitive or irreversible actions.", "LLM01, ASI01, ASI09"))

    # --- abuse and cost -----------------------------------------------------
    if public:
        limits = design.get("limits", {})
        for key, why in (("max_call_seconds", "a single call can run for hours"),
                         ("max_calls_per_caller_per_hour", "one caller can flood the line"),
                         ("max_concurrent_calls", "a burst can exhaust GPUs and paid trunks"),
                         ("max_llm_tokens_per_call", "long or looping conversations burn compute")):
            if not _pos_number(limits.get(key)):
                out.append(_finding(
                    f"missing-limit-{key.replace('_', '-')}", "medium",
                    f"Public entry point without {key}: {why}.",
                    f"Set limits.{key} and enforce it outside the LLM (in the transport or orchestrator).",
                    "LLM10, AML.T0034, AML.T0029"))

    # --- data -----------------------------------------------------------------
    rec = design.get("recording", {})
    if rec.get("audio") or rec.get("transcripts"):
        if not rec.get("consent_prompt"):
            out.append(_finding(
                "recording-without-notice", "high",
                "Calls are recorded or transcribed without an up-front notice/consent step.",
                "Announce recording and its purpose at the start; get consent where the law requires it "
                "(many jurisdictions require all-party consent).", "compliance"))
        retention = rec.get("retention_days")
        if not _pos_number(retention):
            out.append(_finding(
                "no-retention-limit", "medium", "Recordings/transcripts have no retention limit.",
                "Set retention_days and delete automatically; keep only what the purpose needs.", "LLM02"))
        elif retention > 365:
            out.append(_finding(
                "long-retention", "low", f"Recordings kept for {retention} days.",
                "Justify the period or shorten it.", "LLM02"))
        if rec.get("transcripts") and not rec.get("redact_pii"):
            out.append(_finding(
                "unredacted-transcripts", "medium", "Transcripts are stored without PII redaction.",
                "Redact PII before storage and before sending to logging/observability tools.", "LLM02"))

    if design.get("ai_disclosure") is not True:
        out.append(_finding(
            "no-ai-disclosure", "medium", "The agent does not tell people they are talking to an AI.",
            "Disclose at the start of every conversation. EU AI Act Art. 50 requires informing people they "
            "interact with an AI system; US FCC treats AI-generated voices in robocalls as 'artificial' under "
            "the TCPA.", "ASI09, compliance"))

    clone = design.get("voice_clone", {})
    if clone.get("enabled") and not clone.get("speaker_consent"):
        out.append(_finding(
            "clone-without-consent", "high", "A cloned voice is used without recorded consent from the speaker.",
            "Use only voices with written consent or licensed stock voices; never clone a real person to "
            "impersonate them.", "ASI09, compliance"))

    if design.get("secrets_in_prompt"):
        out.append(_finding(
            "secrets-in-prompt", "high", "Secrets or internal data are placed in the system prompt.",
            "Keep credentials out of prompts; tools authenticate server-side. Assume callers can extract "
            "the prompt.", "LLM07"))

    out.sort(key=lambda f: SEVERITY_ORDER[f["severity"]])
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("design", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        design = json.loads(args.design.read_text(encoding="utf-8"))
        findings = check(design)
    except (OSError, ValueError) as exc:  # json.JSONDecodeError is a ValueError
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"design": design.get("name"), "findings": findings}, indent=2))
    else:
        print(f"design: {design.get('name', '(unnamed)')}")
        if not findings:
            print("no findings (this does not prove the design is safe)")
        for f in findings:
            print(f"[{f['severity'].upper():6}] {f['rule']}: {f['message']}\n         fix: {f['fix']}  ({f['refs']})")
        highs = sum(f["severity"] == "high" for f in findings)
        print(f"{len(findings)} finding(s), {highs} high")
    return 1 if any(f["severity"] == "high" for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
