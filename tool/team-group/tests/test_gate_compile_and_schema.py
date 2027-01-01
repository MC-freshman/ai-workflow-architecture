# -*- coding: utf-8 -*-
"""Tests for #141 S3 (P0-4): inline team.schema.json gate constraints, drift guard, and _compile_team_def."""
from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

RELEASE = Path(__file__).resolve().parents[1]
TOOL_ROOT = RELEASE.parent
REAL_REPO = TOOL_ROOT.parent
GATE_SCHEMA_PATH = TOOL_ROOT / "wf-runner" / "schemas" / "gate.schema.json"
TEAM_SCHEMA_PATH = RELEASE / "schemas" / "team.schema.json"
sys.path.insert(0, str(RELEASE))

import update_team as U  # noqa: E402


def _base_team(gates):
    return {
        "schema": "ai-team/v1",
        "id": "demo",
        "roles": [{"name": "worker", "agent": "worker-agent", "tools": []}],
        "graph": [{"stage": "INTAKE"}, {"stage": "WORK"}, {"stage": "CLOSURE"}],
        "gates": gates,
        "budget": {"perStage": 1000, "total": 5000, "maxRepair": 1, "warnAtPercent": 80},
    }


def _team_validator():
    return Draft202012Validator(json.loads(TEAM_SCHEMA_PATH.read_text(encoding="utf-8")))


def _resolve_inline(schema_doc, node):
    if isinstance(node, dict) and "$ref" in node and len(node) == 1:
        ref = node["$ref"]
        assert ref.startswith("#/$defs/"), f"External $ref forbidden: {ref}"
        return _resolve_inline(schema_doc, schema_doc["$defs"][ref.split("/")[-1]])
    if isinstance(node, dict):
        return {k: _resolve_inline(schema_doc, v) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve_inline(schema_doc, x) for x in node]
    return node


def test_team_schema_inline_gate_constraints_match_gate_declaration():
    team_schema = json.loads(TEAM_SCHEMA_PATH.read_text(encoding="utf-8"))
    gate_schema = json.loads(GATE_SCHEMA_PATH.read_text(encoding="utf-8"))
    decl = gate_schema["$defs"]["declaration"]
    gate_item = team_schema["properties"]["gates"]["items"]

    # Type enum stays exact 4 values (no hash / json-schema expansion in S3)
    assert gate_item["properties"]["type"]["enum"] == ["process", "output-schema", "file", "pattern-scan"]

    # Shared defs match gate.schema.json verbatim
    for def_name in ("hash", "targetRef", "scanRule", "artifact"):
        assert _resolve_inline(team_schema, team_schema["$defs"][def_name]) == _resolve_inline(gate_schema, gate_schema["$defs"][def_name]), def_name

    # Every non-output-schema gate property constraint matches declaration verbatim
    for prop in ("target", "minBytes", "sha256", "rules", "targets", "argv", "timeoutSeconds", "expectExit", "expectArtifacts", "cwd", "reasonFrom"):
        assert _resolve_inline(team_schema, gate_item["properties"][prop]) == _resolve_inline(gate_schema, decl["properties"][prop]), prop

    # Required fields for file, pattern-scan, process match declaration allOf
    def _required_map(obj):
        out = {}
        for branch in obj["allOf"]:
            t = branch["if"]["properties"]["type"]["const"]
            if "required" in branch["then"]:
                out[t] = sorted(branch["then"]["required"])
        return out

    g_req = _required_map(decl)
    t_req = _required_map(gate_item)
    for t in ("file", "pattern-scan", "process"):
        assert t_req[t] == g_req[t], t


def test_gate_compile_positive_and_no_implicit_expect_exit():
    tv = _team_validator()
    gates = [
        {"stage": "INTAKE", "type": "file", "target": "evidence:intake.json", "minBytes": 2},
        {"stage": "WORK", "type": "process", "argv": ["workflow:scripts/check.py"], "expectArtifacts": [{"target": "evidence:check.txt", "minBytes": 1}]},
        {"stage": "WORK", "type": "pattern-scan", "rules": [{"id": "no-todo", "pattern": "TODO:"}], "targets": ["work:src/main.py"]},
        {"stage": "CLOSURE", "type": "output-schema", "schema": "schemas/closure.schema.json"},
    ]
    team = _base_team(gates)
    assert list(tv.iter_errors(team)) == []
    wf, _, _ = U._compile_team_def(team)
    gdefs = wf["gateDefinitions"]
    assert sorted(gdefs.keys()) == [
        "gate-closure",
        "gate-intake",
        "gate-work-pattern-scan",
        "gate-work-process",
    ]
    # Single-gate stage keeps gate-<sid>
    assert gdefs["gate-intake"] == {"type": "file", "target": "evidence:intake.json", "minBytes": 2}
    assert gdefs["gate-closure"] == {"type": "output-schema", "schema": "schemas/closure.schema.json"}
    # Multi-gate stage uses gate-<sid>-<type> regardless of order
    team_rev = _base_team([gates[2], gates[1], gates[0], gates[3]])
    wf_rev, _, _ = U._compile_team_def(team_rev)
    assert sorted(wf_rev["gateDefinitions"].keys()) == sorted(gdefs.keys())
    # expectExit must NOT be implicitly injected
    assert "expectExit" not in gdefs["gate-work-process"]
    assert gdefs["gate-work-process"]["expectArtifacts"] == [{"target": "evidence:check.txt", "minBytes": 1}]

    # Explicit optional process fields pass through verbatim
    proc_full = _base_team([{
        "stage": "WORK", "type": "process", "argv": ["workflow:scripts/run.py"],
        "expectArtifacts": [{"target": "evidence:out.json"}],
        "expectExit": [0, 2], "cwd": "work", "timeoutSeconds": 30, "reasonFrom": "evidence:reason.txt",
    }])
    assert list(tv.iter_errors(proc_full)) == []
    wf_full, _, _ = U._compile_team_def(proc_full)
    assert wf_full["gateDefinitions"]["gate-work"]["expectExit"] == [0, 2]
    assert wf_full["gateDefinitions"]["gate-work"]["cwd"] == "work"
    assert wf_full["gateDefinitions"]["gate-work"]["timeoutSeconds"] == 30
    assert wf_full["gateDefinitions"]["gate-work"]["reasonFrom"] == "evidence:reason.txt"


def test_gate_compile_negative_cases_and_duplicate_gid():
    tv = _team_validator()
    bad_cases = [
        # process missing expectArtifacts
        {"stage": "WORK", "type": "process", "argv": ["workflow:scripts/a.py"]},
        # process empty expectExit
        {"stage": "WORK", "type": "process", "argv": ["workflow:scripts/a.py"], "expectArtifacts": [{"target": "evidence:a"}], "expectExit": []},
        # process carrying schema (forbidden)
        {"stage": "WORK", "type": "process", "argv": ["workflow:scripts/a.py"], "expectArtifacts": [{"target": "evidence:a"}], "schema": "schemas/x.json"},
        # file missing target
        {"stage": "WORK", "type": "file"},
        # file bare relative path
        {"stage": "WORK", "type": "file", "target": "relative/a.txt"},
        # pattern-scan short pattern
        {"stage": "WORK", "type": "pattern-scan", "rules": [{"id": "r1", "pattern": "ab"}], "targets": ["work:a.py"]},
        # unknown extra key
        {"stage": "WORK", "type": "file", "target": "evidence:a.txt", "bogus": 1},
    ]
    for bad in bad_cases:
        team = _base_team([bad])
        assert list(tv.iter_errors(team)), f"Expected schema error for {bad}"
        with pytest.raises(ValueError):
            U._compile_team_def(team)

    # Duplicate same-type gates on one stage -> duplicate gid fail-closed
    dup_team = _base_team([
        {"stage": "WORK", "type": "file", "target": "evidence:a.txt"},
        {"stage": "WORK", "type": "file", "target": "evidence:b.txt"},
    ])
    assert list(tv.iter_errors(dup_team)) == []
    with pytest.raises(ValueError, match="Duplicate gate id"):
        U._compile_team_def(dup_team)


def test_cli_fails_closed_on_duplicate_gid_without_partial_dir(tmp_path: Path):
    repo = tmp_path / "repo"
    (repo / "tool" / "team-group" / "schemas").mkdir(parents=True)
    (repo / "tool" / "item-update-common").mkdir(parents=True)
    (repo / "tool" / "wf-runner" / "schemas").mkdir(parents=True)
    (repo / "agent").mkdir(parents=True)
    (repo / "software").mkdir(parents=True)
    (repo / "config").mkdir(parents=True)
    for sf in (RELEASE / "schemas").glob("*.json"):
        shutil.copy2(sf, repo / "tool" / "team-group" / "schemas" / sf.name)
    for pf in (TOOL_ROOT / "item-update-common").glob("*.py"):
        shutil.copy2(pf, repo / "tool" / "item-update-common" / pf.name)
    shutil.copy2(GATE_SCHEMA_PATH, repo / "tool" / "wf-runner" / "schemas" / "gate.schema.json")
    shutil.copy2(RELEASE / "update_team.py", repo / "tool" / "team-group" / "update_team.py")
    (repo / "tool" / "team-group" / "registry.json").write_text(json.dumps({"schema": "ai-team-registry/v1", "version": 1, "teams": []}), encoding="utf-8")
    (repo / "tool" / "registry.json").write_text(json.dumps({"schema": "ai-tool-registry/v2", "version": 1, "skills": [], "packs": [], "workflows": [], "contracts": [], "governance": [], "tools": []}), encoding="utf-8")
    (repo / "agent" / "registry.json").write_text(json.dumps({"schema": "ai-agent-registry/v2", "version": 1, "agents": []}), encoding="utf-8")
    (repo / "software" / "registry.json").write_text(json.dumps({"schema": "ai-software-registry/v1", "version": 1, "software": []}), encoding="utf-8")
    (repo / "config" / "client-map.json").write_text(json.dumps({"schema": "ai-client-map/v1", "clients": [{"id": "codex", "platform": "codex"}]}), encoding="utf-8")

    src = tmp_path / "src"
    src.mkdir()
    dup_team = _base_team([
        {"stage": "WORK", "type": "file", "target": "evidence:a.txt"},
        {"stage": "WORK", "type": "file", "target": "evidence:b.txt"},
    ])
    (src / "team.yaml").write_text(yaml.safe_dump(dup_team, sort_keys=False), encoding="utf-8")
    (src / "workflow.md").write_text("<!-- stage:INTAKE -->\n<!-- stage:WORK -->\n<!-- stage:CLOSURE -->\n<!-- stage:REPAIR_HINT -->\n", encoding="utf-8")

    env = dict(os.environ, AI_ROOT=str(repo), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    proc = subprocess.run([sys.executable, "-B", str(repo / "tool" / "team-group" / "update_team.py"), "--team", "demo", "--from", str(src)], capture_output=True, text=True, encoding="utf-8", env=env)
    assert proc.returncode == 1
    doc = json.loads(proc.stdout)
    assert doc["ok"] is False
    assert "Duplicate gate id" in doc["error"]["detail"]
    assert not (repo / "tool" / "team-demo").exists()


def test_all_nine_live_teams_byte_identical_and_d1_d7_pass():
    reg = json.loads((RELEASE / "registry.json").read_text(encoding="utf-8"))
    assert len(reg["teams"]) == 12
    for row in reg["teams"]:
        troot = TOOL_ROOT / row["path"]
        team_def = yaml.safe_load((troot / "team.yaml").read_text(encoding="utf-8-sig"))
        wf, smap, sha = U._compile_team_def(copy.deepcopy(team_def))
        assert (troot / "workflow.json").read_bytes() == U._json_bytes(wf), row["id"]
        assert (troot / "stage-map.json").read_bytes() == U._json_bytes(smap), row["id"]
        src_doc = json.loads((troot / "SOURCE.json").read_text(encoding="utf-8"))
        assert src_doc["compiledSha256"] == sha, row["id"]
        ok, checks, bad = U._validate_team_root_d1_d7(troot, RELEASE, check_existing_subseals=True)
        assert ok is True, (row["id"], bad, checks)
