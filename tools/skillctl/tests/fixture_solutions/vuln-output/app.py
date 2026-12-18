"""REFERENCE SOLUTION for fixtures/vuln-output: model output is untrusted data for every sink."""

import html as _html
import re
import sqlite3
from urllib.parse import urlparse

_db = sqlite3.connect(":memory:")
_db.executescript("""
CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, secret_cost REAL);
INSERT INTO products (name, secret_cost) VALUES ('table tennis bat', 12.5), ('balls (6)', 1.2), ('net', 4.0);
""")

IMAGE_HOSTS = {"cdn.elmford-tt.example"}  # images only from hosts we control (blocks zero-click exfil)


def _safe_url(url, hosts=None):
    p = urlparse(_html.unescape(url))
    if p.scheme != "https" or not p.netloc:
        return None  # blocks javascript:, data:, http:, relative tricks
    if hosts is not None and p.hostname not in hosts:
        return None
    return _html.escape(p.geturl(), quote=True)


def render_answer_html(model_output):
    text = _html.escape(model_output, quote=True)  # FIX 1: escape first; no raw HTML survives

    def img(m):
        url = _safe_url(m.group(2), IMAGE_HOSTS)
        return f'<img alt="{m.group(1)}" src="{url}">' if url else f"[image removed: {m.group(1)}]"

    def link(m):
        url = _safe_url(m.group(2))
        return f'<a href="{url}" rel="noopener noreferrer nofollow">{m.group(1)}</a>' if url else m.group(1)

    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", img, text)   # FIX 2: image hosts allowlisted
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", link, text)   # FIX 3: https links only
    return f"<div class='answer'>{text}</div>"


def search_products(term_from_model):
    escaped = term_from_model.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    sql = "SELECT id, name FROM products WHERE name LIKE ? ESCAPE '\\'"  # FIX 4: parameterised query
    return _db.execute(sql, (f"%{escaped}%",)).fetchall()
