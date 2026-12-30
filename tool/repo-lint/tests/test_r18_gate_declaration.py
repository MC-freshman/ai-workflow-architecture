# -*- coding: utf-8 -*-
"""R18 gate-declaration check tests (#141 S1 Q6)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "repo_lint.py"
if str(SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(SCRIPT.parent))
SPEC = importlib.util.spec_from_file_location("repo_lint_r18_gate", SCRIPT)
repo_lint = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = repo_lint
SPEC.loader.exec_module(repo_lint)

REAL_ROOT = Path(__file__).resolve().parents[3]


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _seal(root: Path) -> str:
    lines = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        rel = p.relative_to(root).as_posix()
        if rel == "SHA256SUMS":
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        lines.append(f"{h}  {rel}")
    sums = root / "SHA256SUMS"
    with open(sums, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    return hashlib.sha256(sums.read_bytes()).hexdigest()


class R18GateDeclarationTests(unittest.TestCase):
    def _setup_team(self, gate_defs: dict, include_gate_schema: bool = True):
        tmp = tempfile.TemporaryDirectory(prefix="r18-gate-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        tool = root / "tool"
        agent = root / "agent"
        tool.mkdir()
        agent.mkdir()
        _write_json(tool / "registry.json", {
            "schema": "ai-tool-registry/v2", "version": 1,
            "workflows": [], "packs": [], "skills": [], "tools": [],
        })
        _write_json(agent / "registry.json", {
            "schema": "ai-agent-registry/v2", "version": 1, "agents": [],
        })
        if include_gate_schema:
            dst = tool / "wf-runner" / "schemas" / "gate.schema.json"
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((REAL_ROOT / "tool/wf-runner/schemas/gate.schema.json").read_bytes())

        # Minimal team-group templates
        tpl_dst = tool / "team-group" / "schemas"
        tpl_dst.mkdir(parents=True, exist_ok=True)
        for sf in (REAL_ROOT / "tool/team-group/schemas").glob("*.json"):
            (tpl_dst / sf.name).write_bytes(sf.read_bytes())

        tdir = tool / "team-demo"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / "schemas").mkdir()
        for sf in tpl_dst.glob("*.json"):
            (tdir / "schemas" / sf.name).write_bytes(sf.read_bytes())
        _write_json(tdir / "manifest.json", {
            "schema": "ai-workflow/v2.1",
            "id": "team-demo",
            "displayName": "Demo",
            "mode": "pipeline",
            "entry": "workflow.json",
            "stageMap": "stage-map.json",
            "peerLock": "peer-lock.json",
            "inputSchema": "schemas/input.schema.json",
            "outputSchema": "schemas/closure.schema.json",
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        _write_json(tdir / "workflow.json", {
            "schema": "ai-workflow-definition/v3",
            "id": "team-demo",
            "mode": "pipeline",
            "maxParallel": 1,
            "roles": ["worker"],
            "outputWorker": "worker",
            "defaultScenario": "default",
            "requiredStages": ["S1"],
            "scenarios": {"default": {"summary": "test"}},
            "gateDefinitions": gate_defs,
            "stages": [{
                "id": "S1",
                "action": "prompt",
                "worker": "worker",
                "dependsOn": [],
                "promptRef": "workflow.md#stage:S1",
                "outputs": "schemas/intake.schema.json",
                "gates": list(gate_defs.keys()),
            }],
        })
        _write_json(tdir / "stage-map.json", {"schema": "wfat-stage-map/v1", "teamId": "demo", "workflowId": "team-demo", "order": ["S1"], "fanout": {}, "agents": {}})
        _write_json(tdir / "peer-lock.json", {"schema": "ai-peer-lock/v2", "peers": []})
        with open(tdir / "workflow.md", "w", encoding="utf-8", newline="\n") as wf_md:
            wf_md.write("<!-- stage:S1 -->\nDo S1\n<!-- /stage:S1 -->\n")
        fp = _seal(tdir)
        _write_json(tool / "team-group" / "registry.json", {
            "schema": "ai-team-registry/v1", "version": 1,
            "teams": [{"id": "team-demo", "path": "team-demo", "sha256": fp[:12], "state": "active", "enabled": True}],
        })
        return tool, agent

    def _gate_errors(self, report):
        return [f for f in report["findings"] if f["rule"] == "R18" and f["code"] == "gate-declaration"]

    def test_valid_output_schema_exempt(self):
        tool, agent = self._setup_team({
            "gate-s1": {"type": "output-schema", "schema": "schemas/intake.schema.json"},
        }, include_gate_schema=False)
        self.assertEqual(self._gate_errors(repo_lint.scan(tool, agent)), [])

    def test_valid_process_gate_passes(self):
        tool, agent = self._setup_team({
            "gate-s1": {
                "type": "process",
                "argv": ["workflow:check.py"],
                "expectArtifacts": [{"target": "evidence:check.json", "minBytes": 2}],
            },
        })
        self.assertEqual(self._gate_errors(repo_lint.scan(tool, agent)), [])

    def test_invalid_process_missing_expect_artifacts_fails(self):
        tool, agent = self._setup_team({
            "gate-s1": {"type": "process", "argv": ["workflow:check.py"]},
        })
        errs = self._gate_errors(repo_lint.scan(tool, agent))
        self.assertTrue(errs, "Expected R18 gate-declaration error for missing expectArtifacts")
        self.assertIn("expectArtifacts", errs[0]["message"])

    def test_invalid_file_bare_target_fails(self):
        tool, agent = self._setup_team({
            "gate-s1": {"type": "file", "target": "output.json"},
        })
        errs = self._gate_errors(repo_lint.scan(tool, agent))
        self.assertTrue(errs, "Expected R18 gate-declaration error for bare relative target")

    def test_missing_gate_schema_fail_closed(self):
        tool, agent = self._setup_team({
            "gate-s1": {"type": "file", "target": "evidence:output.json"},
        }, include_gate_schema=False)
        errs = self._gate_errors(repo_lint.scan(tool, agent))
        self.assertTrue(errs, "Expected fail-closed error when gate.schema.json is missing")


if __name__ == "__main__":
    unittest.main()
