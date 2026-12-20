"""Exercise the manager provider with a disposable copy of the runner's locked peer fixture."""
import importlib.util
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
PROVIDER = ROOT / "architecture-manager/src/runtime/peer_dispatcher.py"
FIXTURE = ROOT / "tool/wf-runner/tests/test_peer_delegation.py"
spec = importlib.util.spec_from_file_location("peer_delegation_test_support", FIXTURE)
support = importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)


class ProviderContract(unittest.TestCase):
    def setUp(self):
        self.fixture = support.PeerDelegationTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.root
        self.platform = self.root / "fixture"
        self.cfg = self.fixture.config_path
        self.provider = self.platform / "bridge/manager-providers/peer_dispatcher.py"
        self.provider.parent.mkdir()
        shutil.copyfile(PROVIDER, self.provider)
        self.put(self.provider.with_name("dispatcher-config.json"),
                 {"runnerConfig": self.cfg.relative_to(self.root).as_posix()})
        self.content = self.platform / "runtime/peer-content"
        self.put(self.cfg, {**self.read(self.cfg),
                           "peerDispatcherModule": self.provider.relative_to(self.root).as_posix(),
                           "peerContentRoot": self.content.relative_to(self.root).as_posix()})
        self.brief = "Review two controlled collection records with the same item number."

    @staticmethod
    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    def put(self, path, value):
        self.fixture._write(path, value)

    def dispatch(self):
        result = self.fixture.engine().dispatch_delegation("parent-run", {
            "peers": [{"id": "research-analyst"}], "brief": self.brief,
            "idempotencyKey": "provider-contract"})
        child, = result["results"]["children"]
        self.assertEqual(child["peerVersion"], "1.2.1")
        self.assertEqual(child["requestSha256"], result["results"]["requestSha256"])
        self.assertTrue(child.get("claimReached", False), child)
        child_root = self.platform / "runtime/runs" / child["childRunId"]
        lock = self.read(child_root / "run-lock.json")
        self.assertEqual(lock["parentRunId"], "parent-run")
        self.assertEqual(lock["execution"]["rigor"], "balanced")
        self.assertEqual(lock["input"]["parameters"]["objective"], self.brief)
        return child, child_root, self.read(child_root / "state.json")

    def materials(self, invalid=False):
        root = self.content / "parent-run/research-analyst"
        summary = "Two controlled records agree on item A-13 but disagree on location."
        base = {"status": "pass", "summary": summary}
        self.put(root / "INTAKE.json", {**base, "stage": "INTAKE", "objective": self.brief})
        item = {"name": "Controlled comparison", "status": "delivered",
                "inline": "A-13: record one lists room 3. Record two lists room 8."}
        if invalid:
            item.pop("status")
        work = {**base, "stage": "WORK", "deliverables": [item]}
        self.put(root / "WORK.json", work)
        # Produce the real offline audit for the fixture. The engine executes the process gate.
        self.put(root / "output.json", work)
        script = self.root / "tool/research-analyst-pipeline/scripts/audit_deliverables.py"
        subprocess.run([sys.executable, "-B", str(script)], cwd=root, check=True, timeout=30)
        audit = self.read(root / "audit-manifest.json")
        self.assertEqual((audit["status"], audit["auditedCount"]), ("passed", 1))
        self.put(root / "AUDIT.json", audit)
        self.put(root / "REPORT.json", {**base, "stage": "REPORT", "conclusion": summary,
                                       "findings": [{"observation": summary}]})

    def test_scoped_material_reaches_real_child_and_two_gates(self):
        self.materials()
        child, root, state = self.dispatch()
        self.assertEqual(child["status"], "completed", child)
        self.assertEqual(state["status"], "succeeded")
        self.assertEqual([x["stageId"] for x in state["completed"]],
                         ["INTAKE", "WORK", "AUDIT", "REPORT"])
        self.assertEqual({g["gateId"]: g["status"] for x in state["completed"] for g in x["gates"]},
                         {"work-integrity": "pass", "report-complete": "pass"})
        self.assertEqual(self.read(root / "evidence/WORK/1/expert-work-check.json")["status"], "passed")
        self.assertEqual(self.read(root / "run-handoff.json")["out"]["finalOutput"], state["finalOutput"][0])

    def test_receipt_requires_closed_bound_unmodified_evidence(self):
        from runtime_core import Store, Rejected
        path = ROOT / "tool/wf-kernel/kernel.py"
        spec = importlib.util.spec_from_file_location("kernel_receipt", path)
        kernel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kernel)
        kernel._prepare_state()
        self.materials()
        child, root, state = self.dispatch()
        self.assertEqual(child["status"], "completed", child)
        store = Store(root, self.fixture.engine().c)
        raw = (root / "run-handoff.json").read_bytes()
        doc = self.read(root / "run-handoff.json")

        def receipt():
            return kernel._handoff_receipt(store, state, "fixture")

        result = receipt()
        self.assertEqual(result["parentRunId"], "parent-run")
        self.assertEqual(result["out"]["acceptance"], doc["out"]["acceptance"])
        self.assertEqual(result["out"]["finalOutput"], state["finalOutput"][0])
        self.assertEqual(result["checkedOutputs"], 4)
        self.assertNotIn(self.brief, json.dumps(result))
        self.assertEqual((root / "run-handoff.json").read_bytes(), raw)
        self.assertEqual(result["peerClaims"], [])
        self.assertEqual(result["effectiveRigor"], "balanced")
        self.assertEqual(result["selection"]["agent"], "agent:research-analyst")
        with self.assertRaisesRegex(kernel.ps.Reject, "requires a succeeded"):
            kernel._handoff_receipt(store, {**state, "status": "running"}, "fixture")
        self.put(root / "run-handoff.json", {**doc, "out": None})
        with self.assertRaisesRegex(kernel.ps.Reject, "not closed"):
            receipt()
        for change in ({"lockSha": "0"*64}, {"acceptance": []},
                       {"finalOutput": {**doc["out"]["finalOutput"], "sha256": "0"*64}}):
            self.put(root / "run-handoff.json", {**doc, "out": {**doc["out"], **change}})
            with self.assertRaises(kernel.ps.Reject) as caught:
                receipt()
            self.assertEqual(caught.exception.code, "HASH_MISMATCH")
        (root / "run-handoff.json").write_bytes(raw)
        gate_path = root / result["out"]["acceptance"][0]["evidence"]["path"]
        gate_path.write_bytes(gate_path.read_bytes() + b" ")
        with self.assertRaisesRegex(Rejected, "evidence bytes changed"):
            receipt()

    def test_prefixed_workflow_peer_claims_are_scoped_to_the_parent_stage(self):
        path = ROOT / "tool/wf-kernel/kernel.py"
        spec = importlib.util.spec_from_file_location("kernel_claims", path)
        kernel = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kernel)
        kernel._prepare_state()
        state = {"runId": "parent", "completed": [{
            "stageId": "ANALYZE", "outputs": [{"path": "evidence/ANALYZE/1/output.json"}]}]}
        envelope = {"schema": "ai-team-handoff/v1", "parentRunId": "parent",
                    "parentStageId": "ANALYZE", "childRunId": "child", "notes": "private"}
        class Fixture:
            def read(self, ref):
                return envelope
        for key in ("workflow:team-research", "team-research"):
            claim, = kernel._team_claims(Fixture(), state, key)
            self.assertEqual(claim["childRunId"], "child")
            self.assertNotIn("notes", claim)
        self.assertEqual(kernel._team_claims(Fixture(), state, "workflow:expert-task"), [])
        envelope["parentRunId"] = "alien"
        with self.assertRaisesRegex(kernel.ps.Reject, "different parent"):
            kernel._team_claims(Fixture(), state, "workflow:team-research")

    def test_process_gate_rejects_malformed_deliverable(self):
        self.materials(invalid=True)
        child, root, state = self.dispatch()
        self.assertEqual(child["status"], "failed", child)
        self.assertIn(state["status"], ("stopped", "failed", "cancelled"))
        self.assertEqual(child["reason"]["code"], "GATE_FAILED", child)
        self.assertIn("work-integrity", child["reason"]["message"])
        self.assertNotIn("stopError", child)
        self.assertNotIn("resultSha256", child)
        self.assertEqual(self.read(root / "evidence/WORK/1/expert-work-check.json")["status"], "violations")

    def test_missing_scoped_input_stops_without_consuming_other_material(self):
        self.materials()
        (self.content / "parent-run").rename(self.content / "other-parent")
        (self.content / "parent-run").mkdir()
        shutil.copytree(self.content / "other-parent/research-analyst", self.content / "research-analyst")
        child, _, state = self.dispatch()
        self.assertEqual(child["status"], "failed", child)
        self.assertEqual(child["reason"], "authored business output required")
        self.assertTrue(child["stopOk"])
        self.assertFalse(child["businessExecuted"])
        self.assertEqual(state["status"], "stopped")
        self.assertFalse(state["completed"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
