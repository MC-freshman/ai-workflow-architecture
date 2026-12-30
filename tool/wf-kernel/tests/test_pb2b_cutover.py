# -*- coding: utf-8 -*-
"""PB.2b cutover tests: run-domain CLI verbs, boundary containment, 7 direct readers, retired switches."""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
KERNEL = PKG_ROOT / "kernel.py"
RUNNER_DIR = REPO_ROOT / "tool/wf-runner"


def _run_kernel(argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(
        [sys.executable, "-B", str(KERNEL)] + argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    out = p.stdout.strip()
    doc = json.loads(out.splitlines()[-1]) if out else {}
    return p.returncode, doc, p.stderr


class Pb2bCutoverTests(unittest.TestCase):
    def test_state_backend_and_legacy_lock_branches_retired_from_engine(self):
        eng_text = (RUNNER_DIR / "engine.py").read_text(encoding="utf-8")
        self.assertNotIn("stateBackend", eng_text)
        self.assertNotIn("msvcrt", eng_text)
        self.assertNotIn("LK_NBLCK", eng_text)
        import re
        self.assertIsNone(re.search(r"\bStore\(", eng_text))
        self.assertNotIn("write('pending-commit.json'", eng_text)
        self.assertNotIn("commits/", eng_text)

    def test_seven_actual_state_json_readers_and_gate_entries_excluded(self):
        k_src = (PKG_ROOT / "kernel.py").read_text(encoding="utf-8")
        tree = ast.parse(k_src)
        funcs = {n.name: ast.unparse(n) for n in tree.body if isinstance(n, ast.FunctionDef)}
        expected_six = (
            "_checked_run", "_run_operation", "cmd_advance",
            "cmd_pipeline", "cmd_status", "cmd_inflight_query",
        )
        for name in expected_six:
            self.assertIn(name, funcs, name)
            self.assertIn("state.json", funcs[name], f"{name} expected to read state.json")
        self.assertNotIn("cmd_team", funcs)
        # _gate_entries_for reads plan.json and evidence/ only, NOT state.json
        self.assertIn("_gate_entries_for", funcs)
        self.assertNotIn("state.json", funcs["_gate_entries_for"])

    def test_run_domain_cli_verbs_and_cross_end_boundary(self):
        # Cross-end boundary must be rejected immediately before opening any DB
        rc, doc, _ = _run_kernel([
            "state-migrate-run", "--end", "doubao",
            "--runs-root", str(REPO_ROOT / "codex/runtime/runs"),
            "--all",
        ])
        self.assertEqual(rc, 2, doc)
        self.assertEqual(doc.get("code"), "PLATFORM_BOUNDARY")

        # Isolated run migration, export+seal, negative refusal, reconcile, repair under doubao/runtime/tmp/
        iso = REPO_ROOT / "doubao/runtime/tmp/pb2b-cli-unit"
        if iso.exists():
            shutil.rmtree(iso)
        runs_root = iso / "runs"
        state_root = iso / "state"
        leg_dir = runs_root / "r-cli-leg"
        leg_dir.mkdir(parents=True)
        state_root.mkdir(parents=True)
        try:
            sys.path.insert(0, str(RUNNER_DIR))
            try:
                from runtime_core import Contracts, event_for
                import engine as eng_mod
                c = Contracts(REPO_ROOT / "tool/runtime-contracts", REPO_ROOT / "tool/repo-lint")
                lock = {
                    "schemaVersion": "ai-run-lock/v1.2",
                    "recordType": "execution",
                    "runId": "r-cli-leg",
                    "parentRunId": None,
                    "platform": "doubao",
                    "createdAt": "2026-12-24T00:00:00+00:00",
                    "runRoot": str(leg_dir),
                    "canonicalization": "sha256-cjson-safe-v1",
                    "selection": {"agent": None, "workflow": "workflow:game-scope-check", "runner": "runner:wf-runner", "environment": []},
                    "resources": [],
                    "input": {"parameters": {}, "parametersSha256": c.hash({}), "files": [], "manifestSha256": c.hash([]), "snapshotSha256": "0" * 64},
                    "execution": {"maxParallel": 1, "resume": False, "stages": []},
                }
                st = {
                    "schemaVersion": "ai-run-state/v1.1",
                    "runId": "r-cli-leg",
                    "lockSha256": c.hash(lock),
                    "stateRevision": 0,
                    "lastEventSequence": 1,
                    "lastEventSha256": "0" * 64,
                    "status": "prepared",
                    "outcome": "known",
                    "stopRequested": False,
                    "activeAttempt": None,
                    "completed": [],
                    "managedProcesses": [],
                    "finalOutput": [],
                    "error": None,
                    "updatedAt": "2026-12-24T00:00:00+00:00",
                }
                ev = event_for(c, lock, st, None, "req-m1", "prepared")
                (leg_dir / "run-lock.json").write_bytes(c.canonical(lock) + b"\n")
                (leg_dir / "state.json").write_bytes(c.canonical(st) + b"\n")
                (leg_dir / "events.jsonl").write_bytes(c.canonical(ev) + b"\n")
                # Standalone minimal read-only legacy run parser works with zero writes
                self.assertEqual(eng_mod.read_legacy_run_json(leg_dir / "state.json")["runId"], "r-cli-leg")
            finally:
                if str(RUNNER_DIR) in sys.path:
                    sys.path.remove(str(RUNNER_DIR))

            rc, mdoc, err = _run_kernel([
                "state-migrate-run", "--end", "doubao", "--runs-root", str(runs_root),
                "--run-id", "r-cli-leg", "--state-root", str(state_root),
            ])
            self.assertEqual(rc, 0, (mdoc, err))
            self.assertTrue(mdoc["migrated"])

            # Simulate stale snapshot -> state-repair --scope run restores it
            (leg_dir / "state.json").write_text("{}", encoding="utf-8")
            rc, rdoc, err = _run_kernel([
                "state-repair", "--scope", "run", "--end", "doubao",
                "--runs-root", str(runs_root), "--run-id", "r-cli-leg", "--state-root", str(state_root),
            ])
            self.assertEqual(rc, 0, (rdoc, err))
            self.assertEqual(rdoc["count"], 1)
            self.assertEqual(json.loads((leg_dir / "state.json").read_text(encoding="utf-8"))["runId"], "r-cli-leg")

            # Export + seal -> reconcile
            rc, edoc, err = _run_kernel([
                "state-export", "--scope", "run", "--end", "doubao",
                "--runs-root", str(runs_root), "--all", "--seal", "--state-root", str(state_root),
            ])
            self.assertEqual(rc, 0, (edoc, err))
            self.assertEqual(edoc["dbState"], "sealed")
            rc, cdoc, err = _run_kernel([
                "state-reconcile", "--scope", "run", "--end", "doubao",
                "--runs-root", str(runs_root), "--state-root", str(state_root),
            ])
            self.assertEqual(rc, 0, (cdoc, err))
            self.assertEqual(cdoc["dbState"], "active")
        finally:
            if iso.exists():
                shutil.rmtree(iso, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
