# -*- coding: utf-8 -*-
"""Atomic read/update helpers for the four management tables (no side rewrites)."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any, Optional


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    tmp = path.with_name(path.name + ".tmp." + str(os.getpid()))
    try:
        with open(tmp, "wb") as f:
            f.write(raw)
        if path.exists():
            os.chmod(str(path), stat.S_IWRITE | stat.S_IREAD)
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def find_entry(rows: list[dict], ident: str) -> tuple[Optional[int], Optional[dict]]:
    for idx, row in enumerate(rows):
        if row.get("id") == ident:
            return idx, row
    return None, None


def upsert_entry(rows: list[dict], new_row: dict) -> tuple[list[dict], Optional[dict]]:
    """Update existing row in place (preserving list order) or append if absent."""
    idx, old = find_entry(rows, new_row["id"])
    updated = list(rows)
    if idx is None:
        updated.append(new_row)
        return updated, None
    updated[idx] = new_row
    return updated, old


def remove_entry(rows: list[dict], ident: str) -> tuple[list[dict], Optional[dict]]:
    idx, old = find_entry(rows, ident)
    if idx is None:
        return list(rows), None
    return [r for i, r in enumerate(rows) if i != idx], old


def table_entry_supports_enabled(table_kind: str) -> bool:
    """Fact-verified per Map 78 P0.2: only tool/registry.json skills lacks `enabled`."""
    return table_kind != "skill"


def check_referenced_entry_active(
    repo_root: Path,
    kind: str,
    ident: str,
    now_iso: Optional[str] = None,
) -> tuple[bool, str]:
    """Validate that a referenced (kind, id) exists in the 4 tables, legal state, enabled, not expired."""
    from datetime import datetime

    mapping = {
        "skill": (repo_root / "tool" / "registry.json", "skills", {"active", "temporary"}),
        "pack": (repo_root / "tool" / "registry.json", "packs", {"active", "temporary"}),
        "workflow": (repo_root / "tool" / "registry.json", "workflows", {"active", "temporary"}),
        "agent": (repo_root / "agent" / "registry.json", "agents", {"active", "temporary"}),
        "team": (repo_root / "tool" / "team-group" / "registry.json", "teams", {"active", "temporary"}),
    }
    if kind not in mapping:
        return False, f"unknown kind: {kind}"
    reg_path, section, legal_states = mapping[kind]
    if not reg_path.is_file():
        return False, f"registry missing: {reg_path.name}"
    reg = read_json(reg_path)
    _, row = find_entry(reg.get(section) or [], ident)
    if row is None:
        return False, f"not registered: {kind}:{ident}"
    state = row.get("state")
    if state not in legal_states:
        return False, f"disallowed state '{state}' for direct reference: {kind}:{ident}"
    if table_entry_supports_enabled(kind) and row.get("enabled", True) is False:
        return False, f"disabled entry: {kind}:{ident}"
    if state == "temporary" and row.get("expiresAt"):
        try:
            exp_dt = datetime.fromisoformat(str(row["expiresAt"]).replace("Z", "+00:00"))
            now_dt = (
                datetime.fromisoformat(now_iso.replace("Z", "+00:00"))
                if now_iso
                else datetime.now(exp_dt.tzinfo)
            )
        except ValueError:
            return False, f"invalid expiresAt for {kind}:{ident}"
        if now_dt > exp_dt:
            return False, f"temporary access expired: {kind}:{ident}"
    base = reg_path.parent
    rel_path = row.get("path")
    if not isinstance(rel_path, str) or not rel_path:
        return False, f"missing path for {kind}:{ident}"
    target_root = base / rel_path
    if not (target_root / "SHA256SUMS").is_file():
        return False, f"missing SHA256SUMS for {kind}:{ident}"
    return True, "ok"
