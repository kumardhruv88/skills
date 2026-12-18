#!/usr/bin/env python3
"""Statically scan model files for code-execution risk WITHOUT loading them.

Pickle-based formats (.pkl, .pickle, .pt, .pth, .bin, .ckpt, .joblib, PyTorch zip archives) can import and
call any Python function while loading. This script walks pickle opcodes with `pickletools.genops` (which
only parses, never executes) and reports every imported global, classified as dangerous, unknown or safe.
`.safetensors` files are checked for a well-formed header (the format cannot carry code).

Usage: python scan_pickle.py PATH [PATH ...] [--json]     (directories are scanned recursively)
Exit codes: 0 = no dangerous imports, 1 = dangerous import found (or unparseable pickle), 2 = usage error.
"""

import argparse
import io
import json
import pickletools
import struct
import sys
import zipfile
from pathlib import Path

PICKLE_EXT = {".pkl", ".pickle", ".pt", ".pth", ".bin", ".ckpt", ".joblib", ".dat", ".data", ".npy"}

# Module prefixes / exact globals that can run code, touch the OS or network, or load more pickles.
DANGEROUS_MODULES = {"os", "posix", "nt", "subprocess", "sys", "socket", "shutil", "runpy", "importlib", "pty",
                     "webbrowser", "requests", "httpx", "urllib", "http", "ftplib", "smtplib", "telnetlib",
                     "pickle", "_pickle", "dill", "marshal", "ctypes", "code", "codeop", "commands", "platform",
                     "multiprocessing", "asyncio", "signal", "tempfile", "glob", "pathlib", "io", "_io",
                     "operator", "functools", "types", "inspect", "pdb", "bdb", "timeit", "trace", "profile",
                     "cProfile", "pydoc", "torch.hub", "torch.jit", "numpy.testing", "joblib"}
DANGEROUS_BUILTINS = {"eval", "exec", "compile", "open", "getattr", "setattr", "delattr", "__import__",
                      "globals", "locals", "vars", "input", "breakpoint", "memoryview", "help"}
SAFE_GLOBALS = {
    "collections.OrderedDict", "collections.defaultdict", "builtins.set", "builtins.frozenset",
    "builtins.slice", "builtins.complex", "builtins.bytearray", "builtins.range", "builtins.dict",
    "builtins.list", "builtins.tuple", "builtins.object", "copyreg._reconstructor",
    "torch._utils._rebuild_tensor", "torch._utils._rebuild_tensor_v2", "torch._utils._rebuild_parameter",
    "torch._utils._rebuild_parameter_with_state", "torch._tensor._rebuild_from_type_v2",
    "torch._utils._rebuild_qtensor", "torch._utils._rebuild_sparse_tensor", "torch.device", "torch.Size",
    "torch.serialization._get_layout", "torch.storage._load_from_bytes",
    "numpy.core.multiarray._reconstruct", "numpy._core.multiarray._reconstruct", "numpy.ndarray",
    "numpy.dtype", "numpy.core.multiarray.scalar", "numpy._core.multiarray.scalar",
    "_codecs.encode", "argparse.Namespace", "datetime.datetime", "datetime.date", "datetime.timedelta",
}
SAFE_PREFIXES = ("torch.", "numpy.dtypes.")  # torch.*Storage, torch.float32 etc.; dangerous torch modules listed above
STRING_OPS = {"SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8", "UNICODE", "STRING", "BINSTRING",
              "SHORT_BINSTRING"}


def classify(module, name):
    full = f"{module}.{name}"
    if module in ("builtins", "__builtin__"):
        return "dangerous" if name in DANGEROUS_BUILTINS else ("safe" if full in SAFE_GLOBALS else "unknown")
    if any(module == m or module.startswith(m + ".") for m in DANGEROUS_MODULES):
        return "dangerous"
    if full in SAFE_GLOBALS or module.startswith(SAFE_PREFIXES):
        return "safe"
    return "unknown"


def scan_pickle_bytes(data):
    """Return (imports, error). imports = list of (module, name). Handles several concatenated pickles."""
    imports, pos = [], 0
    while pos < len(data):
        strings, memo, last_put_value = [], {}, None
        stream = io.BytesIO(data[pos:])
        try:
            end = None
            for op, arg, offset in pickletools.genops(stream):
                if op.name in STRING_OPS:
                    val = arg.decode("latin-1") if isinstance(arg, bytes) else arg
                    strings.append(val)
                    last_put_value = val
                elif op.name in ("PUT", "BINPUT", "LONG_BINPUT"):
                    memo[arg] = last_put_value
                elif op.name == "MEMOIZE":
                    memo[len(memo)] = last_put_value
                elif op.name in ("GET", "BINGET", "LONG_BINGET"):
                    if isinstance(memo.get(arg), str):
                        strings.append(memo[arg])
                    last_put_value = memo.get(arg)
                else:
                    last_put_value = None
                if op.name in ("GLOBAL", "INST"):
                    module, _, name = str(arg).partition(" ")
                    imports.append((module, name))
                elif op.name == "STACK_GLOBAL":
                    if len(strings) >= 2:
                        imports.append((strings[-2], strings[-1]))
                    else:
                        imports.append(("?", "?"))  # obfuscated: can't resolve statically -> treat as dangerous
                if op.name == "STOP":
                    end = stream.tell()
                    break
        except Exception as e:  # noqa: BLE001 - malformed pickles are themselves a finding
            return imports, f"unparseable pickle at byte {pos}: {e}"
        if end is None:
            return imports, f"pickle at byte {pos} has no STOP opcode"
        pos += end
        if not data[pos:].strip(b"\x00"):
            break
        if data[pos:pos + 1] != b"\x80" and data[pos:pos + 1] not in (b"(", b"c", b"}", b"]"):
            break  # trailing non-pickle payload (e.g. raw tensor bytes in legacy torch files)
    return imports, None


def check_safetensors(data):
    if len(data) < 8:
        return "file too small for safetensors"
    (n,) = struct.unpack("<Q", data[:8])
    if n <= 0 or 8 + n > len(data) or n > 100_000_000:
        return "invalid safetensors header length"
    try:
        header = json.loads(data[8:8 + n].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return "safetensors header is not valid JSON"
    if not isinstance(header, dict):
        return "safetensors header is not an object"
    return None


def scan_file(path):
    res = {"file": str(path), "format": None, "imports": [], "verdict": "ok", "notes": []}
    data = Path(path).read_bytes()
    if path.suffix == ".safetensors":
        res["format"] = "safetensors"
        err = check_safetensors(data)
        if err:
            res["verdict"], res["notes"] = "error", [err]
        return res
    blobs = []
    if zipfile.is_zipfile(io.BytesIO(data)):
        res["format"] = "zip"
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for info in z.infolist():
                if info.filename.endswith((".pkl", ".pickle")) or info.filename.endswith("/data"):
                    blobs.append((info.filename, z.read(info)))
        if not blobs:
            res["notes"].append("zip archive with no pickle members")
    else:
        res["format"] = "pickle"
        blobs.append(("", data))
    for member, blob in blobs:
        imports, err = scan_pickle_bytes(blob)
        for module, name in imports:
            res["imports"].append({"member": member, "global": f"{module}.{name}",
                                   "class": "dangerous" if module == "?" else classify(module, name)})
        if err:
            res["notes"].append(f"{member or path.name}: {err}")
    classes = {i["class"] for i in res["imports"]}
    if "dangerous" in classes or any("unparseable" in n or "no STOP" in n for n in res["notes"]):
        res["verdict"] = "dangerous"
    elif "unknown" in classes:
        res["verdict"] = "review"
    return res


def iter_paths(paths):
    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and (f.suffix in PICKLE_EXT or f.suffix == ".safetensors"):
                    yield f
        else:
            yield p


def main(argv=None):
    ap = argparse.ArgumentParser(description="Statically scan model files for pickle code-execution risk.")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    results = []
    for p in iter_paths(a.paths):
        try:
            results.append(scan_file(p))
        except OSError as e:
            print(f"error: {p}: {e}", file=sys.stderr)
            return 2
    if a.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"[{r['verdict'].upper()}] {r['file']} ({r['format']})")
            seen = set()
            for i in r["imports"]:
                key = (i["global"], i["class"])
                if i["class"] != "safe" and key not in seen:
                    seen.add(key)
                    print(f"    {i['class']:9} {i['global']}" + (f"  in {i['member']}" if i["member"] else ""))
            for n in r["notes"]:
                print(f"    note: {n}")
        print(f"\n{len(results)} file(s), {sum(r['verdict'] == 'dangerous' for r in results)} dangerous, "
              f"{sum(r['verdict'] == 'review' for r in results)} need review")
    return 1 if any(r["verdict"] in ("dangerous", "error") for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
