# -*- coding: utf-8 -*-
"""End-to-end P2-5 Engine.dispatch tests: resume 1->7, suspended next/stop, executor-receipt (#145 §一.3 ①-④), host-claim replay gate."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
sys.path.insert(0, str(PKG_ROOT))

import cli as runner_cli
import engine as eng_mod
import envelope_checks as ec
from runtime_core import Contracts, Rejected, event_for


def _make_mini_workflow(wf_root: Path):
    wf_root.mkdir(parents=True, exist_ok=True)
    (wf_root / "schemas").mkdir(exist_ok=True)
    (wf_root / "prompts").mkdir(exist_ok=True)
    in_s = {"type": "object", "properties": {"objective": {"type": "string"}}, "required": ["objective"]}
    out_s = {"type": "object", "properties": {"status": {"type": "string"}}, "required": ["status"]}
    (wf_root / "schemas" / "input.json").write_text(json.dumps(in_s), encoding="utf-8")
    (wf_root / "schemas" / "output.json").write_text(json.dumps(out_s), encoding="utf-8")
    (wf_root / "prompts" / "s1.md").write_text("<!-- stage:s1 -->\ndo s1\n<!-- /stage:s1 -->\n<!-- stage:s1-repair -->\nfix s1\n<!-- /stage:s1-repair -->\n", encoding="utf-8")
    (wf_root / "prompts" / "s2.md").write_text("<!-- stage:s2 -->\ndo s2\n<!-- /stage:s2 -->\n", encoding="utf-8")
    wf_def = {
        "schema": "ai-workflow-definition/v2",
        "id": "mini-p25",
        "version": "1.0.0",
        "mode": "pipeline",
        "maxParallel": 1,
        "roles": ["r1"],
        "stages": [
            {"id": "s1", "action": "prompt", "worker": "r1", "promptRef": "prompts/s1.md#stage:s1", "repairPromptRef": "prompts/s1.md#stage:s1-repair", "outputs": "schemas/output.json", "dependsOn": [], "gates": [], "onFail": "repair", "maxIterations": 2},
            {"id": "s2", "action": "prompt", "worker": "r1", "promptRef": "prompts/s2.md#stage:s2", "outputs": "schemas/output.json", "dependsOn": ["s1"], "gates": [], "onFail": "stop"},
        ],
    }
    (wf_root / "workflow.yaml").write_text(json.dumps(wf_def), encoding="utf-8")
    man = {
        "schema": "ai-workflow/v2.1",
        "id": "mini-p25",
        "displayName": "Mini P2-5 Test Workflow",
        "version": "1.0.0",
        "mode": "pipeline",
        "entry": "workflow.yaml",
        "inputSchema": "schemas/input.json",
        "outputSchema": "schemas/output.json",
        "permissions": {"filesystem": "project-scoped", "network": "deny", "process": "none"},
        "dependencies": {"skills": {}, "workflows": {}, "packs": {}},
        "interface": {"transport": "cli-json", "execution": "prompt-only"},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    (wf_root / "manifest.json").write_text(json.dumps(man), encoding="utf-8")
    lines = []
    for p in sorted(wf_root.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS":
            rel = p.relative_to(wf_root).as_posix()
            lines.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {rel}")
    (wf_root / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")


class P25EngineDispatchTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(prefix="p25-eng-")
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.tool_root = self.root / "tool"
        self.agent_root = self.root / "agent"
        self.plat_root = self.root / "codex"
        self.runs_root = self.plat_root / "runtime" / "runs"
        self.input_root = self.root / "inputs"
        for d in (self.tool_root, self.agent_root, self.runs_root, self.input_root):
            d.mkdir(parents=True)
        _make_mini_workflow(self.tool_root / "mini-p25")
        (self.tool_root / "registry.json").write_text(json.dumps({
            "schema": "ai-tool-registry/v2",
            "version": 1,
            "workflows": [{"id": "mini-p25", "path": "mini-p25", "state": "active", "enabled": True}],
            "skills": [], "packs": [],
        }), encoding="utf-8")
        (self.agent_root / "registry.json").write_text(json.dumps({"schema": "ai-agent-registry/v2", "version": 1, "agents": []}), encoding="utf-8")
        # Copy/reference live sealed packages for runner/contracts/repo-lint
        self.bridge_file = self.plat_root / "bridge.json"
        self.bridge_file.write_text(json.dumps({"platform": "codex", "shared": {"readOnly": True}}), encoding="utf-8")
        self.cap_file = self.plat_root / "capabilities.json"
        self.cap_file.write_text(json.dumps({
            "permissionAdapters": [{"filesystem": "project-scoped", "network": "deny", "process": "none"}],
            "checks": {"isolated": True},
        }), encoding="utf-8")
        cfg = {
            "platform": "codex",
            "platformRoot": str(self.plat_root),
            "runsRoot": str(self.runs_root),
            "toolRoot": str(self.tool_root),
            "agentRoot": str(self.agent_root),
            "runner": str(REPO_ROOT / "tool" / "wf-runner"),
            "contracts": str(REPO_ROOT / "tool" / "runtime-contracts"),
            "scannerRelease": str(REPO_ROOT / "tool" / "repo-lint"),
            "bridge": str(self.bridge_file),
            "capabilities": str(self.cap_file),
            "inputRoots": [str(self.input_root)],
            "projectWriteRoots": [],
        }
        # Mark paths resolved so Engine accepts temp platformRoot
        rc = runner_cli.ResolvedConfig(cfg)
        self.engine = eng_mod.Engine(rc)
        self.c = self.engine.c

    def _prepare_v14(self, run_id: str):
        req = {
            "schemaVersion": "ai-run-protocol/v1.4",
            "kind": "request",
            "requestId": "prep-" + run_id,
            "operation": "prepare",
            "runId": run_id,
            "idempotencyKey": "k-prep-" + run_id,
            "payload": {
                "platform": "codex",
                "parentRunId": None,
                "target": {"mode": "workflow", "id": "mini-p25", "version": "1.0.0"},
                "parameters": {"objective": "test v1.4 prepare and resume flow"},
                "inputSources": [],
            },
        }
        resp = self.engine.dispatch(req)
        self.assertTrue(resp["ok"], resp)
        return resp

    def test_v14_prepare_resume_1_to_7_next_stop_and_replay(self):
        resp = self._prepare_v14("r-res-1")
        st = resp["result"]["state"]
        self.assertEqual(st["schemaVersion"], "ai-run-state/v1.3")
        store = self.engine.store("r-res-1")
        lock = store.read("run-lock.json")
        self.assertEqual(lock["schemaVersion"], "ai-run-lock/v1.5")
        self.assertEqual(lock["execution"]["graphHashKind"], "ai-expanded-graph/v1")
        self.assertIn("resourceIsolation", lock["execution"])
        self.assertNotIn("x-resourceIsolation", lock["execution"])
        # Prepared event must be v1.3
        evs = store.read_events()
        self.assertEqual(evs[0]["schemaVersion"], "ai-run-event/v1.3")

        # Put run into interrupted state with 1 raised interrupt row + CAS envelope
        before = copy.deepcopy(st)
        after_int = copy.deepcopy(st)
        after_int["status"] = "interrupted"
        int_env = {"schema": "ai-run-interrupt-raised/v1", "runId": "r-res-1", "interruptId": "int-g1", "nodeId": "INT_G1", "superstep": 0}
        int_ref = ec.write_cas_json(store.root, "interrupts", self.c.canonical(int_env))
        ev_int = event_for(self.c, lock, after_int, before, "tx-int", "interrupt-raised", [int_ref])

        def _ins_int(conn, _s, _e):
            conn.execute(
                "INSERT INTO interrupts(run_id, interrupt_id, node_id, superstep, status, raised_event_seq, raised_at) "
                "VALUES (?, 'int-g1', 'INT_G1', 0, 'raised', ?, ?)",
                ("r-res-1", ev_int["sequence"], ev_int["at"]),
            )
        store.commit(before, after_int, [ev_int], extra_writes=_ins_int)

        # next while interrupted -> task=None, reason=waiting, zero new events
        n_resp = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "n-1", "operation": "next",
            "runId": "r-res-1", "idempotencyKey": "k-n1", "expectedStateRevision": 1, "payload": {},
        })
        self.assertTrue(n_resp["ok"], n_resp)
        self.assertIsNone(n_resp["result"]["task"])
        self.assertEqual(n_resp["result"]["reason"], "waiting")
        self.assertEqual(len(store.read_events()), 2)

        # Unknown interruptId -> INVALID_REQUEST (retryable=False)
        bad_id = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "res-bad", "operation": "resume",
            "runId": "r-res-1", "idempotencyKey": "k-res-bad", "expectedStateRevision": 1,
            "payload": {"interruptId": "nope", "decision": {"action": "continue"}, "actor": "h1"},
        })
        self.assertFalse(bad_id["ok"])
        self.assertEqual(bad_id["error"]["code"], "INVALID_REQUEST")
        self.assertFalse(bad_id["error"]["retryable"])

        # Valid resume -> running, immutable decision file, interrupts row resumed
        res_req = {
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "res-ok", "operation": "resume",
            "runId": "r-res-1", "idempotencyKey": "k-res-ok", "expectedStateRevision": 1,
            "payload": {"interruptId": "int-g1", "decision": {"action": "continue", "notes": "approved"}, "actor": "h1"},
        }
        r_ok = self.engine.dispatch(res_req)
        self.assertTrue(r_ok["ok"], r_ok)
        self.assertEqual(r_ok["result"]["state"]["status"], "running")
        self.assertNotIn("reason", r_ok["result"])
        self.assertNotIn("task", r_ok["result"])
        row = store.list_interrupts()[0]
        self.assertEqual(row["status"], "resumed")
        self.assertTrue((store.root / row["decision_path"]).is_file())

        # Identical key replay returns same response without advancing revision
        r_rep = self.engine.dispatch(dict(res_req, requestId="res-ok-dup"))
        self.assertEqual(r_rep["result"]["state"]["stateRevision"], r_ok["result"]["state"]["stateRevision"])

        # New key targeting already-resumed run -> REVISION_CONFLICT retryable=False
        r_again = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "res-2", "operation": "resume",
            "runId": "r-res-1", "idempotencyKey": "k-res-2", "expectedStateRevision": r_ok["result"]["state"]["stateRevision"],
            "payload": {"interruptId": "int-g1", "decision": {"action": "continue"}, "actor": "h1"},
        })
        self.assertFalse(r_again["ok"])
        self.assertEqual(r_again["error"]["code"], "REVISION_CONFLICT")
        self.assertFalse(r_again["error"]["retryable"])

        # stop while interrupted cancels raised row & tombstones host-claim lease
        self._prepare_v14("r-stop-1")
        st2 = self.engine.store("r-stop-1")
        b2 = st2.observe()
        lk2 = st2.read("run-lock.json")
        a2 = copy.deepcopy(b2)
        a2["status"] = "interrupted"
        ie2 = {"schema": "ai-run-interrupt-raised/v1", "runId": "r-stop-1", "interruptId": "int-s", "nodeId": "INT_G1", "superstep": 0}
        ir2 = ec.write_cas_json(st2.root, "interrupts", self.c.canonical(ie2))
        ei2 = event_for(self.c, lk2, a2, b2, "tx-is", "interrupt-raised", [ir2])
        st2.commit(b2, a2, [ei2], extra_writes=lambda conn, _s, _e: conn.execute(
            "INSERT INTO interrupts(run_id, interrupt_id, node_id, superstep, status, raised_event_seq, raised_at) VALUES ('r-stop-1','int-s','INT_G1',0,'raised',?,?)",
            (ei2["sequence"], ei2["at"]),
        ))
        st2.claim_host_lease(client="codex", session_id="s1", token_override="tok-s")
        s_resp = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "stp-1", "operation": "stop",
            "runId": "r-stop-1", "idempotencyKey": "k-stp-1", "expectedStateRevision": 1, "payload": {"reason": "cancel"},
        })
        self.assertTrue(s_resp["ok"], s_resp)
        self.assertEqual(s_resp["result"]["state"]["status"], "stopped")
        self.assertEqual(st2.list_interrupts()[0]["status"], "cancelled")
        self.assertEqual(st2.get_host_claim_lease()["epoch"], 2)

    def test_executor_receipt_ruling_1_single_event_priority_and_rejected_zero_receipt(self):
        prep = self._prepare_v14("r-er-1")
        store = self.engine.store("r-er-1")
        n1 = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "n-s1", "operation": "next",
            "runId": "r-er-1", "idempotencyKey": "kn-s1", "expectedStateRevision": prep["result"]["state"]["stateRevision"], "payload": {},
        })
        t1 = n1["result"]["task"]
        # Rejected submit (bad output) writes ZERO executor-receipt.json
        bad_sub = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "sub-bad", "operation": "submit",
            "runId": "r-er-1", "idempotencyKey": "ks-bad", "expectedStateRevision": n1["result"]["state"]["stateRevision"],
            "payload": {"stageId": "s1", "attempt": 1, "inputSha256": t1["inputSha256"], "artifacts": [], "outputs": [], "gates": [], "x-executorReceipt": {"usage": "unavailable"}},
        })
        self.assertFalse(bad_sub["ok"])
        self.assertFalse((store.root / "evidence/s1/1/executor-receipt.json").exists())

        # Valid non-final submit s1 -> attaches ONCE to result-accepted
        ev_dir = store.root / "evidence/s1/1"
        ev_dir.mkdir(parents=True, exist_ok=True)
        out_b = b'{"status":"ok"}\n'
        (ev_dir / "output.json").write_bytes(out_b)
        out_ref = {"path": "evidence/s1/1/output.json", "sha256": hashlib.sha256(out_b).hexdigest(), "size": len(out_b)}
        s1_ok = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "sub-s1", "operation": "submit",
            "runId": "r-er-1", "idempotencyKey": "ks-s1", "expectedStateRevision": n1["result"]["state"]["stateRevision"],
            "payload": {"stageId": "s1", "attempt": 1, "inputSha256": t1["inputSha256"], "artifacts": [], "outputs": [out_ref], "gates": [], "x-executorReceipt": {"usage": "unavailable"}},
        })
        self.assertTrue(s1_ok["ok"], s1_ok)
        self.assertTrue((store.root / "evidence/s1/1/executor-receipt.json").is_file())
        evs_after_s1 = store.read_events()
        self.assertEqual(len(evs_after_s1[-1]["evidence"]), 1)
        self.assertEqual(evs_after_s1[-1]["type"], "result-accepted")

        # Claim & submit final stage s2 -> receipt attaches ONLY to 'succeeded' (NOT 'result-accepted'!)
        n2 = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "n-s2", "operation": "next",
            "runId": "r-er-1", "idempotencyKey": "kn-s2", "expectedStateRevision": s1_ok["result"]["state"]["stateRevision"], "payload": {},
        })
        t2 = n2["result"]["task"]
        ev_dir2 = store.root / "evidence/s2/1"
        ev_dir2.mkdir(parents=True, exist_ok=True)
        (ev_dir2 / "output.json").write_bytes(out_b)
        out_ref2 = {"path": "evidence/s2/1/output.json", "sha256": hashlib.sha256(out_b).hexdigest(), "size": len(out_b)}
        s2_ok = self.engine.dispatch({
            "schemaVersion": "ai-run-protocol/v1.4", "kind": "request", "requestId": "sub-s2", "operation": "submit",
            "runId": "r-er-1", "idempotencyKey": "ks-s2", "expectedStateRevision": n2["result"]["state"]["stateRevision"],
            "payload": {"stageId": "s2", "attempt": 1, "inputSha256": t2["inputSha256"], "artifacts": t2["artifacts"], "outputs": [out_ref2], "gates": [], "x-executorReceipt": {"usage": "unavailable"}},
        })
        self.assertTrue(s2_ok["ok"], s2_ok)
        evs_final = store.read_events()
        ra_s2 = evs_final[-2]
        suc_s2 = evs_final[-1]
        self.assertEqual(ra_s2["type"], "result-accepted")
        self.assertEqual(ra_s2["evidence"], [])
        self.assertEqual(suc_s2["type"], "succeeded")
        self.assertEqual(len(suc_s2["evidence"]), 1)
        self.assertEqual(suc_s2["evidence"][0]["path"], "evidence/s2/1/executor-receipt.json")


if __name__ == "__main__":
    unittest.main()
