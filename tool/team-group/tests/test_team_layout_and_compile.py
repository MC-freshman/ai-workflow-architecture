# -*- coding: utf-8 -*-
"""Post-Map-78 team-group tests: update_team._compile_team_def & live 9 self-contained teams."""
from __future__ import annotations

import copy
import json
from pathlib import Path
import re
import sys

import pytest
import yaml
from jsonschema import Draft202012Validator

RELEASE = Path(__file__).resolve().parents[1]
TOOL_ROOT = RELEASE.parent
sys.path.insert(0, str(RELEASE))

import update_team as U  # noqa: E402


EXPECTED_TEAMS = [
    "team-k12-study",
    "team-novel",
    "team-research",
    "team-study",
    "team-sw-dev",
    "team-topic-scout",
    "team-wfat-architecture-review",
    "team-wfat-data-science",
    "team-wfat-game-production",
    "team-wfat-llm-app",
    "team-wfat-security-audit",
    "team-wfat-tech-research",
]


def test_compile_team_def_deterministic_for_sw_dev():
    team_path = TOOL_ROOT / "team-sw-dev" / "team.yaml"
    base = yaml.safe_load(team_path.read_text(encoding="utf-8-sig"))
    wf1, map1, sha1 = U._compile_team_def(base)
    wf2, map2, sha2 = U._compile_team_def(copy.deepcopy(base))
    assert sha1 == sha2
    assert wf1 == wf2
    assert map1 == map2
    assert wf1["maxParallel"] == 1
    assert wf1["requiredStages"] == ["INTAKE", "CLOSURE"]
    assert wf1["scenarios"] == {"default": {"summary": "compiled from team sw-dev"}}
    assert wf1["defaultScenario"] == "default"
    assert [s["id"] for s in wf1["stages"]] == [
        "INTAKE", "FANOUT_1", "SYNTHESIS", "ARCHITECT", "FANOUT_2", "REVIEW", "CLOSURE"
    ]
    assert map1["budget"]["maxRepair"] == 3
    assert map1["canWrite"]["implement"] is True
    assert map1["canWrite"]["audit"] is False


def test_compile_team_def_minimal_single_role_without_version():
    team_def = {
        "schema": "ai-team/v1",
        "id": "team-mini",
        "displayName": "Mini",
        "roles": [{"name": "solo", "agent": "solo-agent", "tools": []}],
        "graph": [{"stage": "INTAKE"}, {"stage": "WORK"}, {"stage": "CLOSURE"}],
        "budget": {"perStage": 1000, "total": 5000, "maxRepair": 0, "warnAtPercent": 80},
    }
    schema = json.loads((RELEASE / "schemas" / "team.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(schema).validate(team_def)
    wf, map_, sha = U._compile_team_def(team_def)
    assert len(sha) == 64
    assert wf["roles"] == ["orchestrator", "solo"]
    assert "version" not in wf


def test_live_team_registry_and_nine_self_contained_teams():
    reg_path = RELEASE / "registry.json"
    reg = json.loads(reg_path.read_text(encoding="utf-8"))
    reg_schema = json.loads((RELEASE / "schemas" / "team-registry.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator(reg_schema).validate(reg)
    ids = sorted(row["id"] for row in reg["teams"])
    assert ids == EXPECTED_TEAMS
    assert all(row["state"] == "active" and row["enabled"] is True for row in reg["teams"])

    # Fourth table must NOT be sealed inside team-group/SHA256SUMS
    tg_sums = (RELEASE / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert not any(line.split("  ", 1)[1] == "registry.json" for line in tg_sums if "  " in line)

    src_schema = json.loads((RELEASE / "schemas" / "workflow-source.schema.json").read_text(encoding="utf-8"))
    for row in reg["teams"]:
        troot = TOOL_ROOT / row["path"]
        assert troot.is_dir()
        team = yaml.safe_load((troot / "team.yaml").read_text(encoding="utf-8-sig"))
        expected_peers = sorted({r["agent"] for r in team["roles"]})
        pl = json.loads((troot / "peer-lock.json").read_text(encoding="utf-8"))
        assert pl == {"schema": "ai-peer-lock/v2", "peers": expected_peers}
        actual_embedded = sorted(p.name for p in (troot / "agents").iterdir() if p.is_dir())
        assert actual_embedded == expected_peers
        src = json.loads((troot / "SOURCE.json").read_text(encoding="utf-8"))
        Draft202012Validator(src_schema).validate(src)
        assert set(src.keys()) == {"schema", "derivedFrom", "compiledSha256"}
        if row["id"].startswith("team-wfat-"):
            smap = json.loads((troot / "stage-map.json").read_text(encoding="utf-8"))
            assert smap["teamDisplayName"].startswith("wfat ")
            assert all(re.search(r"[\u4e00-\u9fff]", d["displayName"]) for d in smap["roleDetails"].values())
