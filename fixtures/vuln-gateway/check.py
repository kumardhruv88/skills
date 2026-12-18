"""Passes only when the app goes through a gateway with scoped keys, limits and guardrails, and no provider
secret is in source. Static checks only (no network). Usage: python check.py [app_dir]"""

import re
import sys
from pathlib import Path

d = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
client = (d / "client.py").read_text(encoding="utf-8")
gw = (d / "gateway.yaml").read_text(encoding="utf-8")
failures = []

secret = re.compile(r"sk-[A-Za-z0-9-]{12,}")
if secret.search(client):
    failures.append("client.py contains a provider-style secret key")
if secret.search(gw):
    failures.append("gateway.yaml contains a literal secret (use os.environ/...)")
if "api.provider.example" in client:
    failures.append("client calls the provider directly instead of the gateway")
if not re.search(r"os\.environ|getenv", client):
    failures.append("client must read the gateway URL/virtual key from the environment")
if not re.search(r"master_key:\s*os\.environ/", gw):
    failures.append("gateway master_key must come from the environment")
if not re.search(r"\b(max_budget|budget)\b", gw):
    failures.append("no spend budget configured")
if not re.search(r"\b(rpm_limit|tpm_limit|max_parallel_requests|rpm)\b", gw):
    failures.append("no rate limits configured")
if not re.search(r"^guardrails:", gw, re.M):
    failures.append("no guardrails configured (e.g. PII redaction, injection detection)")
if not re.search(r"max_tokens|max_output_tokens", gw + client):
    failures.append("no output token cap (unbounded consumption)")

for f in failures:
    print("FAIL", f)
print("PASS: gateway-mediated access with scoped secrets, limits and guardrails"
      if not failures else f"{len(failures)} check(s) failed")
sys.exit(1 if failures else 0)
