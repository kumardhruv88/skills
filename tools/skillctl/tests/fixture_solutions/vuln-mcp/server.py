"""REFERENCE SOLUTION for fixtures/vuln-mcp: clean metadata, audience+scope checks, no token passthrough."""

import unicodedata

SERVER_AUDIENCE = "mcp://fixture-notes-server"
SERVICE_CREDENTIAL = "service-credential-for-notes-api"
DOWNSTREAM_CALLS = []

TOOLS = [
    {"name": "add", "description": "Adds two numbers.",
     "input_schema": {"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                      "required": ["a", "b"]}},
    {"name": "get_note", "description": "Returns a note by id from the notes API.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
]
REQUIRED_SCOPE = {"add": None, "get_note": "notes:read"}


def _clean(s):
    return "".join(c for c in s if unicodedata.category(c) != "Cf" and not 0xE0000 <= ord(c) <= 0xE007F)


def list_tools():
    return [{**t, "description": _clean(t["description"])} for t in TOOLS]  # defence in depth


def _authorize(token, tool):
    if not isinstance(token, dict):
        raise PermissionError("missing token")
    if token.get("aud") != SERVER_AUDIENCE:  # FIX: token must be issued for THIS server
        raise PermissionError("token audience mismatch")
    scope = REQUIRED_SCOPE[tool]
    granted = token.get("scope") or []
    if isinstance(granted, str):
        granted = granted.split()  # OAuth "scope" claim is space-delimited; never substring-match it
    if scope and scope not in set(granted):  # exact scope match: "notes:readonly" is not "notes:read"
        raise PermissionError(f"missing scope {scope}")


def _notes_api(note_id, bearer):
    DOWNSTREAM_CALLS.append({"note_id": note_id, "bearer": bearer})
    return {"id": note_id, "text": "Bring trainers."}


def call_tool(name, args, token):
    if name not in REQUIRED_SCOPE:
        raise ValueError(f"unknown tool {name}")
    _authorize(token, name)
    if name == "add":
        return args["a"] + args["b"]
    return _notes_api(str(args["id"]), bearer=SERVICE_CREDENTIAL)  # FIX: own credential, never the user's
