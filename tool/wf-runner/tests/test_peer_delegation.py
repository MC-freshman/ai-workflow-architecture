"""Regression test for strict peer delegation from a team workflow parent.

A team workflow (workflow id ``team-*``) delegates to the shared agent-team peer-lock. The test
builds an isolated repository fixture from the real contracts, scanner, runner, agent-team and
research-analyst closure, then proves:
  * an exact-locked valid peer yields a real prepared child run (run-lock + state on disk);
  * a stale/wrong peer-lock version is rejected before any dispatch record or child run;
  * an unlocked peer and a mismatched explicit version are still rejected.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RUNNER = REPO / "tool" / "wf-runner"
sys.path.insert(0, str(RUNNER))

from cli import _resolve_config_paths  # noqa: E402
from engine import Engine  # noqa: E402
from runtime_core import Rejected  # noqa: E402

SKILLS = [
    "domain-core-research-analyst",
    "domain-source-catalog",
    "research-analyst-task-01",
    "research-analyst-task-02",
    "research-analyst-task-03",
    "research-analyst-task-04",
    "research-analyst-task-05",
    "research-analyst-task-06",
    "research-paper-reader",
    "research-paper-card",
]


def seal(root):
    rows = []
    files = [p for p in Path(root).rglob("*") if p.is_file() and p.name != "SHA256SUMS"]
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix().lower()):
        rel = path.relative_to(root).as_posix()
        rows.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + rel)
    with (Path(root) / "SHA256SUMS").open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(rows) + "\n")


DISPATCHER = '''import hashlib, json, os, subprocess, sys
from pathlib import Path

class Dispatcher:
    def __init__(self, options):
        self.config = options["configPath"]
        self.control = Path(options["callsLog"]).parent / "requests"
        self.root = Path(os.environ["AI_ROOT"]).resolve()
        self.runner = self.root / "tool" / "wf-runner" / "cli.py"

    def dispatch(self, record):
        children = []
        for peer in record["peers"]:
            child_id = record["sequence"] + "-" + peer["id"]
            self.control.mkdir(parents=True, exist_ok=True)
            request = {
                "schemaVersion": "ai-run-protocol/v1.2", "kind": "request", "operation": "prepare",
                "runId": child_id, "requestId": "prepare-" + child_id,
                "idempotencyKey": "prepare-" + child_id,
                "payload": {
                    "platform": "fixture", "parentRunId": record["parentRunId"],
                    "target": {"mode": "agent", "id": peer["id"], "version": peer["version"]},
                    "parameters": {"objective": "peer delegation fixture"},
                    "inputSources": [], "rigor": record.get("rigor", "balanced"),
                },
            }
            path = self.control / ("request-" + child_id + ".json")
            path.write_text(json.dumps(request), encoding="utf-8")
            proc = subprocess.run([sys.executable, "-B", str(self.runner), "--config", self.config,
                                   "--request", str(path)], capture_output=True, text=True, encoding="utf-8")
            lines = [line for line in proc.stdout.splitlines() if line.strip().startswith("{")]
            answer = json.loads(lines[-1]) if lines else {"ok": False, "error": {"code": "NO_RESPONSE"}}
            base = {"peerId": peer["id"], "peerVersion": peer["version"], "childRunId": child_id,
                    "requestSha256": record["requestSha256"]}
            if not answer.get("ok"):
                children.append(dict(base, status="rejected", reason=answer.get("error", {})))
                continue
            runs_root = self.root / "fixture" / "runtime" / "runs"
            lock_bytes = (runs_root / child_id / "run-lock.json").read_bytes()
            children.append(dict(base, status="completed", claimReached=True,
                                 resultSha256=hashlib.sha256(lock_bytes).hexdigest()))
        return {"children": children, "status": "completed", "dispatcherVersion": "fixture/1.0"}

def create(options):
    return Dispatcher(options)
'''


class PeerDelegationTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wf-runner-peer-"))
        self.old_root = os.environ.get("AI_ROOT")
        os.environ["AI_ROOT"] = str(self.root)
        for marker in ("tool", "agent", "software"):
            (self.root / marker).mkdir(parents=True)
        shutil.copytree(REPO / "tool" / "runtime-contracts", self.root / "tool" / "runtime-contracts")
        shutil.copytree(REPO / "tool" / "repo-lint", self.root / "tool" / "repo-lint")
        shutil.copytree(REPO / "tool" / "wf-runner", self.root / "tool" / "wf-runner")
        shutil.copytree(REPO / "tool" / "research-analyst-pipeline", self.root / "tool" / "research-analyst-pipeline")
        for name in SKILLS:
            shutil.copytree(REPO / "tool" / "skills" / name, self.root / "tool" / "skills" / name)
        shutil.copytree(REPO / "agent" / "agent-team", self.root / "agent" / "agent-team")
        shutil.copytree(REPO / "agent" / "research-analyst", self.root / "agent" / "research-analyst")
        platform = self.root / "fixture"
        (platform / "bridge").mkdir(parents=True)
        (platform / "runtime" / "runs").mkdir(parents=True)
        self._write(platform / "bridge.json", {"platform": "fixture", "shared": {"readOnly": True}})
        self._write(platform / "capabilities.json", {
            "platform": "fixture",
            "checks": {"peerDispatch": True, "io": True},
            "permissionAdapters": [{"filesystem": "project-scoped", "network": "deny", "process": "allowlisted-only"}],
            "permissions": None,
        })
        self._write(platform / "env.json", {"pythonVersion": "3.10.12", "packages": {"pymupdf": "1.26.4"}})
        self._write(platform / "backend.json", {"schema": "wf-runner-execution-backend/v1", "kind": "fixture"})
        (platform / "peer_dispatcher.py").write_text(DISPATCHER, encoding="utf-8")
        self._write(platform / "bridge" / "fixture-config.json", {
            "platform": "fixture", "platformRoot": "fixture",
            "contracts": "tool/runtime-contracts", "scannerRelease": "tool/repo-lint",
            "toolRoot": "tool", "agentRoot": "agent", "bridge": "fixture/bridge.json",
            "runner": "tool/wf-runner", "runsRoot": "fixture/runtime/runs",
            "capabilities": "fixture/capabilities.json",
            "environmentManifest": "fixture/env.json",
            "scriptEnvironmentRungs": [{"execPath": "platform-venv",
                                        "executionBackend": "fixture/backend.json",
                                        "requiresSealedEnvironment": True}],
            "peerDispatcherModule": "fixture/peer_dispatcher.py",
            "inputRoots": ["fixture"],
        })
        self.config_path = platform / "bridge" / "fixture-config.json"
        self._write(platform / "runtime" / "runs" / "parent-run" / "run-lock.json", {
            "schemaVersion": "ai-run-lock/v1.2", "runId": "parent-run", "platform": "fixture",
            "selection": {"agent": None, "workflow": "workflow:team-research", "runner": "runner:wf-runner",
                          "environment": ["interpreter:python"]},
            "resources": [{"kind": "workflow", "id": "team-research", "sha256": "0" * 64}],
            "execution": {"rigor": "balanced"},
        })

    def tearDown(self):
        if self.old_root is None:
            os.environ.pop("AI_ROOT", None)
        else:
            os.environ["AI_ROOT"] = self.old_root
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def engine(self):
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        config = _resolve_config_paths(raw)
        config._source_file = str(self.config_path)
        return Engine(config)

    def test_exact_locked_peer_creates_a_real_child_run(self):
        engine = self.engine()
        outcome = engine.dispatch_delegation("parent-run", {
            "peers": [{"id": "research-analyst"}], "brief": "exact lock fixture",
            "idempotencyKey": "peer-key-ok"})
        self.assertTrue(outcome["ok"])
        child = outcome["results"]["children"][0]
        self.assertEqual(child["status"], "completed")
        self.assertEqual(child["peerVersion"], "1.2.1")
        child_id = child["childRunId"]
        child_root = self.root / "fixture" / "runtime" / "runs" / child_id
        self.assertTrue((child_root / "run-lock.json").is_file())
        self.assertTrue((child_root / "state.json").is_file())
        lock = json.loads((child_root / "run-lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["runId"], child_id)
        self.assertEqual(lock["parentRunId"], "parent-run")
        self.assertEqual(lock["selection"]["agent"], "agent:research-analyst")
        rows = {(row["kind"], row["id"]): row for row in lock["resources"]}
        expected = hashlib.sha256((self.root / "agent" / "research-analyst" / "SHA256SUMS").read_bytes()).hexdigest()
        self.assertEqual(rows[("agent", "research-analyst")]["sha256"], expected)
        state = json.loads((child_root / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "prepared")
        recorded = json.loads((self.root / "fixture" / "runtime" / "runs" / "parent-run" /
                               "peer-dispatch" / outcome["sequence"] / "request.json").read_text(encoding="utf-8"))
        self.assertEqual(recorded["peers"][0]["version"], "1.2.1")
        self.assertEqual(recorded["requestSha256"], child["requestSha256"])

    def test_wrong_version_peer_lock_is_rejected_before_dispatch(self):
        lock_path = self.root / "agent" / "agent-team" / "peer-lock.json"
        lock = json.loads(lock_path.read_text(encoding="utf-8-sig"))
        lock["peers"]["research-analyst"] = "1.2.0"
        lock_path.write_text(json.dumps(lock, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        seal(self.root / "agent" / "agent-team")
        engine = self.engine()
        with self.assertRaises(Rejected) as caught:
            engine.dispatch_delegation("parent-run", {
                "peers": [{"id": "research-analyst"}], "brief": "wrong lock",
                "idempotencyKey": "peer-key-wrong"})
        self.assertEqual(caught.exception.code, "UNAUTHORIZED")
        self.assertIn("Locked peer version is missing: research-analyst@1.2.0", str(caught.exception))
        self.assertFalse((self.root / "fixture" / "runtime" / "runs" / "parent-run" / "peer-dispatch").exists())

    def test_unlocked_peer_is_rejected_before_dispatch(self):
        engine = self.engine()
        with self.assertRaises(Rejected) as caught:
            engine.dispatch_delegation("parent-run", {
                "peers": [{"id": "unlisted-expert"}], "brief": "unlocked",
                "idempotencyKey": "peer-key-unlocked"})
        self.assertEqual(caught.exception.code, "UNAUTHORIZED")
        self.assertIn("Peer is not locked by the parent: unlisted-expert", str(caught.exception))
        self.assertFalse((self.root / "fixture" / "runtime" / "runs" / "parent-run" / "peer-dispatch").exists())

    def test_explicit_version_must_match_exact_lock(self):
        engine = self.engine()
        with self.assertRaises(Rejected) as caught:
            engine.dispatch_delegation("parent-run", {
                "peers": [{"id": "research-analyst", "version": "1.2.0"}], "brief": "wrong requested",
                "idempotencyKey": "peer-key-explicit"})
        self.assertEqual(caught.exception.code, "UNAUTHORIZED")
        self.assertIn("Peer version does not match the exact lock", str(caught.exception))


if __name__ == "__main__":
    unittest.main(verbosity=2)
