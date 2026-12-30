# -*- coding: utf-8 -*-
"""Canonical JSON summary builders for update_team / update_agent / update_skill."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Optional


def canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compute_summary_digest(summary: dict) -> str:
    body = {k: v for k, v in summary.items() if k != "summaryDigest"}
    return hashlib.sha256(canonical_json_bytes(body)).hexdigest()


def build_summary(
    *,
    schema: str,
    id_field: str,
    item_id: str,
    root: str,
    mode: str,
    status: str,
    ok: bool,
    operation: Optional[str] = None,
    fp_before: Optional[str] = None,
    fp_after: Optional[str] = None,
    changed_files: Optional[list[dict]] = None,
    registry: Optional[dict] = None,
    checks: Optional[list[dict]] = None,
    affected_callers: Optional[list[dict]] = None,
    destructive: Optional[list[dict]] = None,
    suggested_commit: Optional[str] = None,
    suggested_tag: Optional[str] = None,
    error: Optional[dict] = None,
) -> dict:
    # Omit conform:skip noise unless caller explicitly includes a real conform check row.
    cleaned_checks = [c for c in (checks or []) if not (c.get("id") == "conform" and c.get("result") == "skip")]
    doc: dict[str, Any] = {
        "schema": schema,
        "ok": bool(ok),
        "mode": mode,
        "status": status,
        id_field: item_id,
        "root": root,
        "contentFingerprint": {"before": fp_before, "after": fp_after},
        "changedFiles": sorted(changed_files or [], key=lambda r: (r.get("path", ""), r.get("action", ""))),
        "registry": registry or {},
        "checks": cleaned_checks,
        "affectedCallers": sorted(affected_callers or [], key=lambda r: (r.get("kind", ""), r.get("id", ""))),
        "destructive": list(destructive or []),
        "suggestedCommitMessage": suggested_commit or "",
        "suggestedTag": suggested_tag,
        "smoke": "not-run (static verification only; does not claim runtime succeeded)",
    }
    if operation is not None:
        doc["operation"] = operation
    if error is not None:
        doc["error"] = error
    doc["summaryDigest"] = compute_summary_digest(doc)
    return doc


def make_error(
    code: str,
    detail: str,
    *,
    check: Optional[str] = None,
    obj: Optional[str] = None,
    missing: Optional[list[str]] = None,
    conflicts: Optional[list[str]] = None,
    run_ids: Optional[list[str]] = None,
) -> dict:
    err: dict[str, Any] = {"code": code, "detail": detail}
    if check:
        err["check"] = check
    if obj:
        err["object"] = obj
    if missing is not None:
        err["missing"] = sorted(set(missing))
    if conflicts is not None:
        err["conflicts"] = sorted(set(conflicts))
    if run_ids is not None:
        err["runIds"] = sorted(set(run_ids))
    return err


def emit_json(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
