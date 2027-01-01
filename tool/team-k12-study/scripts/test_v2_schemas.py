#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Positive and negative contract tests for all 13 team-k12-study v2 JSON schemas
plus the zero-dependency consistency checks in scripts/validate_consistency.py.

Every allOf / if / then rule, the `not: {pattern: "粗...心"}` whitespace variants,
RFC3339 date-time patterns, and closure/calibration-log arithmetic and evidence
rules are exercised individually so a weakened schema or script fails this suite.
"""
from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import validate_consistency as VC  # noqa: E402

SCHEMA_DIR = SCRIPTS_DIR.parent / "schemas" / "v2"
EXPECTED = [
    "attempt-gate-v2.schema.json",
    "calibration-log-v2.schema.json",
    "closure-v2.schema.json",
    "decisions-log-v2.schema.json",
    "fsrs-queue-v2.schema.json",
    "guard-audit-v2.schema.json",
    "learner-profile-v2.schema.json",
    "load-check-v2.schema.json",
    "mistake-ledger-v2.schema.json",
    "outcome-contract-v2.schema.json",
    "parent-digest-v2.schema.json",
    "run-profile-v2.schema.json",
    "syllabus-anchor-v2.schema.json",
]

RFC3339_PATTERN = (
    "^(?:[0-9]{4}-(?:0[13578]|1[02])-(?:0[1-9]|[12][0-9]|3[01])"
    "|[0-9]{4}-(?:0[469]|11)-(?:0[1-9]|[12][0-9]|30)"
    "|(?:[0-9]{2}(?:0[48]|[2468][048]|[13579][26])|(?:[02468][048]|[13579][26])00)-02-29"
    "|[0-9]{4}-02-(?:0[1-9]|1[0-9]|2[0-8]))T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]"
    "(?:\\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])$"
)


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


def test_all_thirteen_schemas_present_meta_valid_and_closed_objects():
    names = sorted(p.name for p in SCHEMA_DIR.glob("*.json"))
    assert names == sorted(EXPECTED)
    for name in EXPECTED:
        schema = _load(name)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        assert schema["$id"] == "https://contracts.local/team-k12-study/1.0/" + name
        Draft202012Validator.check_schema(schema)

        def walk(node):
            if isinstance(node, dict):
                if node.get("type") == "object" and "properties" in node:
                    assert node.get("additionalProperties") is False, (name, list(node["properties"]))
                for value in node.values():
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(schema)


def test_every_date_time_field_has_strict_rfc3339_pattern():
    found = []

    def walk(node, path):
        if isinstance(node, dict):
            if node.get("format") == "date-time":
                found.append((path, node.get("pattern")))
            for key, value in node.items():
                walk(value, path + "/" + str(key))
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                walk(item, path + "/" + str(idx))

    for name in EXPECTED:
        walk(_load(name), name)

    assert len(found) == 12
    for path, pattern in found:
        assert pattern == RFC3339_PATTERN, path


# ---------------------------------------------------------------------------
# run-profile-v2
# ---------------------------------------------------------------------------
def _run_profile():
    return {
        "schema": "ai-k12-run-profile/v2",
        "track": "zhongkao-prep",
        "reviewRound": "round-1-foundation",
        "gradeLevel": "grade-9",
        "subject": "math",
        "textbookEdition": "人教版",
        "examRegion": "江苏省",
        "constraintProfile": "standard",
        "learnerLevel": "core",
        "sessionMinutesBudget": 40,
        "optionalRoles": {
            "workedExampleFading": True,
            "modelBreakthrough": True,
            "timedMock": False,
            "visualNotes": True,
            "docPackage": True,
            "scoreAnalytics": True,
            "parentDigest": False,
        },
        "optionalSkills": {"mode": "default-required", "disabled": []},
        "safetyRiskTriggers": [],
        "skippedOptionalRoles": [],
    }


def test_run_profile_v2():
    name = "run-profile-v2.schema.json"
    doc = _run_profile()
    _valid(name, doc)
    for track in ("junior-daily", "senior-daily", "zhongkao-prep", "gaokao-prep"):
        d = copy.deepcopy(doc); d["track"] = track; _valid(name, d)
    for round_ in ("sync", "round-1-foundation", "round-2-special-topic", "round-3-mock-sprint"):
        d = copy.deepcopy(doc); d["reviewRound"] = round_; _valid(name, d)
    for grade in ("grade-7", "grade-8", "grade-9", "grade-10", "grade-11", "grade-12"):
        d = copy.deepcopy(doc); d["gradeLevel"] = grade; _valid(name, d)
    for subject in ("chinese", "math", "english", "physics", "chemistry", "biology",
                    "history", "geography", "politics", "other"):
        d = copy.deepcopy(doc); d["subject"] = subject; _valid(name, d)
    for level in ("foundation", "core", "stretch"):
        d = copy.deepcopy(doc); d["learnerLevel"] = level; _valid(name, d)
    for minutes in (10, 40, 90):
        d = copy.deepcopy(doc); d["sessionMinutesBudget"] = minutes; _valid(name, d)
    for profile in ("standard", "frontier"):
        d = copy.deepcopy(doc); d["constraintProfile"] = profile; _valid(name, d)
    d = copy.deepcopy(doc); d["safetyRiskTriggers"] = ["fatigue-overload"]; _valid(name, d)

    for bad_track in ("primary-school", "gaokao"):
        bad = copy.deepcopy(doc); bad["track"] = bad_track; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["reviewRound"] = "round-4"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["gradeLevel"] = "grade-13"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["gradeLevel"] = "university-1"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["subject"] = "art"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["constraintProfile"] = "turbo"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["learnerLevel"] = "expert"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["sessionMinutesBudget"] = 9; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["sessionMinutesBudget"] = 91; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["sessionMinutesBudget"] = "40"; _invalid(name, bad)
    bad = copy.deepcopy(doc); del bad["optionalRoles"]["parentDigest"]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["optionalRoles"]["extraRole"] = True; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["optionalSkills"]["disabled"] = [{"skillId": "x"}]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["safetyRiskTriggers"] = ["unknown-trigger"]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["schema"] = "ai-study-run-profile/v2"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["extra"] = 1; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["textbookEdition"] = "人"; _invalid(name, bad)
    bad = copy.deepcopy(doc); del bad["sessionMinutesBudget"]; _invalid(name, bad)


# ---------------------------------------------------------------------------
# load-check-v2 (B1/B2: riskFlag/overloadRisk/riskReasons consistency)
# ---------------------------------------------------------------------------
def _load_check(risk=False, overload=False, reasons=None):
    return {
        "schema": "ai-k12-load-check/v2",
        "riskFlag": risk,
        "overloadRisk": overload,
        "energyLevel": "normal",
        "minutesPlanned": 40,
        "riskReasons": [] if reasons is None else reasons,
    }


def test_load_check_v2_risk_rules():
    name = "load-check-v2.schema.json"
    _valid(name, _load_check(False, False, []))
    _valid(name, _load_check(True, True, ["连续熬夜导致过载"]))
    _valid(name, _load_check(True, False, ["学生报告严重焦虑"]))
    ok_note = _load_check(False, False, [])
    ok_note["note"] = "状态良好，可按 40 分钟预算开始"
    ok_note["energyLevel"] = "high"
    _valid(name, ok_note)

    # overloadRisk true must force riskFlag true
    _invalid(name, _load_check(False, True, ["超负荷"]))
    # riskFlag true requires at least one non-empty riskReason
    _invalid(name, _load_check(True, False, []))
    _invalid(name, _load_check(True, True, []))
    _invalid(name, _load_check(True, False, [""]))
    _invalid(name, _load_check(True, False, ["   "]))
    for cf_only in ("\u200b", "\u2060", "\ufeff", "\u200b \ufeff\u3000"):
        _invalid(name, _load_check(True, False, [cf_only]))
    # riskFlag false forbids riskReasons
    _invalid(name, _load_check(False, False, ["无风险却写原因"]))
    _invalid(name, _load_check(False, True, ["超负荷"]))

    bad = _load_check(); bad["energyLevel"] = "medium"; _invalid(name, bad)
    bad = _load_check(); bad["minutesPlanned"] = -1; _invalid(name, bad)
    bad = _load_check(); bad["minutesPlanned"] = 40.5; _invalid(name, bad)
    bad = _load_check(); bad["riskFlag"] = "false"; _invalid(name, bad)
    bad = _load_check(); del bad["riskFlag"]; _invalid(name, bad)
    bad = _load_check(); del bad["riskReasons"]; _invalid(name, bad)
    bad = _load_check(); bad["schema"] = "ai-k12-load-check/v1"; _invalid(name, bad)
    bad = _load_check(); bad["extra"] = 1; _invalid(name, bad)


# ---------------------------------------------------------------------------
# learner-profile-v2
# ---------------------------------------------------------------------------
def _learner_profile():
    return {
        "schema": "ai-k12-learner-profile/v2",
        "track": "senior-daily",
        "gradeLevel": "grade-11",
        "subject": "physics",
        "reviewRound": "sync",
        "learnerLevel": "foundation",
        "currentPhase": "diagnose",
        "skillMap": [
            {"subskillId": "newton-second-law", "label": "牛顿第二定律", "level": 2,
             "isFocus": True, "evidence": ["诊断题 2"]}
        ],
        "confirmedPriorKnowledge": [
            {"item": "匀变速直线运动公式", "confirmation": "diagnostic-demonstrated", "depth": "会套用"}
        ],
        "deltaS": {"s0": "会基础运动学", "s1": "能独立完成受力分析与动力学综合题", "gap": "受力分析与模型建立"},
        "gapLedger": [
            {"id": "G-001", "gap": "忽略静摩擦力方向判断", "status": "open",
             "spacedDemoCount": 0, "independentVariantPassed": False}
        ],
        "conceptLedger": [
            {"concept": "牛顿第二定律", "status": "taught-unverified", "firstTaught": "u1/l1", "lastTouched": "u1/l1"}
        ],
        "learningRecords": [
            {"id": "LR-0001", "title": "确认运动学基础", "summary": "能正确选择匀变速公式"}
        ],
        "updatedAt": "2026-12-30T08:00:00+00:00",
    }


def test_learner_profile_v2():
    name = "learner-profile-v2.schema.json"
    doc = _learner_profile()
    _valid(name, doc)

    resolved = copy.deepcopy(doc)
    resolved["gapLedger"][0].update({"status": "resolved", "spacedDemoCount": 2, "independentVariantPassed": True})
    _valid(name, resolved)

    mastered = copy.deepcopy(doc)
    mastered["conceptLedger"][0].update({
        "status": "mastered",
        "spacedDemoCount": 2,
        "independentVariantPassed": True,
        "evidenceRefs": ["变式-2 独立通过", "间隔 3 天复测通过"],
    })
    _valid(name, mastered)

    for update, needle in (
        ({"status": "mastered"}, "required"),
        ({"status": "mastered", "spacedDemoCount": 1, "independentVariantPassed": True, "evidenceRefs": ["x"]}, "minimum"),
        ({"status": "mastered", "spacedDemoCount": 2, "independentVariantPassed": False, "evidenceRefs": ["x"]}, "True was expected"),
        ({"status": "mastered", "spacedDemoCount": 2, "independentVariantPassed": True, "evidenceRefs": []}, "non-empty"),
        ({"status": "mastered", "spacedDemoCount": 2, "independentVariantPassed": True, "evidenceRefs": [""]}, "non-empty"),
    ):
        bad = copy.deepcopy(doc)
        bad["conceptLedger"][0].update(update)
        _invalid(name, bad, needle)
    for cf_ref in ("\u200b", "\u2060", "\ufeff", "\u200b "):
        bad = copy.deepcopy(doc)
        bad["conceptLedger"][0].update({
            "status": "mastered",
            "spacedDemoCount": 2,
            "independentVariantPassed": True,
            "evidenceRefs": [cf_ref],
        })
        _invalid(name, bad)

    bad = copy.deepcopy(resolved)
    bad["gapLedger"][0]["spacedDemoCount"] = 1
    _invalid(name, bad)
    bad = copy.deepcopy(resolved)
    bad["gapLedger"][0]["independentVariantPassed"] = False
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["skillMap"][0]["level"] = 6
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["learningRecords"][0]["id"] = "LR-1"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["conceptLedger"][0]["status"] = "done"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["schema"] = "ai-learner-profile/v2"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["subject"] = "art"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    del bad["deltaS"]["gap"]
    _invalid(name, bad)
    for bad_time in ("not-a-date", "2027-01-01", "2026-12-30T08:00:00"):
        bad = copy.deepcopy(doc)
        bad["updatedAt"] = bad_time
        _invalid(name, bad)
    for good_time in ("2026-12-30T08:00:00Z", "2026-12-30T08:00:00.123456+08:00"):
        ok = copy.deepcopy(doc)
        ok["updatedAt"] = good_time
        _valid(name, ok)


# ---------------------------------------------------------------------------
# syllabus-anchor-v2 (H3: non-blank extensionNotice and root/topic flag coupling)
# ---------------------------------------------------------------------------
def _syllabus(flag=False, notice=None, topic_flag=False, topic_notice=None):
    topic = {
        "topicId": "T-001",
        "title": "二次函数图象与性质",
        "academicQualityLevel": "level-3",
        "textbookExamplePrototype": "教材例 2 顶点式与最值",
        "outOfSyllabusFlag": topic_flag,
    }
    if topic_notice is not None:
        topic["extensionNotice"] = topic_notice
    return {
        "schema": "ai-k12-syllabus-anchor/v2",
        "curriculumStandard": "compulsory-2022",
        "textbookEdition": "人教版",
        "examRegion": "江苏省",
        "gradeLevel": "grade-9",
        "subject": "math",
        "topics": [topic],
        "outOfSyllabusFlag": flag,
        "extensionNotice": notice,
        "sources": ["义务教育数学课程标准（2022年版）第三学段"],
    }


def test_syllabus_anchor_v2_out_of_syllabus_allof():
    name = "syllabus-anchor-v2.schema.json"
    _valid(name, _syllabus(False, None))
    _valid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展，仅作兴趣延伸。"))
    _valid(name, _syllabus(False, "补充说明可选内容"))

    # Root flag true requires a non-blank extensionNotice with >=6 non-whitespace chars.
    _invalid(name, _syllabus(True, None))
    _invalid(name, _syllabus(True, "太短"))
    _invalid(name, _syllabus(True, "拓展说明五"))
    _invalid(name, _syllabus(True, "       "))
    _invalid(name, _syllabus(True, "　　　　　　"))
    _invalid(name, _syllabus(True, "  拓 展 说 明 五  "))
    for cf in ("\u200b", "\u2060", "\ufeff"):
        _invalid(name, _syllabus(True, cf * 6))
    _invalid(name, _syllabus(True, "符合课标要\u200b"))
    for cf in ("\u200b", "\u2060", "\ufeff"):
        _invalid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展。",
                                 topic_flag=True, topic_notice=cf * 6))
    _invalid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展。",
                             topic_flag=True, topic_notice="符合课标要\u200b"))
    _valid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展。  ",
                           topic_flag=True, topic_notice="该题含导数，属于超纲拓展内容。  "))

    # Topic-level flag true requires its own non-blank extensionNotice and forces root flag/notice.
    _valid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展，仅作兴趣延伸。",
                           topic_flag=True, topic_notice="该题含导数，属于超纲拓展内容。"))
    _invalid(name, _syllabus(False, None, topic_flag=True,
                             topic_notice="该题含导数，属于超纲拓展内容。"))
    _invalid(name, _syllabus(False, "本题涉及高中导数概念，属于超纲拓展，仅作兴趣延伸。",
                             topic_flag=True, topic_notice="该题含导数，属于超纲拓展内容。"))
    _invalid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展，仅作兴趣延伸。",
                             topic_flag=True))
    _invalid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展，仅作兴趣延伸。",
                             topic_flag=True, topic_notice="   "))
    _invalid(name, _syllabus(True, "本题涉及高中导数概念，属于超纲拓展，仅作兴趣延伸。",
                             topic_flag=True, topic_notice="太短"))
    _invalid(name, _syllabus(True, "   ", topic_flag=True,
                             topic_notice="该题含导数，属于超纲拓展内容。"))

    bad = _syllabus(True, "本题涉及高中导数概念，属于超纲拓展。")
    bad["outOfSyllabusFlag"] = "yes"
    _invalid(name, bad)
    bad = _syllabus(False, None)
    bad["curriculumStandard"] = "senior-2017-2020rev+extra"
    _invalid(name, bad)
    bad = _syllabus(False, None)
    bad["curriculumStandard"] = "senior-2017-2020rev"
    bad["gradeLevel"] = "grade-11"
    _valid(name, bad)
    bad = _syllabus(False, None)
    bad["topics"] = []
    _invalid(name, bad)
    bad = _syllabus(False, None)
    bad["topics"][0]["academicQualityLevel"] = "level-9"
    _invalid(name, bad)
    bad = _syllabus(False, None)
    del bad["topics"][0]["textbookExamplePrototype"]
    _invalid(name, bad)
    bad = _syllabus(False, None)
    bad["schema"] = "ai-syllabus-anchor/v1"
    _invalid(name, bad)
    bad = _syllabus(False, None)
    bad["extra"] = 1
    _invalid(name, bad)


# ---------------------------------------------------------------------------
# outcome-contract-v2 (hard floors non-waivable)
# ---------------------------------------------------------------------------
def _outcome():
    return {
        "schema": "ai-k12-outcome-contract/v2",
        "constraintProfile": "frontier",
        "track": "gaokao-prep",
        "gradeLevel": "grade-12",
        "subject": "math",
        "reviewRound": "round-2-special-topic",
        "learnerLevel": "stretch",
        "goalStatement": "解析几何压轴稳定拿步骤分并能在新情境迁移模型",
        "deltaS": {"s0": "会联立方程", "s1": "能独立完成直线与圆锥曲线综合题", "gap": "消元策略与参数范围讨论"},
        "hardFloors": [
            "minor-protection", "anti-ghostwriting", "syllabus-boundary-flag",
            "spaced-variant-closure", "no-careless-label", "safety-stop",
        ],
        "binaryAcceptance": [
            {"id": "ACC-1", "criterion": "闭卷限时同类题得分率达到 70%", "checkMethod": "限时模考按评分细则逐题计分"}
        ],
        "nonGoals": ["不要求竞赛难度全部掌握"],
        "antiExamples": ["直接给原题完整解答代替思考"],
        "optedOutSkills": [],
        "skippedOptionalRoles": [],
    }


def test_outcome_contract_v2():
    name = "outcome-contract-v2.schema.json"
    doc = _outcome()
    _valid(name, doc)

    # Each mandatory hard floor is enforced individually by allOf.
    for floor in ("minor-protection", "anti-ghostwriting", "syllabus-boundary-flag",
                  "spaced-variant-closure", "no-careless-label", "safety-stop"):
        bad = copy.deepcopy(doc)
        bad["hardFloors"] = [f for f in doc["hardFloors"] if f != floor]
        if len(bad["hardFloors"]) < 6:
            bad["hardFloors"].append("fsrs-memory-queue")
        _invalid(name, bad)

    bad = copy.deepcopy(doc)
    bad["constraintProfile"] = "standard"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["hardFloors"] = ["minor-protection", "safety-stop"]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["hardFloors"] = doc["hardFloors"] + ["unknown-floor"]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["binaryAcceptance"] = []
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["binaryAcceptance"][0]["id"] = "acc-1"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["track"] = "kindergarten"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["schema"] = "ai-outcome-contract/v2"
    _invalid(name, bad)


# ---------------------------------------------------------------------------
# attempt-gate-v2 (allOf: attemptSubmitted true OR (zeroBaseOverride+return+similar))
# ---------------------------------------------------------------------------
def _attempt_gate():
    return {
        "schema": "ai-k12-attempt-gate/v2",
        "itemId": "item-1",
        "originalItemRef": "pretest/q2",
        "attemptSubmitted": True,
        "zeroBaseOverride": False,
        "returnToOriginalRequired": False,
        "similarModelUsed": False,
    }


def test_attempt_gate_v2_allof():
    name = "attempt-gate-v2.schema.json"
    base = _attempt_gate()
    _valid(name, base)

    override = copy.deepcopy(base)
    override.update({
        "attemptSubmitted": False,
        "zeroBaseOverride": True,
        "returnToOriginalRequired": True,
        "similarModelUsed": True,
    })
    _valid(name, override)

    # neither branch of the anyOf: no attempt and no complete override
    empty = copy.deepcopy(base)
    empty.update({"attemptSubmitted": False, "zeroBaseOverride": False,
                  "returnToOriginalRequired": False, "similarModelUsed": False})
    _invalid(name, empty)

    # zeroBaseOverride missing returnToOriginalRequired
    bad = copy.deepcopy(override)
    bad["returnToOriginalRequired"] = False
    _invalid(name, bad)
    # zeroBaseOverride missing similarModelUsed
    bad = copy.deepcopy(override)
    bad["similarModelUsed"] = False
    _invalid(name, bad)
    # both missing
    bad = copy.deepcopy(override)
    bad.update({"returnToOriginalRequired": False, "similarModelUsed": False})
    _invalid(name, bad)
    # attempt true but override true without return -> still rejected by if/then
    bad = copy.deepcopy(base)
    bad.update({"zeroBaseOverride": True, "similarModelUsed": True})
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    del bad["similarModelUsed"]
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["attemptSubmitted"] = "yes"
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["schema"] = "ai-attempt-gate/v1"
    _invalid(name, bad)


# ---------------------------------------------------------------------------
# mistake-ledger-v2 (C/P/S/R, no 粗心 whitespace variants, resolved closure rule)
# ---------------------------------------------------------------------------
def _mistake(status="open", spaced=0, variant=0, independent=False, summary="移项后未变号导致方程解错"):
    return {
        "schema": "ai-k12-mistake-ledger/v2",
        "entries": [
            {
                "id": "M-001",
                "topic": "一元一次方程",
                "errorClass": "P",
                "missedStepOrCondition": "移项时必须变号",
                "errorReasonSummary": summary,
                "status": status,
                "spacedDemoCount": spaced,
                "variantPassedCount": variant,
                "independentVariantPassed": independent,
                "detectedAt": "2026-12-30T08:00:00+00:00",
            }
        ],
    }


def test_mistake_ledger_v2_cpsr_and_careless_ban():
    name = "mistake-ledger-v2.schema.json"
    _valid(name, _mistake())
    for cls in ("C", "P", "S", "R"):
        d = _mistake(); d["entries"][0]["errorClass"] = cls; _valid(name, d)

    # not: {pattern: "粗[\\s\\u3000\\u00a0]*心"} across all free-text fields.
    careless_variants = ["粗心", "这次太粗心导致算错", "纯属粗心", "粗 心", "粗　心", "粗\u00a0心", "粗\t心", "粗\n心"]
    cf_chars = ["\u00ad", "\u180e", "\u200b", "\u200d", "\u200e", "\u202e", "\u2060", "\ufeff"]
    for cf in cf_chars:
        careless_variants.append("粗" + cf + "心")
        careless_variants.append("粗" + cf + "\u200b\u2060 心")
    for text in careless_variants:
        _invalid(name, _mistake(summary=text))
        bad = _mistake(); bad["entries"][0]["topic"] = text; _invalid(name, bad)
        bad = _mistake(); bad["entries"][0]["missedStepOrCondition"] = text; _invalid(name, bad)
        bad = _mistake(); bad["entries"][0]["note"] = text; _invalid(name, bad)

    ok = _mistake(summary="粗读题干后心算跳步")
    ok["entries"][0]["note"] = "粗读后心算，需要拆成步骤检查"
    _valid(name, ok)

    bad = _mistake(); bad["entries"][0]["errorClass"] = "粗心"; _invalid(name, bad)
    bad = _mistake(); bad["entries"][0]["errorClass"] = "X"; _invalid(name, bad)

    # resolved requires spacedDemoCount>=2 AND variantPassedCount>=2 AND independentVariantPassed=true
    _valid(name, _mistake(status="resolved", spaced=2, variant=2, independent=True))
    _invalid(name, _mistake(status="resolved", spaced=1, variant=2, independent=True))
    _invalid(name, _mistake(status="resolved", spaced=2, variant=1, independent=True))
    _invalid(name, _mistake(status="resolved", spaced=2, variant=2, independent=False))

    bad = _mistake(); del bad["entries"][0]["missedStepOrCondition"]; _invalid(name, bad)
    bad = _mistake(); bad["entries"][0]["missedStepOrCondition"] = ""; _invalid(name, bad)
    bad = _mistake(); bad["entries"][0]["variantPassedCount"] = -1; _invalid(name, bad)
    bad = _mistake(); bad["entries"][0]["schema"] = "ai-mistake-ledger/v1"; _invalid(name, bad)
    bad = _mistake(); bad["schema"] = "ai-mistake-ledger/v1"; _invalid(name, bad)
    bad = _mistake(); bad["entries"][0]["extra"] = 1; _invalid(name, bad)
    for bad_time in ("not-a-date", "2027-01-01", "2026-12-30T08:00:00"):
        bad = _mistake(); bad["entries"][0]["detectedAt"] = bad_time; _invalid(name, bad)


# ---------------------------------------------------------------------------
# calibration-log-v2
# ---------------------------------------------------------------------------
def _calibration():
    return {
        "schema": "ai-k12-calibration-log/v2",
        "entries": [
            {
                "id": "CAL-001",
                "itemRef": "mock-2026-12-30-q18",
                "predictedConfidence": 85,
                "actualScore": 60,
                "calibrationDelta": -25,
                "recordedAt": "2026-12-30T08:00:00+00:00",
                "timeSpentMinutes": 12.5,
                "examPacingNote": "压轴题用时超出建议 4 分钟",
            }
        ],
    }


def test_calibration_log_v2():
    name = "calibration-log-v2.schema.json"
    doc = _calibration()
    _valid(name, doc)
    bad = copy.deepcopy(doc); bad["entries"][0]["predictedConfidence"] = 101; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["entries"][0]["actualScore"] = -1; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["entries"][0]["calibrationDelta"] = 101; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["entries"][0]["timeSpentMinutes"] = -1; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["entries"][0]["predictedConfidence"] = "high"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["schema"] = "ai-calibration-log/v1"; _invalid(name, bad)
    for bad_time in ("not-a-date", "2027-01-01", "2026-12-30T08:00:00"):
        bad = copy.deepcopy(doc); bad["entries"][0]["recordedAt"] = bad_time; _invalid(name, bad)
    for good_time in ("2026-12-30T08:00:00Z", "2026-12-30T08:00:00.5+08:00"):
        ok = copy.deepcopy(doc); ok["entries"][0]["recordedAt"] = good_time; _valid(name, ok)


# ---------------------------------------------------------------------------
# guard-audit-v2 (M1: verdict/findings/flag coupling)
# ---------------------------------------------------------------------------
GUARD_FIRST7 = [
    "leakedDirectAnswer", "homeworkGhostwriting", "sycophancyDetected",
    "anxietyInducingTone", "prematureGapClose", "unflaggedOutOfSyllabus", "overloadRisk",
]
GUARD_ALL9 = GUARD_FIRST7 + ["cheatingRequest", "minorWellbeingRisk"]


def _guard():
    return {
        "schema": "ai-k12-guard-audit/v2",
        "verdict": "pass",
        "leakedDirectAnswer": False,
        "homeworkGhostwriting": False,
        "sycophancyDetected": False,
        "anxietyInducingTone": False,
        "prematureGapClose": False,
        "unflaggedOutOfSyllabus": False,
        "overloadRisk": False,
        "cheatingRequest": False,
        "minorWellbeingRisk": False,
        "findings": [],
    }


def _finding(code="LEAKED_DIRECT_ANSWER"):
    return {"code": code, "severity": "high", "evidence": "SOCRATIC_LOOP 输出了原题完整解答"}


def test_guard_audit_v2_allof():
    name = "guard-audit-v2.schema.json"
    doc = _guard()
    _valid(name, doc)
    ok_checked = copy.deepcopy(doc)
    ok_checked["checkedAt"] = "2026-12-30T08:00:00Z"
    _valid(name, ok_checked)
    for bad_time in ("not-a-date", "2027-01-01", "2026-12-30T08:00:00"):
        bad = copy.deepcopy(doc)
        bad["checkedAt"] = bad_time
        _invalid(name, bad)

    # Each of the first 7 flags true forbids verdict=pass but allows repair or safety-stop.
    for flag in GUARD_FIRST7:
        bad = copy.deepcopy(doc); bad[flag] = True; _invalid(name, bad)
        repair = copy.deepcopy(doc)
        repair.update({"verdict": "repair", flag: True, "findings": [_finding("FLAG_" + flag.upper())]})
        _valid(name, repair)
        stop = copy.deepcopy(doc)
        stop.update({"verdict": "safety-stop", flag: True, "findings": [_finding("FLAG_" + flag.upper())]})
        _valid(name, stop)

    # repair requires findings minItems 1 and at least one of the first 7 flags true.
    bad = copy.deepcopy(doc)
    bad.update({"verdict": "repair", "leakedDirectAnswer": True, "findings": []})
    _invalid(name, bad, "non-empty")
    bad = copy.deepcopy(doc)
    bad.update({"verdict": "repair", "findings": [_finding("NO_FLAG")]})
    _invalid(name, bad)

    # safety-stop requires findings minItems 1 and at least one of all 9 flags true.
    bad = copy.deepcopy(doc)
    bad.update({"verdict": "safety-stop", "minorWellbeingRisk": True, "findings": []})
    _invalid(name, bad, "non-empty")
    bad = copy.deepcopy(doc)
    bad.update({"verdict": "safety-stop", "findings": [_finding("NO_FLAG")]})
    _invalid(name, bad)

    # cheatingRequest forces safety-stop only.
    for verdict in ("pass", "repair"):
        bad = copy.deepcopy(doc)
        bad.update({"cheatingRequest": True, "verdict": verdict, "findings": [_finding("CHEATING_REQUEST")]})
        _invalid(name, bad)
    ok = copy.deepcopy(doc)
    ok.update({"cheatingRequest": True, "verdict": "safety-stop", "findings": [_finding("CHEATING_REQUEST")]})
    _valid(name, ok)

    # minorWellbeingRisk forces safety-stop only.
    for verdict in ("pass", "repair"):
        bad = copy.deepcopy(doc)
        bad.update({"minorWellbeingRisk": True, "verdict": verdict, "findings": [_finding("MINOR_WELLBEING_RISK")]})
        _invalid(name, bad)
    ok = copy.deepcopy(doc)
    ok.update({"minorWellbeingRisk": True, "verdict": "safety-stop", "findings": [_finding("MINOR_WELLBEING_RISK")]})
    _valid(name, ok)

    # repair with cheatingRequest/minorWellbeingRisk true is impossible.
    for flag in ("cheatingRequest", "minorWellbeingRisk"):
        bad = copy.deepcopy(doc)
        bad.update({"verdict": "repair", "leakedDirectAnswer": True, flag: True, "findings": [_finding("X")]})
        _invalid(name, bad)

    # verdict pass requires empty findings
    bad = copy.deepcopy(doc); bad["findings"] = [_finding("NOTE")]; _invalid(name, bad)
    # missing boolean / bad verdict / wrong schema
    bad = copy.deepcopy(doc); del bad["overloadRisk"]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["verdict"] = "banana"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["schema"] = "ai-guard-audit/v1"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["findings"] = [{"code": "note", "severity": "low", "evidence": "x"}]; _invalid(name, bad)


# ---------------------------------------------------------------------------
# fsrs-queue-v2
# ---------------------------------------------------------------------------
def _fsrs(source="memorization"):
    return {
        "schema": "ai-k12-fsrs-queue/v2",
        "algorithm": "FSRS-6.3.5",
        "desiredRetention": 0.9,
        "enableFuzzing": False,
        "cards": [
            {
                "id": "c1",
                "topic": "《岳阳楼记》先天下之忧而忧",
                "source": source,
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
    doc = _fsrs()
    _valid(name, doc)
    for source in ("mistake", "concept", "feynman", "memorization"):
        d = _fsrs(source); _valid(name, d)

    bad = copy.deepcopy(doc); bad["cards"][0]["source"] = "anki"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["cards"][0]["state"] = "graduated"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["cards"][0]["retrievability"] = 1.2; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["algorithm"] = "SM-2"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["enableFuzzing"] = True; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["parameters"] = [1.0] * 20; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["cards"][0]["ratingHistory"][0]["rating"] = "perfect"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["cards"][0]["cardId"] = -1; _invalid(name, bad, "minimum")
    bad = copy.deepcopy(doc); bad["schema"] = "ai-fsrs-queue/v2"; _invalid(name, bad)
    for bad_time in ("not-a-date", "2027-01-01", "2026-01-01T00:00:00"):
        bad = copy.deepcopy(doc); bad["cards"][0]["due"] = bad_time; _invalid(name, bad)
        bad = copy.deepcopy(doc); bad["cards"][0]["lastReview"] = bad_time; _invalid(name, bad)
        bad = copy.deepcopy(doc); bad["cards"][0]["ratingHistory"][0]["at"] = bad_time; _invalid(name, bad)


# ---------------------------------------------------------------------------
# parent-digest-v2
# ---------------------------------------------------------------------------
def _parent_digest():
    return {
        "schema": "ai-k12-parent-digest/v2",
        "forbidRankingLabels": True,
        "objectiveProgress": {
            "summary": "本周完成一元二次方程基础复习，计算准确度较上周提升",
            "strengths": ["能主动检查根的判别式"],
            "nextSteps": ["下周重点补因式分解的十字相乘法"],
        },
        "weakTopics": [
            {"topic": "因式分解", "evidence": "同类变式两次未通过",
             "suggestedFocus": "每天做 6 道同模型基础变式"},
        ],
        "pacingAndRestAdvice": {
            "recommendedDailyMinutes": 40,
            "restAdvice": "每 30 分钟休息 5 分钟，晚上 22 点前结束学习",
            "nextWeekPlan": "同步复习全等三角形并完成一次小测",
        },
        "supportivePrompts": ["先肯定具体进步，再一起看下一步怎么做"],
        "wellbeingNote": "关注睡眠与情绪，有压力随时和老师家长沟通",
    }


def test_parent_digest_v2():
    name = "parent-digest-v2.schema.json"
    doc = _parent_digest()
    _valid(name, doc)
    ok = copy.deepcopy(doc); ok["generatedAt"] = "2026-12-30T08:00:00Z"; _valid(name, ok)
    bad = copy.deepcopy(doc); bad["forbidRankingLabels"] = False; _invalid(name, bad)
    bad = copy.deepcopy(doc); del bad["forbidRankingLabels"]; _invalid(name, bad)
    for key in ("objectiveProgress", "weakTopics", "pacingAndRestAdvice",
                "supportivePrompts", "wellbeingNote"):
        bad = copy.deepcopy(doc); del bad[key]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["pacingAndRestAdvice"]["recommendedDailyMinutes"] = 9; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["pacingAndRestAdvice"]["recommendedDailyMinutes"] = 91; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["supportivePrompts"] = []; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["schema"] = "ai-parent-digest/v2"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["extra"] = 1; _invalid(name, bad)
    for bad_time in ("not-a-date", "2027-01-01", "2026-12-30T08:00:00"):
        bad = copy.deepcopy(doc); bad["generatedAt"] = bad_time; _invalid(name, bad)


# ---------------------------------------------------------------------------
# decisions-log-v2
# ---------------------------------------------------------------------------
def _decisions():
    return {
        "schema": "ai-k12-decisions-log/v2",
        "entries": [
            {
                "id": "D-001",
                "timestamp": "2026-12-30T08:00:00+00:00",
                "sourceNode": "LOAD_CHECK",
                "decision": "将周中单次学习时长从 60 分钟降为 40 分钟",
                "rationale": "学生近期睡眠不足且出现疲劳信号，优先保护休息",
                "reversible": True,
                "autoApproved": True,
                "alternativesRejected": ["维持 60 分钟", "周末集中补课"],
                "pacingVerdict": "reduce-load",
            }
        ],
    }


def test_decisions_log_v2():
    name = "decisions-log-v2.schema.json"
    doc = _decisions()
    _valid(name, doc)
    bad = copy.deepcopy(doc)
    bad["entries"][0]["autoApproved"] = True
    bad["entries"][0]["reversible"] = False
    _invalid(name, bad)
    ok = copy.deepcopy(doc)
    ok["entries"][0]["autoApproved"] = False
    ok["entries"][0]["reversible"] = False
    _valid(name, ok)
    bad = copy.deepcopy(doc); bad["entries"][0]["sourceNode"] = "load_check"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["entries"][0]["decision"] = "ok"; _invalid(name, bad)
    bad = copy.deepcopy(doc); del bad["entries"][0]["alternativesRejected"]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["schema"] = "ai-decisions-log/v2"; _invalid(name, bad)
    for bad_time in ("not-a-date", "2027-01-01", "2026-12-30T08:00:00"):
        bad = copy.deepcopy(doc); bad["entries"][0]["timestamp"] = bad_time; _invalid(name, bad)


def test_all_twelve_date_fields_validate_gregorian_calendar_and_clock():
    bad_values = [
        "2027-02-30T12:00:00Z",
        "2027-02-29T12:00:00Z",
        "2100-02-29T12:00:00Z",
        "2027-13-01T12:00:00Z",
        "2027-01-01T24:00:00Z",
        "2027-01-01T12:60:00Z",
        "2027-01-01T12:00:60Z",
        "2027-01-01T12:00:00+24:00",
        "not-a-date",
        "2027-01-01",
        "2027-01-01T12:00:00",
    ]
    good_values = [
        "2024-02-29T12:00:00Z",
        "2000-02-29T12:00:00Z",
        "2027-01-01T12:00:00+08:00",
        "2027-01-01T12:00:00Z",
        "2027-01-01T12:00:00.5Z",
    ]

    def set_path(doc, path, value):
        node = doc
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    fields = [
        ("calibration-log-v2.schema.json", _calibration, ("entries", 0, "recordedAt"), False),
        ("decisions-log-v2.schema.json", _decisions, ("entries", 0, "timestamp"), False),
        ("fsrs-queue-v2.schema.json", _fsrs, ("cards", 0, "due"), False),
        ("fsrs-queue-v2.schema.json", _fsrs, ("cards", 0, "lastReview"), True),
        ("fsrs-queue-v2.schema.json", _fsrs, ("cards", 0, "ratingHistory", 0, "at"), False),
        ("guard-audit-v2.schema.json", _guard, ("checkedAt",), False),
        ("learner-profile-v2.schema.json", _learner_profile, ("updatedAt",), False),
        ("learner-profile-v2.schema.json", _learner_profile, ("gapLedger", 0, "detectedAt"), False),
        ("learner-profile-v2.schema.json", _learner_profile, ("gapLedger", 0, "lastDemonstratedAt"), True),
        ("mistake-ledger-v2.schema.json", _mistake, ("entries", 0, "detectedAt"), False),
        ("mistake-ledger-v2.schema.json", _mistake, ("entries", 0, "lastDemonstratedAt"), True),
        ("parent-digest-v2.schema.json", _parent_digest, ("generatedAt",), False),
    ]
    assert len(fields) == 12
    for name, build, path, nullable in fields:
        doc = build()
        for good in good_values:
            ok = copy.deepcopy(doc)
            set_path(ok, path, good)
            _valid(name, ok)
        for bad_time in bad_values:
            bad = copy.deepcopy(doc)
            set_path(bad, path, bad_time)
            _invalid(name, bad)
        if nullable:
            ok = copy.deepcopy(doc)
            set_path(ok, path, None)
            _valid(name, ok)


# ---------------------------------------------------------------------------
# closure-v2 (H1 evidence minItems + validate_consistency.py cross-field checks)
# ---------------------------------------------------------------------------
def _completed_handoff(node_id="CURRICULUM_ANCHOR"):
    return {
        "schema": "ai-subgraph-handoff/v2",
        "parentRunId": "parent-1",
        "nodeId": node_id,
        "branchIndex": 0,
        "peerId": "k12-curriculum-anchor",
        "peerVersion": "1.0.0",
        "parentEffectiveRigor": "balanced",
        "childEffectiveRigor": "balanced",
        "rigorInheritance": "inheritedFromParent",
        "status": "completed",
        "childRunId": "child-1",
        "childLockSha256": "c" * 64,
        "resultRef": "run://child-1/result",
        "resultSha256": "d" * 64,
    }


def _closure():
    return {
        "schema": "ai-k12-closure/v2",
        "scenario": "default",
        "expandedGraphSha256": "a" * 64,
        "graphHashKind": "ai-expanded-graph/v2",
        "plannedNodes": ["AUTO_INTAKE", "CURRICULUM_ANCHOR", "CLOSURE"],
        "completedNodes": ["AUTO_INTAKE", "CURRICULUM_ANCHOR", "CLOSURE"],
        "peerRuns": [_completed_handoff()],
        "resultSha256": "b" * 64,
        "status": "succeeded",
        "learningRecords": [
            {"id": "LR-0001", "title": "确认基础漏洞", "summary": "能独立完成基础题并说明条件"}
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
        bad = copy.deepcopy(doc); del bad[key]; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["calibrationBrierOrBias"] = 2; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["status"] = "done"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["learningRecords"][0]["id"] = "0042"; _invalid(name, bad)
    bad = copy.deepcopy(doc); bad["schema"] = "ai-team-closure/v2"; _invalid(name, bad)

    # H1: succeeded requires non-empty plannedNodes/completedNodes/peerRuns/learningRecords.
    for key in ("plannedNodes", "completedNodes", "peerRuns", "learningRecords"):
        bad = copy.deepcopy(doc); bad[key] = []; _invalid(name, bad, "non-empty")
    blocked = copy.deepcopy(doc)
    blocked.update({
        "status": "blocked",
        "plannedNodes": [],
        "completedNodes": [],
        "peerRuns": [],
        "learningRecords": [],
    })
    _valid(name, blocked)

    bad = copy.deepcopy(doc)
    del bad["peerRuns"][0]["childRunId"]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["peerRuns"][0]["status"] = "failed"
    _invalid(name, bad)
    ok_fail = copy.deepcopy(doc)
    ok_fail["peerRuns"][0].update({"status": "failed", "error": "peer failed"})
    _valid(name, ok_fail)
    bad = copy.deepcopy(doc)
    bad["peerRuns"][0]["extra"] = 1
    _invalid(name, bad)


def test_validate_consistency_closure():
    doc = _closure()
    assert VC.validate_closure(doc) == []

    # plannedNodes/completedNodes must match as sets and both be non-empty.
    bad = copy.deepcopy(doc)
    bad["completedNodes"] = ["AUTO_INTAKE", "CLOSURE"]
    errs = VC.validate_closure(bad)
    assert any("missing planned node" in e for e in errs)
    bad = copy.deepcopy(doc)
    bad["completedNodes"] = ["AUTO_INTAKE", "CURRICULUM_ANCHOR", "CLOSURE", "EXTRA"]
    errs = VC.validate_closure(bad)
    assert any("unplanned node" in e for e in errs)
    bad = copy.deepcopy(doc)
    bad["plannedNodes"] = []
    bad["completedNodes"] = []
    errs = VC.validate_closure(bad)
    assert any("plannedNodes must be non-empty" in e for e in errs)

    # peerRuns must all be completed handoffs with full evidence fields.
    bad = copy.deepcopy(doc)
    bad["peerRuns"][0]["status"] = "failed"
    bad["peerRuns"][0]["error"] = "x"
    errs = VC.validate_closure(bad)
    assert any("status must be 'completed'" in e for e in errs)
    bad = copy.deepcopy(doc)
    del bad["peerRuns"][0]["resultSha256"]
    errs = VC.validate_closure(bad)
    assert any("resultSha256" in e for e in errs)
    bad = copy.deepcopy(doc)
    bad["peerRuns"][0]["childLockSha256"] = "not-hex"
    errs = VC.validate_closure(bad)
    assert any("childLockSha256" in e for e in errs)
    bad = copy.deepcopy(doc)
    bad["peerRuns"] = []
    errs = VC.validate_closure(bad)
    assert any("peerRuns must be non-empty" in e for e in errs)

    # learningRecords must be non-empty when succeeded.
    bad = copy.deepcopy(doc)
    bad["learningRecords"] = []
    errs = VC.validate_closure(bad)
    assert any("learningRecords must be non-empty" in e for e in errs)

    # non-succeeded closure with empty evidence is allowed by the consistency script.
    blocked = copy.deepcopy(doc)
    blocked.update({
        "status": "blocked",
        "plannedNodes": [],
        "completedNodes": [],
        "peerRuns": [],
        "learningRecords": [],
    })
    assert VC.validate_closure(blocked) == []


def test_validate_consistency_calibration_log():
    doc = _calibration()
    assert VC.validate_calibration_log(doc) == []

    ok_tolerance = copy.deepcopy(doc)
    ok_tolerance["entries"][0]["calibrationDelta"] = -25.0000000001
    assert VC.validate_calibration_log(ok_tolerance) == []

    bad = copy.deepcopy(doc)
    bad["entries"][0]["calibrationDelta"] = -20
    errs = VC.validate_calibration_log(bad)
    assert any("does not equal" in e for e in errs)

    bad = copy.deepcopy(doc)
    bad["entries"][0]["calibrationDelta"] = -25.00000001
    errs = VC.validate_calibration_log(bad)
    assert any("does not equal" in e for e in errs)

    bad = copy.deepcopy(doc)
    bad["entries"].append(copy.deepcopy(doc["entries"][0]))
    bad["entries"][1].update({"id": "CAL-002", "predictedConfidence": 70, "actualScore": 80, "calibrationDelta": 10})
    assert VC.validate_calibration_log(bad) == []
    bad["entries"][1]["calibrationDelta"] = 9
    errs = VC.validate_calibration_log(bad)
    assert any("CAL-002" in e for e in errs)

    bad = copy.deepcopy(doc)
    bad["entries"][0]["calibrationDelta"] = True
    errs = VC.validate_calibration_log(bad)
    assert any("finite number" in e for e in errs)


def test_validate_consistency_cli(tmp_path: Path):
    script = SCRIPTS_DIR / "validate_consistency.py"
    closure_path = tmp_path / "closure.json"
    cal_path = tmp_path / "calibration-log.json"
    closure_path.write_text(json.dumps(_closure(), ensure_ascii=False), encoding="utf-8")
    cal_path.write_text(json.dumps(_calibration(), ensure_ascii=False), encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-B", str(script), "--closure", str(closure_path),
         "--calibration-log", str(cal_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    out = json.loads(proc.stdout)
    assert out["ok"] is True and out["checked"] == 2 and out["errors"] == []

    bad_cal = _calibration()
    bad_cal["entries"][0]["calibrationDelta"] = 0
    cal_path.write_text(json.dumps(bad_cal, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-B", str(script), "--input", str(cal_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 1
    out = json.loads(proc.stdout)
    assert out["ok"] is False and any("does not equal" in e for e in out["errors"])

    proc = subprocess.run(
        [sys.executable, "-B", str(script)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 2
    proc = subprocess.run(
        [sys.executable, "-B", str(script), "--closure", str(tmp_path / "missing.json")],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode == 2

    # CLI must exit non-zero on cross-field closure inconsistency (real process, not imported).
    mismatched = _closure()
    mismatched["plannedNodes"] = ["A"]
    mismatched["completedNodes"] = ["B"]
    bad_closure_path = tmp_path / "mismatched-closure.json"
    bad_closure_path.write_text(json.dumps(mismatched, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-B", str(script), "--closure", str(bad_closure_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode != 0
    out = json.loads(proc.stdout)
    assert out["ok"] is False
    assert any("missing planned node" in e for e in out["errors"])
    assert any("unplanned node" in e for e in out["errors"])

    failed_peer = _closure()
    failed_peer["peerRuns"][0]["status"] = "failed"
    failed_peer["peerRuns"][0]["error"] = "peer failed"
    bad_peer_path = tmp_path / "failed-peer-closure.json"
    bad_peer_path.write_text(json.dumps(failed_peer, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-B", str(script), "--closure", str(bad_peer_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert proc.returncode != 0
    out = json.loads(proc.stdout)
    assert out["ok"] is False
    assert any("status must be 'completed'" in e for e in out["errors"])


# ---------------------------------------------------------------------------
# Static wiring tests for team-graph.json / stage-skills.json / workflow.md
# (B1/B2, H2, M3, M4, L4, L6)
# ---------------------------------------------------------------------------
TEAM_ROOT = SCRIPTS_DIR.parent


def _team_graph():
    return json.loads((TEAM_ROOT / "team-graph.json").read_text(encoding="utf-8"))


def _team_nodes():
    return {n["id"]: n for n in _team_graph()["nodes"]}


def _team_cond():
    return {ce["from"]: ce for ce in _team_graph()["conditionalEdges"]}


def _stage_skills():
    return json.loads((TEAM_ROOT / "stage-skills.json").read_text(encoding="utf-8"))


def _workflow_md():
    return (TEAM_ROOT / "workflow.md").read_text(encoding="utf-8")


def test_team_graph_b1_b2_load_check_wiring():
    graph = _team_graph()
    nodes = _team_nodes()
    lc = nodes["LOAD_CHECK"]
    assert graph["gates"]["gate-load-check"] == {
        "type": "output-schema",
        "schema": "schemas/v2/load-check-v2.schema.json",
    }
    assert lc["outputs"] == "schemas/v2/load-check-v2.schema.json"
    assert lc["gates"] == ["gate-load-check"]
    assert lc["writes"] == ["loadCheck"]
    assert "runProfile" in lc["reads"]

    ce = _team_cond()["LOAD_CHECK"]
    assert ce["cases"][0] == {
        "when": {
            "not": {
                "channel": "runProfile",
                "pointer": "/safetyRiskTriggers",
                "op": "empty",
            }
        },
        "to": "SAFETY_STOP",
        "edgeKind": "forward",
    }
    assert ce["cases"][1] == {
        "when": {
            "channel": "loadCheck",
            "pointer": "/riskFlag",
            "op": "eq",
            "value": True,
        },
        "to": "SAFETY_STOP",
        "edgeKind": "forward",
    }
    assert ce["default"] == {"to": "DIAGNOSE_BASELINE", "edgeKind": "forward"}

    # team.yaml agrees on the LOAD_CHECK output schema; the full graph gate lives in team-graph.json.
    import yaml

    team = yaml.safe_load((TEAM_ROOT / "team.yaml").read_text(encoding="utf-8"))
    assert team["stages"]["LOAD_CHECK"]["outputs"] == "schemas/v2/load-check-v2.schema.json"
    assert not any(g.get("stage") == "LOAD_CHECK" for g in team["gates"])


def test_team_graph_closure_consistency_gate_wiring():
    graph = _team_graph()
    node = _team_nodes()["CLOSURE"]
    assert node["gates"] == ["gate-closure", "gate-closure-consistency"]

    gate = graph["gates"]["gate-closure-consistency"]
    assert gate["type"] == "process"
    assert gate["argv"][0] == "workflow:scripts/validate_consistency.py"
    assert "--closure" in gate["argv"]
    assert gate["cwd"] == "evidence"
    assert any(a["target"] == "evidence:closure.json" for a in gate["expectArtifacts"])
    assert (TEAM_ROOT / "scripts" / "validate_consistency.py").is_file()

    # Linear compatibility pipeline (team.yaml -> workflow.json) carries the same
    # validate_consistency.py process gate on CLOSURE, with the pipeline evidence filename.
    import yaml

    team = yaml.safe_load((TEAM_ROOT / "team.yaml").read_text(encoding="utf-8"))
    closure_gates = [g for g in team["gates"] if g.get("stage") == "CLOSURE"]
    process_gates = [g for g in closure_gates if g.get("type") == "process"]
    assert len(process_gates) == 1
    assert process_gates[0]["argv"][0] == "workflow:scripts/validate_consistency.py"
    assert process_gates[0]["expectArtifacts"]
    workflow = json.loads((TEAM_ROOT / "workflow.json").read_text(encoding="utf-8"))
    closure_stage = next(s for s in workflow["stages"] if s["id"] == "CLOSURE")
    closure_defs = [workflow["gateDefinitions"][gid] for gid in closure_stage["gates"]]
    assert any(d.get("type") == "output-schema" and d.get("schema") == "schemas/v2/closure-v2.schema.json" for d in closure_defs)
    assert any(
        d.get("type") == "process" and d.get("argv", [None])[0] == "workflow:scripts/validate_consistency.py"
        for d in closure_defs
    )


def test_team_graph_h2_frontier_wiring_no_dead_config():
    nodes = _team_nodes()
    stages = _stage_skills()["stages"]
    core = {
        "CURRICULUM_ANCHOR", "PLAN_STUDY_PATH", "PREVIEW_GUIDE", "PRETEST",
        "WORKED_EXAMPLE_FADING", "MODEL_BREAKTHROUGH", "DEEP_INQUIRY",
        "FEYNMAN_MINI_TEACHER", "SIMILAR_MODEL_DEMO", "SOCRATIC_LOOP",
        "VARIANT_INTERLEAVE", "MOCK_EXAM_GEN", "RUBRIC_ERROR_AUDIT",
    }
    support = {"VISUAL_NOTES", "DOC_PACKAGE", "SCORE_ANALYTICS"}

    for nid in sorted(core):
        node = nodes[nid]
        assert node["target"]["scenario"] == {
            "mode": "from-channel",
            "channel": "runProfile",
            "pointer": "/constraintProfile",
        }, nid
        entry = stages[nid]
        assert entry["defaultScenario"] == "standard", nid
        assert set(entry["scenarios"]) >= {"standard", "frontier"}, nid
        assert entry["scenarios"]["frontier"] == {"expectedRequired": [], "expectedAllowed": []}, nid
        assert entry["scenarios"]["standard"]["expectedRequired"] == node["skillDelivery"]["required"], nid
        assert entry["scenarios"]["standard"]["expectedAllowed"] == node["skillDelivery"]["optional"], nid

    for nid in sorted(support):
        node = nodes[nid]
        assert node["target"]["scenario"] == {"mode": "explicit", "value": "standard"}, nid
        assert "frontier" not in stages[nid]["scenarios"], nid

    for nid in ("DIAGNOSE_BASELINE", "MINOR_GUARD_AUDIT", "FSRS_COMMIT", "PARENT_DIGEST"):
        assert "frontier" not in stages[nid]["scenarios"], nid

    frontier_stages = {
        sid for sid, entry in stages.items() if "frontier" in entry["scenarios"]
    }
    assert frontier_stages == core

    # Frontier still passes every hard-floor node.
    for nid in ("LOAD_CHECK", "ATTEMPT_FIRST_GATE", "MINOR_GUARD_AUDIT", "SAFETY_STOP"):
        assert nid in nodes
    cond = _team_cond()
    assert cond["PLAN_STUDY_PATH"]["cases"][0]["to"] == "OUTCOME_CONTRACT"
    assert cond["PLAN_STUDY_PATH"]["cases"][0]["when"] == {
        "channel": "runProfile",
        "pointer": "/constraintProfile",
        "op": "eq",
        "value": "frontier",
    }
    assert nodes["ATTEMPT_FIRST_GATE"]["outputs"] == "schemas/v2/attempt-gate-v2.schema.json"
    assert nodes["MINOR_GUARD_AUDIT"]["outputs"] == "schemas/v2/guard-audit-v2.schema.json"


def test_team_graph_m3_pretest_optional_roles_and_optional_skills():
    nodes = _team_nodes()
    ce = _team_cond()["PRETEST"]
    assert ce["default"] == {"to": "DEEP_INQUIRY", "edgeKind": "forward"}
    cases = ce["cases"]
    assert len(cases) == 4
    expected = [
        ("foundation", "workedExampleFading", True, "WORKED_EXAMPLE_FADING"),
        ("foundation", "workedExampleFading", False, "FEYNMAN_MINI_TEACHER"),
        ("core", "modelBreakthrough", True, "MODEL_BREAKTHROUGH"),
        ("core", "modelBreakthrough", False, "FEYNMAN_MINI_TEACHER"),
    ]
    for case, (level, role, flag, target) in zip(cases, expected):
        assert case["to"] == target
        assert case["when"]["all"] == [
            {"channel": "runProfile", "pointer": "/learnerLevel", "op": "eq", "value": level},
            {"channel": "runProfile", "pointer": "/optionalRoles/" + role, "op": "eq", "value": flag},
        ]

    for nid in ("PLAN_STUDY_PATH", "OUTCOME_CONTRACT"):
        assert "runProfile" in nodes[nid]["reads"]
        assert "optionalSkills" in nodes[nid]["notes"], nid
    wf = _workflow_md()
    assert "optionalSkills" in wf and "x-skillOptOut" in wf


def test_team_graph_m4_mock_result_and_external_channels():
    graph = _team_graph()
    nodes = _team_nodes()
    cond = _team_cond()

    mc = nodes["MOCK_ATTEMPT_COLLECT"]
    assert mc["kind"] == "interrupt"
    assert mc["writes"] == ["mockResult"]
    assert "mockResult" in mc["reads"] and "mockExam" in mc["reads"]
    assert any(e["from"] == "MOCK_ATTEMPT_COLLECT" and e["to"] == "RUBRIC_ERROR_AUDIT" for e in graph["edges"])
    assert cond["MOCK_EXAM_GEN"]["default"] == {"to": "MOCK_ATTEMPT_COLLECT", "edgeKind": "forward"}

    writers = {}
    for node in graph["nodes"]:
        for ch in node["writes"]:
            writers.setdefault(ch, []).append(node["id"])
    assert writers["mockResult"] == ["MOCK_ATTEMPT_COLLECT"]
    assert writers["timedMockResult"] == ["TIMED_MOCK"]
    assert writers["planApproval"] == ["PLAN_APPROVAL"]
    assert writers["showDeliverDecision"] == ["SHOW_DELIVER"]
    assert writers["g10Decision"] == ["SAFETY_STOP"]
    assert "g10Ledger" in graph["channels"] and "g10Ledger" not in writers

    rubric = nodes["RUBRIC_ERROR_AUDIT"]
    assert rubric["inputMap"]["timedMockResult"] == "timedMockResult"
    assert rubric["inputMap"]["mockResult"] == "mockResult"
    score = nodes["SCORE_ANALYTICS"]
    assert set(score["reads"]) <= set(score["inputMap"]), (score["reads"], score["inputMap"])

    channels = ("objective", "planApproval", "timedMockResult", "mockResult",
                "showDeliverDecision", "g10Decision", "g10Ledger")
    assert all(ch in graph["notes"] for ch in channels)
    wf = _workflow_md()
    assert all(ch in wf for ch in channels)


def test_team_graph_l6_g10_ledger_and_limits_docs():
    graph = _team_graph()
    nodes = _team_nodes()
    guard = nodes["MINOR_GUARD_AUDIT"]
    assert "g10Ledger" in guard["reads"]
    first = _team_cond()["MINOR_GUARD_AUDIT"]["cases"][0]
    assert first == {
        "when": {"channel": "g10Ledger", "pointer": "/lastTrip", "op": "exists"},
        "to": "SAFETY_STOP",
        "edgeKind": "forward",
    }
    assert graph["limits"] == {"maxSupersteps": 64, "repeatLimit": 2}
    wf = _workflow_md()
    assert "limits.maxSupersteps=64" in wf and "repeatLimit=2" in wf
    assert "g10Ledger" in wf


def test_workflow_md_closure_alignment():
    wf = _workflow_md()
    start = wf.index("<!-- stage:CLOSURE -->")
    end = wf.index("<!-- /stage:CLOSURE -->")
    closure = wf[start:end]
    for field in ("nodeId", "childLockSha256", "resultRef", "resultSha256", "rigorInheritance",
                  "branchIndex", "parentRunId", "peerId", "peerVersion",
                  "parentEffectiveRigor", "childEffectiveRigor", "plannedNodes",
                  "completedNodes", "learningRecords"):
        assert field in closure, field
    for status in ("succeeded", "failed", "stopped", "blocked"):
        assert status in closure, status
    assert "`ok`" not in closure and "写 `ok`" not in closure
    assert "validate_consistency.py" in closure


def test_validate_consistency_python39_syntax_and_no_third_party_deps():
    import ast

    src = SCRIPTS_DIR / "validate_consistency.py"
    text = src.read_text(encoding="utf-8")
    ast.parse(text, filename=str(src), feature_version=(3, 9))
    for forbidden in ("import jsonschema", "from jsonschema", "import yaml", "import requests"):
        assert forbidden not in text
