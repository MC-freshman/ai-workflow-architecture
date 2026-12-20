"""P8 rule lane: previous probe vs current probe -> one drift record.

The record has exactly five keys ``detectedAt`` / ``comparedTo`` / ``changes`` / ``impact``
/ ``reason``; ``reason`` appears only when ``impact`` is blocking. Impact is one of
none / notice / blocking (零 token 可复核). Exact ``id@version`` matching only: a version
difference is always ``notice``; a capability that disappeared (or an mcp that reports an
unavailable status) is ``blocking``. Only the latest record is kept. A first look — no
previous probe on this machine yet, e.g. the first open on another end — is never judged
as drift (换端首次不判漂移；规则道没报不等于没漂移，模型道负责首探)。
"""

from pathlib import Path

from .probe import (
    ProbeError,
    atomic_write_json,
    iso_now,
    load_json_file,
    read_probe,
    split_native_entry,
)

IMPACTS = ("none", "notice", "blocking")
UNAVAILABLE_STATUSES = frozenset(
    ("unavailable", "missing", "stopped", "error", "failed", "down", "not-ready", "not_ready")
)


def _order(impact):
    return IMPACTS.index(impact)


def _change(category, ident, before, after, impact, note):
    return {
        "category": category,
        "id": ident,
        "from": before,
        "to": after,
        "impact": impact,
        "note": note,
    }


def _index_native(entries):
    indexed = {}
    for entry in entries:
        _, ident, version = split_native_entry(entry)
        indexed[ident] = version
    return indexed


def _diff_versions(category, before, after):
    changes = []
    for ident in sorted(set(before) - set(after)):
        changes.append(_change(category, ident, before[ident], None, "blocking", "capability-missing"))
    for ident in sorted(set(after) - set(before)):
        changes.append(_change(category, ident, None, after[ident], "notice", "capability-added"))
    for ident in sorted(set(before) & set(after)):
        if before[ident] != after[ident]:
            changes.append(
                _change(category, ident, before[ident], after[ident], "notice", "version-difference")
            )
    return changes


def _diff_mcp(before, after):
    changes = []
    for ident in sorted(set(before) - set(after)):
        changes.append(_change("mcp", ident, before[ident], None, "blocking", "capability-missing"))
    for ident in sorted(set(after) - set(before)):
        changes.append(_change("mcp", ident, None, after[ident], "notice", "capability-added"))
    for ident in sorted(set(before) & set(after)):
        if before[ident] == after[ident]:
            continue
        unavailable = after[ident].lower() in UNAVAILABLE_STATUSES
        changes.append(
            _change(
                "mcp",
                ident,
                before[ident],
                after[ident],
                "blocking" if unavailable else "notice",
                "capability-unavailable" if unavailable else "status-difference",
            )
        )
    return changes


def diff_probes(previous, current):
    changes = []
    if previous["harness"] != current["harness"]:
        changes.append(
            _change(
                "harness",
                "harness",
                previous["harness"],
                current["harness"],
                "notice",
                "harness-difference",
            )
        )
    changes.extend(_diff_versions("native", _index_native(previous["native"]), _index_native(current["native"])))
    changes.extend(_diff_versions("interpreters", previous["interpreters"], current["interpreters"]))
    changes.extend(_diff_mcp(previous["mcp"], current["mcp"]))
    return changes


def aggregate_impact(changes):
    impact = "none"
    for change in changes:
        if _order(change["impact"]) > _order(impact):
            impact = change["impact"]
    return impact


def blocking_reason(changes):
    missing = sorted(
        "%s:%s" % (change["category"], change["id"])
        for change in changes
        if change["impact"] == "blocking"
    )
    if not missing:
        return None
    return "missing or unavailable capability: " + ", ".join(missing)


def make_record(previous, current, now=None):
    changes = diff_probes(previous, current)
    impact = aggregate_impact(changes)
    record = {
        "detectedAt": now or iso_now(),
        "comparedTo": previous.get("capturedAt"),
        "changes": changes,
        "impact": impact,
    }
    if impact == "blocking":
        record["reason"] = blocking_reason(changes)
    return record


def drift_path(state_dir):
    return Path(state_dir) / "drift" / "latest.json"


def run_diff(state_dir, now=None):
    current = read_probe(state_dir, "current")
    if current is None:
        raise ProbeError("no probe captured yet; run the probe command first")
    previous = read_probe(state_dir, "previous")
    if previous is None:
        # First look on this machine / first open on another end: never judged as drift.
        return {"firstLook": True, "record": None, "driftPath": None}
    record = make_record(previous, current, now=now)
    atomic_write_json(drift_path(state_dir), record)
    return {"firstLook": False, "record": record, "driftPath": str(drift_path(state_dir))}


def read_latest_drift(state_dir):
    path = drift_path(state_dir)
    if not path.exists():
        return None
    return load_json_file(path, "drift record")