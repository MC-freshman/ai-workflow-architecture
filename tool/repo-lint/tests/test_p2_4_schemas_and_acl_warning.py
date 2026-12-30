# -*- coding: utf-8 -*-
"""P2-4 (#144/#145/#146/#148/#151) schema and non-blocking ACL warning tests."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
SCHEMAS = PKG_ROOT / "schemas"


class RepoLintP24Tests(unittest.TestCase):
    def test_all_8_new_schemas_are_valid_draft_2020_12_and_unique_ids(self):
        names = [
            "ai-run-interrupt-raised-v1.schema.json",
            "ai-run-interrupt-decision-v1.schema.json",
            "ai-run-children-scheduled-v1.schema.json",
            "ai-run-channel-snapshot-v1.schema.json",
            "ai-node-remote-receipt-v1.schema.json",
            "team-graph-v2.schema.json",
            "critique-v2.schema.json",
            "closure-v2.schema.json",
        ]
        seen_ids = set()
        for nm in names:
            p = SCHEMAS / nm
            self.assertTrue(p.is_file(), nm)
            doc = json.loads(p.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(doc)
            self.assertNotIn(doc["$id"], seen_ids, nm)
            seen_ids.add(doc["$id"])

    def test_team_graph_v2_merges_144_151_148_constraints(self):
        doc = json.loads((SCHEMAS / "team-graph-v2.schema.json").read_text(encoding="utf-8"))
        v = Draft202012Validator(doc)
        base = {
            "schema": "ai-team-graph/v2",
            "workflowId": "team-demo",
            "workflowVersion": "1.0.0",
            "entry": "INTAKE",
            "roles": [{"name": "product", "tools": ["repo-read", "fs-write"], "canWrite": True, "allowedCapabilities": ["nmap:version"]}],
            "channels": {"objective": {"type": "string", "reducer": "keep_first"}},
            "nodes": [
                {"id": "INTAKE", "kind": "prompt", "worker": "product", "reads": ["objective", "memoryRecall"], "writes": [], "writeRoots": ["work/out"], "sideEffect": "workspace-write", "forkPolicy": "deny"},
                {"id": "RUN_SCRIPT", "kind": "script", "worker": "product", "reads": ["objective"], "writes": [], "sideEffect": "external", "forkPolicy": "deny"},
            ],
            "edges": [{"from": "INTAKE", "to": "RUN_SCRIPT"}],
            "conditionalEdges": [],
            "limits": {"maxSupersteps": 10, "repeatLimit": 2},
            "interruptTargets": {},
        }
        self.assertEqual(list(v.iter_errors(base)), [])

        # #151: memoryRecall forbidden in channels, non-prompt reads, writes, conditionalEdges
        bad_ch = json.loads(json.dumps(base))
        bad_ch["channels"]["memoryRecall"] = {"type": "string", "reducer": "last_value"}
        self.assertTrue(list(v.iter_errors(bad_ch)))
        bad_sc_read = json.loads(json.dumps(base))
        bad_sc_read["nodes"][1]["reads"].append("memoryRecall")
        self.assertTrue(list(v.iter_errors(bad_sc_read)))

        # #148: non-prompt node cannot have non-empty writeRoots; script requires worker
        bad_wr = json.loads(json.dumps(base))
        bad_wr["nodes"][1]["writeRoots"] = ["work/x"]
        self.assertTrue(list(v.iter_errors(bad_wr)))
        bad_no_worker = json.loads(json.dumps(base))
        del bad_no_worker["nodes"][1]["worker"]
        self.assertTrue(list(v.iter_errors(bad_no_worker)))

        # #144: workspace-write cannot allow fork
        bad_fork = json.loads(json.dumps(base))
        bad_fork["nodes"][0]["forkPolicy"] = "allow"
        self.assertTrue(list(v.iter_errors(bad_fork)))

    def test_v1_team_role_acl_conflict_is_non_blocking_warning_on_game_team(self):
        # Run repo_lint selecting live snapshot and verify frontend conflict is warning, blockingFindings==[]
        with tempfile.TemporaryDirectory() as td:
            rep = Path(td) / "report.json"
            md = Path(td) / "report.md"
            env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            p = subprocess.run(
                [sys.executable, "-B", str(PKG_ROOT / "scripts/repo_lint.py"),
                 "--tool-root", str(REPO_ROOT / "tool"),
                 "--agent-root", str(REPO_ROOT / "agent"),
                 "--software-root", str(REPO_ROOT / "software"),
                 "--report", str(rep), "--markdown", str(md),
                 "--scope", "snapshot"],
                cwd=str(REPO_ROOT), capture_output=True, text=True, encoding="utf-8", env=env,
            )
            self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
            doc = json.loads(rep.read_text(encoding="utf-8"))
            self.assertEqual(doc["decision"]["status"], "static-pass")
            self.assertEqual(doc["decision"]["blockingFindings"], [])
            hits = [f for f in doc["findings"] if f.get("code") == "team-role-acl-conflict"]
            self.assertTrue(any("team-wfat-game-production/frontend" in f.get("message", "") for f in hits), hits)
            self.assertTrue(all(f.get("severity") == "warning" for f in hits), hits)


if __name__ == "__main__":
    unittest.main()
