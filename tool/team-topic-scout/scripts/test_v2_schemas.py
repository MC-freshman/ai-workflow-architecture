#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Positive and negative contract tests for all 6 team-topic-scout v2 JSON schemas.

Explicitly enforces the user hard rules:
- collision-check: preprint + partial + kill FAILS; preprint + exact + kill PASSES;
  preprint + partial + monitor PASSES; peer-reviewed + partial + kill PASSES;
  preprintCannotFinalKill=false FAILS; kill + finalCollisionBasis=none FAILS.
- support-gate: passed=true requires ccfACount>=2 AND sameMechanismAndObjectCount>=1
  AND preprintOnlyHopsCount==0.
- entry-gate-handoff: entryGate validated 1:1 against team-research run-profile-v2
  properties.entryGate.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schemas" / "v2"
EXPECTED = [
    "closure-v2.schema.json",
    "collision-check-v2.schema.json",
    "entry-gate-handoff-v2.schema.json",
    "run-profile-v2.schema.json",
    "support-gate-v2.schema.json",
    "topic-card-v2.schema.json",
]
TEAM_RESEARCH_ENTRY_GATE = (
    Path(__file__).resolve().parents[2]
    / "team-research" / "schemas" / "v2" / "run-profile-v2.schema.json"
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


def test_all_six_schemas_present_and_meta_valid():
    names = sorted(p.name for p in SCHEMA_DIR.glob("*.json"))
    assert names == sorted(EXPECTED)
    for name in EXPECTED:
        schema = _load(name)
        assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
        Draft202012Validator.check_schema(schema)


# ---------------------------------------------------------------------------
# run-profile-v2 (ai-topic-scout-run-profile/v2)
# ---------------------------------------------------------------------------

def _run_profile():
    return {
        "schema": "ai-topic-scout-run-profile/v2",
        "domain": "AI 安全的越狱攻防",
        "contributionMode": "attack-and-defense-only",
        "requireCompleteAttackRoute": True,
        "requireFullTextNotes": True,
        "minCcfASupport": 2,
        "constraintProfile": "standard",
        "academicContextOnly": True,
        "dualUseRiskTriggers": [],
    }


def test_run_profile_v2():
    name = "run-profile-v2.schema.json"
    doc = _run_profile()
    _valid(name, doc)
    for mode in ("attack-and-defense-only", "non-empirical-general", "allow-measurement"):
        d = copy.deepcopy(doc)
        d["contributionMode"] = mode
        _valid(name, d)

    bad = copy.deepcopy(doc)
    bad["schema"] = "ai-research-run-profile/v2"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["contributionMode"] = "empirical-only"
    _invalid(name, bad)
    # requireFullTextNotes is const true: abstract-only reading can never be declared.
    bad = copy.deepcopy(doc)
    bad["requireFullTextNotes"] = False
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    del bad["requireFullTextNotes"]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["minCcfASupport"] = -1
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["constraintProfile"] = "turbo"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["domain"] = "x"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["academicContextOnly"] = "yes"
    _invalid(name, bad)


# ---------------------------------------------------------------------------
# topic-card-v2 (ai-topic-card/v2)
# ---------------------------------------------------------------------------

def _neighbor():
    return {
        "title": "Jailbreakzoo: benchmarking adversarial prompts",
        "venue": "IEEE S&P 2025",
        "isPreprint": False,
        "readingDepth": "full-text",
        "sameMechanism": True,
        "sameObject": False,
    }


def _hop():
    return {
        "hopId": "H1",
        "mechanism": "defense-aware prompt rewriting loop",
        "precondition": "公开防御模型可复现",
        "representativeWork": "Pair-style adversarial prompting, USENIX Sec 2024",
        "venueStatus": "peer-reviewed",
        "isPreprint": False,
    }


def _six_plus_six():
    keys = [
        "gapReal", "gapUncovered", "gapGrounded", "gapNonEmpiricalViable",
        "gapRouteComplete", "gapDefensible", "fullTextNotes", "citationSupport",
        "venueStatusVerified", "preprintMargin", "collisionMargin", "boundaryStatement",
    ]
    return {k: "pass" for k in keys}


def _topic_card():
    return {
        "schema": "ai-topic-card/v2",
        "id": "T-001",
        "title": "防御感知的越狱攻击链空白：把已有攻击步串成完整攻防链",
        "gapType": "chain-composition",
        "oneSentenceBoundary": "本研究只做攻击链组合与防御侧反推，不做新攻击算法也不做实证测量。",
        "nearestNeighbors": [_neighbor(), _neighbor(), _neighbor()],
        "noSinglePaperCoverage": True,
        "argumentMode": "attack-defense-chain",
        "completeAttackRoute": [_hop(), _hop()],
        "collisionRisk": "low",
        "fatalRejectionRisks": ["评审认为组合式贡献新颖性不足"],
        "sixPlusSixCheck": _six_plus_six(),
        "verdict": "shortlist",
    }


def test_topic_card_v2():
    name = "topic-card-v2.schema.json"
    doc = _topic_card()
    _valid(name, doc)

    bad = copy.deepcopy(doc)
    bad["id"] = "T-1"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["gapType"] = "unknown-gap"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["nearestNeighbors"] = doc["nearestNeighbors"][:2]
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["nearestNeighbors"] = doc["nearestNeighbors"] + [_neighbor(), _neighbor(), _neighbor()]
    _invalid(name, bad)  # 6 neighbors out of bounds
    bad = copy.deepcopy(doc)
    bad["argumentMode"] = "empirical-benchmark"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["completeAttackRoute"] = []
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["collisionRisk"] = "extreme"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["sixPlusSixCheck"]["gapReal"] = "unknown"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    del bad["sixPlusSixCheck"]["boundaryStatement"]
    _invalid(name, bad)
    # shortlist requires noSinglePaperCoverage=true
    bad = copy.deepcopy(doc)
    bad["noSinglePaperCoverage"] = False
    _invalid(name, bad)
    # reject requires at least one fatal rejection risk
    bad = copy.deepcopy(doc)
    bad["verdict"] = "reject"
    bad["fatalRejectionRisks"] = []
    _invalid(name, bad)
    ok_reject = copy.deepcopy(doc)
    ok_reject["verdict"] = "reject"
    ok_reject["noSinglePaperCoverage"] = False
    _valid(name, ok_reject)
    for verdict in ("candidate-only", "downgrade-lead"):
        d = copy.deepcopy(doc)
        d["verdict"] = verdict
        d["noSinglePaperCoverage"] = False
        _valid(name, d)


# ---------------------------------------------------------------------------
# collision-check-v2 (ai-topic-collision-check/v2) — user hard rule enforcement
# ---------------------------------------------------------------------------

def _colliding(is_preprint: bool, overlap: str):
    return {
        "title": "Prompt-injection defense taxonomy",
        "ref": "arXiv:2501.00000" if is_preprint else "DOI:10.1109/SP.2025.00000",
        "venue": "arXiv preprint" if is_preprint else "IEEE S&P 2025",
        "isPreprint": is_preprint,
        "overlapLevel": overlap,
        "readingDepth": "full-text",
        "notes": "机制同、对象不同" if overlap == "partial" else "本质相同",
    }


def _collision(colliding, decision, basis, preprint_rule=True):
    return {
        "schema": "ai-topic-collision-check/v2",
        "topicCardId": "T-001",
        "queriesTried": ["prompt injection defense chain composition"],
        "databasesVisited": ["DBLP", "Google Scholar"],
        "databasesUnvisited": ["Web of Science"],
        "collidingPapers": colliding,
        "finalCollisionBasis": basis,
        "preprintCannotFinalKill": preprint_rule,
        "killOrNarrowDecision": decision,
        "cannotClaimPhrases": ["尚无同题工作"],
    }


def test_collision_check_v2_user_hard_rule():
    name = "collision-check-v2.schema.json"
    base = _collision([], "survive", "none")
    _valid(name, base)

    # 1. preprint + partial + kill FAILS (the exact user rule)
    _invalid(name, _collision([_colliding(True, "partial")], "kill", "preprint-exact-only"))
    # 2. preprint + exact + kill PASSES
    _valid(name, _collision([_colliding(True, "exact")], "kill", "preprint-exact-only"))
    # 3. preprint + partial + monitor PASSES
    _valid(name, _collision([_colliding(True, "partial")], "monitor", "none"))
    # 4. peer-reviewed + partial + kill PASSES
    _valid(name, _collision([_colliding(False, "partial")], "kill", "peer-reviewed-partial"))
    # 5. preprintCannotFinalKill=false FAILS (const true)
    _invalid(name, _collision([_colliding(False, "exact")], "kill", "peer-reviewed-exact", preprint_rule=False))
    # 6. kill + finalCollisionBasis=none FAILS
    _invalid(name, _collision([_colliding(False, "partial")], "kill", "none"))
    # kill + preprint orthogonal only FAILS
    _invalid(name, _collision([_colliding(True, "orthogonal")], "kill", "preprint-exact-only"))
    # kill + empty collidingPapers FAILS (contains needs a match)
    _invalid(name, _collision([], "kill", "peer-reviewed-exact"))
    # kill + peer-reviewed exact PASSES
    _valid(name, _collision([_colliding(False, "exact")], "kill", "peer-reviewed-exact"))
    # narrow / monitor / survive with preprint partial PASSES
    for decision in ("narrow", "monitor", "survive"):
        _valid(name, _collision([_colliding(True, "partial")], decision, "none"))

    bad = copy.deepcopy(base)
    bad["schema"] = "ai-research-collision/v1"
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["queriesTried"] = []
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["topicCardId"] = "T1"
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["killOrNarrowDecision"] = "defer"
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["collidingPapers"] = [{"title": "x", "isPreprint": True}]
    _invalid(name, bad)
    bad = copy.deepcopy(base)
    bad["collidingPapers"] = [dict(_colliding(True, "partial"), overlapLevel="unknown")]
    _invalid(name, bad)


# ---------------------------------------------------------------------------
# support-gate-v2 (ai-topic-support-gate/v2)
# ---------------------------------------------------------------------------

def _support_gate(**overrides):
    doc = {
        "schema": "ai-topic-support-gate/v2",
        "ccfACount": 2,
        "sameMechanismAndObjectCount": 1,
        "preprintOnlyHopsCount": 0,
        "leadsExcludedFromSupport": True,
        "verdict": "strict-pass",
        "passed": True,
    }
    doc.update(overrides)
    return doc


def test_support_gate_v2():
    name = "support-gate-v2.schema.json"
    # strict-pass valid combo PASSES
    _valid(name, _support_gate())
    # passed=true requires ccfACount>=2
    _invalid(name, _support_gate(ccfACount=1, verdict="candidate-only"))
    # passed=true requires sameMechanismAndObjectCount>=1
    _invalid(name, _support_gate(sameMechanismAndObjectCount=0, verdict="candidate-only"))
    # passed=true requires preprintOnlyHopsCount==0
    _invalid(name, _support_gate(preprintOnlyHopsCount=1, verdict="candidate-only"))
    # strict-pass verdict implies passed=true
    _invalid(name, _support_gate(passed=False, verdict="strict-pass"))
    # candidate-only with passed=false PASSES
    _valid(name, _support_gate(ccfACount=1, sameMechanismAndObjectCount=0, verdict="candidate-only", passed=False))
    # expand-search PASSES with passed=false
    _valid(name, _support_gate(ccfACount=0, sameMechanismAndObjectCount=0, verdict="expand-search", passed=False))

    bad = _support_gate()
    bad["schema"] = "ai-topic-support/v1"
    _invalid(name, bad)
    bad = _support_gate()
    bad["leadsExcludedFromSupport"] = False
    _invalid(name, bad)
    bad = _support_gate()
    bad["ccfACount"] = "two"
    _invalid(name, bad)
    bad = _support_gate()
    bad["verdict"] = "pass-with-notes"
    _invalid(name, bad)
    ok_override = _support_gate(ccfACount=1, sameMechanismAndObjectCount=0, verdict="candidate-only", passed=False, overrideReason="前沿领域 CCF-A 供给不足，评审默认接受顶会 workshop")
    _valid(name, ok_override)


# ---------------------------------------------------------------------------
# entry-gate-handoff-v2 (ai-topic-entry-gate-handoff/v2) — 1:1 with team-research
# ---------------------------------------------------------------------------

def _entry_gate():
    return {
        "gapConfirmed": True,
        "objectiveConfirmed": True,
        "gapEvidenceRef": "run://scout-2026/T-001/collision-survive",
        "objectiveStatement": "把防御感知的越狱攻击步组合成完整攻防链并给出可辩护边界",
        "confirmedBy": "human-approval/TOPIC_SHORTLIST_APPROVAL",
    }


def _handoff():
    return {
        "schema": "ai-topic-entry-gate-handoff/v2",
        "selectedTopicCardId": "T-001",
        "recommendedTrack": "lit-review",
        "entryGate": _entry_gate(),
    }


def test_entry_gate_handoff_v2_one_to_one_with_team_research():
    name = "entry-gate-handoff-v2.schema.json"
    doc = _handoff()
    _valid(name, doc)
    for track in ("lit-review", "hypothesis-design", "compute-experiment"):
        d = copy.deepcopy(doc)
        d["recommendedTrack"] = track
        _valid(name, d)

    # 1:1 check: the entryGate object must validate against team-research's
    # run-profile-v2 properties.entryGate sub-schema verbatim.
    tr_schema = json.loads(TEAM_RESEARCH_ENTRY_GATE.read_text(encoding="utf-8"))
    sub = tr_schema["properties"]["entryGate"]
    Draft202012Validator.check_schema(sub)
    errs = list(Draft202012Validator(sub).iter_errors(doc["entryGate"]))
    assert not errs, "entryGate not 1:1 with team-research: %s" % [e.message for e in errs]

    bad = copy.deepcopy(doc)
    bad["entryGate"]["gapEvidenceRef"] = ""
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["entryGate"]["objectiveStatement"] = "短"
    # both confirmed requires confirmedBy (string) - statement too short fails
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["entryGate"]["confirmedBy"] = None
    _invalid(name, bad)  # both confirmed requires non-null confirmedBy
    bad = copy.deepcopy(doc)
    bad["entryGate"]["extraField"] = 1
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["selectedTopicCardId"] = "T-42"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["recommendedTrack"] = "build-demo"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    del bad["entryGate"]
    _invalid(name, bad)


# ---------------------------------------------------------------------------
# closure-v2 (ai-topic-scout-closure/v2)
# ---------------------------------------------------------------------------

def _closure():
    return {
        "schema": "ai-topic-scout-closure/v2",
        "shortlistedCount": 2,
        "candidateOnlyCount": 1,
        "rejectedOrCollidedCount": 3,
        "leadsPoolCount": 12,
        "handoffRef": "run://scout-2026/handoff/T-001",
        "unvisitedDatabases": ["Web of Science"],
        "decisionLog": ["T-003 因预印本 partial 命中仅降级为 lead，未判 kill"],
    }


def test_closure_v2():
    name = "closure-v2.schema.json"
    doc = _closure()
    _valid(name, doc)
    no_handoff = copy.deepcopy(doc)
    no_handoff["handoffRef"] = None
    _valid(name, no_handoff)

    for key in ("shortlistedCount", "candidateOnlyCount", "rejectedOrCollidedCount",
                "leadsPoolCount", "handoffRef", "unvisitedDatabases", "decisionLog"):
        bad = copy.deepcopy(doc)
        del bad[key]
        _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["shortlistedCount"] = -1
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["handoffRef"] = "run"
    _invalid(name, bad)
    bad = copy.deepcopy(doc)
    bad["schema"] = "ai-team-closure/v2"
    _invalid(name, bad)
