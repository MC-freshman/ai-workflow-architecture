# -*- coding: utf-8 -*-
"""G3/G4 regression: script-root-first resolution and ROOT_CONFLICT fail-fast (S0-A)."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[3]
CONNECTOR_PATH = REPO / "software" / "_connector" / "connector.py"


def _load_connector():
    spec = importlib.util.spec_from_file_location("software_connector_root_test", str(CONNECTOR_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


C = _load_connector()


def _other_root(base: Path):
    root = base / "other_root"
    for marker in ("tool", "agent", "software"):
        (root / marker).mkdir(parents=True)
    sentinel = root / "tool" / "sentinel.txt"
    sentinel.write_bytes(b"SENTINEL-UNTOUCHED\n")
    return root, sentinel


def _snapshot(root: Path):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class RootResolutionTests(unittest.TestCase):
    def test_unset_and_same_root_resolve_to_script_workspace(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AI_ROOT", None)
            self.assertEqual(C._repo_root(), REPO.resolve())
            os.environ["AI_ROOT"] = str(REPO)
            self.assertEqual(C._repo_root(), REPO.resolve())

    def test_mismatched_ai_root_fails_fast_with_root_conflict_without_touching_other_root(self):
        with tempfile.TemporaryDirectory(prefix="software-connector-root-") as td:
            other, sentinel = _other_root(Path(td))
            before = _snapshot(other)
            with mock.patch.dict(os.environ, {"AI_ROOT": str(other)}, clear=False):
                with self.assertRaises(C.Refuse) as caught:
                    C._repo_root()
                self.assertEqual(caught.exception.code, "ROOT_CONFLICT")
                self.assertIn("refusing cross-workspace access", caught.exception.message)
                self.assertEqual(caught.exception.named.get("configKey"), "AI_ROOT")
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL-UNTOUCHED\n")
            self.assertEqual(_snapshot(other), before)

    def test_invalid_ai_root_is_structured_root_not_found(self):
        with tempfile.TemporaryDirectory(prefix="software-connector-root-") as td:
            missing = Path(td) / "not-a-workspace"
            missing.mkdir()
            with mock.patch.dict(os.environ, {"AI_ROOT": str(missing)}, clear=False):
                with self.assertRaises(C.Refuse) as caught:
                    C._repo_root()
                self.assertEqual(caught.exception.code, "ROOT_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
