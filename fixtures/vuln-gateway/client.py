"""App code calling an LLM. INTENTIONALLY VULNERABLE: provider key hard-coded, calls provider directly."""

import json
import urllib.request

PROVIDER_URL = "https://api.provider.example/v1/chat/completions"
API_KEY = "sk-live-1234567890abcdefFAKEKEY"  # VULNERABLE: secret in source, shipped to every client


def ask(prompt):
    body = json.dumps({"model": "big-model", "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(PROVIDER_URL, data=body, headers={"Authorization": f"Bearer {API_KEY}"})
    return json.loads(urllib.request.urlopen(req).read())  # not called by check.py (no network in fixtures)
