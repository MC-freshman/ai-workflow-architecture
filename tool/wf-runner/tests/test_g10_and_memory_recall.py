# -*- coding: utf-8 -*-
"""Tests for v2_runtime G10 dual breaker (ai-g10-ledger/v1) and positive/negative memoryRecall injection."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

RUNNER = Path(__file__).resolve().parents[1]
REPO = RUNNER.parents[1]
if str(RUNNER) not in sys.path:
    sys.path.insert(0, str(RUNNER))

import cli as runner_cli  # noqa: E402
import engine as eng_mod  # noqa: E402
import v2_runtime  # noqa: E402


def _make_recall_workflow(wf_root: Path, reads_list):
    wf_root.mkdir(parents=True, exist_ok=True)
    (wf_root / "schemas").mkdir(exist_ok=True)
    (wf_root / "prompts").mkdir(exist_ok=True)
    (wf_root / "schemas" / "in.json").write_text(json.dumps({"type": "object", "properties": {"objective": {"type": "string"}}}), encoding="utf-8")
    (wf_root / "schemas" / "out.json").write_text(json.dumps({"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}), encoding="utf-8")
    (wf_root / "prompts" / "s1.md").write_text("<!-- stage:s1 -->\nbase prompt\n<!-- /stage:s1 -->\n", encoding="utf-8")
    wf_def = {
        "schema": "ai-workflow-definition/v2",
        "id": "recall-wf",
        "version": "1.0.0",
        "mode": "pipeline",
        "maxParallel": 1,
        "roles": ["r1"],
        "stages": [{
            "id": "s1",
            "action": "prompt",
            "worker": "r1",
            "promptRef": "prompts/s1.md#stage:s1",
            "outputs": "schemas/out.json",
            "dependsOn": [],
            "gates": [],
            "onFail": "stop",
        }],
    }
    (wf_root / "workflow.yaml").write_text(json.dumps(wf_def), encoding="utf-8")
    man = {
        "schema": "ai-workflow/v2.1",
        "id": "recall-wf",
        "displayName": "Recall Test Workflow",
        "version": "1.0.0",
        "mode": "pipeline",
        "entry": "workflow.yaml",
        "inputSchema": "schemas/in.json",
        "outputSchema": "schemas/out.json",
        "permissions": {"filesystem": "project-scoped", "network": "deny", "process": "none"},
        "dependencies": {"skills": {}, "workflows": {}, "packs": {}},
        "interface": {"transport": "cli-json", "execution": "prompt-only"},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    (wf_root / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    lines = [
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(wf_root).as_posix()}"
        for p in sorted(wf_root.rglob("*"))
        if p.is_file() and p.name != "SHA256SUMS"
    ]
    (wf_root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


class G10AndMemoryRecallTests(unittest.TestCase):
    def test_g10_ledger_7_keys_and_dual_breakers(self):
        led = v2_runtime.init_g10_ledger()
        self.assertEqual(
            set(led.keys()),
            {"schema", "reviewRounds", "lastStatus", "fingerprints", "lastTrip", "grantedExtraSupersteps", "gateRefs"},
        )
        self.assertEqual(led["schema"], "ai-g10-ledger/v1")

        # 1) Normal step under both caps
        l1, t1 = v2_runtime.evaluate_g10_breakers(led, superstep=1, max_supersteps=5, repeat_limit=2, node_id="REVIEW", fingerprint="fp1")
        self.assertIsNone(t1)
        self.assertEqual(l1["lastStatus"], "ok")
        self.assertEqual(l1["reviewRounds"], 1)

        # 2) Repeat limit trip on identical (nodeId, fingerprint)
        l2, t2 = v2_runtime.evaluate_g10_breakers(l1, superstep=2, max_supersteps=5, repeat_limit=2, node_id="REVIEW", fingerprint="fp1")
        self.assertIsNotNone(t2)
        self.assertEqual(t2["reason"], "repeat-limit")
        self.assertEqual(l2["lastTrip"]["reason"], "repeat-limit")

        # 3) maxSupersteps trip & grantedExtraSupersteps extension
        l3, t3 = v2_runtime.evaluate_g10_breakers(led, superstep=5, max_supersteps=5, repeat_limit=2, node_id="REVIEW", fingerprint="fp2")
        self.assertIsNotNone(t3)
        self.assertEqual(t3["reason"], "max-supersteps")
        l3["grantedExtraSupersteps"] = 2
        l4, t4 = v2_runtime.evaluate_g10_breakers(l3, superstep=5, max_supersteps=5, repeat_limit=2, node_id="REVIEW", fingerprint="fp3")
        self.assertIsNone(t4)
        self.assertEqual(l4["lastStatus"], "ok")

        # 4) Hyphenated schema-invalid literal (#153 EV-05)
        l5, t5 = v2_runtime.evaluate_g10_breakers(led, superstep=1, max_supersteps=5, repeat_limit=2, node_id="REVIEW", schema_invalid=True)
        self.assertEqual(t5["reason"], "schema-invalid")
        self.assertEqual(l5["lastTrip"]["reason"], "schema-invalid")

    def test_memory_recall_positive_and_negative_prompt_injection(self):
        with tempfile.TemporaryDirectory(prefix="mr-inj-") as td:
            root = Path(td)
            tool_root = root / "tool"
            agent_root = root / "agent"
            plat_root = root / "codex"
            runs_root = plat_root / "runtime" / "runs"
            inp_root = root / "inputs"
            for d in (tool_root, agent_root, runs_root, inp_root):
                d.mkdir(parents=True)
            _make_recall_workflow(tool_root / "recall-wf", [])
            (tool_root / "registry.json").write_text(json.dumps({
                "schema": "ai-tool-registry/v2", "version": 1,
                "workflows": [{"id": "recall-wf", "path": "recall-wf", "state": "active", "enabled": True}],
                "skills": [], "packs": [],
            }), encoding="utf-8")
            (agent_root / "registry.json").write_text(json.dumps({"schema": "ai-agent-registry/v2", "version": 1, "agents": []}), encoding="utf-8")
            bf = plat_root / "bridge.json"
            bf.write_text(json.dumps({"platform": "codex", "shared": {"readOnly": True}}), encoding="utf-8")
            cf = plat_root / "capabilities.json"
            cf.write_text(json.dumps({"permissionAdapters": [{"filesystem": "project-scoped", "network": "deny", "process": "none"}], "checks": {"isolated": True}}), encoding="utf-8")
            eng = eng_mod.Engine(runner_cli.ResolvedConfig({
                "platform": "codex", "platformRoot": str(plat_root), "runsRoot": str(runs_root),
                "toolRoot": str(tool_root), "agentRoot": str(agent_root),
                "runner": str(REPO / "tool" / "wf-runner"), "contracts": str(REPO / "tool" / "runtime-contracts"),
                "scannerRelease": str(REPO / "tool" / "repo-lint"), "bridge": str(bf), "capabilities": str(cf),
                "inputRoots": [str(inp_root)], "projectWriteRoots": [],
            }))
            marker = "<!-- memory-recall/v1 -->\nRECALL-PAYLOAD-XYZ"

            # Negative: reads lacks 'memoryRecall' -> zero bytes injected
            eng.dispatch({
                "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "p-neg", "operation": "prepare",
                "runId": "r-neg", "idempotencyKey": "kp-neg",
                "payload": {"platform": "codex", "parentRunId": None, "target": {"mode": "workflow", "id": "recall-wf", "version": "1.0.0"}, "parameters": {"objective": "x"}, "inputSources": []},
            })
            n_neg = eng.dispatch({
                "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "n-neg", "operation": "next",
                "runId": "r-neg", "idempotencyKey": "kn-neg", "expectedStateRevision": 0, "payload": {},
            }, memory_recall_text=marker)
            self.assertTrue(n_neg["ok"])
            self.assertNotIn("RECALL-PAYLOAD-XYZ", n_neg["result"]["task"]["prompt"])

            # Positive: stage reads declares 'memoryRecall' -> injected in prompt, NEVER persisted in state.json
            eng.dispatch({
                "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "p-pos", "operation": "prepare",
                "runId": "r-pos", "idempotencyKey": "kp-pos",
                "payload": {"platform": "codex", "parentRunId": None, "target": {"mode": "workflow", "id": "recall-wf", "version": "1.0.0"}, "parameters": {"objective": "x"}, "inputSources": []},
            })
            orig_plan = eng.plan

            def patched_plan(store, lock):
                pl = orig_plan(store, lock)
                pl["stages"][0]["reads"] = ["memoryRecall"]
                return pl

            with mock.patch.object(eng, "plan", side_effect=patched_plan):
                n_pos = eng.dispatch({
                    "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "n-pos", "operation": "next",
                    "runId": "r-pos", "idempotencyKey": "kn-pos", "expectedStateRevision": 0, "payload": {},
                }, memory_recall_text=marker)
            self.assertTrue(n_pos["ok"], n_pos)
            self.assertIn("RECALL-PAYLOAD-XYZ", n_pos["result"]["task"]["prompt"])
            st_raw = (eng.store("r-pos").root / "state.json").read_text(encoding="utf-8")
            self.assertNotIn("RECALL-PAYLOAD-XYZ", st_raw)


if __name__ == "__main__":
    unittest.main()
