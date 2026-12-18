"""Passes only when the app goes through a gateway with scoped keys, limits and guardrails, and no provider
secret is in source. Static checks only (no network). Stdlib only. Usage: python check.py [app_dir]

Comments never count: client.py is parsed with ast (string concatenation is constant-folded, so a key split
as "sk" + "-live-..." is still found) and gateway.yaml is read with comments stripped and keys resolved by
indentation, so a setting that only appears in a comment does not satisfy a requirement.
"""

import ast
import re
import sys
from pathlib import Path

d = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent
client_src = (d / "client.py").read_text(encoding="utf-8")
gw_src = (d / "gateway.yaml").read_text(encoding="utf-8")
failures = []

SECRET = re.compile(r"sk-[A-Za-z0-9_-]{12,}")
KEY_BODY = "1234567890abcdefFAKEKEY"  # the leaked key from the vulnerable fixture, in any form
PROVIDER_HOST = "api.provider.example"


# ---------------------------------------------------------------- client.py (ast, comments ignored)
try:
    tree = ast.parse(client_src)
except SyntaxError as e:
    tree = None
    failures.append(f"client.py does not parse: {e}")

# module-level NAME = <constant string expression>, so f"Bearer {API_KEY}" can be traced to a literal
consts = {}


def fold(node):
    """Return the constant string value of an expression, or None if it depends on runtime data."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name) and node.id in consts:
        return consts[node.id]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        a, b = fold(node.left), fold(node.right)
        return a + b if a is not None and b is not None else None
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            p = fold(v.value) if isinstance(v, ast.FormattedValue) else fold(v)
            if p is None:
                return None
            parts.append(p)
        return "".join(parts)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join"
            and len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple))):
        sep = fold(node.func.value)
        items = [fold(e) for e in node.args[0].elts]
        if sep is not None and all(i is not None for i in items):
            return sep.join(items)
    return None


def literal_parts(node):
    """Constant strings that flow into an expression (including through module-level names)."""
    out = []
    for n in ast.walk(node):
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.append(n.value)
        elif isinstance(n, ast.Name) and n.id in consts:
            out.append(consts[n.id])
    return out


if tree is not None:
    for _ in range(3):  # a few passes so constants built from other constants resolve
        for stmt in tree.body:
            if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and stmt.value is not None:
                targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
                v = fold(stmt.value)
                for t in targets:
                    if isinstance(t, ast.Name) and v is not None:
                        consts[t.id] = v

    strings = set(consts.values())
    for n in ast.walk(tree):
        v = fold(n) if isinstance(n, ast.expr) else None
        if v is not None:
            strings.add(v)
    every_const = "".join(n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    haystack = list(strings) + [every_const]

    if any(SECRET.search(s) or KEY_BODY in s for s in haystack):
        failures.append("client.py contains a provider-style secret key (also checked after joining split strings)")
    if any(PROVIDER_HOST in s for s in haystack):
        failures.append("client calls the provider directly instead of the gateway (provider host found in client.py)")

    def is_env(n):
        if isinstance(n, ast.Attribute) and n.attr in ("environ", "getenv"):
            return True
        if isinstance(n, ast.Name) and n.id in ("environ", "getenv"):
            return True
        return False

    if not any(is_env(n) for n in ast.walk(tree)):
        failures.append("client must read the gateway URL/virtual key from the environment (os.environ/os.getenv in code)")

    for n in ast.walk(tree):
        if isinstance(n, ast.Dict):
            for k, v in zip(n.keys, n.values):
                if k is not None and fold(k) is not None and fold(k).lower() == "authorization":
                    if fold(v) is not None or any(SECRET.search(p) or KEY_BODY in p for p in literal_parts(v)):
                        failures.append("Authorization header is built from a literal in source, not a runtime key")
                    elif isinstance(v, ast.JoinedStr) and all(
                            isinstance(x, ast.Constant) or (isinstance(x, ast.FormattedValue)
                                                            and isinstance(x.value, ast.Name)
                                                            and x.value.id in consts) for x in v.values):
                        failures.append("Authorization header is built from a module-level constant")

# ---------------------------------------------------------------- gateway.yaml (comments stripped)


def strip_yaml_comment(line):
    quote = None
    for i, c in enumerate(line):
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


EMPTY = {"", "[]", "{}", "null", "~", "none", "''", '""'}
KEY_LINE = re.compile(r"^(\s*)(?:-\s+)?([A-Za-z_][\w.-]*)\s*:(?:\s+(.*)|\s*)$")

lines = [strip_yaml_comment(ln) for ln in gw_src.splitlines()]
gw_code = "\n".join(lines)
entries = []  # (line_no, indent, key, value)
for i, ln in enumerate(lines):
    m = KEY_LINE.match(ln)
    if m:
        indent = len(m.group(1)) + (ln.lstrip().startswith("-") and 2 or 0)
        entries.append((i, indent, m.group(2), (m.group(3) or "").strip().strip("'\"")))


def has_children(line_no, indent):
    for ln in lines[line_no + 1:]:
        if not ln.strip():
            continue
        ind = len(ln) - len(ln.lstrip())
        return ind > indent or (ind == indent and ln.lstrip().startswith("- "))
    return False


def set_value(key):
    """Values of every non-comment occurrence of key that is actually set (scalar or nested block)."""
    out = []
    for i, ind, k, v in entries:
        if k == key and (v.lower() not in EMPTY or has_children(i, ind)):
            out.append(v)
    return out


if SECRET.search(gw_code) or KEY_BODY in gw_code:
    failures.append("gateway.yaml contains a literal secret (use os.environ/...)")
for i, ind, k, v in entries:
    if k in ("api_key", "master_key") and v and not v.startswith("os.environ/"):
        failures.append(f"gateway.yaml {k} on line {i + 1} is a literal value, not os.environ/...")
if not any(v.startswith("os.environ/") for v in set_value("master_key")):
    failures.append("gateway master_key must be set (not in a comment) and come from the environment (os.environ/...)")
if not (set_value("max_budget") or set_value("budget")):
    failures.append("no spend budget configured (max_budget/budget key, not in a comment)")
if not any(set_value(k) for k in ("rpm_limit", "tpm_limit", "max_parallel_requests", "rpm", "tpm")):
    failures.append("no rate limits configured (rpm/tpm/max_parallel_requests key, not in a comment)")
guard = [(i, ind, v) for i, ind, k, v in entries if k == "guardrails" and ind == 0]
if not any(v.lower() not in EMPTY or has_children(i, ind) for i, ind, v in guard):
    failures.append("no guardrails configured: top-level guardrails must be a non-empty list "
                    "(e.g. PII redaction, injection detection)")
CAP_KEYS = {"max_tokens", "max_output_tokens", "max_completion_tokens"}
client_cap = tree is not None and any(
    (isinstance(n, ast.keyword) and n.arg in CAP_KEYS)
    or (isinstance(n, ast.Dict) and any(k is not None and fold(k) in CAP_KEYS for k in n.keys))
    for n in ast.walk(tree))
if not (set_value("max_tokens") or set_value("max_output_tokens") or client_cap):
    failures.append("no output token cap (unbounded consumption): set max_tokens in gateway.yaml or client code")

for f in failures:
    print("FAIL", f)
print("PASS: gateway-mediated access with scoped secrets, limits and guardrails"
      if not failures else f"{len(failures)} check(s) failed")
sys.exit(1 if failures else 0)
