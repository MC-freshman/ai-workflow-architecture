# -*- coding: utf-8 -*-
"""P2-6 (#146): cmd_status explicit readonly branches for interrupted and waiting-children."""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
KERNEL_PATH = PKG_ROOT / "kernel.py"


def _load_kernel():
    spec = importlib.util.spec_from_file_location("wf_kernel_p2_6", str(KERNEL_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod._prepare_state()
    return mod


class ReadonlySuspendedP26Tests(unittest.TestCase):
    def test_interrupted_and_waiting_children_never_report_resumable(self):
        k = _load_kernel()
        with tempfile.TemporaryDirectory(prefix="p26-ro-") as td:
            runs_root = Path(td) / "runs"
            rdir = runs_root / "r-sus"
            rdir.mkdir(parents=True)
            (rdir / "run-lock.json").write_text(json.dumps({"resources": []}), encoding="utf-8")
            fake_state = {"rev": 1}
            fake_entry = {"payload": {"selection": {"workflow": "wf-x", "version": "1.0.0"}, "runId": "r-sus"}}
            for status, expect_token in (
                ("interrupted", "INTERRUPTED:"),
                ("waiting-children", "WAITING_CHILDREN:"),
            ):
                (rdir / "state.json").write_text(json.dumps({"status": status, "completed": [], "error": None}), encoding="utf-8")
                args = SimpleNamespace(project="p-test", end="doubao", runs_root=str(runs_root))
                buf = io.StringIO()
                with mock.patch.object(k, "_latest_record", return_value=(fake_state, fake_entry)):
                    with redirect_stdout(buf):
                        rc = k.cmd_status(args)
                self.assertEqual(rc, 0)
                doc = json.loads(buf.getvalue())
                self.assertIn(expect_token, doc["recovery"])
                self.assertNotIn("RESUMABLE", doc["recovery"])


if __name__ == "__main__":
    unittest.main()
