# -*- coding: utf-8 -*-
"""Read-only derived trace & metrics views over platform.db (#152 Q1-Q5).

Pure stdlib + jsonschema self-validation; strictly mode=ro + PRAGMA query_only=ON;
zero writes, zero P1/P3 leakage, zero `*Tokens` keys in v1 output.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from jsonschema import Draft202012Validator

from engine import open_platform_db
from runtime_core import Contracts, Rejected

TRACE_SCHEMA_VER = "ai-run-trace-view/v1"
METRICS_SCHEMA_VER = "ai-run-metrics-view/v1"
RECEIPT_PATH_RE = re.compile(r"^evidence/[^/]+/[0-9]+/executor-receipt\.json$")
P1_RE = re.compile(r"(?i)token|password|passwd|secret|cookie|api[_-]?key|open_?id|user_?id|union_?id")
P3_WIN_RE = re.compile(r"[A-Za-z]:[\\/]")
P3_POSIX_RE = re.compile(r"/(?:Users|home)/")
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "stopped"})
COMMON_STATUSES = frozenset({
    "prepared", "running", "waiting-for-input", "blocked", "failed",
    "succeeded", "stopped", "interrupted", "waiting-children",
})
REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMAS_DIR = Path(__file__).resolve().parent / "schemas"


def _err(schema_ver: str, code: str, message: str, retryable: bool = False) -> Dict[str, Any]:
    safe_msg = re.sub(P1_RE, "[redacted]", str(message or code))
    safe_msg = P3_WIN_RE.sub("<path>", safe_msg)
    safe_msg = P3_POSIX_RE.sub("<path>", safe_msg)
    return {
        "schemaVersion": schema_ver,
        "ok": False,
        "error": {"code": code, "message": safe_msg[:500] or code, "retryable": bool(retryable)},
    }


def _parse_iso_ms(val: Any) -> Optional[int]:
    if not isinstance(val, str) or not val:
        return None
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00").replace("z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except (ValueError, OverflowError):
        return None


def _span_id(key_tuple: List[Any]) -> str:
    raw = b"ai-run-trace-span/v1\x00" + Contracts.canonical(key_tuple)
    return hashlib.sha256(raw).hexdigest()


def _validate_view_output(schema_name: str, obj: Dict[str, Any]) -> Optional[str]:
    sp = SCHEMAS_DIR / schema_name
    if not sp.is_file():
        return "view schema missing"
    schema = json.loads(sp.read_text(encoding="utf-8"))
    errs = list(Draft202012Validator(schema).iter_errors(obj))
    if errs:
        return errs[0].message
    serialized = json.dumps(obj, ensure_ascii=False)
    if P1_RE.search(serialized):
        return "P1 sensitive keyword hit in serialized output"
    if P3_WIN_RE.search(serialized) or P3_POSIX_RE.search(serialized):
        return "P3 absolute path hit in serialized output"
    return None


def _check_owner_and_runs_root(end: str, runs_root: Optional[Path]) -> Tuple[Path, Path]:
    cmap_p = REPO_ROOT / "config" / "client-map.json"
    if not cmap_p.is_file():
        raise Rejected("CAPABILITY_UNAVAILABLE", "client-map missing", retryable=False)
    cmap = json.loads(cmap_p.read_text(encoding="utf-8-sig"))
    platforms = set(cmap.get("platforms") or [])
    if not isinstance(end, str) or end not in platforms:
        raise Rejected("UNAUTHORIZED", "owner end not registered", retryable=False)
    plat_root = (REPO_ROOT / end).resolve()
    default_runs = (plat_root / "runtime" / "runs").resolve()
    rr = default_runs if runs_root is None else Path(runs_root).resolve()
    tmp_root = (plat_root / "runtime" / "tmp").resolve()
    in_default = rr == default_runs
    in_tmp = False
    try:
        rr.relative_to(tmp_root)
        in_tmp = True
    except ValueError:
        in_tmp = False
    if not (in_default or in_tmp):
        raise Rejected("UNAUTHORIZED", "runs root outside owner boundary", retryable=False)
    return plat_root, rr


def _open_ro_safe(runs_root: Path, owner_end: str, platform_root: Path):
    conn = open_platform_db(runs_root, owner_end, platform_root=platform_root, create=True, readonly=True)
    if conn is None:
        return None, None
    try:
        conn.execute("PRAGMA query_only = ON")
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        sv = str(row[0]) if row is not None else None
        if sv not in ("ai-platform-db/v1", "ai-platform-db/v2"):
            conn.close()
            raise Rejected("VERSION_CONFLICT", "unsupported platform store version", retryable=False)
        return conn, sv
    except Rejected:
        raise
    except Exception as exc:
        try:
            conn.close()
        except Exception:
            pass
        raise Rejected("PERSISTENCE_ERROR", "read-only store access failed: " + type(exc).__name__, retryable=True)


def _metric_shell(value: Any, numerator: Optional[int] = None, denominator: Optional[int] = None) -> Dict[str, Any]:
    if value is None:
        return {"value": None, "status": "unavailable", "numerator": numerator, "denominator": denominator}
    return {"value": value, "status": "ok", "numerator": numerator, "denominator": denominator}


def _nearest_rank(vals: List[int], p: float) -> Optional[int]:
    if not vals:
        return None
    s = sorted(vals)
    idx = max(0, min(len(s) - 1, math.ceil(p * len(s)) - 1))
    return s[idx]


def _usage_from_events_and_receipts(runs_root: Path, run_id: str, events: List[Dict[str, Any]], receipts: List[Dict[str, Any]], include_refs: bool) -> Dict[str, Any]:
    ok_submit_payloads: Dict[Tuple[str, int], str] = {}
    for rec in receipts:
        req = rec.get("request") or {}
        resp = rec.get("response") or {}
        if rec.get("phase") == "committed" and resp.get("ok") is True and req.get("operation") == "submit":
            pl = req.get("payload") or {}
            sid = pl.get("stageId")
            att = pl.get("attempt")
            if isinstance(sid, str) and isinstance(att, int) and not isinstance(att, bool):
                ok_submit_payloads[(sid, att)] = str(pl.get("inputSha256") or "")
    total = len(ok_submit_payloads)
    reported = 0
    mismatch = 0
    refs: List[Dict[str, Any]] = []
    seen_paths = set()
    for ev in events:
        for ev_ref in ev.get("evidence") or []:
            if not isinstance(ev_ref, dict):
                continue
            rp = str(ev_ref.get("path") or "")
            if not RECEIPT_PATH_RE.match(rp) or rp in seen_paths:
                continue
            seen_paths.add(rp)
            fp = runs_root / run_id / rp
            if not fp.is_file():
                mismatch += 1
                continue
            raw = fp.read_bytes()
            if len(raw) != ev_ref.get("size") or hashlib.sha256(raw).hexdigest() != ev_ref.get("sha256"):
                mismatch += 1
                continue
            try:
                doc = json.loads(raw.decode("utf-8-sig"))
            except ValueError:
                mismatch += 1
                continue
            parts = rp.split("/")
            p_stage, p_att = parts[1], int(parts[2])
            if doc.get("stageId") != p_stage or doc.get("attempt") != p_att:
                mismatch += 1
                continue
            if (p_stage, p_att) not in ok_submit_payloads:
                continue
            if doc.get("inputSha256") != ok_submit_payloads[(p_stage, p_att)]:
                mismatch += 1
                continue
            if isinstance(doc.get("usage"), dict):
                reported += 1
            if include_refs:
                refs.append({"path": rp, "sha256": ev_ref["sha256"], "size": ev_ref["size"]})
    if total == 0 or reported == 0:
        avail = "unavailable"
    elif reported < total:
        avail = "partial"
    else:
        avail = "reported"
    out: Dict[str, Any] = {
        "usageAvailability": avail,
        "reportedAttemptCount": reported,
        "totalAttemptCount": total,
        "integrityMismatchCount": mismatch,
    }
    if include_refs:
        out["receiptRefs"] = refs
    return out


def build_trace_view(end: str, run_id: str, runs_root: Optional[Path] = None, projection: str = "full", max_nodes: int = 2000) -> Dict[str, Any]:
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}", run_id):
        return _err(TRACE_SCHEMA_VER, "INVALID_REQUEST", "invalid runId")
    if projection not in ("full", "narrow"):
        return _err(TRACE_SCHEMA_VER, "INVALID_REQUEST", "invalid projection")
    if not isinstance(max_nodes, int) or isinstance(max_nodes, bool) or not (1 <= max_nodes <= 10000):
        return _err(TRACE_SCHEMA_VER, "INVALID_REQUEST", "max-nodes out of range")
    try:
        plat_root, rr = _check_owner_and_runs_root(end, runs_root)
        conn, db_ver = _open_ro_safe(rr, end, plat_root)
    except Rejected as exc:
        return _err(TRACE_SCHEMA_VER, exc.code, str(exc), bool(exc.retryable))
    if conn is None:
        out = {
            "schemaVersion": TRACE_SCHEMA_VER,
            "ok": True,
            "ownerEnd": end,
            "projection": projection,
            "storeStatus": "absent",
            "platformDbSchemaVersion": None,
            "runId": run_id,
            "traceId": None,
            "traceComplete": False,
            "lineageConflict": False,
            "eventChainLinkageOk": False,
            "truncated": False,
            "totalSpanCount": 0,
            "omittedSpanCount": 0,
            "clockAnomalyCount": 0,
            "unverifiableCount": 0,
            "spans": [],
            "externalChildren": [],
            "usageSummary": {
                "usageAvailability": "unavailable",
                "reportedAttemptCount": 0,
                "totalAttemptCount": 0,
                "integrityMismatchCount": 0,
            },
        }
        if projection == "full":
            out["usageSummary"]["receiptRefs"] = []
        ve = _validate_view_output("ai-run-trace-view.schema.json", out)
        return _err(TRACE_SCHEMA_VER, "PERSISTENCE_ERROR", ve) if ve else out

    try:
        st_row = conn.execute("SELECT state_json FROM run_state WHERE run_id = ?", (run_id,)).fetchone()
        if st_row is None:
            out = {
                "schemaVersion": TRACE_SCHEMA_VER,
                "ok": True,
                "ownerEnd": end,
                "projection": projection,
                "storeStatus": "empty",
                "platformDbSchemaVersion": db_ver,
                "runId": run_id,
                "traceId": None,
                "traceComplete": False,
                "lineageConflict": False,
                "eventChainLinkageOk": False,
                "truncated": False,
                "totalSpanCount": 0,
                "omittedSpanCount": 0,
                "clockAnomalyCount": 0,
                "unverifiableCount": 0,
                "spans": [],
                "externalChildren": [],
                "usageSummary": {
                    "usageAvailability": "unavailable",
                    "reportedAttemptCount": 0,
                    "totalAttemptCount": 0,
                    "integrityMismatchCount": 0,
                },
            }
            if projection == "full":
                out["usageSummary"]["receiptRefs"] = []
            ve = _validate_view_output("ai-run-trace-view.schema.json", out)
            return _err(TRACE_SCHEMA_VER, "PERSISTENCE_ERROR", ve) if ve else out

        state_obj = json.loads(st_row[0])
        ev_rows = conn.execute(
            "SELECT sequence, event_json, event_sha256 FROM events WHERE run_id = ? ORDER BY sequence ASC",
            (run_id,),
        ).fetchall()
        rec_rows = conn.execute(
            "SELECT receipt_json FROM receipts WHERE run_id = ?",
            (run_id,),
        ).fetchall()
        events = []
        chain_ok = True
        prev_sha = None
        for idx, r in enumerate(ev_rows, 1):
            ev = json.loads(r[1])
            if int(r[0]) != idx or ev.get("eventSha256") != r[2] or ev.get("previousEventSha256") != prev_sha:
                chain_ok = False
            prev_sha = r[2]
            events.append(ev)
        receipts = [json.loads(r[0]) for r in rec_rows]

        # External children (platform != owner_end never read locally)
        ext_children: List[Dict[str, Any]] = []
        has_rc = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='run_children'").fetchone() is not None
        if has_rc:
            for cr in conn.execute(
                "SELECT child_run_id, child_platform, receipt_path FROM run_children WHERE parent_run_id = ?",
                (run_id,),
            ).fetchall():
                if cr[1] != end:
                    item: Dict[str, Any] = {"childRunId": str(cr[0]), "externalEnd": str(cr[1]), "runtimeReadable": False}
                    if cr[2]:
                        item["receiptPath"] = str(cr[2])
                    ext_children.append(item)
    except Exception as exc:
        return _err(TRACE_SCHEMA_VER, "PERSISTENCE_ERROR", type(exc).__name__, retryable=True)
    finally:
        conn.close()

    lock_p = rr / run_id / "run-lock.json"
    lock_obj = json.loads(lock_p.read_text(encoding="utf-8-sig")) if lock_p.is_file() else {}
    parent_run_id = lock_obj.get("parentRunId")
    trace_id = run_id
    trace_complete = True
    lineage_conflict = False
    root_parent_sid = None
    root_parent_link = None
    root_parent_ext = False
    if isinstance(parent_run_id, str) and parent_run_id:
        root_parent_sid = _span_id(["root", parent_run_id])
        parent_lock_p = rr / parent_run_id / "run-lock.json"
        if parent_lock_p.is_file():
            try:
                pl = json.loads(parent_lock_p.read_text(encoding="utf-8-sig"))
                if pl.get("runId") == parent_run_id:
                    root_parent_link = "parent-run-lock"
                    trace_id = parent_run_id
                else:
                    lineage_conflict = True
                    trace_complete = False
                    root_parent_link = "external-parent-ref"
                    root_parent_ext = True
            except Exception:
                lineage_conflict = True
                trace_complete = False
                root_parent_link = "external-parent-ref"
                root_parent_ext = True
        else:
            trace_complete = False
            root_parent_link = "external-parent-ref"
            root_parent_ext = True

    ev_by_seq = {int(ev["sequence"]): ev for ev in events if "sequence" in ev}
    ev_to_attempt: Dict[int, Tuple[str, int]] = {}
    for rec in receipts:
        req = rec.get("request") or {}
        resp = rec.get("response") or {}
        seqs = rec.get("eventSequences") or []
        att_key = None
        if req.get("operation") == "submit":
            pl = req.get("payload") or {}
            if isinstance(pl.get("stageId"), str) and isinstance(pl.get("attempt"), int):
                att_key = (pl["stageId"], pl["attempt"])
        elif req.get("operation") == "next" and resp.get("ok") is True:
            t = (resp.get("result") or {}).get("task") or {}
            if t.get("action") == "prompt" and isinstance(t.get("stageId"), str) and isinstance(t.get("attempt"), int):
                att_key = (t["stageId"], t["attempt"])
        if att_key is not None:
            for s in seqs:
                ev_to_attempt[int(s)] = att_key

    clock_anomalies = 0
    unverifiable = 0
    times = [(_parse_iso_ms(ev.get("at")), ev) for ev in events]
    valid_ms = [t for t, _ in times if t is not None]
    unverifiable += sum(1 for t, _ in times if t is None)
    r_start = min(valid_ms) if valid_ms else None
    r_end = max(valid_ms) if valid_ms else None
    r_dur = None
    if r_start is not None and r_end is not None:
        if r_end < r_start:
            clock_anomalies += 1
        else:
            r_dur = r_end - r_start
    st_val = state_obj.get("status")
    common_st = st_val if st_val in COMMON_STATUSES else None
    span_st = "ok" if st_val == "succeeded" else ("error" if st_val in ("failed", "stopped", "blocked") else "running")
    root_sid = _span_id(["root", run_id])
    raw_spans: List[Tuple[int, Dict[str, Any]]] = [(0, {
        "spanId": root_sid,
        "parentSpanId": root_parent_sid,
        "parentLink": root_parent_link,
        "parentExternal": root_parent_ext,
        "kind": "root",
        "name": run_id,
        "spanStatus": span_st,
        "commonStatus": common_st,
        "startTimeUnixMs": r_start,
        "endTimeUnixMs": r_end,
        "durationMs": r_dur,
    })]

    att_events: Dict[Tuple[str, int], List[Dict[str, Any]]] = {}
    for seq, ev in sorted(ev_by_seq.items()):
        if seq in ev_to_attempt:
            att_events.setdefault(ev_to_attempt[seq], []).append(ev)
    for (sid, att), evs in sorted(att_events.items()):
        ems = [t for t in (_parse_iso_ms(e.get("at")) for e in evs) if t is not None]
        s_ms = min(ems) if ems else None
        e_ms = max(ems) if ems else None
        dur = None
        if s_ms is not None and e_ms is not None:
            if e_ms < s_ms:
                clock_anomalies += 1
            else:
                dur = e_ms - s_ms
        last_st = evs[-1].get("status")
        last_t = evs[-1].get("type")
        a_status = "error" if (last_t in ("attempt-failed", "failed") or last_st in ("failed", "stopped", "blocked")) else ("ok" if last_t in ("result-accepted", "stage-completed", "succeeded") else "running")
        raw_spans.append((1, {
            "spanId": _span_id(["attempt", run_id, sid, att]),
            "parentSpanId": root_sid,
            "parentLink": "run-root",
            "parentExternal": False,
            "kind": "attempt",
            "name": f"{sid}#{att}",
            "spanStatus": a_status,
            "commonStatus": last_st if last_st in COMMON_STATUSES else None,
            "startTimeUnixMs": s_ms,
            "endTimeUnixMs": e_ms,
            "durationMs": dur,
        }))

    total_spans = len(raw_spans)
    raw_spans.sort(key=lambda x: (x[0], 0 if x[1]["startTimeUnixMs"] is None else 1, x[1]["startTimeUnixMs"] or 0, x[1]["spanId"]))
    truncated = total_spans > max_nodes
    kept = [s for _, s in raw_spans[:max_nodes]]
    kept.sort(key=lambda s: (0 if s["startTimeUnixMs"] is None else 1, s["startTimeUnixMs"] or 0, s["spanId"]))

    out = {
        "schemaVersion": TRACE_SCHEMA_VER,
        "ok": True,
        "ownerEnd": end,
        "projection": projection,
        "storeStatus": "ready",
        "platformDbSchemaVersion": db_ver,
        "runId": run_id,
        "traceId": trace_id,
        "traceComplete": trace_complete,
        "lineageConflict": lineage_conflict,
        "eventChainLinkageOk": chain_ok,
        "truncated": truncated,
        "totalSpanCount": total_spans,
        "omittedSpanCount": max(0, total_spans - max_nodes),
        "clockAnomalyCount": clock_anomalies,
        "unverifiableCount": unverifiable,
        "spans": kept,
        "externalChildren": ext_children,
        "usageSummary": _usage_from_events_and_receipts(rr, run_id, events, receipts, include_refs=(projection == "full")),
    }
    ve = _validate_view_output("ai-run-trace-view.schema.json", out)
    return _err(TRACE_SCHEMA_VER, "PERSISTENCE_ERROR", ve) if ve else out


def build_metrics_view(
    end: str,
    runs_root: Optional[Path] = None,
    projection: str = "full",
    window_start_ms: Optional[int] = None,
    window_end_ms: Optional[int] = None,
    as_of_ms: Optional[int] = None,
) -> Dict[str, Any]:
    if projection not in ("full", "narrow"):
        return _err(METRICS_SCHEMA_VER, "INVALID_REQUEST", "invalid projection")
    try:
        plat_root, rr = _check_owner_and_runs_root(end, runs_root)
        conn, db_ver = _open_ro_safe(rr, end, plat_root)
    except Rejected as exc:
        return _err(METRICS_SCHEMA_VER, exc.code, str(exc), bool(exc.retryable))
    empty_metrics = {
        "wallClockMs": {"p50": _metric_shell(None), "p95": _metric_shell(None), "count": 0},
        "attemptLatencyMs": {"p50": _metric_shell(None), "p95": _metric_shell(None), "count": 0},
        "runFirstPassRate": _metric_shell(None),
        "stageFirstPassRate": _metric_shell(None),
        "reworkTurns": _metric_shell(None),
        "gateRejectionRate": _metric_shell(None),
        "runCount": 0,
    }
    if conn is None:
        out = {
            "schemaVersion": METRICS_SCHEMA_VER,
            "ok": True,
            "ownerEnd": end,
            "projection": projection,
            "storeStatus": "absent",
            "platformDbSchemaVersion": None,
            "metrics": empty_metrics,
            "usageSummary": {"usageAvailability": "unavailable", "reportedAttemptCount": 0, "totalAttemptCount": 0, "integrityMismatchCount": 0},
            "unresolvedTransactionCount": 0,
            "clockAnomalyCount": 0,
            "unverifiableCount": 0,
        }
        ve = _validate_view_output("ai-run-metrics-view.schema.json", out)
        return _err(METRICS_SCHEMA_VER, "PERSISTENCE_ERROR", ve) if ve else out

    try:
        run_rows = conn.execute("SELECT run_id, state_json FROM run_state").fetchall()
        if not run_rows:
            out = {
                "schemaVersion": METRICS_SCHEMA_VER,
                "ok": True,
                "ownerEnd": end,
                "projection": projection,
                "storeStatus": "empty",
                "platformDbSchemaVersion": db_ver,
                "metrics": empty_metrics,
                "usageSummary": {"usageAvailability": "unavailable", "reportedAttemptCount": 0, "totalAttemptCount": 0, "integrityMismatchCount": 0},
                "unresolvedTransactionCount": 0,
                "clockAnomalyCount": 0,
                "unverifiableCount": 0,
            }
            ve = _validate_view_output("ai-run-metrics-view.schema.json", out)
            return _err(METRICS_SCHEMA_VER, "PERSISTENCE_ERROR", ve) if ve else out

        wall_durs: List[int] = []
        att_durs: List[int] = []
        clock_anomalies = 0
        unverifiable = 0
        unresolved_tx = 0
        term_runs = 0
        first_pass_runs = 0
        closed_stages = 0
        first_pass_stages = 0
        rework_total = 0
        gate_den = 0
        gate_num = 0
        total_usage_att = 0
        rep_usage_att = 0
        mismatch_usage = 0
        evaluated_runs = 0

        for rrow in run_rows:
            rid = str(rrow[0])
            st_obj = json.loads(rrow[1])
            evs = [json.loads(x[0]) for x in conn.execute("SELECT event_json FROM events WHERE run_id = ? ORDER BY sequence ASC", (rid,)).fetchall()]
            recs = [json.loads(x[0]) for x in conn.execute("SELECT receipt_json FROM receipts WHERE run_id = ?", (rid,)).fetchall()]
            prep_ms = _parse_iso_ms(evs[0].get("at")) if evs else None
            if window_start_ms is not None and (prep_ms is None or prep_ms < window_start_ms):
                continue
            if window_end_ms is not None and (prep_ms is None or prep_ms >= window_end_ms):
                continue
            evaluated_runs += 1
            term_ev = next((e for e in evs if e.get("status") in TERMINAL_STATUSES), None)
            if term_ev is not None and prep_ms is not None:
                t_ms = _parse_iso_ms(term_ev.get("at"))
                if t_ms is None:
                    unverifiable += 1
                elif t_ms < prep_ms:
                    clock_anomalies += 1
                else:
                    wall_durs.append(t_ms - prep_ms)
            stage_max: Dict[str, int] = {}
            for rec in recs:
                if rec.get("phase") != "committed":
                    unresolved_tx += 1
                    continue
                req = rec.get("request") or {}
                resp = rec.get("response") or {}
                if req.get("operation") == "submit":
                    pl = req.get("payload") or {}
                    sid = pl.get("stageId")
                    att = pl.get("attempt")
                    if resp.get("ok") is True and isinstance(sid, str) and isinstance(att, int):
                        stage_max[sid] = max(stage_max.get(sid, 0), att)
                    for g in pl.get("gates") or []:
                        if isinstance(g, dict):
                            gate_den += 1
                            if g.get("status") != "pass":
                                gate_num += 1
            for c in st_obj.get("completed") or []:
                sid = c.get("stageId")
                att = c.get("attempt")
                if isinstance(sid, str) and isinstance(att, int):
                    stage_max[sid] = max(stage_max.get(sid, 0), att)
            aa = st_obj.get("activeAttempt") or {}
            if isinstance(aa.get("stageId"), str) and isinstance(aa.get("attempt"), int):
                stage_max[aa["stageId"]] = max(stage_max.get(aa["stageId"], 0), aa["attempt"])

            if st_obj.get("status") in TERMINAL_STATUSES:
                term_runs += 1
                if st_obj.get("status") == "succeeded" and all(v == 1 for v in stage_max.values()) and stage_max:
                    first_pass_runs += 1
            for sid, mx in stage_max.items():
                if any(c.get("stageId") == sid for c in (st_obj.get("completed") or [])):
                    closed_stages += 1
                    if mx == 1:
                        first_pass_stages += 1
                rework_total += max(0, mx - 1)
            us = _usage_from_events_and_receipts(rr, rid, evs, recs, include_refs=False)
            total_usage_att += us["totalAttemptCount"]
            rep_usage_att += us["reportedAttemptCount"]
            mismatch_usage += us["integrityMismatchCount"]
    except Exception as exc:
        return _err(METRICS_SCHEMA_VER, "PERSISTENCE_ERROR", type(exc).__name__, retryable=True)
    finally:
        conn.close()

    avail = "unavailable" if (total_usage_att == 0 or rep_usage_att == 0) else ("partial" if rep_usage_att < total_usage_att else "reported")
    metrics = {
        "wallClockMs": {"p50": _metric_shell(_nearest_rank(wall_durs, 0.5)), "p95": _metric_shell(_nearest_rank(wall_durs, 0.95)), "count": len(wall_durs)},
        "attemptLatencyMs": {"p50": _metric_shell(_nearest_rank(att_durs, 0.5)), "p95": _metric_shell(_nearest_rank(att_durs, 0.95)), "count": len(att_durs)},
        "runFirstPassRate": _metric_shell((first_pass_runs / term_runs) if term_runs else None, first_pass_runs, term_runs),
        "stageFirstPassRate": _metric_shell((first_pass_stages / closed_stages) if closed_stages else None, first_pass_stages, closed_stages),
        "reworkTurns": _metric_shell(rework_total if stage_max_exists(closed_stages, rework_total) else (0 if evaluated_runs else None), rework_total, closed_stages),
        "gateRejectionRate": _metric_shell((gate_num / gate_den) if gate_den else None, gate_num, gate_den),
        "runCount": evaluated_runs,
    }
    out = {
        "schemaVersion": METRICS_SCHEMA_VER,
        "ok": True,
        "ownerEnd": end,
        "projection": projection,
        "storeStatus": "ready",
        "platformDbSchemaVersion": db_ver,
        "metrics": metrics,
        "usageSummary": {
            "usageAvailability": avail,
            "reportedAttemptCount": rep_usage_att,
            "totalAttemptCount": total_usage_att,
            "integrityMismatchCount": mismatch_usage,
        },
        "unresolvedTransactionCount": unresolved_tx,
        "clockAnomalyCount": clock_anomalies,
        "unverifiableCount": unverifiable,
    }
    ve = _validate_view_output("ai-run-metrics-view.schema.json", out)
    return _err(METRICS_SCHEMA_VER, "PERSISTENCE_ERROR", ve) if ve else out


def stage_max_exists(closed_stages: int, rework_total: int) -> bool:
    return closed_stages > 0 or rework_total > 0
