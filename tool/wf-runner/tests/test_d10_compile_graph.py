# -*- coding: utf-8 -*-
"""Regression test for D10 Option A (#156/#155): compile_graph forbids zero executable stages."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

REPO = Path(__file__).resolve().parents[3]
CLI = REPO / "tool" / "wf-runner" / "compile_graph_cli.py"
SCHEMA = REPO / "tool" / "repo-lint" / "schemas" / "team-graph-v2.schema.json"


class D10OptionATests(unittest.TestCase):
    def test_empty_executable_stages_rejected_without_acl_prefix(self):
        graph = {
            "schema": "ai-team-graph/v2",
            "workflowId": "d10-empty",
            "workflowVersion": "1.0.0",
            "entry": "START",
            "roles": [{"name": "product", "tools": ["repo-read"]}],
            "channels": {"objective": {"type": "string", "reducer": "last_value", "initial": ""}},
            "nodes": [
                {"id": "START", "kind": "router", "reads": ["objective"], "writes": [], "sideEffect": "none", "forkPolicy": "allow"}
            ],
            "edges": [{"from": "START", "to": "$end", "edgeKind": "forward"}],
            "conditionalEdges": [],
            "limits": {"maxSupersteps": 4, "repeatLimit": 2},
            "interruptTargets": {},
        }
        with tempfile.TemporaryDirectory() as td:
            inp = Path(td) / "g.json"
            out = Path(td) / "compiled.json"
            inp.write_text(json.dumps(graph), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", str(CLI), "--input", str(inp), "--output", str(out), "--schema", str(SCHEMA)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
                encoding="utf-8",
                env=dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1"),
            )
            self.assertNotEqual(proc.returncode, 0)
            doc = json.loads(proc.stdout)
            self.assertFalse(doc["ok"])
            self.assertEqual(doc["error"]["code"], "INVALID_REQUEST")
            self.assertFalse(doc["error"]["message"].startswith("ACL_DENY["))
            self.assertNotIn("x-errorReason", doc["error"])
            self.assertFalse(out.exists())
            self.assertFalse(out.with_name(out.name + ".tmp").exists())


if __name__ == "__main__":
    unittest.main()
