# -*- coding: utf-8 -*-
"""S-07 tests for environment-bridge run-trace / run-metrics verbs and timeout tree-kill."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = PKG_ROOT / "src"
REPO_ROOT = PKG_ROOT.parents[1]
ARTIFACT = PKG_ROOT / "bridge.py"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from bridge_src import paths_client, subproc  # noqa: E402


def _run_bridge(argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(
        [sys.executable, "-B", str(ARTIFACT)] + argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    doc = json.loads(p.stdout) if p.stdout.strip() else {}
    return p.returncode, doc, p.stderr


class TestS07AuditVerbs(unittest.TestCase):
    def test_summary_still_rejects_end_client(self):
        rc, doc, _ = _run_bridge(["summary", "--end", "codex", "--client", "codex"])
        self.assertNotEqual(rc, 0)
        self.assertFalse(doc["ok"])
        self.assertEqual(doc["machine"]["error"]["code"], "VERSION_CONFLICT")

    def test_run_trace_and_metrics_require_end_client_and_match_binding(self):
        for verb in ("run-trace", "run-metrics"):
            extra = ["--run-id", "r1"] if verb == "run-trace" else []
            rc, doc, _ = _run_bridge([verb] + extra)
            self.assertNotEqual(rc, 0)
            self.assertEqual(doc["machine"]["error"]["code"], "VERSION_CONFLICT")

            rc2, doc2, _ = _run_bridge([verb, "--end", "codex", "--client", "trae"] + extra)
            self.assertNotEqual(rc2, 0)
            self.assertEqual(doc2["machine"]["error"]["code"], "INVALID_REQUEST")

    def test_run_trace_and_metrics_round_trip_absent_runs_root(self):
        absent = REPO_ROOT / "codex" / "runtime" / "tmp" / "s07-absent-runs"
        self.assertFalse(absent.exists())
        rc_t, doc_t, _ = _run_bridge([
            "run-trace", "--end", "codex", "--client", "codex",
            "--run-id", "r-none", "--projection", "narrow", "--runs-root", str(absent),
        ])
        self.assertNotEqual(rc_t, 0)
        self.assertEqual(doc_t["schema"], "ai-bridge-result/v1")
        self.assertEqual(doc_t["command"], "run-trace")
        self.assertFalse(doc_t["ok"])

        rc_m, doc_m, _ = _run_bridge([
            "run-metrics", "--end", "codex", "--client", "codex",
            "--projection", "narrow", "--runs-root", str(absent),
        ])
        self.assertNotEqual(rc_m, 0)
        self.assertEqual(doc_m["schema"], "ai-bridge-result/v1")
        self.assertEqual(doc_m["command"], "run-metrics")
        self.assertFalse(doc_m["ok"])
        self.assertFalse(absent.exists())

    def test_subproc_timeout_kills_process_tree(self):
        with mock.patch.object(subproc, "_kill_proc_tree") as m_kill:
            with self.assertRaises(paths_client.CliError) as ctx:
                subproc._run_python(Path("-c"), ["import time; time.sleep(10)"], timeout=0.2)
            self.assertEqual(ctx.exception.code, "EXECUTION_TIMEOUT")
            self.assertTrue(m_kill.called)


if __name__ == "__main__":
    unittest.main()
