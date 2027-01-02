# -*- coding: utf-8 -*-
"""Portability P1.2: wf-runner Engine platform must not hardcode codex/workbuddy defaults."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

import cli as runner_cli  # noqa: E402
import engine as eng_mod  # noqa: E402


class _Config(runner_cli.ResolvedConfig):
    _paths_resolved = True


class EngineLocalPlatformTests(unittest.TestCase):
    def _build_engine(self, root: Path, include_platform: bool):
        plat_root = root / "local"
        runs_root = plat_root / "runtime" / "runs"
        runs_root.mkdir(parents=True, exist_ok=True)
        cfg = _Config({
            "platformRoot": str(plat_root),
            "runsRoot": str(runs_root),
            "contracts": str(REPO_ROOT / "tool" / "runtime-contracts"),
            "scannerRelease": str(REPO_ROOT / "tool" / "repo-lint"),
            "runner": str(REPO_ROOT / "tool" / "wf-runner"),
        })
        if include_platform:
            cfg["platform"] = "local"
        return eng_mod.Engine(cfg)

    def test_engine_local_only_workspace_platform(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            self.assertFalse((root / "codex").exists())
            self.assertFalse((root / "workbuddy").exists())
            engine = self._build_engine(root, True)
            self.assertEqual(engine.platform, "local")
            engine2 = self._build_engine(root, False)
            # no hardcoded 'codex' fallback: derive from platformRoot when absent
            self.assertEqual(engine2.platform, "local")


if __name__ == "__main__":
    unittest.main()
