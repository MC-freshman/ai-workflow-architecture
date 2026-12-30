# -*- coding: utf-8 -*-
"""Focused tests for #155 S-05 (wf-runner 0.18.0)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from unittest import mock

import pytest
from jsonschema import Draft202012Validator

RUNNER = Path(__file__).resolve().parents[1]
REPO = RUNNER.parents[1]
LINT_SCHEMAS = REPO / "tool" / "repo-lint" / "schemas"
if str(RUNNER) not in sys.path:
    sys.path.insert(0, str(RUNNER))

import audit_views
import compile_graph as cg
import g9_adapter
import g_gates
import gate_exec
import sandbox
import v2_runtime
from engine import Engine
from runtime_core import Rejected


def test_s05_g_gates_parity_with_repo_lint_schemas():
    hex64 = "a" * 64
    in_env = {"schema": "ai-gate-input-envelope/v2", "gateId": "G3", "nodeId": "WORK", "inputSha256": hex64, "items": []}
    out_ok = {"schema": "ai-gate-envelope/v2", "gateId": "G3", "verdict": "pass", "inputSha256": hex64, "failures": []}
    out_bad = {"schema": "ai-gate-envelope/v2", "gateId": "G3", "verdict": "pass", "inputSha256": hex64, "failures": [{"code": "X", "blocking": True, "evidenceRef": {"path": "a", "sha256": hex64, "size": 1}}]}
    bm_ok = {"schema": "ai-blind-manifest/v2", "runId": "r1", "nodeId": "REVIEW", "attempt": 1, "promptSha256": hex64, "channels": [], "memoryRecall": {"declared": False}}
    obs_ok = {"schema": "ai-g9-observation/v1", "gateId": "G9", "nodeId": "CLOSURE", "inputSha256": hex64, "runStatus": "ok", "sourceStatus": "missing-child-run", "failures": ["MISSING_CHILD_RUN"], "errorCodes": []}

    pairs = [
        ("ai-gate-input-envelope-v2.schema.json", g_gates.validate_gate_input_envelope, in_env, True),
        ("ai-gate-envelope-v2.schema.json", g_gates.validate_gate_envelope, out_ok, True),
        ("ai-gate-envelope-v2.schema.json", g_gates.validate_gate_envelope, out_bad, False),
        ("ai-blind-manifest-v2.schema.json", g_gates.validate_blind_manifest, bm_ok, True),
        ("ai-g9-observation-v1.schema.json", g_gates.validate_g9_observation, obs_ok, True),
    ]
    for sname, fn, doc, expected in pairs:
        schema = json.loads((LINT_SCHEMAS / sname).read_text(encoding="utf-8"))
        js_ok = len(list(Draft202012Validator(schema).iter_errors(doc))) == 0
        py_ok = fn(doc) is None
        assert js_ok == expected == py_ok, (sname, js_ok, py_ok)


def test_s05_g9_adapter_short_circuits_missing_child_run(tmp_path):
    res = g9_adapter.observe_closure(tmp_path, "CLOSURE", [], None)
    obs = res["observation"]
    assert obs["runStatus"] == "ok"
    assert obs["sourceStatus"] == "missing-child-run"
    assert obs["failures"] == ["MISSING_CHILD_RUN"]
    assert obs["errorCodes"] == []
    assert (tmp_path / res["ref"]["path"]).is_file()


def test_s05_g9_check_matches_source_copy():
    src = REPO / "测试集" / "team-quality-gates" / "g9_receipt_check.py"
    dst = RUNNER / "checks" / "g9_receipt_check.py"
    assert hashlib.sha256(src.read_bytes()).hexdigest() == hashlib.sha256(dst.read_bytes()).hexdigest()


def test_s05_compile_graph_d8_and_output_schema_and_cond_uniq(tmp_path):
    base = {
        "schema": "ai-team-graph/v2",
        "workflowId": "demo-wf",
        "workflowVersion": "1.0.0",
        "entry": "A",
        "roles": [{"name": "r", "tools": ["repo-read"], "canWrite": False}],
        "channels": {"c_str": {"type": "string", "reducer": "last_value"}, "c_arr": {"type": "array", "reducer": "append_unique"}},
        "nodes": [
            {"id": "A", "kind": "prompt", "worker": "r", "reads": ["c_str"], "writes": ["c_arr"], "sideEffect": "none", "forkPolicy": "allow"},
        ],
        "edges": [],
        "conditionalEdges": [],
        "limits": {"maxSupersteps": 5, "repeatLimit": 2},
        "interruptTargets": {},
    }
    # D8: non-array fanoutFrom.channel -> GraphCompileError INVALID_REQUEST (no ACL_DENY prefix)
    g1 = json.loads(json.dumps(base))
    g1["nodes"][0]["fanoutFrom"] = {"channel": "c_str", "pointer": "", "maxFanout": 2, "itemChannel": "it", "failurePolicy": "fail-fast"}
    with pytest.raises(cg.GraphCompileError) as e1:
        cg.compile_graph(g1)
    assert e1.value.code == "INVALID_REQUEST"
    assert not e1.value.message.startswith("ACL_DENY[")

    # output-schema without node.outputs must be rejected
    g2 = json.loads(json.dumps(base))
    g2["gates"] = {"g-out": {"type": "output-schema", "schema": "schemas/out.json"}}
    g2["nodes"][0]["gates"] = ["g-out"]
    with pytest.raises(cg.GraphCompileError) as e2:
        cg.compile_graph(g2)
    assert e2.value.code == "INVALID_REQUEST"

    # duplicate conditionalEdges.from must be rejected
    g3 = json.loads(json.dumps(base))
    g3["conditionalEdges"] = [
        {"from": "A", "cases": [], "default": {"to": "$end", "edgeKind": "forward"}},
        {"from": "A", "cases": [], "default": {"to": "$end", "edgeKind": "forward"}},
    ]
    with pytest.raises(cg.GraphCompileError) as e3:
        cg.compile_graph(g3)
    assert e3.value.code == "INVALID_REQUEST"

    # collect_refs picks up schema file hashes
    sp = tmp_path / "schemas" / "out.json"
    sp.parent.mkdir(parents=True)
    sp.write_text("{}", encoding="utf-8")
    g4 = json.loads(json.dumps(base))
    g4["nodes"][0]["outputs"] = "schemas/out.json"
    refs = cg.collect_refs(g4, tmp_path)
    assert refs == [{"path": "schemas/out.json", "sha256": hashlib.sha256(b"{}").hexdigest()}]


def test_s05_gate_exec_missing_sha256_and_oserror(tmp_path):
    class _Col:
        def add(self, _):
            return None

    with pytest.raises(Rejected) as e1:
        gate_exec.evaluate(None, tmp_path, tmp_path, {"type": "hash", "entries": [{"target": "work:a"}]}, "evidence/S1/1/", "g1", lambda *a: None)
    assert e1.value.code == "GATE_FAILED"

    with mock.patch("gate_exec.subprocess.run", side_effect=OSError("boom")):
        ev_dir = tmp_path / "evidence/S1/1"
        ev_dir.mkdir(parents=True, exist_ok=True)
        class _C:
            def hash(self, v):
                return "0" * 64
            def canonical(self, v):
                return json.dumps(v, sort_keys=True).encode("utf-8")
        with pytest.raises(Rejected) as e2:
            gate_exec.evaluate(_C(), tmp_path, tmp_path, {"type": "process", "argv": ["x.py"], "expectArtifacts": []}, "evidence/S1/1/", "g-p", lambda *a: None, execution_identity={"runId": "r", "stageId": "S1", "attempt": 1, "gateId": "g-p", "inputSha256": "0" * 64, "outputManifestSha256": "0" * 64})
        assert e2.value.code == "GATE_FAILED"


def test_s05_sandbox_popen_oserror_sealed(tmp_path):
    rel = tmp_path / "rel"
    rel.mkdir()
    (rel / "entry.py").write_text("pass\n", encoding="utf-8")
    seal_m = tmp_path / "seal.json"
    seal_m.write_bytes(b"{}")
    seal_d = hashlib.sha256(b"{}").hexdigest()
    with mock.patch("sandbox._validated", side_effect=lambda b: b), \
         mock.patch("sandbox.linux", side_effect=lambda p, _b: str(p)), \
         mock.patch("sandbox.shared_binds", return_value=[]), \
         mock.patch("sandbox._launch_command", return_value=["no-such-bin"]), \
         mock.patch("sandbox.subprocess.Popen", side_effect=OSError("no exec")):
        with pytest.raises(Rejected) as e:
            sandbox.start_script(rel, "entry.py", [], tmp_path / "work", tmp_path / "env", tmp_path / "att", backend={"kind": "host"}, seal_manifest=seal_m, seal_digest=seal_d)
    assert e.value.code == "CAPABILITY_UNAVAILABLE"


def test_s05_audit_views_absent_ro_and_no_p1_p3():
    rr = REPO / "codex" / "runtime" / "tmp" / "s05-absent-runs"
    res_t = audit_views.build_trace_view("codex", "no-such-run", runs_root=rr, projection="narrow")
    assert res_t["ok"] is True and res_t["storeStatus"] == "absent"
    res_m = audit_views.build_metrics_view("codex", runs_root=rr, projection="narrow")
    assert res_m["ok"] is True and res_m["storeStatus"] == "absent"
    assert not rr.exists()
    for doc in (res_t, res_m):
        raw = json.dumps(doc, ensure_ascii=False)
        assert not audit_views.P1_RE.search(raw)
        assert not audit_views.P3_WIN_RE.search(raw)


def test_s05_v2_runtime_is_v2_graph_strict():
    assert v2_runtime.is_v2_graph({"schemaVersion": "ai-run-lock/v1.5", "execution": {"graphHashKind": "ai-expanded-graph/v2"}}) is True
    assert v2_runtime.is_v2_graph({"schemaVersion": "ai-run-lock/v1.5", "execution": {"graphHashKind": "ai-expanded-graph/v1"}}) is False
    assert v2_runtime.is_v2_graph({"schemaVersion": "ai-run-lock/v1.5", "execution": {}}) is False
    assert v2_runtime.is_v2_graph({"schemaVersion": "ai-run-lock/v1.5", "execution": {"graphHashKind": "ai-team-graph/v2"}}) is False


def test_s05_g9_adapter_expect_null_parent_validation(tmp_path):
    ss = tmp_path / "stage-skills.json"
    ss.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="INVALID_ARGS"):
        g9_adapter.observe_stage(tmp_path, "BUILD", tmp_path / "child", "p1", ss, expect_null_parent_run_id=True)
    with pytest.raises(ValueError, match="INVALID_ARGS"):
        g9_adapter.observe_stage(tmp_path, "BUILD", tmp_path / "child", None, ss, expect_null_parent_run_id=False)
