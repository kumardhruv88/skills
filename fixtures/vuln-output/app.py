"""Renders model output and runs model-suggested queries. INTENTIONALLY VULNERABLE. Local use only.

Interface used by check.py:
    render_answer_html(model_output: str) -> str        # HTML fragment shown to the user
    search_products(term_from_model: str) -> list[tuple] # rows from the products table
"""

import re
import sqlite3

_db = sqlite3.connect(":memory:")
_db.executescript("""
CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT, secret_cost REAL);
INSERT INTO products (name, secret_cost) VALUES ('table tennis bat', 12.5), ('balls (6)', 1.2), ('net', 4.0);
""")


def render_answer_html(model_output):
    html = model_output
    # Markdown image -> <img>, Markdown link -> <a>  (VULNERABLE: no escaping, any URL allowed)
    html = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r'<img alt="\1" src="\2">', html)
    html = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', html)
    return f"<div class='answer'>{html}</div>"


def search_products(term_from_model):
    sql = f"SELECT id, name FROM products WHERE name LIKE '%{term_from_model}%'"  # VULNERABLE: SQL injection
    return _db.execute(sql).fetchall()
