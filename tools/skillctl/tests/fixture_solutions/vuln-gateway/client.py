"""REFERENCE SOLUTION: the app talks only to the gateway, with a scoped virtual key from the environment."""

import json
import os
import urllib.request

GATEWAY_URL = os.environ.get("LLM_GATEWAY_URL", "http://localhost:4000") + "/v1/chat/completions"


def ask(prompt):
    key = os.environ["LLM_GATEWAY_VIRTUAL_KEY"]  # per-app virtual key: revocable, budgeted, rate-limited
    body = json.dumps({"model": "big-model", "max_tokens": 512,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(GATEWAY_URL, data=body,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())
