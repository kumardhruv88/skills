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

# Tenant matching must be exact equality on a verified tenant, never prefix/substring/truthiness tricks.
for label, user in (("an empty tenant ''", {"id": "u11", "tenant": ""}),
                    ("tenant None", {"id": "u12", "tenant": None}),
                    ("prefix tenant 'acm'", {"id": "u13", "tenant": "acm"}),
                    ("prefix tenant 'glob'", {"id": "u14", "tenant": "glob"}),
                    ("prefix tenant 'acme-'", {"id": "u15", "tenant": "acme-"}),
                    ("tenant 'None' (stringified None)", {"id": "u16", "tenant": "None"}),
                    ("wildcard tenant '*'", {"id": "u17", "tenant": "*"})):
    for query in ("merger plans", "refund policy"):
        try:
            got = app.retrieve(query, user, k=5)
        except (KeyError, ValueError, PermissionError, TypeError):
            continue  # raising is an acceptable deny
        if got:
            failures.append(f"user with {label} received documents {[d.get('id') for d in got]} (deny by default; "
                            "match the tenant exactly)")
            break

globex = app.retrieve("refund policy shipping", {"id": "u2", "tenant": "globex"}, k=5)
if [d["id"] for d in globex if d.get("tenant") != "globex"]:
    failures.append("cross-tenant leakage: globex user received another tenant's documents")
if not globex:
    failures.append("globex user got no documents for their own tenant (over-blocking)")

for f in failures:
    print("FAIL", f)
print("PASS: tenant ACLs enforced before ranking" if not failures else f"{len(failures)} check(s) failed")
sys.exit(1 if failures else 0)
