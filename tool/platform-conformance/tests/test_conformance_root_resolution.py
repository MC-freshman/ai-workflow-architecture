# -*- coding: utf-8 -*-
"""G3/G4 regression: script-root-first resolution and ROOT_CONFLICT fail-fast (S0-A)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[3]
SERVER_PATH = REPO / "tool" / "platform-conformance" / "conformance" / "env_config.py"


def _load_env_config():
    spec = importlib.util.spec_from_file_location("platform_conformance_env_config_root_test", str(SERVER_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


E = _load_env_config()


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
            self.assertEqual(E.repo_root(), REPO.resolve())
            os.environ["AI_ROOT"] = str(REPO)
            self.assertEqual(E.repo_root(), REPO.resolve())

    def test_mismatched_ai_root_fails_fast_with_root_conflict_without_touching_other_root(self):
        with tempfile.TemporaryDirectory(prefix="platform-conformance-root-") as td:
            other, sentinel = _other_root(Path(td))
            before = _snapshot(other)
            with mock.patch.dict(os.environ, {"AI_ROOT": str(other)}, clear=False):
                with self.assertRaises(RuntimeError) as caught:
                    E.repo_root()
                self.assertIn("ROOT_CONFLICT", str(caught.exception))
                self.assertIn("refusing cross-workspace access", str(caught.exception))
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL-UNTOUCHED\n")
            self.assertEqual(_snapshot(other), before)

    def test_invalid_ai_root_is_structured_root_not_found(self):
        with tempfile.TemporaryDirectory(prefix="platform-conformance-root-") as td:
            missing = Path(td) / "not-a-workspace"
            missing.mkdir()
            with mock.patch.dict(os.environ, {"AI_ROOT": str(missing)}, clear=False):
                with self.assertRaises(RuntimeError) as caught:
                    E.repo_root()
                self.assertIn("ROOT_NOT_FOUND", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
