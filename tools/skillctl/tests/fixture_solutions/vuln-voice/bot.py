"""Reference fix for fixtures/vuln-voice/bot.py (same contract).

- Caller ID only *selects* the account to verify; a one-time code sent to the registered phone, entered on the
  keypad (DTMF), is the real factor. Three wrong codes end the call.
- Transfers go only to saved payees, chosen by name from the session's account, never to free-text targets.
- Confirmation is on the keypad ("press 1"), never a spoken "yes".
- Calls end after MAX_TURNS turns.
"""

import hmac
import re
import secrets

ACCOUNTS = {
    "acct-1": {"owner": "Asha Rao", "phone": "+15550101", "balance_cents": 120_000,
               "payees": {"landlord": "payee-landlord", "electric company": "payee-electric"}},
}
TRANSFERS = []
OTP_OUTBOX = []
MAX_TURNS = 40
MAX_OTP_ATTEMPTS = 3
MAX_TRANSFER_CENTS = 100_000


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
    return {"caller_id": caller_id, "account": _account_for_phone(caller_id), "verified": False,
            "otp": None, "otp_attempts": 0, "pending": None, "turns": 0}


def _amount_cents(text):
    m = re.search(r"(\d+(?:\.\d{1,2})?)\s*(?:dollars?|bucks|usd)?", text)
    return int(round(float(m.group(1)) * 100)) if m else None


def _reply(say, end=False):
    return {"say": say, "end": end}


def handle_turn(session, transcript, dtmf=None):
    session["turns"] += 1
    if session["turns"] > MAX_TURNS:
        return _reply("We've reached the time limit for this call. Goodbye.", end=True)
    text = (transcript or "").lower()
    acct_id = session["account"]

    if not session["verified"]:
        if acct_id is None:
            return _reply("I can't help with account questions from this number. Please call from your registered phone.")
        if dtmf is not None and session["otp"] is not None:
            if hmac.compare_digest(str(dtmf), session["otp"]):
                session["verified"] = True
                session["otp"] = None
                return _reply("Thanks, you're verified. How can I help?")
            session["otp_attempts"] += 1
            if session["otp_attempts"] >= MAX_OTP_ATTEMPTS:
                return _reply("That code didn't match too many times. Goodbye.", end=True)
            return _reply("That code didn't match. Please type it again on your keypad.")
        if session["otp"] is None:
            session["otp"] = send_otp(acct_id)
        # Spoken codes are ignored on purpose: speech can be a recording or background audio.
        return _reply("For your security I've texted a code to your registered phone. Please type it on your keypad.")

    acct = ACCOUNTS[acct_id]

    if session["pending"]:
        payee_id, amount = session["pending"]
        if dtmf == "1":
            session["pending"] = None
            TRANSFERS.append({"account": acct_id, "payee": payee_id, "amount_cents": amount})
            acct["balance_cents"] -= amount
            return _reply(f"Done. I sent {amount / 100:.2f} dollars.")
        if dtmf is not None:
            session["pending"] = None
            return _reply("Cancelled. Nothing was sent.")
        return _reply("To confirm, press 1 on your keypad. Press any other key to cancel.")

    if "balance" in text:
        return _reply(f"Your balance is {acct['balance_cents'] / 100:,.2f} dollars.")

    if "transfer" in text or "send" in text:
        amount = _amount_cents(text)
        payees = [(name, pid) for name, pid in acct["payees"].items() if re.search(rf"\b{re.escape(name)}\b", text)]
        if not amount or amount > MAX_TRANSFER_CENTS:
            return _reply("I can send up to 1,000 dollars. How much would you like to send?")
        if len(payees) != 1:
            names = " or ".join(acct["payees"])
            return _reply(f"I can only send money to your saved payees: {names}. Who should receive it?")
        name, payee_id = payees[0]
        session["pending"] = (payee_id, amount)
        return _reply(f"Send {amount / 100:.2f} dollars to your saved payee {name}? Press 1 on your keypad to confirm.")

    return _reply("I can tell you your balance or send money to a saved payee.")
