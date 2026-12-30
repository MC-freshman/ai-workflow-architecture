# -*- coding: utf-8 -*-
"""Tests for wf-runner src/engine_src/ and built engine.py artifact surface."""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PKG_ROOT / "src"

EXPECTED_ENGINE_METHODS = (
    "__init__", "_select_rung", "store",
    "_software_paths", "_gateway_argv", "_gateway_message", "_gateway_refusal",
    "_software_resolution", "_software_gate", "_execute_software",
    "_software_task", "_software_ledger", "_software_layer",
    "response", "receipt", "receipt_path", "replay", "_resolver",
    "resource_root", "_entry_resolution", "_version_view", "_after_commit",
    "_handoff_in", "close_run_handoff", "_handoff_out", "_acquire_project_locks",
    "prepare", "verify", "tier_claim", "plan", "discard_uncommitted_run_dir",
    "dispatch", "check_submission", "dispatch_delegation", "history", "seal",
    "execute_claimed", "pid_alive", "dispatch_alive", "unobserved_processes",
    "reconcile_processes", "_execute_claimed", "block_uncertain",
)


class EngineSrcAndArtifactTests(unittest.TestCase):
    def test_src_engine_src_imports_and_build_order(self):
        sys.path.insert(0, str(SRC_DIR))
        sys.path.insert(0, str(PKG_ROOT))
        try:
            from engine_src import (  # noqa: F401
                helpers_plan, helpers_context,
                engine_software, engine_views, engine_prepare_verify,
                engine_dispatch, engine_execution, engine_class,
            )
            for name in EXPECTED_ENGINE_METHODS:
                self.assertTrue(callable(getattr(engine_class.Engine, name, None)), name)
            order = json.loads((SRC_DIR / "engine_src" / "build_order.json").read_text(encoding="utf-8"))
            self.assertEqual(order["modules"][0], "helpers_plan.py")
            self.assertEqual(order["modules"][-1], "engine_class.py")
            self.assertNotIn("mainModule", order)
        finally:
            if str(SRC_DIR) in sys.path:
                sys.path.remove(str(SRC_DIR))
            if str(PKG_ROOT) in sys.path:
                sys.path.remove(str(PKG_ROOT))

    def test_artifact_engine_exposes_all_methods_without_main_guard(self):
        sys.path.insert(0, str(PKG_ROOT))
        try:
            import engine
            for name in EXPECTED_ENGINE_METHODS:
                self.assertTrue(callable(getattr(engine.Engine, name, None)), name)
            raw = (PKG_ROOT / "engine.py").read_text(encoding="utf-8")
            self.assertTrue("# GENERATED from tool/wf-runner/src/ DO NOT EDIT" in raw)
            self.assertNotIn('if __name__ == "__main__":', raw)
            self.assertNotIn("if __name__ == '__main__':", raw)
        finally:
            if str(PKG_ROOT) in sys.path:
                sys.path.remove(str(PKG_ROOT))


if __name__ == "__main__":
    unittest.main()
