#!/usr/bin/env python3
"""External read-only G9 skill receipt checker (supports v1/v2 stage-skills and optional catalogLoaded)."""

import argparse
import datetime
import hashlib
import json
import re
import sys
from pathlib import Path

RECEIPT_SCHEMA = "ai-skill-receipt/v1"
HOST_INVOCATION_SCHEMA = "ai-host-invocations/v1"
HOST_INVOCATION_TOP_KEYS = {"schema", "runId", "nodeId", "attempt", "invocations"}
HOST_INVOCATION_ITEM_KEYS = {"skillId", "entrySha256", "actor", "invocationSource", "userDirectiveSha256", "invokedAt"}
SAFE_NODE_ID_RE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
BARE_SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
ISO_TZ_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$")
OPT_OUT_TOP_KEYS = {"profile", "skills"}
OPT_OUT_ITEM_KEYS = {"skillId", "reason"}
OPT_OUT_PROFILE_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
RECEIPT_REQUIRED_KEYS = {"schema", "stage", "appliedSkills", "skippedSkills"}
RECEIPT_OPTIONAL_KEYS = {"catalogLoaded"}
RECEIPT_ALLOWED_KEYS = RECEIPT_REQUIRED_KEYS | RECEIPT_OPTIONAL_KEYS
SKIPPED_ITEM_KEYS = {"skillId", "reason"}
CATALOG_ITEM_KEYS = {"id", "sha256", "purpose", "evidenceQuote"}
STAGE_SKILLS_SCHEMA_V1 = "ai-team-stage-skills/v1"
STAGE_SKILLS_SCHEMA_V2 = "ai-team-stage-skills/v2"
PLACEHOLDER_WORD_RE = re.compile(r"\b(tbd|todo)\b", re.IGNORECASE)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json_strict(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"missing file: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def strip_version(ref: str) -> str:
    return ref.split("@", 1)[0]


def context_set_from_lock(lock_obj: dict) -> set:
    raw = ((lock_obj or {}).get("execution") or {}).get("contextSkills") or []
    return {strip_version(x) for x in raw if isinstance(x, str) and x.strip()}


def strip_frontmatter(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0] == "---":
        for idx in range(1, len(lines)):
            if lines[idx] == "---":
                return "\n".join(lines[idx + 1:])
    return text


def emit_result(mode: str, report_scope: str, checks: dict, failures: list, context_skills: list, undelivered: list, details: dict) -> int:
    dedup_failures = list(dict.fromkeys(failures))
    ok_val = len(dedup_failures) == 0
    if mode == "report":
        # Strictly forbid top-level ok/pass/passed/gatePass in report mode.
        payload = {
            "script": "g9_receipt_check",
            "mode": "report",
            "reportScope": report_scope,
            "gateVerdict": "REPORT_ONLY",
            "completed": True,
            "checks": checks,
            "failures": dedup_failures,
            "contextSkills": context_skills,
            "undeliveredRequired": undelivered,
            "details": details,
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0
    payload = {
        "script": "g9_receipt_check",
        "mode": "enforce",
        "reportScope": report_scope,
        "ok": ok_val,
        "checks": checks,
        "failures": dedup_failures,
        "contextSkills": context_skills,
        "undeliveredRequired": undelivered,
        "details": details,
    }
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    return 0 if ok_val else 1


def find_latest_stage_entry(state_obj: dict, stage_id: str):
    completed = state_obj.get("completed") or []
    matches = [r for r in completed if isinstance(r, dict) and r.get("stageId") == stage_id]
    if not matches:
        return None
    return max(matches, key=lambda r: int(r.get("attempt") or 0))


def is_valid_reason(reason) -> bool:
    if not isinstance(reason, str):
        return False
    s = reason.strip()
    if not s:
        return False
    if PLACEHOLDER_WORD_RE.search(s):
        return False
    if "待定" in s or "占位" in s:
        return False
    return True


def resolve_stage_expectations(ss_obj: dict, expected_stage: str, lock_obj: dict) -> dict:
    """Resolve expectedRequired / expectedAllowed for v1 or v2 stage-skills without hardcoding names."""
    schema_ver = ss_obj.get("schema")
    stage_decl = (ss_obj.get("stages") or {}).get(expected_stage)
    raw_scn = ((lock_obj or {}).get("execution") or {}).get("scenario")
    scenario_from_lock = raw_scn if isinstance(raw_scn, str) and raw_scn.strip() else None
    if not isinstance(stage_decl, dict):
        return {
            "schema": schema_ver,
            "declared": False,
            "reqSet": set(),
            "allowedSet": set(),
            "resolvedScenario": None,
            "scenarioFromLock": scenario_from_lock,
            "fallbackUsed": False,
        }
    if schema_ver == STAGE_SKILLS_SCHEMA_V2:
        scenarios = stage_decl.get("scenarios") or {}
        default_scn = stage_decl.get("defaultScenario") or "standard"
        fallback_used = False
        if scenario_from_lock is None:
            scn = default_scn
            fallback_used = True
        else:
            scn = scenario_from_lock
        scn_entry = scenarios.get(scn)
        if not isinstance(scn_entry, dict):
            scn_entry = scenarios.get(default_scn)
            scn = default_scn
            fallback_used = True
        if not isinstance(scn_entry, dict):
            return {
                "schema": schema_ver,
                "declared": False,
                "reqSet": set(),
                "allowedSet": set(),
                "resolvedScenario": scn,
                "scenarioFromLock": scenario_from_lock,
                "fallbackUsed": fallback_used,
            }
        req_set = {x for x in (scn_entry.get("expectedRequired") or []) if isinstance(x, str)}
        allowed_set = {x for x in (scn_entry.get("expectedAllowed") or []) if isinstance(x, str)}
        return {
            "schema": schema_ver,
            "declared": True,
            "reqSet": req_set,
            "allowedSet": allowed_set,
            "resolvedScenario": scn,
            "scenarioFromLock": scenario_from_lock,
            "fallbackUsed": fallback_used,
        }
    req_set = {x for x in (stage_decl.get("requiredSkills") or []) if isinstance(x, str)}
    allowed_set = {x for x in (stage_decl.get("optionalSkills") or []) if isinstance(x, str)}
    return {
        "schema": schema_ver,
        "declared": True,
        "reqSet": req_set,
        "allowedSet": allowed_set,
        "resolvedScenario": None,
        "scenarioFromLock": scenario_from_lock,
        "fallbackUsed": False,
    }


def resolve_skills_root(args, ss_path: Path, lock_obj: dict):
    if args.skills_root:
        return Path(args.skills_root)
    sel_agent = ((lock_obj or {}).get("selection") or {}).get("agent")
    agent_id = None
    if isinstance(sel_agent, str) and sel_agent.strip():
        agent_id = sel_agent.split(":", 1)[1] if ":" in sel_agent else sel_agent
        agent_id = agent_id.split("@", 1)[0]
    team_root = Path(args.team_root) if args.team_root else ss_path.parent
    if agent_id:
        cand = team_root / "agents" / agent_id / "skills"
        if cand.is_dir():
            return cand
    return None


def _valid_iso_tz(val) -> bool:
    if not isinstance(val, str) or not ISO_TZ_RE.match(val):
        return False
    try:
        datetime.datetime.fromisoformat(val.replace("Z", "+00:00").replace("z", "+00:00"))
        return True
    except ValueError:
        return False


def _load_host_invocation_pool(log_paths: list, expected_run_id: str, expected_node_id):
    """Pure stdlib validation of ai-host-invocations/v1 sidecar logs (#150 Q4/Q9)."""
    if not isinstance(expected_node_id, str) or not SAFE_NODE_ID_RE.match(expected_node_id):
        return set(), False
    if not log_paths:
        return set(), False
    verified_pairs = set()
    all_valid = True
    for raw_p in log_paths:
        p = Path(raw_p)
        if not p.is_file():
            all_valid = False
            continue
        try:
            obj = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            all_valid = False
            continue
        if (
            not isinstance(obj, dict)
            or set(obj.keys()) != HOST_INVOCATION_TOP_KEYS
            or obj.get("schema") != HOST_INVOCATION_SCHEMA
            or not isinstance(obj.get("runId"), str) or not obj["runId"]
            or not isinstance(obj.get("nodeId"), str) or not SAFE_NODE_ID_RE.match(obj["nodeId"])
            or not isinstance(obj.get("attempt"), int) or isinstance(obj.get("attempt"), bool) or obj["attempt"] < 1
            or not isinstance(obj.get("invocations"), list) or len(obj["invocations"]) < 1
        ):
            all_valid = False
            continue
        if obj["runId"] != expected_run_id or obj["nodeId"] != expected_node_id:
            all_valid = False
            continue
        for item in obj["invocations"]:
            if (
                not isinstance(item, dict)
                or set(item.keys()) != HOST_INVOCATION_ITEM_KEYS
                or not isinstance(item.get("skillId"), str) or not BARE_SKILL_ID_RE.match(item["skillId"])
                or not isinstance(item.get("entrySha256"), str) or not HEX64_RE.match(item["entrySha256"])
                or not isinstance(item.get("actor"), str) or not item["actor"].strip()
                or item.get("invocationSource") != "user-explicit"
                or not isinstance(item.get("userDirectiveSha256"), str) or not HEX64_RE.match(item["userDirectiveSha256"])
                or not _valid_iso_tz(item.get("invokedAt"))
            ):
                all_valid = False
                continue
            verified_pairs.add((item["skillId"], item["entrySha256"]))
    return verified_pairs, all_valid


def validate_catalog_loaded(raw_catalog, run_dir: Path, lock_obj: dict, c_set: set, a_set: set, s_set: set, snap_path: Path, skills_root, failures: list, checks: dict, details: dict, host_invocation_logs=None) -> set:
    """Validate optional catalogLoaded entries against pinned menu snapshot and on-disk SKILL.md."""
    if not isinstance(raw_catalog, list):
        checks["catalog_loaded_ok"] = False
        failures.append("RECEIPT_FORMAT_INVALID")
        return set()
    if len(raw_catalog) == 0:
        checks["catalog_loaded_ok"] = True
        details["catalogLoadedIds"] = []
        return set()

    expected_cat_sha = ((lock_obj or {}).get("execution") or {}).get("catalogSha256")
    if not isinstance(expected_cat_sha, str) or not HEX64_RE.match(expected_cat_sha.lower()):
        checks["catalog_loaded_ok"] = False
        failures.append("CATALOG_SNAPSHOT_INVALID")
        details["catalogError"] = "missing or invalid lock.execution.catalogSha256"
        return set()
    if not snap_path.is_file():
        checks["catalog_loaded_ok"] = False
        failures.append("CATALOG_SNAPSHOT_INVALID")
        details["catalogError"] = f"snapshot missing: {snap_path}"
        return set()
    if sha256_file(snap_path) != expected_cat_sha.lower():
        checks["catalog_loaded_ok"] = False
        failures.append("CATALOG_SNAPSHOT_INVALID")
        details["catalogError"] = "snapshot sha256 mismatch with run-lock"
        return set()
    try:
        snap_obj = json.loads(snap_path.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        checks["catalog_loaded_ok"] = False
        failures.append("CATALOG_SNAPSHOT_INVALID")
        details["catalogError"] = f"snapshot unreadable: {exc}"
        return set()

    snap_items = snap_obj.get("skills") if isinstance(snap_obj, dict) else None
    if not isinstance(snap_items, list):
        checks["catalog_loaded_ok"] = False
        failures.append("CATALOG_SNAPSHOT_INVALID")
        details["catalogError"] = "snapshot skills array missing"
        return set()
    snap_map = {
        row["id"]: row
        for row in snap_items
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    }

    all_ok = True
    seen = set()
    verified_ids = set()
    recorded_ids = []
    dmi_pool_loaded = False
    dmi_pool = set()
    for item in raw_catalog:
        if not isinstance(item, dict) or set(item.keys()) != CATALOG_ITEM_KEYS:
            all_ok = False
            failures.append("RECEIPT_FORMAT_INVALID")
            continue
        sid = item.get("id")
        sha = item.get("sha256")
        purpose = item.get("purpose")
        quote = item.get("evidenceQuote")
        if (
            not isinstance(sid, str) or not sid.strip() or "@" in sid or sid in seen
            or not isinstance(sha, str) or not HEX64_RE.match(sha.lower())
            or not is_valid_reason(purpose)
            or not isinstance(quote, str) or len(quote.strip()) < 20
        ):
            all_ok = False
            failures.append("RECEIPT_FORMAT_INVALID")
            continue
        seen.add(sid)
        recorded_ids.append(sid)
        sha_l = sha.lower()
        q_clean = quote.strip()

        item_ok = True
        if sid in c_set:
            item_ok = False
            failures.append("CATALOG_OVERLAP_CONTEXT")
        if sid in a_set or sid in s_set:
            item_ok = False
            failures.append("CATALOG_OVERLAP_RECEIPT")
        snap_entry = snap_map.get(sid)
        if snap_entry is None:
            item_ok = False
            failures.append("CATALOG_SKILL_NOT_IN_MENU")
        else:
            snap_sha = str(snap_entry.get("sha256") or "").lower()
            if snap_sha != sha_l:
                item_ok = False
                failures.append("CATALOG_HASH_MISMATCH")
            entry_rel = snap_entry.get("entryRel") or "SKILL.md"
            if skills_root is None:
                item_ok = False
                failures.append("CATALOG_SKILL_FILE_MISSING")
            else:
                skill_file = Path(skills_root) / sid / entry_rel
                if not skill_file.is_file():
                    item_ok = False
                    failures.append("CATALOG_SKILL_FILE_MISSING")
                else:
                    disk_sha = sha256_file(skill_file)
                    if disk_sha != sha_l:
                        item_ok = False
                        failures.append("CATALOG_DISK_HASH_MISMATCH")
                    else:
                        body = strip_frontmatter(skill_file.read_text(encoding="utf-8-sig"))
                        snap_name = str(snap_entry.get("name") or "").strip()
                        snap_desc = str(snap_entry.get("description") or "").strip()
                        if q_clean in (snap_name, snap_desc) or q_clean not in body:
                            item_ok = False
                            failures.append("CATALOG_EVIDENCE_QUOTE_MISMATCH")
        if item_ok and snap_entry is not None and snap_entry.get("disableModelInvocation") is True:
            if not dmi_pool_loaded:
                trace = ((lock_obj or {}).get("execution") or {}).get("x-skillDeliveryTrace")
                trace_node_id = trace.get("nodeId") if isinstance(trace, dict) else None
                dmi_pool, _ = _load_host_invocation_pool(
                    list(host_invocation_logs or []),
                    str((lock_obj or {}).get("runId") or ""),
                    trace_node_id,
                )
                dmi_pool_loaded = True
            if (sid, sha_l) not in dmi_pool:
                item_ok = False
                failures.append("CATALOG_NOT_MODEL_INVOCABLE")
        if item_ok:
            verified_ids.add(sid)
        else:
            all_ok = False

    checks["catalog_loaded_ok"] = all_ok
    details["catalogLoadedIds"] = recorded_ids
    details["catalogVerifiedIds"] = sorted(verified_ids)
    return verified_ids


def validate_skill_opt_out(lock_obj: dict, req_set: set, allowed_set: set, c_set: set, a_set: set, s_set: set, verified_cat_ids: set, failures: list, checks: dict, details: dict) -> set:
    """Validate optional execution.x-skillDeliveryTrace.optOut (Principle #9, non-silent opt-out)."""
    trace = ((lock_obj or {}).get("execution") or {}).get("x-skillDeliveryTrace")
    if not isinstance(trace, dict) or "optOut" not in trace:
        return set()
    raw_oo = trace.get("optOut")
    if not isinstance(raw_oo, dict) or set(raw_oo.keys()) != OPT_OUT_TOP_KEYS:
        checks["opt_out_valid"] = False
        failures.append("OPTOUT_INVALID")
        return set()
    profile = raw_oo.get("profile")
    items = raw_oo.get("skills")
    if not isinstance(profile, str) or not OPT_OUT_PROFILE_RE.match(profile) or not isinstance(items, list) or len(items) == 0:
        checks["opt_out_valid"] = False
        failures.append("OPTOUT_INVALID")
        return set()
    seen = set()
    waived = set()
    reasons = {}
    ok = True
    declared = req_set | allowed_set
    delivered_or_used = c_set | a_set | s_set | verified_cat_ids
    for entry in items:
        if not isinstance(entry, dict) or set(entry.keys()) != OPT_OUT_ITEM_KEYS:
            ok = False
            failures.append("OPTOUT_INVALID")
            continue
        sid = entry.get("skillId")
        reason = entry.get("reason")
        if not isinstance(sid, str) or not BARE_SKILL_ID_RE.match(sid) or sid in seen or not is_valid_reason(reason):
            ok = False
            failures.append("OPTOUT_INVALID")
            continue
        seen.add(sid)
        reasons[sid] = reason.strip()
        if sid not in declared:
            ok = False
            failures.append("OPTOUT_UNDECLARED_SKILL")
            continue
        if sid in delivered_or_used:
            ok = False
            failures.append("OPTOUT_OVERLAP_DELIVERED")
            continue
        waived.add(sid)
    checks["opt_out_valid"] = ok
    details["optOutProfile"] = profile
    details["optedOutSkills"] = sorted(waived)
    details["optOutReasons"] = {k: reasons[k] for k in sorted(reasons)}
    details["effectiveRequiredSkills"] = sorted(req_set - waived)
    return waived


def run_stage_mode(args) -> int:
    run_dir = Path(args.run_dir)
    lock_path = run_dir / "run-lock.json"
    state_path = run_dir / "state.json"
    ss_path = Path(args.stage_skills)
    snap_path = Path(args.catalog_snapshot) if args.catalog_snapshot else (run_dir / "catalog" / "menu-snapshot.json")

    lock_obj = load_json_strict(lock_path)
    state_obj = load_json_strict(state_path)
    ss_obj = load_json_strict(ss_path)

    c_set = context_set_from_lock(lock_obj)
    c_sorted = sorted(c_set)
    exp = resolve_stage_expectations(ss_obj, args.expected_stage, lock_obj)
    stage_declared = exp["declared"]
    req_set = exp["reqSet"]
    allowed_set = exp["allowedSet"]
    schema_ver = exp["schema"]
    is_v2 = schema_ver == STAGE_SKILLS_SCHEMA_V2

    expect_null_parent = bool(getattr(args, "expect_null_parent_run_id", False))
    parent_id_ok = (
        ("parentRunId" in lock_obj and lock_obj["parentRunId"] is None)
        if expect_null_parent
        else (lock_obj.get("parentRunId") == args.expected_parent_run_id)
    )
    failures = []
    checks = {
        "receipt_in_work_outputs": False,
        "receipt_keys_ok": False,
        "stage_matches": False,
        "applied_list_ok": False,
        "skipped_list_ok": False,
        "reason_valid": False,
        "applied_skipped_disjoint": False,
        "applied_subset_context": False,
        "context_accounted": False,
        "catalog_loaded_ok": True,
        "required_applied": False,
        "required_delivered": False,
        "parent_run_id_ok": parent_id_ok,
        "child_lock_sha_ok": HEX64_RE.match(args.child_run_lock_sha256.lower()) is not None
        and sha256_file(lock_path) == args.child_run_lock_sha256.lower(),
    }
    if is_v2:
        checks["allowed_context_ok"] = False
        if not stage_declared:
            failures.append("STAGE_NOT_IN_STAGE_SKILLS")
        if exp["fallbackUsed"]:
            failures.append("SCENARIO_FALLBACK_FORBIDDEN")
    if not checks["parent_run_id_ok"]:
        failures.append("PARENT_RUN_ID_MISMATCH")
    if not checks["child_lock_sha_ok"]:
        failures.append("CHILD_RUN_LOCK_SHA_MISMATCH")

    # Locate receipt strictly via state.json completed WORK outputs
    receipt_obj = None
    work_entry = find_latest_stage_entry(state_obj, "WORK")
    if work_entry is not None:
        attempt = int(work_entry.get("attempt") or 0)
        outputs = work_entry.get("outputs") or []
        exact_rel = f"evidence/WORK/{attempt}/skill-receipt.json"
        rec_desc = None
        for item in outputs:
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                continue
            p_norm = item["path"].replace("\\", "/")
            if p_norm == exact_rel or (p_norm.startswith("evidence/WORK/") and p_norm.endswith("/skill-receipt.json")):
                rec_desc = item
                break
        if rec_desc is None:
            failures.append("RECEIPT_NOT_IN_WORK_OUTPUTS")
        else:
            rec_path = run_dir / rec_desc["path"]
            if not rec_path.is_file():
                failures.append("RECEIPT_NOT_IN_WORK_OUTPUTS")
            else:
                actual_sha = sha256_file(rec_path)
                actual_size = rec_path.stat().st_size
                if actual_sha != rec_desc.get("sha256") or actual_size != rec_desc.get("size"):
                    failures.append("RECEIPT_HASH_MISMATCH")
                else:
                    checks["receipt_in_work_outputs"] = True
                    try:
                        receipt_obj = json.loads(rec_path.read_text(encoding="utf-8-sig"))
                    except Exception:
                        failures.append("RECEIPT_FORMAT_INVALID")
                        receipt_obj = None
    else:
        failures.append("RECEIPT_NOT_IN_WORK_OUTPUTS")

    applied_list = []
    skipped_ids = []
    verified_cat_ids = set()
    unexpected_context = []
    if isinstance(receipt_obj, dict):
        keys = set(receipt_obj.keys())
        # Non-strict check: required 4 keys subset AND all keys within required ∪ {"catalogLoaded"}.
        if (RECEIPT_REQUIRED_KEYS <= keys <= RECEIPT_ALLOWED_KEYS) and receipt_obj.get("schema") == RECEIPT_SCHEMA:
            checks["receipt_keys_ok"] = True
        else:
            failures.append("RECEIPT_FORMAT_INVALID")

        if receipt_obj.get("stage") == args.expected_stage:
            checks["stage_matches"] = True
        else:
            failures.append("RECEIPT_STAGE_MISMATCH")

        raw_applied = receipt_obj.get("appliedSkills")
        if (
            isinstance(raw_applied, list)
            and all(isinstance(x, str) and x.strip() and "@" not in x for x in raw_applied)
            and len(set(raw_applied)) == len(raw_applied)
        ):
            checks["applied_list_ok"] = True
            applied_list = list(raw_applied)
        else:
            failures.append("RECEIPT_FORMAT_INVALID")

        raw_skipped = receipt_obj.get("skippedSkills")
        skipped_struct_ok = True
        reason_ok = True
        seen_skipped = set()
        if not isinstance(raw_skipped, list):
            skipped_struct_ok = False
            reason_ok = False
        else:
            for item in raw_skipped:
                if not isinstance(item, dict) or set(item.keys()) != SKIPPED_ITEM_KEYS:
                    skipped_struct_ok = False
                    continue
                sid = item.get("skillId")
                if not isinstance(sid, str) or not sid.strip() or "@" in sid or sid in seen_skipped:
                    skipped_struct_ok = False
                    continue
                seen_skipped.add(sid)
                skipped_ids.append(sid)
                if not is_valid_reason(item.get("reason")):
                    reason_ok = False
        checks["skipped_list_ok"] = skipped_struct_ok
        checks["reason_valid"] = skipped_struct_ok and reason_ok
        if not skipped_struct_ok:
            failures.append("RECEIPT_FORMAT_INVALID")
        elif not reason_ok:
            failures.append("SKIPPED_REASON_INVALID")

        a_set = set(applied_list)
        s_set = set(skipped_ids)
        if "catalogLoaded" in receipt_obj:
            skills_root = resolve_skills_root(args, ss_path, lock_obj)
            verified_cat_ids = validate_catalog_loaded(
                receipt_obj.get("catalogLoaded"), run_dir, lock_obj, c_set, a_set, s_set, snap_path, skills_root, failures, checks, details := {},
                host_invocation_logs=args.host_invocation_log,
            )
        else:
            details = {}

        if checks["applied_list_ok"] and checks["skipped_list_ok"]:
            checks["applied_skipped_disjoint"] = (a_set & s_set) == set()
            checks["applied_subset_context"] = a_set <= c_set
            checks["context_accounted"] = (a_set | s_set) == c_set
            if not checks["applied_skipped_disjoint"]:
                failures.append("APPLIED_SKIPPED_OVERLAP")
            if not checks["applied_subset_context"]:
                failures.append("APPLIED_NOT_IN_CONTEXT")
            if not checks["context_accounted"]:
                failures.append("CONTEXT_NOT_ACCOUNTED")

            opted_out_ids = validate_skill_opt_out(
                lock_obj, req_set, allowed_set, c_set, a_set, s_set, verified_cat_ids, failures, checks, details
            )
            effective_req = req_set - opted_out_ids

            # Required check: in v2, r satisfied iff r ∈ appliedSkills OR r ∈ verified catalogLoaded.
            # Opted-out skills (explicitly recorded in x-skillDeliveryTrace.optOut) are subtracted from effective_req.
            # If r IS in contextSkills yet NOT in appliedSkills (e.g. skipped), REQUIRED_SKILL_NOT_APPLIED fires.
            if is_v2:
                undelivered = sorted(effective_req - c_set - verified_cat_ids)
                skipped_req = sorted((effective_req & c_set) - a_set)
                checks["required_delivered"] = len(undelivered) == 0
                checks["required_applied"] = len(skipped_req) == 0
                unexpected_context = sorted((c_set - req_set) - allowed_set)
                checks["allowed_context_ok"] = len(unexpected_context) == 0
                if not checks["allowed_context_ok"]:
                    failures.append("UNEXPECTED_CONTEXT_SKILL")
            else:
                undelivered = sorted(effective_req - c_set)
                checks["required_delivered"] = len(undelivered) == 0
                checks["required_applied"] = (effective_req & c_set) <= a_set

            if not checks["required_delivered"]:
                failures.append("SKILL_NOT_DELIVERED")
            if not checks["required_applied"]:
                failures.append("REQUIRED_SKILL_NOT_APPLIED")
        else:
            opted_out_ids = validate_skill_opt_out(
                lock_obj, req_set, allowed_set, c_set, set(), set(), set(), failures, checks, details
            )
            undelivered = sorted((req_set - opted_out_ids) - c_set)
            checks["required_delivered"] = len(undelivered) == 0
            if not checks["required_delivered"]:
                failures.append("SKILL_NOT_DELIVERED")
    else:
        details = {}
        opted_out_ids = validate_skill_opt_out(
            lock_obj, req_set, allowed_set, c_set, set(), set(), set(), failures, checks, details
        )
        undelivered = sorted((req_set - opted_out_ids) - c_set)
        checks["required_delivered"] = len(undelivered) == 0
        if not checks["required_delivered"]:
            failures.append("SKILL_NOT_DELIVERED")
        if receipt_obj is not None:
            failures.append("RECEIPT_FORMAT_INVALID")

    details.update({
        "stageSkillsSchema": schema_ver,
        "stageDeclared": stage_declared,
        "resolvedScenario": exp["resolvedScenario"],
        "scenarioFromLock": exp["scenarioFromLock"],
        "scenarioFallbackUsed": exp["fallbackUsed"],
        "machineContextSkills": c_sorted,
        "modelAppliedSkills": applied_list,
        "modelSkippedSkillIds": skipped_ids,
    })
    if is_v2:
        details["unexpectedContextSkills"] = unexpected_context
    mode = "enforce" if args.enforce else "report"
    return emit_result(mode, "stage", checks, failures, c_sorted, undelivered, details)


def run_closure_mode(args) -> int:
    parent_dir = Path(args.parent_run_dir)
    if args.closure_candidate:
        closure_obj = load_json_strict(Path(args.closure_candidate))
    else:
        state_obj = load_json_strict(parent_dir / "state.json")
        entry = find_latest_stage_entry(state_obj, "CLOSURE")
        if entry is None:
            raise ValueError("CLOSURE stage not found in parent state.json completed list")
        out_desc = next(
            (o for o in (entry.get("outputs") or []) if isinstance(o, dict) and str(o.get("path", "")).endswith("/output.json")),
            None,
        )
        if out_desc is None:
            raise ValueError("CLOSURE output.json not found in state.json completed outputs")
        closure_obj = load_json_strict(parent_dir / out_desc["path"])

    union_c = set()
    for cdir in args.child_run_dir:
        lock_obj = load_json_strict(Path(cdir) / "run-lock.json")
        union_c |= context_set_from_lock(lock_obj)
    union_sorted = sorted(union_c)

    raw_cs = closure_obj.get("contextSkills") if isinstance(closure_obj, dict) else None
    valid_list = (
        isinstance(raw_cs, list)
        and all(isinstance(x, str) and x.strip() and "@" not in x for x in raw_cs)
        and len(set(raw_cs)) == len(raw_cs)
    )
    matches_union = valid_list and set(raw_cs) == union_c
    failures = [] if matches_union else ["CLOSURE_CONTEXT_SKILLS_MISMATCH"]
    checks = {"closure_context_skills_match": matches_union}
    details = {
        "machineContextSkills": union_sorted,
        "modelAppliedSkills": list(raw_cs) if isinstance(raw_cs, list) else [],
        "modelSkippedSkillIds": [],
    }
    mode = "enforce" if args.enforce else "report"
    return emit_result(mode, "closure", checks, failures, union_sorted, [], details)


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only G9 skill receipt checker.")
    parser.add_argument("--closure", action="store_true")
    parser.add_argument("--enforce", action="store_true")
    # Stage mode args
    parser.add_argument("--run-dir", default=None)
    parser.add_argument("--expected-stage", default=None)
    parser.add_argument("--expected-parent-run-id", default=None)
    parser.add_argument("--expect-null-parent-run-id", action="store_true")
    parser.add_argument("--child-run-lock-sha256", default=None)
    parser.add_argument("--stage-skills", default=None)
    parser.add_argument("--catalog-snapshot", default=None)
    parser.add_argument("--team-root", default=None)
    parser.add_argument("--skills-root", default=None)
    parser.add_argument("--host-invocation-log", action="append", default=[])
    # Closure mode args
    parser.add_argument("--parent-run-dir", default=None)
    parser.add_argument("--child-run-dir", action="append", default=[])
    parser.add_argument("--closure-candidate", default=None)
    args = parser.parse_args()

    try:
        if args.closure:
            if not args.parent_run_dir or not args.child_run_dir:
                sys.stderr.write("INVALID_ARGS: --closure requires --parent-run-dir and at least one --child-run-dir\n")
                return 2
            return run_closure_mode(args)
        has_parent_id = bool(args.expected_parent_run_id)
        if has_parent_id == bool(args.expect_null_parent_run_id):
            sys.stderr.write(
                "INVALID_ARGS: stage mode requires exactly one of --expected-parent-run-id or --expect-null-parent-run-id\n"
            )
            return 2
        required_stage = [args.run_dir, args.expected_stage, args.child_run_lock_sha256, args.stage_skills]
        if any(not x for x in required_stage):
            sys.stderr.write(
                "INVALID_ARGS: stage mode requires --run-dir, --expected-stage, "
                "--child-run-lock-sha256, and --stage-skills\n"
            )
            return 2
        return run_stage_mode(args)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        sys.stderr.write(f"INPUT_ERROR: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
