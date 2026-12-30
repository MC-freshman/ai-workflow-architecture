# -*- coding: utf-8 -*-
"""Unit tests for #143 Q3 P0-2a anti-stop guardrail in drivers.py (cmd_pipeline retained post cmd_team retirement)."""
from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PKG_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from kernel_src import drivers, platform_paths, runner_client  # noqa: E402


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=1) + "\n")


class _FakeArgs:
    def __init__(self, runs_root: Path, outputs_dir: Path = None, stages: int = 2):
        self.end = "doubao"
        self.client = None
        self.ident = "demo-wf"
        self.objective = "guardrail unit test"
        self.rigor = "balanced"
        self.project = "p-guard"
        self.state_root = str(runs_root.parent / "state")
        self.runs_root = str(runs_root)
        self.outputs_dir = str(outputs_dir) if outputs_dir else None
        self.stages = stages


class DriversGuardrailTests(unittest.TestCase):
    def test_cmd_team_retired(self):
        self.assertFalse(hasattr(drivers, "cmd_team"))

    def test_cmd_pipeline_end_stop_guardrail(self):
        with tempfile.TemporaryDirectory() as td:
            runs_root = Path(td) / "runs"
            runs_root.mkdir()
            calls = []

            def fake_call(op, rid, payload, expected_rev=None, end=None, runs_root=None):
                calls.append(op)
                if op == "prepare":
                    _write_json(runs_root / rid / "state.json", {"status": "waiting-children", "stateRevision": 2, "completed": [], "activeAttempt": None})
                    return {"ok": True}, {}
                raise AssertionError(f"Unexpected call {op}")

            buf = io.StringIO()
            with mock.patch.object(platform_paths, "is_under", return_value=True), \
                 mock.patch.object(platform_paths, "ps") as mock_ps, \
                 mock.patch.object(runner_client, "select", return_value={"workflow": "demo-wf", "version": "1.0.0"}), \
                 mock.patch.object(runner_client, "_call", side_effect=fake_call), \
                 redirect_stdout(buf):
                mock_ps.Reject = RuntimeError
                mock_ps.init.return_value = None
                mock_ps.record.return_value = {"rev": 1}
                rc = drivers.cmd_pipeline(_FakeArgs(runs_root))
            doc = json.loads(buf.getvalue())
            self.assertEqual(rc, 3)
            self.assertEqual(doc["code"], "UNSUPPORTED_RUN_STATUS")
            self.assertFalse(doc["stopCalled"])
            self.assertEqual(calls, ["prepare"])

        # Re-read terminal at end of pipeline -> clean exit, zero stop, no UNSUPPORTED_RUN_STATUS
        with tempfile.TemporaryDirectory() as td:
            runs_root = Path(td) / "runs"
            runs_root.mkdir()
            calls = []

            def fake_call_done(op, rid, payload, expected_rev=None, end=None, runs_root=None):
                calls.append(op)
                if op == "prepare":
                    _write_json(runs_root / rid / "state.json", {"status": "succeeded", "stateRevision": 2, "completed": [], "activeAttempt": None})
                    return {"ok": True}, {}
                raise AssertionError(f"Unexpected call {op}")

            buf = io.StringIO()
            with mock.patch.object(platform_paths, "is_under", return_value=True), \
                 mock.patch.object(platform_paths, "ps") as mock_ps, \
                 mock.patch.object(runner_client, "select", return_value={"workflow": "demo-wf", "version": "1.0.0"}), \
                 mock.patch.object(runner_client, "_call", side_effect=fake_call_done), \
                 redirect_stdout(buf):
                mock_ps.Reject = RuntimeError
                mock_ps.init.return_value = None
                mock_ps.record.return_value = {"rev": 1}
                rc = drivers.cmd_pipeline(_FakeArgs(runs_root))
            doc = json.loads(buf.getvalue())
            self.assertEqual(rc, 0)
            self.assertNotIn("code", doc)
            self.assertEqual(calls, ["prepare"])


if __name__ == "__main__":
    unittest.main()
