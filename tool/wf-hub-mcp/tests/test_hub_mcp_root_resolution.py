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
SERVER_PATH = REPO / "tool" / "wf-hub-mcp" / "server.py"


def _load_server():
    spec = importlib.util.spec_from_file_location("wf_hub_mcp_root_test", str(SERVER_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


S = _load_server()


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
            self.assertEqual(S.locate_repo_root(), REPO.resolve())
            os.environ["AI_ROOT"] = str(REPO)
            self.assertEqual(S.locate_repo_root(), REPO.resolve())

    def test_mismatched_ai_root_fails_fast_with_root_conflict_without_touching_other_root(self):
        with tempfile.TemporaryDirectory(prefix="wf-hub-mcp-root-") as td:
            other, sentinel = _other_root(Path(td))
            before = _snapshot(other)
            with mock.patch.dict(os.environ, {"AI_ROOT": str(other)}, clear=False):
                with self.assertRaises(S.RootResolutionError) as caught:
                    S.locate_repo_root()
                self.assertEqual(caught.exception.code, "ROOT_CONFLICT")
                self.assertIn("refusing cross-workspace access", str(caught.exception))
                # explicit --repo-root stays explicit and must keep working even under a stale AI_ROOT
                self.assertEqual(S.locate_repo_root(str(other)), other.resolve())
            env = dict(os.environ, AI_ROOT=str(other), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            proc = subprocess.run(
                [sys.executable, "-B", str(SERVER_PATH), "--end", "codex", "--client", "codex"],
                input="", capture_output=True, text=True, encoding="utf-8", env=env,
            )
            self.assertEqual(proc.returncode, 2)
            error = json.loads(proc.stderr.strip().splitlines()[-1])
            self.assertEqual(error["code"], "ROOT_CONFLICT")
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL-UNTOUCHED\n")
            self.assertEqual(_snapshot(other), before)

    def test_invalid_ai_root_is_structured_root_not_found(self):
        with tempfile.TemporaryDirectory(prefix="wf-hub-mcp-root-") as td:
            missing = Path(td) / "not-a-workspace"
            missing.mkdir()
            with mock.patch.dict(os.environ, {"AI_ROOT": str(missing)}, clear=False):
                with self.assertRaises(S.RootResolutionError) as caught:
                    S.locate_repo_root()
                self.assertEqual(caught.exception.code, "ROOT_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
