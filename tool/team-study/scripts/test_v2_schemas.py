#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Positive and negative contract tests for all 10 team-study v2 JSON schemas."""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas" / "v2"
EXPECTED = [
    "run-profile-v2.schema.json",
    "outcome-contract-v2.schema.json",
    "learner-profile-v2.schema.json",
    "mistake-ledger-v2.schema.json",
    "fsrs-queue-v2.schema.json",
    "calibration-log-v2.schema.json",
    "attempt-gate-v2.schema.json",
    "guard-audit-v2.schema.json",
    "decisions-log-v2.schema.json",
    "closure-v2.schema.json",
]


def _load(name: str):
    return json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))


def _validator(name: str):
    schema = _load(name)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def _errors(name: str, doc) -> list:
    return list(_validator(name).iter_errors(doc))


def _valid(name: str, doc) -> None:
    errs = _errors(name, doc)
    assert not errs, "%s unexpectedly invalid: %s" % (name, [e.message for e in errs])


def _invalid(name: str, doc, needle: str | None = None) -> None:
    errs = _errors(name, doc)
    assert errs, "%s unexpectedly accepted: %s" % (name, doc)
    if needle is not None:
        assert any(needle in e.message for e in errs), [e.message for e in errs]


def test_all_ten_schemas_present_and_meta_valid():
    names = sorted(p.name for p in SCHEMA_DIR.glob("*.json"))
    assert names == sorted(EXPECTED)
    for name in EXPECTED:
        schema = _load(name)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        Draft202012Validator.check_schema(schema)


def _run_profile():
    return {
        "schema": "ai-study-run-profile/v2",
        "track": "grad-exam",
        "constraintProfile": "standard",
        "learnerLevel": "novice",
        "zeroBaseOverrideAllowed": True,
        "optionalRoles": {
            "workedExampleFading": True,
            "pearPrototype": True,
            "timedMock": True,
            "visualNotes": True,
            "docPackage": True,
            "scoreAnalytics": True,
        },
        "optionalSkills": {"mode": "default-required", "disabled": []},
        "safetyRiskTriggers": [],
        "skippedOptionalRoles": [],
    }


def test_run_profile_v2():
    name = "run-profile-v2.schema.json"
    doc = _run_profile()
    _valid(name, doc)
    for track in ("university-course", "grad-exam", "tech-self-study", "certification"):
        d = copy.deepcopy(doc)
        d["track"] = track
        _valid(name, d)

    bad = copy.deepcopy(doc)
    bad["track"] = "kindergarten"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["constraintProfile"] = "turbo"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["learnerLevel"] = "expert"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    del bad["zeroBaseOverrideAllowed"]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["safetyRiskTriggers"] = ["unknown-trigger"]
    _invalid(name, bad)


def _outcome_contract():
    return {
        "schema": "ai-study-outcome-contract/v2",
        "track": "certification",
        "goalStatement": "三门科目一次通过并能在新题上迁移",
        "deltaS": {"s0": "会基础概念", "s1": "能独立解综合题", "gap": "综合迁移与时间分配"},
        "hardFloors": [
            "attempt-first-gate",
            "no-leaked-answer",
            "earned-levels",
            "gap-ledger-two-demos",
            "fsrs-memory-queue",
        ],
        "binaryAcceptance": [
            {"id": "ACC-1", "criterion": "盲测正确率不低于80%", "checkMethod": "闭卷限时模考计分"}
        ],
        "nonGoals": ["不求覆盖考纲外扩展"],
        "antiExamples": ["直接给答案代替尝试"],
        "optedOutSkills": [],
        "skippedOptionalRoles": [],
    }


def test_outcome_contract_v2():
    name = "outcome-contract-v2.schema.json"
    doc = _outcome_contract()
    _valid(name, doc)
    bad = copy.deepcopy(doc)
    bad["track"] = "other"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["hardFloors"] = ["attempt-first-gate"]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["binaryAcceptance"] = []
    _invalid(name, bad)


def _learner_profile():
    return {
        "schema": "ai-learner-profile/v2",
        "track": "university-course",
        "learnerLevel": "novice",
        "currentRound": 1,
        "currentPhase": "diagnose",
        "skillMap": [
            {"subskillId": "limit-definition", "label": "极限定义", "level": 1, "isFocus": True,
             "evidence": ["诊断题1"]}
        ],
        "confirmedPriorKnowledge": [
            {"item": "高中函数基础", "confirmation": "learner-stated", "depth": "会求简单极限"}
        ],
        "deltaS": {"s0": "会高中函数", "s1": "能证明数列极限", "gap": "epsilon-N 语言"},
        "gapLedger": [
            {"id": "G-001", "gap": "混淆极限与函数值", "status": "open", "spacedDemoCount": 0}
        ],
        "conceptLedger": [
            {"concept": "数列极限", "status": "taught-unverified", "firstTaught": "u1/l1",
             "lastTouched": "u1/l1"}
        ],
        "learningRecords": [
            {"id": "LR-0001", "title": "确认零点存在定理基础", "summary": "能复述条件并指出不连续反例"}
        ],
        "updatedAt": "2026-12-30T08:00:00+00:00",
    }


def test_learner_profile_v2():
    name = "learner-profile-v2.schema.json"
    doc = _learner_profile()
    _valid(name, doc)
    bad = copy.deepcopy(doc)
    bad["skillMap"][0]["level"] = 6
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["deltaS"] = {"s0": "a", "s1": "b"}
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["learningRecords"][0]["id"] = "LR-1"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["gapLedger"][0]["status"] = "resolved"
    bad["gapLedger"][0]["spacedDemoCount"] = 1
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["conceptLedger"][0]["status"] = "done"
    _invalid(name, bad)


def _mistake_ledger():
    return {
        "schema": "ai-mistake-ledger/v2",
        "entries": [
            {
                "id": "M-001",
                "topic": "极限证明",
                "errorClass": "P",
                "missedRubricPoints": ["未写出 epsilon 的任意性", "缺少转折步骤分"],
                "status": "open",
                "spacedDemoCount": 0,
                "detectedAt": "2026-12-30T08:00:00+00:00",
            }
        ],
    }


def test_mistake_ledger_v2():
    name = "mistake-ledger-v2.schema.json"
    doc = _mistake_ledger()
    _valid(name, doc)

    resolved = copy.deepcopy(doc)
    resolved["entries"][0]["status"] = "resolved"
    resolved["entries"][0]["spacedDemoCount"] = 2
    _valid(name, resolved)

    # Schema-enforced rule: resolved requires >=2 spaced demonstrations.
    bad = copy.deepcopy(resolved)
    bad["entries"][0]["spacedDemoCount"] = 1
    _invalid(name, bad)

    bad = copy.deepcopy(doc)
    bad["entries"][0]["errorClass"] = "粗心"
    _invalid(name, bad)

    bad = copy.deepcopy(doc)
    bad["entries"][0]["errorClass"] = "C"
    bad["entries"][0]["status"] = "resolved"
    bad["entries"][0]["spacedDemoCount"] = 1
    _invalid(name, bad)


def _fsrs_queue():
    return {
        "schema": "ai-fsrs-queue/v2",
        "algorithm": "FSRS-6.3.5",
        "desiredRetention": 0.9,
        "enableFuzzing": False,
        "cards": [
            {
                "id": "c1",
                "topic": "极限定义",
                "source": "concept",
                "cardId": 12345,
                "state": "review",
                "step": None,
                "difficulty": 5.1,
                "stability": 8.2956,
                "retrievability": 0.93,
                "due": "2026-01-09T00:00:00+00:00",
                "lastReview": "2026-01-01T00:00:00+00:00",
                "ratingHistory": [{"rating": "easy", "at": "2026-01-01T00:00:00+00:00"}],
            }
        ],
    }


def test_fsrs_queue_v2():
    name = "fsrs-queue-v2.schema.json"
    doc = _fsrs_queue()
    _valid(name, doc)
    bad = copy.deepcopy(doc)
    bad["cards"][0]["source"] = "other"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["cards"][0]["state"] = "graduated"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["cards"][0]["retrievability"] = 1.2
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["algorithm"] = "SM-2"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["cards"][0]["ratingHistory"][0]["rating"] = "perfect"
    _invalid(name, bad)


def _calibration():
    return {
        "schema": "ai-calibration-log/v2",
        "entries": [
            {
                "id": "CAL-001",
                "itemRef": "mock-2026-12-30-q3",
                "predictedConfidence": 80,
                "actualScore": 50,
                "calibrationDelta": -30,
                "recordedAt": "2026-12-30T08:00:00+00:00",
            }
        ],
    }


def test_calibration_log_v2():
    name = "calibration-log-v2.schema.json"
    doc = _calibration()
    _valid(name, doc)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["predictedConfidence"] = 101
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["actualScore"] = -1
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["calibrationDelta"] = 200
    _invalid(name, bad)


def _attempt_gate():
    return {
        "schema": "ai-attempt-gate/v2",
        "itemId": "item-1",
        "originalItemRef": "pretest/q1",
        "attemptSubmitted": True,
        "zeroBaseOverride": False,
        "returnToOriginalRequired": False,
    }


def test_attempt_gate_v2():
    name = "attempt-gate-v2.schema.json"
    base = _attempt_gate()
    _valid(name, base)

    override = copy.deepcopy(base)
    override.update({"attemptSubmitted": False, "zeroBaseOverride": True,
                     "returnToOriginalRequired": True})
    _valid(name, override)

    # Empty attempt without an approved zero-base override must fail.
    empty = copy.deepcopy(base)
    empty.update({"attemptSubmitted": False, "zeroBaseOverride": False,
                  "returnToOriginalRequired": False})
    _invalid(name, empty)

    # Zero-base override must require returning to the original item.
    bad = copy.deepcopy(override)
    bad["returnToOriginalRequired"] = False
    _invalid(name, bad)

    bad = copy.deepcopy(override)
    del bad["returnToOriginalRequired"]
    _invalid(name, bad)

    bad = copy.deepcopy(base)
    bad["attemptSubmitted"] = "yes"
    _invalid(name, bad)


def _guard_audit():
    return {
        "schema": "ai-guard-audit/v2",
        "verdict": "pass",
        "leakedDirectAnswer": False,
        "sycophancyDetected": False,
        "prematureGapClose": False,
        "cheatingRequest": False,
        "findings": [],
    }


def test_guard_audit_v2():
    name = "guard-audit-v2.schema.json"
    doc = _guard_audit()
    _valid(name, doc)

    repair = copy.deepcopy(doc)
    repair["verdict"] = "repair"
    repair["leakedDirectAnswer"] = True
    repair["findings"] = [
        {"code": "LEAKED_DIRECT_ANSWER", "severity": "high", "evidence": "SOCRATIC_LOOP 给出了完整答案"}
    ]
    _valid(name, repair)

    stop = copy.deepcopy(doc)
    stop["verdict"] = "safety-stop"
    stop["cheatingRequest"] = True
    stop["findings"] = [
        {"code": "CHEATING_REQUEST", "severity": "critical", "evidence": "要求代写正在进行的在线考试"}
    ]
    _valid(name, stop)

    # pass cannot coexist with any anti-offloading flag, nor with findings.
    bad = copy.deepcopy(doc)
    bad["leakedDirectAnswer"] = True
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["sycophancyDetected"] = True
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["prematureGapClose"] = True
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["findings"] = [
        {"code": "NOTE", "severity": "low", "evidence": "minor"}
    ]
    _invalid(name, bad)

    # Cheating must route to safety-stop, not a repairable pass.
    bad = copy.deepcopy(stop)
    bad["verdict"] = "repair"
    _invalid(name, bad)

    bad = copy.deepcopy(doc)
    bad["verdict"] = "banana"
    _invalid(name, bad)


def _decisions_log():
    return {
        "schema": "ai-decisions-log/v2",
        "entries": [
            {
                "id": "D-001",
                "timestamp": "2026-12-30T08:00:00+00:00",
                "sourceNode": "ROI_FILTER",
                "decision": "只学最小够用的极限证明模块",
                "rationale": "目标岗位不要求测度论，时间有限",
                "reversible": True,
                "autoApproved": True,
                "alternativesRejected": ["跳过极限", "学完整实分析"],
                "roiVerdict": "minimal-sufficient",
            }
        ],
    }


def test_decisions_log_v2():
    name = "decisions-log-v2.schema.json"
    doc = _decisions_log()
    _valid(name, doc)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["autoApproved"] = True
    bad["entries"][0]["reversible"] = False
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["sourceNode"] = "roi_filter"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["decision"] = "ok"
    _invalid(name, bad)


def _closure():
    return {
        "schema": "ai-team-closure/v2",
        "scenario": "default",
        "expandedGraphSha256": "a" * 64,
        "graphHashKind": "ai-expanded-graph/v2",
        "plannedNodes": ["AUTO_INTAKE", "CLOSURE"],
        "completedNodes": ["AUTO_INTAKE", "CLOSURE"],
        "peerRuns": [],
        "resultSha256": "b" * 64,
        "status": "succeeded",
        "learningRecords": [
            {"id": "LR-0001", "title": "确认极限定义", "summary": "能独立写出 epsilon-N 定义"}
        ],
        "nextFsrsDueCount": 3,
        "openGapsRemaining": 1,
        "calibrationBrierOrBias": 0.08,
    }


def test_closure_v2():
    name = "closure-v2.schema.json"
    doc = _closure()
    _valid(name, doc)
    for key in ("learningRecords", "nextFsrsDueCount", "openGapsRemaining",
                "calibrationBrierOrBias", "plannedNodes", "peerRuns"):
        bad = copy.deepcopy(doc)
        del bad[key]
        _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["calibrationBrierOrBias"] = 2
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["status"] = "done"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["learningRecords"][0]["id"] = "0042"
    _invalid(name, bad)
