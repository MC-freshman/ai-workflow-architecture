# -*- coding: utf-8 -*-
"""Source and artifact tests for tool/environment-bridge (Map 103 PA.1)."""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import os
import subprocess
import unittest
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PKG_ROOT / "src"
REPO_ROOT = PKG_ROOT.parents[1]
ARTIFACT = PKG_ROOT / "bridge.py"


class TestBridgeSrcAndArtifact(unittest.TestCase):
    def test_src_imports_and_client_map_validation(self):
        src_str = str(SRC_ROOT)
        inserted = src_str not in sys.path
        if inserted:
            sys.path.insert(0, src_str)
        try:
            from bridge_src import cli, paths_client, subproc, summary, verbs

            for mod in (paths_client, subproc, summary, verbs, cli):
                self.assertIn(SRC_ROOT.resolve(), Path(mod.__file__).resolve().parents)

            # Repo root resolution works from src/
            paths_client.BASE = paths_client._repo_root()
            self.assertEqual(paths_client.BASE.resolve(), REPO_ROOT.resolve())
            self.assertIsNone(paths_client._validate_client_map_doc({
                "schema": "ai-client-map/v1",
                "platforms": ["doubao"],
                "clients": [{"client": "trae", "platform": "doubao", "dispatch": "delegated", "status": "active"}],
            }))
            self.assertIsNotNone(paths_client._validate_client_map_doc([]))
            self.assertEqual(summary._make_result("summary", True, {"ok": True})["schema"], "ai-bridge-result/v1")
            # Invalid platform / client rejected cleanly
            with self.assertRaises(paths_client.CliError) as ctx:
                paths_client._validate_invocation("trae", "trae")
            self.assertEqual(ctx.exception.code, "INVALID_REQUEST")
            with self.assertRaises(paths_client.CliError) as ctx2:
                paths_client._validate_invocation("doubao", "trae-cn")
            self.assertEqual(ctx2.exception.code, "INVALID_REQUEST")
            self.assertEqual(paths_client._validate_invocation("doubao", "trae"), "trae")
        finally:
            if inserted and src_str in sys.path:
                sys.path.remove(src_str)

    def test_artifact_cli_summary_and_unknown_verb(self):
        env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        p_sum = subprocess.run(
            [sys.executable, "-B", str(ARTIFACT), "summary"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self.assertEqual(p_sum.returncode, 0, p_sum.stderr)
        doc = json.loads(p_sum.stdout)
        self.assertEqual(doc["schema"], "ai-bridge-result/v1")
        self.assertTrue(doc["ok"])
        self.assertEqual(doc["command"], "summary")

        p_bad = subprocess.run(
            [sys.executable, "-B", str(ARTIFACT), "nonexistent-verb"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self.assertNotEqual(p_bad.returncode, 0)
        bad_doc = json.loads(p_bad.stdout)
        self.assertFalse(bad_doc["ok"])
        self.assertEqual(bad_doc["machine"]["error"]["code"], "VERSION_CONFLICT")

        p_menu = subprocess.run(
            [sys.executable, "-B", str(ARTIFACT), "menu"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        self.assertEqual(p_menu.returncode, 0, p_menu.stderr)
        self.assertTrue(json.loads(p_menu.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
