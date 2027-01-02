# -*- coding: utf-8 -*-
"""G3/G4 regression: script-root-first resolution and ROOT_CONFLICT fail-fast (S0-A)."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[3]
RUNNER = REPO / "tool" / "wf-runner"
if str(RUNNER) not in sys.path:
    sys.path.insert(0, str(RUNNER))

from runtime_core import Rejected  # noqa: E402
import cli  # noqa: E402
import sandbox  # noqa: E402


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
            self.assertEqual(cli._repo_root(), REPO.resolve())
            self.assertEqual(sandbox._repo_root(), REPO.resolve())
            os.environ["AI_ROOT"] = str(REPO)
            self.assertEqual(cli._repo_root(), REPO.resolve())
            self.assertEqual(sandbox._repo_root(), REPO.resolve())

    def test_mismatched_ai_root_fails_fast_with_root_conflict_without_touching_other_root(self):
        with tempfile.TemporaryDirectory(prefix="wf-runner-root-") as td:
            other, sentinel = _other_root(Path(td))
            before = _snapshot(other)
            with mock.patch.dict(os.environ, {"AI_ROOT": str(other)}, clear=False):
                for reader in (cli._repo_root, sandbox._repo_root):
                    with self.subTest(reader=reader.__module__):
                        with self.assertRaises(Rejected) as caught:
                            reader()
                        self.assertEqual(caught.exception.code, "ROOT_CONFLICT")
                        self.assertIn("refusing cross-workspace access", str(caught.exception))
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL-UNTOUCHED\n")
            self.assertEqual(_snapshot(other), before)

    def test_invalid_ai_root_is_structured_root_not_found(self):
        with tempfile.TemporaryDirectory(prefix="wf-runner-root-") as td:
            missing = Path(td) / "not-a-workspace"
            missing.mkdir()
            with mock.patch.dict(os.environ, {"AI_ROOT": str(missing)}, clear=False):
                with self.assertRaises(Rejected) as caught:
                    cli._repo_root()
                self.assertEqual(caught.exception.code, "ROOT_NOT_FOUND")

    def test_root_resolution_errors_are_non_retryable_envelopes(self):
        for code in ("ROOT_CONFLICT", "ROOT_NOT_FOUND"):
            with self.subTest(code=code):
                envelope = cli._envelope(code, "root error", rid="r1", op="config",
                                         run_id=None, phase="config")
                self.assertIn(code, cli.NON_RETRYABLE)
                self.assertFalse(envelope["error"]["retryable"])
                self.assertEqual(envelope["error"]["code"], code)


if __name__ == "__main__":
    unittest.main()
