# -*- coding: utf-8 -*-
"""S-06 unit tests: _team_claims guard, audit_ops run-trace/run-metrics, transient --memory-recall-file cleanup."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
SRC_DIR = PKG_ROOT / "src"
KERNEL = PKG_ROOT / "kernel.py"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from kernel_src import audit_ops, memory_fts, platform_paths, runner_client  # noqa: E402


def _run_kernel(argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run(
        [sys.executable, "-B", str(KERNEL)] + argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    lines = [ln for ln in (proc.stdout or "").splitlines() if ln.strip().startswith("{")]
    doc = json.loads(lines[-1]) if lines else {}
    return proc.returncode, doc, proc.stderr


class _DummyStore:
    def __init__(self, bodies):
        self._bodies = bodies

    def read(self, rel):
        return self._bodies[rel]


class S06AuditAndRecallTests(unittest.TestCase):
    def test_team_claims_filters_non_team_and_validates_parent(self):
        state = {
            "runId": "parent-1",
            "completed": [
                {"stageId": "S1", "outputs": [{"path": "evidence/S1/1/output.json"}]},
            ],
        }
        good_body = {
            "schema": "ai-team-handoff/v1",
            "parentRunId": "parent-1",
            "parentStageId": "S1",
            "worker": "research",
            "peerId": "research-analyst",
            "childRunId": "child-1",
            "childRunLockSha256": "a" * 64,
            "status": "completed",
            "inline": False,
        }
        store = _DummyStore({"evidence/S1/1/output.json": good_body})
        self.assertEqual(runner_client._team_claims(store, state, "workflow:se-pipeline"), [])
        claims = runner_client._team_claims(store, state, "workflow:team-sw-dev")
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["childRunId"], "child-1")

        bad_body = dict(good_body, parentRunId="other-parent")
        bad_store = _DummyStore({"evidence/S1/1/output.json": bad_body})
        platform_paths._prepare_state()
        with self.assertRaises(platform_paths.ps.Reject) as ctx:
            runner_client._team_claims(bad_store, state, "workflow:team-sw-dev")
        self.assertEqual(ctx.exception.code, "HASH_MISMATCH")

    def test_recall_for_objective_never_raises_and_passes_allow_rebuild_false(self):
        self.assertEqual(audit_ops.recall_for_objective("", "codex"), "")
        with mock.patch.object(memory_fts, "recall_memory_block", return_value=("<!-- memory-recall/v1 -->", {"hits": 1})) as m:
            got = audit_ops.recall_for_objective("fix lock", "codex")
            self.assertEqual(got, "<!-- memory-recall/v1 -->")
            m.assert_called_once_with("fix lock", end="codex", allow_rebuild=False)
        with mock.patch.object(memory_fts, "recall_memory_block", side_effect=RuntimeError("boom")):
            self.assertEqual(audit_ops.recall_for_objective("fix lock", "codex"), "")

    def test_call_writes_and_deletes_transient_memory_recall_file(self):
        seen = {}
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td)

            def fake_run(cmd, **kwargs):
                seen["cmd"] = list(cmd)
                idx = cmd.index("--memory-recall-file")
                rf = Path(cmd[idx + 1])
                seen["file"] = rf
                seen["content_during"] = rf.read_text(encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true}\n', stderr="")

            with mock.patch.object(platform_paths, "_request_dir", return_value=run_dir), \
                 mock.patch.object(runner_client, "_runner_config", return_value=platform_paths.ENDS["codex"]["config"]), \
                 mock.patch.object(platform_paths, "_cleanup_tmp_config"), \
                 mock.patch("subprocess.run", side_effect=fake_run):
                ans, rc = runner_client._call("next", "r-s06", {}, end="codex", memory_recall_text="<!-- memory-recall/v1 -->")
            self.assertEqual(rc, 0)
            self.assertTrue(ans["ok"])
            self.assertEqual(seen["content_during"], "<!-- memory-recall/v1 -->")
            self.assertFalse(seen["file"].exists(), "transient recall file must be deleted in finally")

            # Also verify cleanup when subprocess raises
            with mock.patch.object(platform_paths, "_request_dir", return_value=run_dir), \
                 mock.patch.object(runner_client, "_runner_config", return_value=platform_paths.ENDS["codex"]["config"]), \
                 mock.patch.object(platform_paths, "_cleanup_tmp_config"), \
                 mock.patch("subprocess.run", side_effect=RuntimeError("exec fail")):
                with self.assertRaises(RuntimeError):
                    runner_client._call("next", "r-s06-err", {}, end="codex", memory_recall_text="temp-data")
            self.assertEqual(list(run_dir.glob("recall-*.txt")), [], "transient recall file must be deleted even on error")

    def test_kernel_artifact_run_trace_and_run_metrics_on_absent_runs_root(self):
        base = REPO_ROOT / "codex" / "runtime" / "tmp" / "s06-audit-test-absent"
        self.assertFalse(base.exists())
        rc_t, doc_t, _ = _run_kernel(["run-trace", "--end", "codex", "--runs-root", str(base), "--run-id", "no-such-run", "--projection", "narrow"])
        self.assertEqual(doc_t.get("schemaVersion"), "ai-run-trace-view/v1", doc_t)
        self.assertTrue(doc_t.get("ok"), doc_t)
        self.assertEqual(rc_t, 0, doc_t)
        self.assertEqual(doc_t.get("storeStatus"), "absent", doc_t)
        self.assertEqual(doc_t.get("ownerEnd"), "codex", doc_t)
        self.assertEqual(doc_t.get("projection"), "narrow", doc_t)
        rc_m, doc_m, _ = _run_kernel(["run-metrics", "--end", "codex", "--runs-root", str(base), "--projection", "narrow"])
        self.assertEqual(doc_m.get("schemaVersion"), "ai-run-metrics-view/v1", doc_m)
        self.assertTrue(doc_m.get("ok"), doc_m)
        self.assertEqual(rc_m, 0, doc_m)
        self.assertEqual(doc_m.get("storeStatus"), "absent", doc_m)
        self.assertEqual(doc_m.get("ownerEnd"), "codex", doc_m)
        self.assertEqual(doc_m.get("projection"), "narrow", doc_m)
        self.assertFalse(base.exists(), "read-only audit commands must not create absent runs-root")

        # Unknown end rejected
        rc_u, doc_u, _ = _run_kernel(["run-metrics", "--end", "bogus", "--projection", "narrow"])
        self.assertNotEqual(rc_u, 0)
        self.assertFalse(doc_u.get("ok"))
        self.assertEqual(doc_u.get("error", {}).get("code"), "INVALID_REQUEST")


if __name__ == "__main__":
    unittest.main()
