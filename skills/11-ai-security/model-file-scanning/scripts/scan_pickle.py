#!/usr/bin/env python3
"""Statically scan model files for code-execution risk WITHOUT loading them.

Pickle-based formats (.pkl, .pickle, .pt, .pth, .bin, .ckpt, .joblib, .npy/.npz with object arrays, PyTorch
zip archives) can import and call any Python function while loading. This script walks pickle opcodes with
`pickletools.genops` (which only parses, never executes), simulates the unpickler's stack and memo so that
STACK_GLOBAL imports are resolved the way the real unpickler resolves them, and reports every imported global,
classified as dangerous, unknown or safe. `.safetensors` files are checked for a well-formed header (the format
cannot carry code).

Usage: python scan_pickle.py PATH [PATH ...] [--json] [--max-member-bytes N]
       (directories are scanned recursively)
Exit codes: 0 = no dangerous imports, 1 = dangerous import found (or unparseable/unscannable input),
            2 = usage error.
"""

import argparse
import ast
import io
import json
import pickletools
import struct
import sys
import zipfile
import zlib
from pathlib import Path

PICKLE_EXT = {".pkl", ".pickle", ".pt", ".pth", ".bin", ".ckpt", ".joblib", ".dat", ".data", ".npy", ".npz"}
DEFAULT_MAX_MEMBER_BYTES = 2 * 1024 ** 3  # refuse to decompress larger archive members (zip-bomb guard)
ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")  # what numpy.load / torch.load treat as an archive
NPY_MAGIC = b"\x93NUMPY"
MAX_NPY_HEADER = 1 << 20

# Module prefixes / exact globals that can run code, touch the OS or network, or load more pickles.
DANGEROUS_MODULES = {"os", "posix", "nt", "subprocess", "sys", "socket", "shutil", "runpy", "importlib", "pty",
                     "webbrowser", "requests", "httpx", "urllib", "http", "ftplib", "smtplib", "telnetlib",
                     "pickle", "_pickle", "dill", "marshal", "ctypes", "code", "codeop", "commands", "platform",
                     "multiprocessing", "asyncio", "signal", "tempfile", "glob", "pathlib", "io", "_io",
                     "operator", "functools", "types", "inspect", "pdb", "bdb", "timeit", "trace", "profile",
                     "cProfile", "pydoc", "torch.hub", "torch.jit", "numpy.testing", "joblib",
                     "torch.fx", "torch.utils.cpp_extension", "torch.package", "torch._dynamo", "torch._inductor"}
DANGEROUS_GLOBALS = {"torch.load", "torch.serialization.load", "torch.serialization._load",
                     "torch.storage._load_from_bytes", "numpy.load", "numpy.lib.npyio.load"}
DANGEROUS_BUILTINS = {"eval", "exec", "compile", "open", "getattr", "setattr", "delattr", "__import__",
                      "globals", "locals", "vars", "input", "breakpoint", "memoryview", "help"}

# Exact allowlist. No prefix allowlisting for torch: torch.* contains exec-capable functions
# (torch.load, torch.fx.graph_module._exec_with_source, torch.utils.cpp_extension.load_inline, ...).
_TORCH_STORAGE_TYPES = ("Float", "Double", "Half", "BFloat16", "Long", "Int", "Short", "Char", "Byte", "Bool",
                        "ComplexFloat", "ComplexDouble", "QInt8", "QUInt8", "QInt32", "QUInt4x2", "QUInt2x4")
_TORCH_DTYPES = ("float32", "float", "float64", "double", "float16", "half", "bfloat16", "complex32", "chalf",
                 "complex64", "cfloat", "complex128", "cdouble", "uint8", "uint16", "uint32", "uint64", "int8",
                 "int16", "short", "int32", "int", "int64", "long", "bool", "qint8", "quint8", "qint32",
                 "quint4x2", "quint2x4", "float8_e4m3fn", "float8_e5m2", "float8_e4m3fnuz", "float8_e5m2fnuz")
_TORCH_LAYOUTS_FORMATS = ("strided", "sparse_coo", "sparse_csr", "sparse_csc", "sparse_bsr", "sparse_bsc",
                          "_mkldnn", "contiguous_format", "channels_last", "channels_last_3d", "preserve_format")
_TORCH_REBUILDS = ("_rebuild_tensor", "_rebuild_tensor_v2", "_rebuild_tensor_v3", "_rebuild_parameter",
                   "_rebuild_parameter_with_state", "_rebuild_qtensor", "_rebuild_sparse_tensor",
                   "_rebuild_sparse_csr_tensor", "_rebuild_nested_tensor", "_rebuild_meta_tensor_no_storage",
                   "_rebuild_wrapper_subclass", "_rebuild_device_tensor_from_numpy")
SAFE_GLOBALS = {
    "collections.OrderedDict", "collections.defaultdict", "builtins.set", "builtins.frozenset",
    "builtins.slice", "builtins.complex", "builtins.bytearray", "builtins.range", "builtins.dict",
    "builtins.list", "builtins.tuple", "builtins.object", "copyreg._reconstructor",
    "torch._tensor._rebuild_from_type_v2", "torch.device", "torch.Size", "torch.serialization._get_layout",
    "torch.UntypedStorage", "torch.storage.UntypedStorage", "torch.storage.TypedStorage",
    "torch.nn.parameter.Parameter",
    "numpy.core.multiarray._reconstruct", "numpy._core.multiarray._reconstruct", "numpy.ndarray",
    "numpy.dtype", "numpy.core.multiarray.scalar", "numpy._core.multiarray.scalar",
    "_codecs.encode", "argparse.Namespace", "datetime.datetime", "datetime.date", "datetime.timedelta",
}
SAFE_GLOBALS.update(f"torch._utils.{n}" for n in _TORCH_REBUILDS)
SAFE_GLOBALS.update(f"torch.{n}" for n in _TORCH_DTYPES + _TORCH_LAYOUTS_FORMATS)
SAFE_GLOBALS.update(f"{m}.{t}Storage" for m in ("torch", "torch.cuda") for t in _TORCH_STORAGE_TYPES)

STRING_OPS = {"SHORT_BINUNICODE", "BINUNICODE", "BINUNICODE8", "UNICODE", "STRING", "BINSTRING",
              "SHORT_BINSTRING"}
UNRESOLVED = "?"  # module name used for imports that cannot be resolved statically (always dangerous)
RANK = {"ok": 0, "review": 1, "error": 2, "dangerous": 3}


def classify(module, name):
    full = f"{module}.{name}"
    if module == UNRESOLVED:
        return "dangerous"
    if module in ("builtins", "__builtin__"):  # __builtin__ is the protocol 0-2 spelling
        return "dangerous" if name in DANGEROUS_BUILTINS else (
            "safe" if f"builtins.{name}" in SAFE_GLOBALS else "unknown")
    if full in DANGEROUS_GLOBALS:
        return "dangerous"
    if full in SAFE_GLOBALS:
        return "safe"
    if any(module == m or module.startswith(m + ".") for m in DANGEROUS_MODULES):
        return "dangerous"
    if module == "numpy.dtypes" and name.endswith("DType") and name.isidentifier():
        return "safe"
    return "unknown"


class _Mark:
    __slots__ = ()


_MARK = _Mark()      # MARK on the simulated stack
_UNKNOWN = object()  # any non-string-literal stack value


def _pop(stack):
    return stack.pop() if stack else _UNKNOWN


def _pop_to_mark(stack):
    while stack:
        if stack.pop() is _MARK:
            return


def _scan_one(stream, imports):
    """Parse one pickle from the stream's position, simulating the stack. Returns the end offset or None."""
    stack, memo = [], {}
    for op, arg, _pos in pickletools.genops(stream):
        name = op.name
        if name in STRING_OPS:
            stack.append(arg.decode("latin-1") if isinstance(arg, bytes) else arg)
        elif name in ("GLOBAL", "INST"):
            module, _, attr = str(arg).partition(" ")
            imports.append((module, attr))
            if name == "INST":
                _pop_to_mark(stack)
            stack.append(_UNKNOWN)
        elif name == "STACK_GLOBAL":
            attr, module = _pop(stack), _pop(stack)
            if isinstance(module, str) and isinstance(attr, str):
                imports.append((module, attr))
            else:  # operands are not string literals: cannot resolve statically -> dangerous
                imports.append((UNRESOLVED, UNRESOLVED))
            stack.append(_UNKNOWN)
        elif name in ("EXT1", "EXT2", "EXT4"):  # global from the copyreg extension registry: unresolvable
            imports.append((UNRESOLVED, f"ext{arg}"))
            stack.append(_UNKNOWN)
        elif name == "MARK":
            stack.append(_MARK)
        elif name == "POP_MARK":
            _pop_to_mark(stack)
        elif name == "DUP":
            stack.append(stack[-1] if stack else _UNKNOWN)
        elif name in ("PUT", "BINPUT", "LONG_BINPUT"):
            memo[arg] = stack[-1] if stack else _UNKNOWN
        elif name == "MEMOIZE":
            memo[len(memo)] = stack[-1] if stack else _UNKNOWN
        elif name in ("GET", "BINGET", "LONG_BINGET"):
            stack.append(memo.get(arg, _UNKNOWN))
        elif name == "STOP":
            return stream.tell()
        else:  # generic: pop per opcode signature, push placeholders
            before = op.stack_before
            if pickletools.markobject in before:
                _pop_to_mark(stack)
                for _ in range(before.index(pickletools.markobject)):
                    _pop(stack)
            else:
                for _ in before:
                    _pop(stack)
            stack.extend(_UNKNOWN for _ in op.stack_after)
    return None


def scan_pickle_bytes(data):
    """Return (imports, error, notes) for one or more consecutive pickles in `data`.

    imports = list of (module, name). error is set when the first pickle cannot be parsed (fatal). Later
    pickles (legacy torch files concatenate several) are parsed while they parse; non-pickle trailing bytes
    (e.g. raw tensor storage) end the scan with a note. Imports seen before a parse failure are kept.
    """
    imports, notes, pos, index = [], [], 0, 0
    stream = io.BytesIO(data)
    while pos < len(data):
        stream.seek(pos)
        try:
            end = _scan_one(stream, imports)
        except Exception as e:  # noqa: BLE001 - malformed pickles are themselves a finding
            if index == 0:
                return imports, f"unparseable pickle at byte {pos}: {e}", notes
            notes.append(f"stopped at byte {pos}: trailing data does not parse as a pickle ({e})")
            break
        if end is None:
            if index == 0:
                return imports, f"pickle at byte {pos} has no STOP opcode", notes
            notes.append(f"stopped at byte {pos}: trailing pickle has no STOP opcode")
            break
        pos, index = end, index + 1
        if not data[pos:].strip(b"\x00"):
            break
    return imports, None, notes


def parse_npy_header(data):
    """Return (has_object_dtype, payload_offset) for a .npy file. Raises ValueError if malformed."""
    if not data.startswith(NPY_MAGIC) or len(data) < 10:
        raise ValueError("not a .npy file")
    major = data[6]
    if major == 1:
        (hlen,), start = struct.unpack("<H", data[8:10]), 10
    elif major in (2, 3):
        if len(data) < 12:
            raise ValueError("truncated .npy header")
        (hlen,), start = struct.unpack("<I", data[8:12]), 12
    else:
        raise ValueError(f"unsupported .npy format version {major}")
    if hlen > MAX_NPY_HEADER or start + hlen > len(data):
        raise ValueError("invalid .npy header length")
    try:
        text = data[start:start + hlen].decode("utf-8" if major == 3 else "latin-1")
        header = ast.literal_eval(text)  # literals only, never executes code
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"unparseable .npy header ({e.__class__.__name__})") from None
    if not isinstance(header, dict) or "descr" not in header:
        raise ValueError(".npy header has no descr")
    return _descr_has_object(header["descr"]), start + hlen


def _descr_has_object(descr):
    if isinstance(descr, str):
        return descr.lstrip("<>|=").startswith("O")
    if isinstance(descr, (list, tuple)):
        return any(_descr_has_object(f[1]) for f in descr if isinstance(f, (list, tuple)) and len(f) >= 2)
    return True  # unrecognised descr: treat as possibly-object so the payload gets scanned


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


class _Result:
    def __init__(self, path):
        self.r = {"file": str(path), "format": None, "imports": [], "verdict": "ok", "notes": []}

    def flag(self, verdict, note=None):
        if note:
            self.r["notes"].append(note)
        if RANK[verdict] > RANK[self.r["verdict"]]:
            self.r["verdict"] = verdict


def _add_npy(res, label, member, raw, blobs):
    try:
        has_object, offset = parse_npy_header(raw)
    except ValueError as e:
        res.flag("error", f"{label}: {e}")
        return
    if has_object:
        blobs.append((member, raw[offset:], True))


_READ_ERRORS = (zipfile.BadZipFile, zlib.error, RuntimeError, EOFError, NotImplementedError, ValueError, OSError)


def _collect_zip(res, data, blobs, max_member_bytes):
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except _READ_ERRORS as e:
        res.flag("dangerous", f"corrupt zip archive, not scannable: {e}")
        return
    examined = 0
    with z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = info.filename
            named = name.endswith((".pkl", ".pickle")) or name == "data" or name.endswith("/data")
            try:
                with z.open(info) as fh:
                    head = fh.read(8)
                is_npy = name.endswith(".npy") or head.startswith(NPY_MAGIC)
                sniffed = len(head) > 1 and head[0] == 0x80 and 2 <= head[1] <= 5
                if not (named or is_npy or sniffed):
                    continue
                if info.file_size > max_member_bytes:
                    res.flag("dangerous", f"{name}: {info.file_size} bytes uncompressed exceeds "
                                          f"--max-member-bytes {max_member_bytes}; not scanned")
                    continue
                raw = z.read(info)  # bounded by file_size; verifies CRC
                examined += 1
            except _READ_ERRORS as e:
                res.flag("dangerous", f"{name}: cannot read archive member ({e.__class__.__name__}: {e})")
                continue
            if raw.startswith(NPY_MAGIC):
                _add_npy(res, name, name, raw, blobs)
            else:
                blobs.append((name, raw, named or is_npy))
    if not examined and res.r["verdict"] == "ok":
        res.flag("review", "zip archive with no pickle members")


def scan_file(path, max_member_bytes=DEFAULT_MAX_MEMBER_BYTES):
    path = Path(path)
    res = _Result(path)
    data = path.read_bytes()
    if path.suffix == ".safetensors":
        res.r["format"] = "safetensors"
        err = check_safetensors(data)
        if err:
            res.flag("error", err)
        return res.r
    blobs = []  # (member, bytes, strict): strict -> a parse failure is a dangerous finding
    if data[:4] in ZIP_MAGIC:
        res.r["format"] = "zip"
        _collect_zip(res, data, blobs, max_member_bytes)
    elif data.startswith(NPY_MAGIC):
        res.r["format"] = "npy"
        _add_npy(res, path.name, "", data, blobs)
    else:
        res.r["format"] = "pickle"
        blobs.append(("", data, True))
    for member, blob, strict in blobs:
        label = member or path.name
        imports, err, notes = scan_pickle_bytes(blob)
        for module, name in imports:
            res.r["imports"].append({"member": member, "global": f"{module}.{name}",
                                     "class": classify(module, name)})
        for n in notes:
            res.r["notes"].append(f"{label}: {n}")
        if err:
            res.flag("dangerous" if strict else "ok", f"{label}: {err}")
    classes = {i["class"] for i in res.r["imports"]}
    if "dangerous" in classes:
        res.flag("dangerous")
    elif "unknown" in classes:
        res.flag("review")
    return res.r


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
    ap.add_argument("--max-member-bytes", type=int, default=DEFAULT_MAX_MEMBER_BYTES,
                    help="largest uncompressed zip member to scan (default 2 GiB); larger ones are flagged")
    a = ap.parse_args(argv)
    if a.max_member_bytes <= 0:
        ap.error("--max-member-bytes must be positive")
    results = []
    for p in iter_paths(a.paths):
        try:
            results.append(scan_file(p, a.max_member_bytes))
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
