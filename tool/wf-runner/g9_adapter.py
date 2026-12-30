# -*- coding: utf-8 -*-
"""v2 engine G9 observation hook adapter (S0 non-blocking, #147/#150/#155).

Naming disambiguation (#155):
- Distinct from host-side P2-9 pre-merge G9 gate (#150, pause-on-ERROR).
- Never passes --enforce or --report-only.
- REVIEW never calls G9 and emits no "unmapped-pending-150" record.
- CLOSURE with zero readable child runs short-circuits MISSING_CHILD_RUN before invoking script.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import g_gates

CHECK_SCRIPT = Path(__file__).resolve().parent / "checks" / "g9_receipt_check.py"


def _raw_file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _input_envelope(node_id: str, items: Dict[str, Any]) -> Dict[str, Any]:
    raw = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return {
        "schema": "ai-gate-input-envelope/v2",
        "gateId": "G9",
        "nodeId": node_id,
        "inputSha256": hashlib.sha256(raw).hexdigest(),
        "items": items,
    }


def observe_stage(
    parent_run_root: Path,
    node_id: str,
    child_run_dir: Path,
    expected_parent_run_id: Optional[str],
    stage_skills_path: Path,
    catalog_snapshot: Optional[Path] = None,
    team_root: Optional[Path] = None,
    skills_root: Optional[Path] = None,
    host_invocation_logs: Optional[List[Path]] = None,
    timeout: int = 30,
    expect_null_parent_run_id: bool = False,
) -> Dict[str, Any]:
    if bool(expected_parent_run_id) == bool(expect_null_parent_run_id):
        raise ValueError("INVALID_ARGS: supply exactly one of expected_parent_run_id or expect_null_parent_run_id=True")
    lock_path = Path(child_run_dir) / "run-lock.json"
    raw_lock_sha = _raw_file_sha256(lock_path) if lock_path.is_file() else ""
    in_env = _input_envelope(node_id, {
        "mode": "stage",
        "childRunId": Path(child_run_dir).name,
        "childRunLockFileSha256": raw_lock_sha,
    })
    g_gates.write_gate_cas(parent_run_root, in_env)
    parent_flag = ["--expect-null-parent-run-id"] if expect_null_parent_run_id else ["--expected-parent-run-id", str(expected_parent_run_id)]
    argv = [
        sys.executable, "-B", str(CHECK_SCRIPT),
        "--run-dir", str(child_run_dir),
        "--expected-stage", node_id,
        *parent_flag,
        "--child-run-lock-sha256", raw_lock_sha,
        "--stage-skills", str(stage_skills_path),
    ]
    if catalog_snapshot is not None:
        argv += ["--catalog-snapshot", str(catalog_snapshot)]
    if team_root is not None:
        argv += ["--team-root", str(team_root)]
    if skills_root is not None:
        argv += ["--skills-root", str(skills_root)]
    for log_p in (host_invocation_logs or []):
        argv += ["--host-invocation-log", str(log_p)]
    return _run_check(parent_run_root, node_id, in_env["inputSha256"], "stage-report", argv, timeout)


def observe_closure(
    parent_run_root: Path,
    node_id: str,
    child_run_dirs: List[Path],
    closure_candidate: Optional[Path] = None,
    timeout: int = 30,
) -> Dict[str, Any]:
    readable = [Path(d) for d in (child_run_dirs or []) if Path(d).is_dir()]
    in_env = _input_envelope(node_id, {
        "mode": "closure",
        "childRunIds": sorted(d.name for d in readable),
    })
    g_gates.write_gate_cas(parent_run_root, in_env)
    if not readable:
        obs = {
            "schema": "ai-g9-observation/v1",
            "gateId": "G9",
            "nodeId": node_id,
            "inputSha256": in_env["inputSha256"],
            "runStatus": "ok",
            "sourceStatus": "missing-child-run",
            "failures": ["MISSING_CHILD_RUN"],
            "errorCodes": [],
        }
        err = g_gates.validate_g9_observation(obs)
        if err:
            raise ValueError(err)
        ref = g_gates.write_gate_cas(parent_run_root, obs)
        return {"observation": obs, "ref": ref}

    argv = [
        sys.executable, "-B", str(CHECK_SCRIPT),
        "--closure",
        "--parent-run-dir", str(parent_run_root),
    ]
    for d in readable:
        argv += ["--child-run-dir", str(d)]
    if closure_candidate is not None:
        argv += ["--closure-candidate", str(closure_candidate)]
    return _run_check(parent_run_root, node_id, in_env["inputSha256"], "closure-report", argv, timeout)


def _run_check(parent_run_root: Path, node_id: str, input_sha: str, source_status: str, argv: List[str], timeout: int) -> Dict[str, Any]:
    env = {"PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1", "PATH": os.environ.get("PATH", ""), "SystemRoot": os.environ.get("SystemRoot", "")}
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        obs = {
            "schema": "ai-g9-observation/v1",
            "gateId": "G9",
            "nodeId": node_id,
            "inputSha256": input_sha,
            "runStatus": "error",
            "sourceStatus": "exec-error",
            "failures": [],
            "errorCodes": [type(exc).__name__],
        }
        ref = g_gates.write_gate_cas(parent_run_root, obs)
        return {"observation": obs, "ref": ref}
    if proc.returncode != 0:
        obs = {
            "schema": "ai-g9-observation/v1",
            "gateId": "G9",
            "nodeId": node_id,
            "inputSha256": input_sha,
            "runStatus": "error",
            "sourceStatus": "exec-error",
            "failures": [],
            "errorCodes": [f"G9_RC_{proc.returncode}"],
        }
        ref = g_gates.write_gate_cas(parent_run_root, obs)
        return {"observation": obs, "ref": ref}
    try:
        report = json.loads(proc.stdout)
    except ValueError:
        obs = {
            "schema": "ai-g9-observation/v1",
            "gateId": "G9",
            "nodeId": node_id,
            "inputSha256": input_sha,
            "runStatus": "error",
            "sourceStatus": "exec-error",
            "failures": [],
            "errorCodes": ["G9_BAD_JSON"],
        }
        ref = g_gates.write_gate_cas(parent_run_root, obs)
        return {"observation": obs, "ref": ref}
    obs = {
        "schema": "ai-g9-observation/v1",
        "gateId": "G9",
        "nodeId": node_id,
        "inputSha256": input_sha,
        "runStatus": "ok",
        "sourceStatus": source_status,
        "failures": list(report.get("failures") or []),
        "errorCodes": [],
        "report": report,
    }
    err = g_gates.validate_g9_observation(obs)
    if err:
        raise ValueError(err)
    ref = g_gates.write_gate_cas(parent_run_root, obs)
    return {"observation": obs, "ref": ref}
