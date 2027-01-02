# -*- coding: utf-8 -*-
"""G3/G4 regression: project_state.py / psrc core root resolution (S0-A)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PKG = REPO / "tool" / "wf-kernel"
ARTIFACT = PKG / "project_state.py"
SOURCE = PKG / "src" / "psrc" / "core.py"

DRIVER = """
import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('ps_root_probe', sys.argv[1])
mod = importlib.util.module_from_spec(spec)
sys.modules['ps_root_probe'] = mod
try:
    spec.loader.exec_module(mod)
    print(json.dumps({'ok': True, 'root': str(mod._REPO_ROOT)}))
except Exception as exc:
    print(json.dumps({'ok': False, 'code': getattr(exc, 'code', None), 'message': str(exc)}))
"""


def _probe(target, env):
    proc = subprocess.run([sys.executable, "-B", "-c", DRIVER, str(target)],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _snapshot(root: Path):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


class ProjectStateRootResolutionTests(unittest.TestCase):
    def _targets(self):
        return (("artifact", ARTIFACT), ("source", SOURCE))

    def test_unset_and_same_root_resolve_to_script_workspace(self):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("AI_ROOT", None)
        for label, target in self._targets():
            with self.subTest(target=label):
                out = _probe(target, env)
                self.assertTrue(out["ok"], out)
                self.assertEqual(os.path.normcase(out["root"]), os.path.normcase(str(REPO.resolve())))
                env["AI_ROOT"] = str(REPO)
                out2 = _probe(target, env)
                self.assertTrue(out2["ok"], out2)
                self.assertEqual(os.path.normcase(out2["root"]), os.path.normcase(str(REPO.resolve())))
                env.pop("AI_ROOT", None)

    def test_mismatched_ai_root_fails_fast_with_root_conflict_without_touching_other_root(self):
        with tempfile.TemporaryDirectory(prefix="wf-kernel-root-") as td:
            other = Path(td) / "other_root"
            for marker in ("tool", "agent", "software"):
                (other / marker).mkdir(parents=True)
            sentinel = other / "tool" / "sentinel.txt"
            sentinel.write_bytes(b"SENTINEL-UNTOUCHED\n")
            before = _snapshot(other)
            env = dict(os.environ, AI_ROOT=str(other), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            for label, target in self._targets():
                with self.subTest(target=label):
                    out = _probe(target, env)
                    self.assertFalse(out["ok"], out)
                    self.assertEqual(out["code"], "ROOT_CONFLICT")
                    self.assertIn("refusing cross-workspace access", out["message"])
            self.assertEqual(sentinel.read_bytes(), b"SENTINEL-UNTOUCHED\n")
            self.assertEqual(_snapshot(other), before)

    def test_invalid_ai_root_is_structured_root_not_found(self):
        with tempfile.TemporaryDirectory(prefix="wf-kernel-root-") as td:
            missing = Path(td) / "not-a-workspace"
            missing.mkdir()
            env = dict(os.environ, AI_ROOT=str(missing), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            for label, target in self._targets():
                with self.subTest(target=label):
                    out = _probe(target, env)
                    self.assertFalse(out["ok"], out)
                    self.assertEqual(out["code"], "ROOT_NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
