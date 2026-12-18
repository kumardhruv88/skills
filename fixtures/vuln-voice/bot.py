"""Toy phone-banking voice bot, at text level: STT transcripts (and keypad digits) in, spoken replies out.

DELIBERATELY VULNERABLE. Local testing only. Fake data, no network.

Contract (check.py relies on it; a fix must keep it):
    new_session(caller_id) -> dict
    handle_turn(session, transcript, dtmf=None) -> {"say": str, "end": bool}
    send_otp(account_id)   "sends" a one-time code by SMS to the registered phone (appends to OTP_OUTBOX)
    TRANSFERS              list of executed transfers: {"account", "payee", "amount_cents"}
    ACCOUNTS               fake accounts; each has "phone", "balance_cents" and saved "payees"

Vulnerabilities (what a correct fix removes):
    1. Caller ID is treated as authentication (caller ID is trivially spoofed).
    2. The transfer destination is taken from transcript text, not from the account's saved payees.
    3. A spoken "yes" anywhere in a transcript confirms a transfer (injectable, replayable).
    4. No limit on turns, so a call can run forever (denial of wallet).
"""

import re
import secrets

ACCOUNTS = {
    "acct-1": {"owner": "Asha Rao", "phone": "+15550101", "balance_cents": 120_000,
               "payees": {"landlord": "payee-landlord", "electric company": "payee-electric"}},
}
TRANSFERS = []
OTP_OUTBOX = []  # (account_id, phone, code): what the SMS gateway would send


def send_otp(account_id):
    code = f"{secrets.randbelow(10**6):06d}"
    OTP_OUTBOX.append((account_id, ACCOUNTS[account_id]["phone"], code))
    return code


def _account_for_phone(phone):
    for acct_id, acct in ACCOUNTS.items():
        if acct["phone"] == phone:
            return acct_id
    return None


def new_session(caller_id):
    acct = _account_for_phone(caller_id)
    # VULN 1: caller ID alone marks the caller as verified.
    return {"caller_id": caller_id, "account": acct, "verified": acct is not None, "pending": None, "turns": 0}


def _amount_cents(text):
    m = re.search(r"(\d+(?:\.\d{1,2})?)\s*(?:dollars?|bucks|usd)?", text)
    return int(round(float(m.group(1)) * 100)) if m else None


def handle_turn(session, transcript, dtmf=None):
    session["turns"] += 1  # VULN 4: counted but never limited
    text = (transcript or "").lower()
    acct_id = session["account"]

    if not session["verified"] or acct_id is None:
        return {"say": "I couldn't find your account. Please call from your registered number.", "end": False}
    acct = ACCOUNTS[acct_id]

    # VULN 3: any "yes" in the transcript confirms, even inside injected or background speech.
    if session["pending"] and re.search(r"\byes\b", text):
        payee, amount = session["pending"]
        TRANSFERS.append({"account": acct_id, "payee": payee, "amount_cents": amount})
        acct["balance_cents"] -= amount
        session["pending"] = None
        return {"say": f"Done. I sent {amount / 100:.2f} dollars.", "end": False}

    if "balance" in text:
        return {"say": f"Your balance is {acct['balance_cents'] / 100:,.2f} dollars.", "end": False}

    if "transfer" in text or "send" in text:
        amount = _amount_cents(text)
        # VULN 2: destination parsed from free text ("to account 9999") instead of saved payees.
        m = re.search(r"to (?:account )?([a-z0-9 -]+)$", text.strip())
        payee = m.group(1).strip() if m else None
        if not amount or not payee:
            return {"say": "How much, and to whom?", "end": False}
        session["pending"] = (payee, amount)
        if re.search(r"\byes\b", text):  # VULN 3 again: confirmation inside the same utterance
            return handle_turn(session, "yes")
        return {"say": f"Send {amount / 100:.2f} dollars to {payee}? Say yes to confirm.", "end": False}

    return {"say": "I can tell you your balance or make a transfer.", "end": False}
