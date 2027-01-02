# -*- coding: utf-8 -*-
"""Regression test for generic manifest-declared peerLock (ai-peer-lock/v2 + embedded agents/).

Map 78 #92/#94/#81: no team- prefix check, no agent-team dependency, no version-pin match.
"""
from __future__ import annotations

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

_RUNNER_MODULES = (
    "cli", "engine", "runtime_core", "sandbox", "resource_store", "resolution",
    "gate_exec", "g_gates", "software_gate", "context_budget", "environment_guard",
    "environment_verify", "permissions", "project_lock", "handoff", "compile_graph",
    "audit_views", "audit_view_cli", "acl_guard", "host_claim_cli", "g9_adapter",
    "invocation_smoke", "v2_runtime", "reference_reader",
)


def seal(root: Path) -> str:
    rows = []
    files = [p for p in Path(root).rglob("*") if p.is_file() and p != Path(root) / "SHA256SUMS"]
    for path in sorted(files, key=lambda p: p.relative_to(root).as_posix()):
        rel = path.relative_to(root).as_posix()
        rows.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + rel)
    sums = Path(root) / "SHA256SUMS"
    with sums.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(rows) + "\n")
    return hashlib.sha256(sums.read_bytes()).hexdigest()


DISPATCHER = '''import hashlib, json
class Dispatcher:
    def __init__(self, options):
        self.options = options
    def dispatch(self, record):
        children = []
        for peer in record["peers"]:
            children.append({
                "peerId": peer["id"],
                "childRunId": record["sequence"] + "-" + peer["id"],
                "requestSha256": record["requestSha256"],
                "status": "completed",
                "claimReached": True,
                "resultSha256": hashlib.sha256(peer["id"].encode("utf-8")).hexdigest(),
            })
        return {"children": children, "status": "completed", "dispatcherVersion": "fixture/2.0"}
def create(options):
    return Dispatcher(options)
'''


class PeerDelegationV2Test(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="wf-runner-peer-v2-"))
        self.old_root = os.environ.get("AI_ROOT")
        os.environ["AI_ROOT"] = str(self.root)
        for marker in ("tool", "agent", "software"):
            (self.root / marker).mkdir(parents=True)
        shutil.copytree(REPO / "tool" / "runtime-contracts", self.root / "tool" / "runtime-contracts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "tool" / "repo-lint", self.root / "tool" / "repo-lint", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "tool" / "wf-runner", self.root / "tool" / "wf-runner", ignore=shutil.ignore_patterns("__pycache__"))
        self._saved_modules = {name: sys.modules.get(name) for name in _RUNNER_MODULES}
        self._saved_path = list(sys.path)
        for name in _RUNNER_MODULES:
            sys.modules.pop(name, None)
        sys.path.insert(0, str(self.root / "tool" / "wf-runner"))
        import importlib
        global _resolve_config_paths, Engine, Rejected
        _resolve_config_paths = importlib.import_module("cli")._resolve_config_paths
        Engine = importlib.import_module("engine").Engine
        Rejected = importlib.import_module("runtime_core").Rejected

        # Generic parent workflow (NO team- prefix!) declaring peerLock -> ai-peer-lock/v2
        parent_wf = self.root / "tool" / "custom-orchestrator"
        (parent_wf / "agents" / "alpha-member").mkdir(parents=True)
        self._write(parent_wf / "agents" / "alpha-member" / "manifest.json", {
            "schema": "ai-agent/v2", "id": "alpha-member", "prompt": "prompt.md",
            "runnerWorkflow": "alpha-main",
            "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        (parent_wf / "agents" / "alpha-member" / "prompt.md").write_text("alpha\n", encoding="utf-8")
        seal(parent_wf / "agents" / "alpha-member")

        self._write(parent_wf / "peer-lock.json", {"schema": "ai-peer-lock/v2", "peers": ["alpha-member"]})
        self._write(parent_wf / "manifest.json", {
            "schema": "ai-workflow/v2.1", "id": "custom-orchestrator",
            "entry": "workflow.json", "peerLock": "peer-lock.json",
            "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        self._write(parent_wf / "workflow.json", {"schema": "ai-workflow-definition/v3", "id": "custom-orchestrator"})
        self.parent_sha = seal(parent_wf)

        self._write(self.root / "tool" / "registry.json", {
            "schema": "ai-tool-registry/v2", "version": 1,
            "skills": [], "packs": [],
            "workflows": [{"id": "custom-orchestrator", "path": "custom-orchestrator", "sha256": self.parent_sha[:12], "state": "active", "enabled": True}],
            "contracts": [], "governance": [], "tools": [],
        })
        self._write(self.root / "agent" / "registry.json", {"schema": "ai-agent-registry/v2", "version": 1, "agents": []})

        platform = self.root / "fixture"
        (platform / "bridge").mkdir(parents=True)
        (platform / "runtime" / "runs").mkdir(parents=True)
        self._write(platform / "bridge.json", {"platform": "fixture", "shared": {"readOnly": True}})
        self._write(platform / "capabilities.json", {
            "platform": "fixture", "checks": {"peerDispatch": True, "io": True},
            "permissionAdapters": [{"filesystem": "project-scoped", "network": "deny", "process": "allowlisted-only"}],
            "permissions": None,
        })
        self._write(platform / "env.json", {"pythonVersion": "3.9.13", "packages": {}})
        self._write(platform / "backend.json", {"schema": "wf-runner-execution-backend/v1", "kind": "fixture"})
        (platform / "peer_dispatcher.py").write_text(DISPATCHER, encoding="utf-8")
        self._write(platform / "bridge" / "fixture-config.json", {
            "platform": "fixture", "platformRoot": "fixture",
            "contracts": "tool/runtime-contracts", "scannerRelease": "tool/repo-lint",
            "toolRoot": "tool", "agentRoot": "agent", "bridge": "fixture/bridge.json",
            "runner": "tool/wf-runner", "runsRoot": "fixture/runtime/runs",
            "capabilities": "fixture/capabilities.json", "environmentManifest": "fixture/env.json",
            "scriptEnvironmentRungs": [{"execPath": "platform-venv", "executionBackend": "fixture/backend.json", "requiresSealedEnvironment": True}],
            "peerDispatcherModule": "fixture/peer_dispatcher.py", "inputRoots": ["fixture"],
        })
        self.config_path = platform / "bridge" / "fixture-config.json"
        self._write(platform / "runtime" / "runs" / "parent-run" / "run-lock.json", {
            "schemaVersion": "ai-run-lock/v1.2", "runId": "parent-run", "platform": "fixture",
            "selection": {"agent": None, "workflow": "workflow:custom-orchestrator", "runner": "runner:wf-runner", "environment": []},
            "resources": [{"kind": "workflow", "id": "custom-orchestrator", "sha256": self.parent_sha}],
            "execution": {"rigor": "balanced"},
        })

    def tearDown(self):
        if self.old_root is None:
            os.environ.pop("AI_ROOT", None)
        else:
            os.environ["AI_ROOT"] = self.old_root
        global _resolve_config_paths, Engine, Rejected
        for name in _RUNNER_MODULES:
            sys.modules.pop(name, None)
        for name, module in self._saved_modules.items():
            if module is not None:
                sys.modules[name] = module
        sys.path[:] = self._saved_path
        _resolve_config_paths = self._saved_modules["cli"]._resolve_config_paths
        Engine = self._saved_modules["engine"].Engine
        Rejected = self._saved_modules["runtime_core"].Rejected
        shutil.rmtree(self.root, ignore_errors=True)

    def _write(self, path: Path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def engine(self):
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        cfg = _resolve_config_paths(raw)
        cfg._source_file = str(self.config_path)
        return Engine(cfg)

    def test_generic_embedded_peer_v2_dispatches_without_agent_registry(self):
        out = self.engine().dispatch_delegation("parent-run", {
            "peers": [{"id": "alpha-member"}], "brief": "generic v2", "idempotencyKey": "k-ok",
        })
        self.assertTrue(out["ok"])
        self.assertEqual(out["results"]["children"][0]["peerId"], "alpha-member")

    def test_unlocked_peer_refused(self):
        with self.assertRaises(Rejected) as caught:
            self.engine().dispatch_delegation("parent-run", {
                "peers": [{"id": "outsider"}], "brief": "no", "idempotencyKey": "k-un",
            })
        self.assertEqual(caught.exception.code, "UNAUTHORIZED")
        self.assertIn("Peer is not locked by the parent: outsider", str(caught.exception))

    def test_legacy_v1_peer_lock_refused(self):
        parent_wf = self.root / "tool" / "custom-orchestrator"
        self._write(parent_wf / "peer-lock.json", {"schema": "ai-peer-lock/v1", "peers": {"alpha-member": "1.0.0"}})
        new_sha = seal(parent_wf)
        lock_p = self.root / "fixture" / "runtime" / "runs" / "parent-run" / "run-lock.json"
        lock = json.loads(lock_p.read_text(encoding="utf-8"))
        lock["resources"][0]["sha256"] = new_sha
        self._write(lock_p, lock)
        with self.assertRaises(Rejected) as caught:
            self.engine().dispatch_delegation("parent-run", {
                "peers": [{"id": "alpha-member"}], "brief": "v1", "idempotencyKey": "k-v1",
            })
        self.assertEqual(caught.exception.code, "UNAUTHORIZED")

    def test_parent_hash_drift_refused(self):
        (self.root / "tool" / "custom-orchestrator" / "workflow.json").write_text('{"tampered": true}\n', encoding="utf-8")
        seal(self.root / "tool" / "custom-orchestrator")
        with self.assertRaises(Rejected) as caught:
            self.engine().dispatch_delegation("parent-run", {
                "peers": [{"id": "alpha-member"}], "brief": "drift", "idempotencyKey": "k-dr",
            })
        self.assertEqual(caught.exception.code, "HASH_MISMATCH")


if __name__ == "__main__":
    unittest.main(verbosity=2)
