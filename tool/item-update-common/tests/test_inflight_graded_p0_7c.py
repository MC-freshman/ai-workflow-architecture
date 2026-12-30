# -*- coding: utf-8 -*-
"""Tests for #142 P0-7c: graded IN_FLIGHT gating and legacy cmd_team anti-penetration gate."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

COMMON_ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("iuc_inflight_p0_7c", COMMON_ROOT / "inflight.py")
inflight_mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(inflight_mod)


def test_graded_inflight_update_recompile_vs_delete(tmp_path: Path):
    def fake_isolated_clean(_repo, plat, _kind, _ident):
        if plat == "doubao":
            return {
                "ok": True,
                "platform": "doubao",
                "runs": [{"runId": "r-iso", "status": "running", "isolated": True, "storeOk": True, "legacyCmdTeamRisk": False}],
                "mismatches": [],
            }
        return {"ok": True, "platform": plat, "runs": [], "mismatches": []}

    # update & recompile allow isolated+storeOk run with legacyCmdTeamRisk=False
    for op in ("update", "recompile"):
        res = inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], query_fn=fake_isolated_clean, operation=op)
        assert res["result"] == "pass"
        assert res["isolatedRunIds"] == ["r-iso"]

    # delete ALWAYS blocks even isolated+storeOk runs unless force=True
    with pytest.raises(inflight_mod.InFlightError) as ei:
        inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], query_fn=fake_isolated_clean, operation="delete")
    assert ei.value.code == "IN_FLIGHT"
    assert ei.value.run_ids == ["r-iso"]

    forced_del = inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], force=True, query_fn=fake_isolated_clean, operation="delete")
    assert forced_del["detail"].startswith("forced: runIds=r-iso")


def test_legacy_cmd_team_anti_penetration_gate_defaults_on(tmp_path: Path):
    def fake_legacy_risk(_repo, plat, _kind, _ident):
        return {
            "ok": True,
            "platform": plat,
            "runs": [{"runId": "r-leg", "status": "running", "isolated": True, "storeOk": True, "legacyCmdTeamRisk": True}],
            "mismatches": [],
        }

    # Post #143 Q5 retirement: default legacy_cmd_team_gate=False lets clean isolated run pass
    res = inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], query_fn=fake_legacy_risk, operation="update")
    assert res["result"] == "pass"
    assert res["isolatedRunIds"] == ["r-leg"]

    # Explicit opt-in legacy_cmd_team_gate=True still blocks when requested
    with pytest.raises(inflight_mod.InFlightError) as ei:
        inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], query_fn=fake_legacy_risk, operation="update", legacy_cmd_team_gate=True)
    assert ei.value.run_ids == ["r-leg"]


def test_mismatches_block_and_record_on_force(tmp_path: Path):
    def fake_mismatch(_repo, plat, _kind, _ident):
        return {
            "ok": False,
            "platform": plat,
            "runs": [],
            "mismatches": [{"kind": "db-run-missing-lock", "runId": "ghost-1", "dbStatus": "running"}],
        }

    with pytest.raises(inflight_mod.InFlightError) as ei:
        inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], query_fn=fake_mismatch)
    assert ei.value.mismatches[0]["kind"] == "db-run-missing-lock"

    forced = inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["doubao"], force=True, query_fn=fake_mismatch)
    assert forced["mismatches"][0]["runId"] == "ghost-1"


def test_default_query_runner_preserves_structured_mismatches_on_nonzero_exit(tmp_path: Path):
    fake_proc = SimpleNamespace(
        returncode=1,
        stdout=json.dumps({"ok": False, "platform": "doubao", "runs": [], "mismatches": [{"kind": "status-drift", "runId": "r1"}]}),
        stderr="",
    )
    with mock.patch("subprocess.run", return_value=fake_proc):
        payload = inflight_mod._default_query_runner(tmp_path, "doubao", "workflow", "team-demo", scope="global", embedded_parent="team-demo", runs_root="doubao/runtime/runs")
    assert payload["ok"] is False
    assert payload["mismatches"][0]["kind"] == "status-drift"
