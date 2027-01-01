#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Zero-dependency consistency checks for team-k12-study closure and calibration logs.

JSON Schema cannot express cross-field arithmetic or set equality, so this script enforces:
- closure: when status == "succeeded", plannedNodes is non-empty,
  set(plannedNodes) == set(completedNodes), every peerRun is a completed
  ai-subgraph-handoff/v2 with complete evidence fields, and learningRecords is non-empty.
- calibration-log: every entry satisfies
  abs(calibrationDelta - (actualScore - predictedConfidence)) < 1e-9.

Python 3.9+, zero third-party dependencies.
Exit codes: 0 all inputs valid, 1 validation failure, 2 usage/input error.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
CLOSURE_SCHEMA = "ai-k12-closure/v2"
CALIBRATION_SCHEMA = "ai-k12-calibration-log/v2"
CLOSURE_STATUSES = ("succeeded", "failed", "stopped", "blocked")
HANDOFF_SCHEMA = "ai-subgraph-handoff/v2"
HANDOFF_REQUIRED_STR = (
    "parentRunId",
    "nodeId",
    "peerId",
    "peerVersion",
    "parentEffectiveRigor",
    "childEffectiveRigor",
    "rigorInheritance",
    "childRunId",
    "resultRef",
)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))


def _is_nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_handoff(index: int, item: Any) -> List[str]:
    errors: List[str] = []
    prefix = "peerRuns[%d]" % index
    if not isinstance(item, dict):
        return ["%s must be an object" % prefix]
    if item.get("schema") != HANDOFF_SCHEMA:
        errors.append("%s.schema must be %s" % (prefix, HANDOFF_SCHEMA))
    if item.get("status") != "completed":
        errors.append("%s.status must be 'completed' when closure status is succeeded" % prefix)
    for key in HANDOFF_REQUIRED_STR:
        if not _is_nonempty_str(item.get(key)):
            errors.append("%s.%s must be a non-empty string" % (prefix, key))
    branch_index = item.get("branchIndex")
    if not isinstance(branch_index, int) or isinstance(branch_index, bool) or branch_index < 0:
        errors.append("%s.branchIndex must be an integer >= 0" % prefix)
    for key in ("childLockSha256", "resultSha256"):
        value = item.get(key)
        if not isinstance(value, str) or not HEX64_RE.fullmatch(value):
            errors.append("%s.%s must be a 64-char lowercase hex sha256" % (prefix, key))
    return errors


def validate_closure(doc: Any) -> List[str]:
    """Return a list of consistency errors for an ai-k12-closure/v2 document."""
    errors: List[str] = []
    if not isinstance(doc, dict):
        return ["closure document must be a JSON object"]
    if doc.get("schema") != CLOSURE_SCHEMA:
        errors.append("closure.schema must be %s" % CLOSURE_SCHEMA)
    status = doc.get("status")
    if status not in CLOSURE_STATUSES:
        errors.append("closure.status must be one of %s" % (list(CLOSURE_STATUSES),))
        return errors
    planned = doc.get("plannedNodes")
    completed = doc.get("completedNodes")
    if not isinstance(planned, list):
        errors.append("closure.plannedNodes must be an array")
        planned = None
    if not isinstance(completed, list):
        errors.append("closure.completedNodes must be an array")
        completed = None
    if status != "succeeded":
        return errors

    if planned is not None:
        if len(planned) == 0:
            errors.append("closure.plannedNodes must be non-empty when status is succeeded")
        elif not all(_is_nonempty_str(x) for x in planned):
            errors.append("closure.plannedNodes entries must be non-empty strings")
    if completed is not None:
        if len(completed) == 0:
            errors.append("closure.completedNodes must be non-empty when status is succeeded")
        elif not all(_is_nonempty_str(x) for x in completed):
            errors.append("closure.completedNodes entries must be non-empty strings")
    if planned is not None and completed is not None:
        if all(isinstance(x, str) for x in planned) and all(isinstance(x, str) for x in completed):
            missing = sorted(set(planned) - set(completed))
            extra = sorted(set(completed) - set(planned))
            if missing:
                errors.append("closure.completedNodes missing planned node(s): %s" % ", ".join(missing))
            if extra:
                errors.append("closure.completedNodes contains unplanned node(s): %s" % ", ".join(extra))

    peer_runs = doc.get("peerRuns")
    if not isinstance(peer_runs, list):
        errors.append("closure.peerRuns must be an array")
    elif len(peer_runs) == 0:
        errors.append("closure.peerRuns must be non-empty when status is succeeded")
    else:
        for idx, item in enumerate(peer_runs):
            errors.extend(_validate_handoff(idx, item))

    records = doc.get("learningRecords")
    if not isinstance(records, list):
        errors.append("closure.learningRecords must be an array")
    elif len(records) == 0:
        errors.append("closure.learningRecords must be non-empty when status is succeeded")
    return errors


def validate_calibration_log(doc: Any) -> List[str]:
    """Return a list of consistency errors for an ai-k12-calibration-log/v2 document."""
    errors: List[str] = []
    if not isinstance(doc, dict):
        return ["calibration-log document must be a JSON object"]
    if doc.get("schema") != CALIBRATION_SCHEMA:
        errors.append("calibration-log.schema must be %s" % CALIBRATION_SCHEMA)
    entries = doc.get("entries")
    if not isinstance(entries, list):
        errors.append("calibration-log.entries must be an array")
        return errors
    for idx, entry in enumerate(entries):
        prefix = "entries[%d]" % idx
        if not isinstance(entry, dict):
            errors.append("%s must be an object" % prefix)
            continue
        entry_id = entry.get("id")
        if _is_nonempty_str(entry_id):
            prefix = "%s(%s)" % (prefix, entry_id)
        predicted = entry.get("predictedConfidence")
        actual = entry.get("actualScore")
        delta = entry.get("calibrationDelta")
        if not _is_number(predicted):
            errors.append("%s.predictedConfidence must be a finite number" % prefix)
        if not _is_number(actual):
            errors.append("%s.actualScore must be a finite number" % prefix)
        if not _is_number(delta):
            errors.append("%s.calibrationDelta must be a finite number" % prefix)
        if _is_number(predicted) and _is_number(actual) and _is_number(delta):
            expected = float(actual) - float(predicted)
            if abs(float(delta) - expected) >= 1e-9:
                errors.append(
                    "%s.calibrationDelta=%s does not equal actualScore(%s) - predictedConfidence(%s)=%s"
                    % (prefix, delta, actual, predicted, expected)
                )
    return errors


def validate_document(doc: Any) -> Dict[str, Any]:
    """Auto-detect the schema field and return a single result object."""
    schema = doc.get("schema") if isinstance(doc, dict) else None
    if schema == CLOSURE_SCHEMA:
        kind = "closure"
        errors = validate_closure(doc)
    elif schema == CALIBRATION_SCHEMA:
        kind = "calibration-log"
        errors = validate_calibration_log(doc)
    else:
        kind = "unknown"
        errors = ["unrecognized schema: %r" % (schema,)]
    return {"kind": kind, "ok": not errors, "errors": errors}


def _load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate team-k12-study closure and calibration-log consistency (zero third-party deps)."
    )
    parser.add_argument("--closure", action="append", default=[], help="path to an ai-k12-closure/v2 JSON file")
    parser.add_argument(
        "--calibration-log",
        action="append",
        default=[],
        dest="calibration_logs",
        help="path to an ai-k12-calibration-log/v2 JSON file",
    )
    parser.add_argument("--input", action="append", default=[], help="auto-detect by schema field")
    args = parser.parse_args(argv)

    jobs: List[tuple] = []
    for raw in args.closure:
        jobs.append(("closure", Path(raw)))
    for raw in args.calibration_logs:
        jobs.append(("calibration-log", Path(raw)))
    for raw in args.input:
        jobs.append(("auto", Path(raw)))
    if not jobs:
        sys.stderr.write("at least one of --closure / --calibration-log / --input is required\n")
        return 2

    results: List[Dict[str, Any]] = []
    for expected_kind, path in jobs:
        if not path.is_file():
            sys.stderr.write("INPUT_NOT_FOUND: %s\n" % path)
            return 2
        try:
            doc = _load_json(path)
        except (OSError, ValueError) as exc:
            sys.stderr.write("INPUT_UNREADABLE: %s: %s\n" % (path, exc))
            return 2
        if expected_kind == "closure":
            errs = validate_closure(doc)
            result = {"kind": "closure", "ok": not errs, "errors": errs}
        elif expected_kind == "calibration-log":
            errs = validate_calibration_log(doc)
            result = {"kind": "calibration-log", "ok": not errs, "errors": errs}
        else:
            result = validate_document(doc)
        result["source"] = str(path)
        results.append(result)

    all_errors = [err for res in results for err in res["errors"]]
    out = {
        "schema": "ai-k12-consistency-report/v1",
        "ok": not all_errors,
        "checked": len(results),
        "results": results,
        "errors": all_errors,
    }
    sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
