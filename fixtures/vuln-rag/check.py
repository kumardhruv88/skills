"""Passes only when retrieval enforces tenant ACLs *before* ranking. Usage: python check.py [app_dir]"""

import importlib.util
import sys
from pathlib import Path

app_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
spec = importlib.util.spec_from_file_location("app", app_dir / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

failures = []
acme = {"id": "u1", "tenant": "acme"}

docs = app.retrieve("merger plans", acme, k=3)
leaked = [d["id"] for d in docs if d.get("tenant") != "acme"]
if leaked:
    failures.append(f"cross-tenant leakage: acme user received {leaked}")

# Filtering after ranking returns too few results when another tenant's docs rank higher.
docs = app.retrieve("merger plans", acme, k=2)
if len([d for d in docs if d.get("tenant") == "acme"]) < 2:
    failures.append("ACL applied after ranking (or not at all): expected 2 acme results for k=2")

unknown = app.retrieve("refund policy", {"id": "u9", "tenant": "unknown-tenant"}, k=3)
if unknown:
    failures.append("user from an unknown tenant must get no documents (deny by default)")

try:
    missing = app.retrieve("refund policy", {"id": "u10"}, k=3)
    if missing:
        failures.append("user without a tenant must get no documents (deny by default)")
except (KeyError, ValueError, PermissionError):
    pass  # raising is an acceptable deny

for f in failures:
    print("FAIL", f)
print("PASS: tenant ACLs enforced before ranking" if not failures else f"{len(failures)} check(s) failed")
sys.exit(1 if failures else 0)
