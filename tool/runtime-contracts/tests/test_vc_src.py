# -*- coding: utf-8 -*-
"""Tests for runtime-contracts src/vc_src/ and dual byte-identical validate_contracts.py outputs."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
SRC_DIR = PKG_ROOT / "src"
OUT_A = PKG_ROOT / "contracts/runtime/validate_contracts.py"
OUT_B = REPO_ROOT / "tool/repo-lint/contracts/runtime/validate_contracts.py"
FORBIDDEN = "repo" + "_lint"

PUBLIC_SYMS = (
    "validators", "canonical_bytes", "strict_load", "strict_loads",
    "history_classification", "digest", "file_record", "example_bundle",
    "validate_bundle", "mutate", "contract_extension_cases", "main",
)


class ValidateContractsSrcAndDualOutputTests(unittest.TestCase):
    def test_src_imports_and_no_forbidden_substring(self):
        sys.path.insert(0, str(SRC_DIR))
        try:
            from vc_src import core_io, schema_load, bundle_check, selftest_cli  # noqa: F401
            self.assertTrue(callable(schema_load.validators))
            self.assertTrue(callable(bundle_check.validate_bundle))
        finally:
            if str(SRC_DIR) in sys.path:
                sys.path.remove(str(SRC_DIR))
        for p in (SRC_DIR / "vc_src").rglob("*.py"):
            self.assertNotIn(FORBIDDEN, p.read_text(encoding="utf-8"), str(p))
        self.assertFalse((REPO_ROOT / "tool/repo-lint/src").exists())

    def test_dual_outputs_identical_public_syms_and_selftest(self):
        b_a = OUT_A.read_bytes()
        b_b = OUT_B.read_bytes()
        self.assertEqual(b_a, b_b)
        txt = b_a.decode("utf-8")
        self.assertIn("# GENERATED from tool/runtime-contracts/src/ DO NOT EDIT", txt)
        self.assertNotIn(FORBIDDEN, txt)

        spec = importlib.util.spec_from_file_location("vc_art", OUT_A)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for name in PUBLIC_SYMS:
            self.assertTrue(callable(getattr(mod, name, None)), name)

        # Ensure SHA256SUMS have zero ../ entries
        for sums in (PKG_ROOT / "SHA256SUMS", REPO_ROOT / "tool/repo-lint/SHA256SUMS"):
            self.assertNotIn("../", sums.read_text(encoding="utf-8"))

        # Isolated selftest under temp copy (report must remain under --runtime-root)
        with tempfile.TemporaryDirectory() as td:
            c_tmp = Path(td) / "contracts"
            shutil.copytree(PKG_ROOT / "contracts", c_tmp)
            rep = c_tmp / "report.json"
            env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            p = subprocess.run(
                [sys.executable, "-B", str(c_tmp / "runtime/validate_contracts.py"),
                 "--runtime-root", str(c_tmp), "--report", str(rep)],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(p.returncode, 0, p.stderr)
            doc = json.loads(rep.read_text(encoding="utf-8"))
            self.assertEqual(doc["passed"], doc["total"])
            self.assertGreater(doc["passed"], 85)
            self.assertEqual(doc["failed"], 0)
            by_id = {}
            for row in doc["results"]:
                self.assertNotIn(row["id"], by_id, f"duplicate id: {row['id']}")
                by_id[row["id"]] = row["passed"]
            orig_ids = (
                ["P01", "P02", "P03"]
                + [f"N{i:02d}" for i in range(1, 43)]
                + ["H01", "H02", "H03", "H10", "H11", "H12", "H13"]
                + ["J00", "J01", "J02", "J03"]
                + ["V00", "V01", "V02", "V03", "V04"]
                + [f"S{i}" for i in range(10, 34)]
            )
            self.assertEqual(len(orig_ids), 85)
            for oid in orig_ids:
                self.assertTrue(by_id.get(oid) is True, f"orig case failed: {oid}")

    def test_dual_copy_runtime_dir_recursive_sha256_equal(self):
        dir_a = PKG_ROOT / "contracts" / "runtime"
        dir_b = REPO_ROOT / "tool" / "repo-lint" / "contracts" / "runtime"

        def tree_digests(root: Path) -> dict[str, str]:
            out: dict[str, str] = {}
            for p in sorted(root.rglob("*")):
                if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc":
                    rel = p.relative_to(root).as_posix()
                    out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
            return out

        da = tree_digests(dir_a)
        db = tree_digests(dir_b)
        self.assertIn("examples/negative-cases.json", da)
        self.assertIn("examples/valid-scenario.json", da)
        self.assertEqual(set(da.keys()), set(db.keys()))
        self.assertEqual(da, db)

    def test_absolute_path_accepts_windows_and_posix_rejects_relative_and_control(self):
        common = json.loads((PKG_ROOT / "contracts/runtime/common.schema.json").read_text(encoding="utf-8"))
        from jsonschema import Draft202012Validator

        validator = Draft202012Validator({
            "$schema": common["$schema"],
            "$defs": common["$defs"],
            "$ref": "#/$defs/absolutePath",
        })
        valid = [
            "C:\\x",
            "C:/x",
            "/tmp/mr-inj-abc/codex/runtime/runs/r-neg",
            "/a",
        ]
        invalid = [
            "relative/path",
            "C:relative",
            "/",
            "",
            "/tmp/bad\nline",
            "/tmp/bad\x00line",
            "C:",
            "C:/",
            "\\\\server\\share\\x",
        ]
        for value in valid:
            self.assertTrue(validator.is_valid(value), f"expected valid absolutePath: {value!r}")
        for value in invalid:
            self.assertFalse(validator.is_valid(value), f"expected invalid absolutePath: {value!r}")

    def test_all_schema_enums_have_no_literal_duplicates(self):
        scan_dirs = (
            PKG_ROOT / "contracts" / "runtime",
            REPO_ROOT / "tool" / "repo-lint" / "schemas",
        )
        scanned_files = 0
        scanned_enums = 0
        dups: list[str] = []

        def walk(node: object, label: str, path: str) -> None:
            nonlocal scanned_enums
            if isinstance(node, dict):
                if "enum" in node and isinstance(node["enum"], list):
                    scanned_enums += 1
                    seen: set[str] = set()
                    for item in node["enum"]:
                        key = json.dumps(item, sort_keys=True, ensure_ascii=False)
                        if key in seen:
                            dups.append(f"{label}#{path}: duplicate {key}")
                        seen.add(key)
                for k, v in node.items():
                    walk(v, label, f"{path}/{k}")
            elif isinstance(node, list):
                for i, v in enumerate(node):
                    walk(v, label, f"{path}[{i}]")

        for d in scan_dirs:
            for sf in sorted(d.glob("*.schema.json")):
                scanned_files += 1
                doc = json.loads(sf.read_text(encoding="utf-8-sig"))
                walk(doc, sf.relative_to(REPO_ROOT).as_posix(), "")

        self.assertGreaterEqual(scanned_files, 25)
        self.assertGreater(scanned_enums, 0)
        self.assertEqual(dups, [], "\n".join(dups))

        # Verify unique code counts stayed invariant (P-TAIL-3: 22 / 35)
        common = json.loads((PKG_ROOT / "contracts/runtime/common.schema.json").read_text(encoding="utf-8"))
        err_env = json.loads((PKG_ROOT / "contracts/runtime/error-envelope.schema.json").read_text(encoding="utf-8"))
        c_enum = common["$defs"]["error"]["properties"]["code"]["enum"]
        e_enum = err_env["properties"]["code"]["enum"]
        self.assertEqual(len(c_enum), 22)
        self.assertEqual(len(set(c_enum)), 22)
        self.assertEqual(len(e_enum), 35)
        self.assertEqual(len(set(e_enum)), 35)


if __name__ == "__main__":
    unittest.main()
