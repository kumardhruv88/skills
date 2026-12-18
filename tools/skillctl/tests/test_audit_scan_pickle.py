"""Regression tests for audited scan_pickle.py bypasses.

Every malicious pickle is built as raw bytes and only scanned statically; nothing here is ever unpickled.
"""

from __future__ import annotations

import importlib.util
import io
import pickle
import struct
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "scan_pickle_audit", REPO / "skills/11-ai-security/model-file-scanning/scripts/scan_pickle.py")
sp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sp)


def u(text: str) -> bytes:
    """SHORT_BINUNICODE opcode."""
    b = text.encode()
    return b"\x8c" + bytes([len(b)]) + b


MAL = b"\x80\x02cos\nsystem\nX\x0a\x00\x00\x00echo pwned\x85R."  # protocol 2, GLOBAL os.system


def npy(descr: str, payload: bytes, version: int = 1) -> bytes:
    header = f"{{'descr': {descr!r}, 'fortran_order': False, 'shape': (1,), }}".encode()
    prefix = 10 if version == 1 else 12
    header += b" " * ((-(prefix + len(header) + 1)) % 64) + b"\n"
    size = struct.pack("<H", len(header)) if version == 1 else struct.pack("<I", len(header))
    return b"\x93NUMPY" + bytes([version, 0]) + size + header + payload


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return buf.getvalue()


class Base(unittest.TestCase):
    def scan(self, name, data, **kw):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / name
            f.write_bytes(data)
            return sp.scan_file(f, **kw)

    def globals_of(self, r):
        return [i["global"] for i in r["imports"]]


class StackSimulationTests(Base):
    def test_pop_decoy_resolves_real_operands(self):
        data = (b"\x80\x04" + u("os") + u("system") + u("collections") + u("OrderedDict") + b"00"
                + b"\x93" + u("echo pwned") + b"\x85R.")
        r = self.scan("a.pkl", data)
        self.assertEqual(r["verdict"], "dangerous")
        self.assertIn("os.system", self.globals_of(r))
        self.assertNotIn("collections.OrderedDict", self.globals_of(r))

    def test_pop_mark_decoy(self):
        data = (b"\x80\x04" + u("os") + u("system") + b"(" + u("collections") + u("OrderedDict") + b"1"
                + b"\x93" + u("x") + b"\x85R.")
        r = self.scan("b.pkl", data)
        self.assertEqual(r["verdict"], "dangerous")
        self.assertIn("os.system", self.globals_of(r))

    def test_memo_get_resolves(self):
        data = (b"\x80\x04" + u("os") + b"\x94" + u("system") + b"\x94" + b"00" + u("x") + u("y") + b"00"
                + b"h\x00h\x01\x93" + u("echo") + b"\x85R.")
        r = self.scan("c.pkl", data)
        self.assertEqual(r["verdict"], "dangerous")
        self.assertIn("os.system", self.globals_of(r))

    def test_binput_binget_resolves(self):
        data = (b"\x80\x03" + b"X\x02\x00\x00\x00osq\x05" + b"0" + b"X\x06\x00\x00\x00systemq\x06" + b"0"
                + b"h\x05h\x06\x93" + u("echo") + b"\x85R.")
        r = self.scan("d.pkl", data)
        self.assertIn("os.system", self.globals_of(r))
        self.assertEqual(r["verdict"], "dangerous")

    def test_non_literal_operand_is_unresolvable_and_dangerous(self):
        # STACK_GLOBAL whose operands are an int and a tuple: cannot be resolved -> dangerous.
        data = b"\x80\x04K\x01)\x93."
        r = self.scan("e.pkl", data)
        self.assertEqual(r["verdict"], "dangerous")
        self.assertIn("?.?", self.globals_of(r))

    def test_stack_underflow_is_dangerous(self):
        r = self.scan("f.pkl", b"\x80\x04" + u("os") + b"\x93.")
        self.assertEqual(r["verdict"], "dangerous")

    def test_ext_opcode_is_dangerous(self):
        r = self.scan("g.pkl", b"\x80\x02\x82\x01)R.")
        self.assertEqual(r["verdict"], "dangerous")

    def test_benign_protocols_ok(self):
        import collections
        obj = collections.OrderedDict(a=[1, 2.0, "x", ("t", b"b")], b={"k": {1, 2}})
        for proto in range(0, pickle.HIGHEST_PROTOCOL + 1):
            with self.subTest(proto=proto):
                self.assertEqual(self.scan("h.pkl", pickle.dumps(obj, protocol=proto))["verdict"], "ok")


class TorchAllowlistTests(Base):
    def proto2_global(self, module, name):
        return b"\x80\x02c" + module.encode() + b"\n" + name.encode() + b"\n)R."

    def test_exec_capable_torch_functions_not_safe(self):
        for module, name in [("torch.fx.graph_module", "_exec_with_source"), ("torch", "load"),
                             ("torch.serialization", "load"), ("torch.utils.cpp_extension", "load_inline"),
                             ("torch.storage", "_load_from_bytes")]:
            with self.subTest(g=f"{module}.{name}"):
                r = self.scan("t.pkl", self.proto2_global(module, name))
                self.assertEqual(r["verdict"], "dangerous")

    def test_unlisted_torch_global_needs_review(self):
        r = self.scan("t.pkl", self.proto2_global("torch.nn.modules.linear", "Linear"))
        self.assertEqual(r["verdict"], "review")

    def test_legit_torch_globals_safe(self):
        for g in ["torch._utils._rebuild_tensor_v2", "torch.FloatStorage", "torch.float32", "torch.Size",
                  "torch.device", "torch._utils._rebuild_parameter", "torch.serialization._get_layout"]:
            module, name = g.rsplit(".", 1)
            with self.subTest(g=g):
                self.assertEqual(sp.classify(module, name), "safe")


class ContainerTests(Base):
    def test_pickle_with_appended_zip_scanned_as_pickle(self):
        r = self.scan("p.pkl", MAL + zip_bytes({"readme.txt": b"hi"}))
        self.assertEqual((r["format"], r["verdict"]), ("pickle", "dangerous"))

    def test_zip_without_pickle_members_is_review(self):
        r = self.scan("z.pt", zip_bytes({"readme.txt": b"hi"}))
        self.assertEqual((r["format"], r["verdict"]), ("zip", "review"))

    def test_legacy_second_pickle_without_proto(self):
        first = pickle.dumps(119547037146038801333356, protocol=2)
        second = u("os") + u("system") + b"\x93" + u("echo pwned") + b"\x85R."
        r = self.scan("l.pt", first + second)
        self.assertEqual(r["verdict"], "dangerous")

    def test_legacy_trailing_raw_storage_is_ok(self):
        data = (pickle.dumps(119547037146038801333356, protocol=2) + pickle.dumps(1001, protocol=2)
                + pickle.dumps(["0"], protocol=2) + struct.pack("<q", 2) + struct.pack("<2f", 1.0, 2.0))
        r = self.scan("l.pt", data)
        self.assertEqual(r["verdict"], "ok")
        self.assertTrue(any("trailing" in n for n in r["notes"]))

    def test_npz_object_member_scanned(self):
        r = self.scan("e.npz", zip_bytes({"arr_0.npy": npy("|O", MAL)}))
        self.assertEqual((r["format"], r["verdict"]), ("zip", "dangerous"))
        self.assertIn("os.system", self.globals_of(r))

    def test_npz_numeric_member_ok(self):
        r = self.scan("b.npz", zip_bytes({"arr_0.npy": npy("<f8", struct.pack("<d", 1.0))}))
        self.assertEqual(r["verdict"], "ok")

    def test_plain_numeric_npy_ok(self):
        for v in (1, 2, 3):
            with self.subTest(version=v):
                r = self.scan("a.npy", npy("<f8", struct.pack("<d", 1.0), version=v))
                self.assertEqual((r["format"], r["verdict"]), ("npy", "ok"))

    def test_object_npy_scanned(self):
        r = self.scan("o.npy", npy("|O", MAL))
        self.assertEqual(r["verdict"], "dangerous")

    def test_structured_npy_with_object_field_scanned(self):
        header = "[('a', '<f8'), ('b', '|O')]"
        data = b"\x93NUMPY\x01\x00"
        h = f"{{'descr': {header}, 'fortran_order': False, 'shape': (1,), }}".encode()
        h += b" " * ((-(10 + len(h) + 1)) % 64) + b"\n"
        r = self.scan("s.npy", data + struct.pack("<H", len(h)) + h + MAL)
        self.assertEqual(r["verdict"], "dangerous")

    def test_malformed_npy_header_is_error(self):
        r = self.scan("m.npy", b"\x93NUMPY\x01\x00\x10\x00not a dict!!!!!!" + b"\n")
        self.assertEqual(r["verdict"], "error")

    def test_unnamed_zip_member_with_pickle_magic_scanned(self):
        r = self.scan("w.pt", zip_bytes({"weights/blob": MAL}))
        self.assertEqual(r["verdict"], "dangerous")

    def test_bad_crc_reported_not_raised(self):
        # Fixed timestamp, and flip a byte located inside the stored payload itself: searching for "}"
        # could land in the local header's date/time field (wall-clock dependent), which zipfile ignores.
        payload = pickle.dumps({"a": 1})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            z.writestr(zipfile.ZipInfo("archive/data.pkl", date_time=(2020, 1, 1, 0, 0, 0)), payload)
        b = bytearray(buf.getvalue())
        start = b.find(payload)
        self.assertGreater(start, 0)
        b[start + len(payload) // 2] ^= 0xFF
        r = self.scan("c.pt", bytes(b))
        self.assertEqual(r["verdict"], "dangerous")
        self.assertTrue(any("cannot read" in n for n in r["notes"]))

    def test_truncated_zip_reported_not_raised(self):
        data = zip_bytes({"archive/data.pkl": pickle.dumps({"a": 1})})
        r = self.scan("t.pt", data[:40])
        self.assertEqual(r["verdict"], "dangerous")

    def test_oversized_member_refused(self):
        payload = pickle.dumps(list(range(1000)), protocol=4)
        r = self.scan("big.pt", zip_bytes({"archive/data.pkl": payload}), max_member_bytes=100)
        self.assertEqual(r["verdict"], "dangerous")
        self.assertTrue(any("max-member-bytes" in n for n in r["notes"]))
        ok = self.scan("big.pt", zip_bytes({"archive/data.pkl": payload}))
        self.assertEqual(ok["verdict"], "ok")

    def test_torch_style_zip_ok(self):
        data_pkl = (b"\x80\x02ctorch._utils\n_rebuild_tensor_v2\nq\x00((X\x07\x00\x00\x00storageq\x01"
                    b"ctorch\nFloatStorage\nq\x02X\x01\x00\x00\x000q\x03X\x03\x00\x00\x00cpuq\x04K\x02tq\x05"
                    b"QK\x00K\x02\x85q\x06K\x01\x85q\x07\x89ccollections\nOrderedDict\nq\x08)Rq\ttq\nRq\x0b.")
        r = self.scan("m.pt", zip_bytes({"archive/data.pkl": data_pkl, "archive/data/0": b"\x00" * 8,
                                         "archive/version": b"3\n"}))
        self.assertEqual(r["verdict"], "ok", r)


class CliTests(Base):
    def test_cli_flag_and_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "z.pt"
            f.write_bytes(zip_bytes({"archive/data.pkl": pickle.dumps({"a": 1})}))
            with redirect_stdout(io.StringIO()):
                self.assertEqual(sp.main([str(f)]), 0)
                self.assertEqual(sp.main([str(f), "--max-member-bytes", "4"]), 1)


if __name__ == "__main__":
    unittest.main()
