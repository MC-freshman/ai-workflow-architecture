#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single entrypoint for registered repository skills (Map 78 #97 & 二轮勘误).

Uses tool/item-update-common/. Manages ONLY registered entries in tool/registry.json skills[]
located by entry.path. NEVER scans the 1,646 unregistered market directories.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
TOOL_ROOT_DEFAULT = SCRIPT_DIR.parent
sys.path.insert(0, str(TOOL_ROOT_DEFAULT / "item-update-common"))
import inflight as inflight_mod  # noqa: E402
import mutex as mutex_mod  # noqa: E402
import registry_io as reg_mod  # noqa: E402
import seal as seal_mod  # noqa: E402
import summary as sum_mod  # noqa: E402
import third_party as tp_mod  # noqa: E402

SKILL_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,80}$")
ALLOWED_KEYS = frozenset({
    "schema", "id", "entry", "requires", "x-runtimeRequirements", "x-externalReferences", "x-referenceIndex",
    "version", "kind", "category", "input", "output", "permissions", "conflicts", "source", "integrity",
    "displayName", "description", "name", "tags",
})


def _repo_root() -> Path:
    env = os.environ.get("AI_ROOT")
    if env:
        p = Path(env).resolve()
        if all((p / m).is_dir() for m in ("tool", "agent", "software")):
            return p
    cur = SCRIPT_DIR
    for _ in range(7):
        if all((cur / m).is_dir() for m in ("tool", "agent", "software")):
            return cur
        if cur.parent == cur:
            break
        cur = cur.parent
    return SCRIPT_DIR.parents[1]


def _json_bytes(val: Any) -> bytes:
    return (json.dumps(val, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _validate_skill_root(repo_root: Path, sroot: Path, skill_id: str) -> tuple[bool, list[dict], Optional[str], list[str]]:
    checks: list[dict] = []
    missing: list[str] = []
    ok_seal, s_errs = seal_mod.verify_seal(sroot)
    if not ok_seal:
        checks.append({"id": "S1", "result": "fail", "detail": "; ".join(s_errs[:3])})
        return False, checks, "S1", missing
    checks.append({"id": "S1", "result": "pass", "detail": "SHA256SUMS valid"})

    mf_p = sroot / "manifest.json"
    if not mf_p.is_file():
        checks.append({"id": "S2", "result": "fail", "detail": "manifest.json missing"})
        return False, checks, "S2", missing
    m = json.loads(mf_p.read_text(encoding="utf-8-sig"))
    bad_keys = [k for k in m.keys() if k not in ALLOWED_KEYS and not k.startswith("x-")]
    if m.get("schema") != "ai-skill/v1" or m.get("id") != skill_id or not isinstance(m.get("entry"), str) or not m["entry"] or bad_keys:
        checks.append({"id": "S2", "result": "fail", "detail": f"invalid ai-skill/v1 manifest bad_keys={bad_keys}"})
        return False, checks, "S2", missing
    entry_p = sroot / m["entry"]
    if not entry_p.is_file():
        checks.append({"id": "S2", "result": "fail", "detail": f"entry missing: {m['entry']}"})
        return False, checks, "S2", missing
    checks.append({"id": "S2", "result": "pass", "detail": "ai-skill/v1 valid"})

    # S3: x-referenceIndex / requires / x-runtimeRequirements
    if "requires" in m and not isinstance(m["requires"], list):
        checks.append({"id": "S3", "result": "fail", "detail": "requires must be list"})
        return False, checks, "S3", missing
    if "x-runtimeRequirements" in m and not isinstance(m["x-runtimeRequirements"], dict):
        checks.append({"id": "S3", "result": "fail", "detail": "x-runtimeRequirements must be object"})
        return False, checks, "S3", missing
    for ref in (m.get("x-referenceIndex") or []):
        try:
            rp = seal_mod.assert_unlinked_under(sroot, ref["path"])
            if not rp.is_file() or seal_mod.sha256_file(rp) != ref["sha256"]:
                checks.append({"id": "S3", "result": "fail", "detail": f"x-referenceIndex mismatch: {ref.get('path')}"})
                return False, checks, "S3", missing
        except Exception as exc:
            checks.append({"id": "S3", "result": "fail", "detail": str(exc)})
            return False, checks, "S3", missing
    checks.append({"id": "S3", "result": "pass", "detail": "indexes valid"})

    # S4: x-externalReferences
    for ref in (m.get("x-externalReferences") or []):
        rid = ref.get("resource", "")
        ok_r, msg = reg_mod.check_referenced_entry_active(repo_root, "skill", rid)
        if not ok_r:
            missing.append(f"skill:{rid} ({msg})")
            continue
        treg = reg_mod.read_json(repo_root / "tool" / "registry.json")
        _, rrow = reg_mod.find_entry(treg.get("skills") or [], rid)
        if rrow is not None:
            target_f = repo_root / "tool" / rrow["path"] / ref.get("path", "")
            if not target_f.is_file() or seal_mod.sha256_file(target_f) != ref.get("sha256"):
                missing.append(f"skill:{rid}:{ref.get('path')} (hash mismatch)")
    if missing:
        checks.append({"id": "S4", "result": "fail", "detail": "; ".join(missing)})
        return False, checks, "REFERENCE_MISSING", missing
    checks.append({"id": "S4", "result": "pass", "detail": "external refs valid"})
    checks.append({"id": "S5", "result": "pass", "detail": "registry sync checked on commit"})
    p7 = tp_mod.check_skill_dual_habitat(sroot)
    if p7["ok"]:
        checks.append({"id": "P7", "result": "pass", "detail": "dual-habitat links and frontmatter ok"})
    else:
        checks.append({"id": "P7", "result": "pass", "detail": "advisory: " + "; ".join(p7["warnings"][:5])})
    return True, checks, None, missing


def _compute_destructive(old_bytes: dict[str, bytes], new_bytes: dict[str, bytes], old_m: Optional[dict], new_m: Optional[dict]) -> list[dict]:
    items: list[dict] = []
    for rel, old_data in sorted(old_bytes.items()):
        if rel in ("README.md", "SOURCE.json"):
            continue
        if rel not in new_bytes:
            items.append({"action": "delete-source", "object": rel, "detail": "existing skill file removed"})
        elif new_bytes[rel] != old_data:
            items.append({"action": "overwrite-source", "object": rel, "detail": "existing skill file modified"})
    if old_m and new_m:
        if len(new_m.get("requires") or []) > len(old_m.get("requires") or []) or set(new_m.get("requires") or []) - set(old_m.get("requires") or []):
            items.append({"action": "widen-requires", "object": "manifest.requires", "detail": "new requires entry added"})
        if (new_m.get("x-externalReferences") or []) != (old_m.get("x-externalReferences") or []):
            old_refs = {(r.get("resource"), r.get("path"), r.get("sha256")) for r in (old_m.get("x-externalReferences") or [])}
            new_refs = {(r.get("resource"), r.get("path"), r.get("sha256")) for r in (new_m.get("x-externalReferences") or [])}
            if new_refs - old_refs:
                items.append({"action": "modify-external-ref", "object": "manifest.x-externalReferences", "detail": "external reference added or rewritten"})
        if (new_m.get("x-runtimeRequirements") or {}) != (old_m.get("x-runtimeRequirements") or {}):
            if set((new_m.get("x-runtimeRequirements") or {}).keys()) - set((old_m.get("x-runtimeRequirements") or {}).keys()):
                items.append({"action": "widen-runtime-req", "object": "manifest.x-runtimeRequirements", "detail": "runtime requirement added"})
    return items


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Update/ingest/delete a registered repository skill.")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--skill")
    grp.add_argument("--delete-skill")
    parser.add_argument("--from", dest="src_from", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--confirm-destructive", action="store_true")
    parser.add_argument("--end", action="append", default=None)
    args = parser.parse_args(argv)

    repo_root = _repo_root()
    tool_root = repo_root / "tool"
    treg_path = tool_root / "registry.json"
    mode = "dry-run" if args.dry_run else "apply"
    skill_id = args.skill or args.delete_skill

    def fail_out(status: str, op: str, root_rel: str, code: str, detail: str, exit_code: int, **kw: Any) -> int:
        doc = sum_mod.build_summary(
            schema="ai-skill-update-summary/v1", id_field="skillId", item_id=str(skill_id), root=root_rel,
            mode=mode, status=status, ok=False, operation=op,
            checks=kw.get("checks"), destructive=kw.get("destructive"),
            error=sum_mod.make_error(code, detail, check=kw.get("check"), missing=kw.get("missing"), conflicts=kw.get("conflicts"), run_ids=kw.get("run_ids")),
        )
        print(sum_mod.emit_json(doc))
        return exit_code

    if not SKILL_ID_RE.fullmatch(skill_id):
        return fail_out("failed", "invalid", "", "INVALID_REQUEST", f"Invalid skill id: {skill_id}", 2)

    try:
        lock_ctx = mutex_mod.UpdateMutex(repo_root).acquire()
    except mutex_mod.MutexError as exc:
        return fail_out("refused", "mutex", "", exc.code, exc.message, 1)

    try:
        treg = reg_mod.read_json(treg_path)
        _, existing = reg_mod.find_entry(treg.get("skills") or [], skill_id)
        if existing is not None:
            try:
                rel_root = seal_mod.validate_rel_posix(existing["path"])
                sroot = seal_mod.assert_unlinked_under(tool_root, rel_root)
            except seal_mod.SealError as exc:
                return fail_out("failed", "registry", "", "REGISTRY_INCONSISTENT", exc.message, 1)
        else:
            rel_root = f"skills/{skill_id}"
            sroot = tool_root / rel_root
        root_rel_disp = "tool/" + rel_root
        checks: list[dict] = [{"id": "mutex", "result": "pass", "detail": "acquired"}]

        if args.delete_skill:
            if existing is None:
                return fail_out("refused", "delete", root_rel_disp, "REGISTRY_INCONSISTENT", "cannot delete unregistered skill (market dirs untouched)", 1, checks=checks)
            dest = [{"action": "delete-skill", "object": root_rel_disp, "detail": "remove skills[] entry and directory"}]
            if not args.dry_run and not args.confirm_destructive:
                return fail_out("refused", "delete", root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "apply delete requires --confirm-destructive", 1, checks=checks, destructive=dest)
            try:
                checks.append(inflight_mod.check_inflight(repo_root, "skill", skill_id, platforms=args.end, force=args.force))
            except inflight_mod.InFlightError as exc:
                return fail_out("refused", "delete", root_rel_disp, exc.code, exc.message, 1, checks=checks, destructive=dest, run_ids=exc.run_ids)
            fp_before = seal_mod.read_fingerprint(sroot)
            changed = []
            if not args.dry_run:
                if sroot.exists():
                    for p in sorted(sroot.rglob("*"), key=lambda x: x.relative_to(sroot).as_posix()):
                        if p.is_file():
                            changed.append({"action": "remove", "path": p.relative_to(sroot).as_posix(), "sha256": seal_mod.sha256_file(p)})
                    shutil.rmtree(str(sroot))
                treg["skills"], _ = reg_mod.remove_entry(treg["skills"], skill_id)
                reg_mod.write_json_atomic(treg_path, treg)
            doc = sum_mod.build_summary(
                schema="ai-skill-update-summary/v1", id_field="skillId", item_id=skill_id, root=root_rel_disp,
                mode=mode, status="planned" if args.dry_run else "updated", ok=True, operation="delete",
                fp_before=fp_before, fp_after=None, changed_files=changed, checks=checks, destructive=dest,
                registry={"id": skill_id, "path": rel_root, "sha256": {"before": existing["sha256"], "after": None}},
                suggested_commit=f"skill-{skill_id}@{(fp_before or '')[:12]}: delete skill",
            )
            print(sum_mod.emit_json(doc))
            return 0

        if existing is not None and not args.src_from:
            return fail_out("failed", "invalid", root_rel_disp, "INVALID_REQUEST", "existing skill update requires --from <new-source-dir>", 2, checks=checks)
        src_dir: Optional[Path] = None
        if args.src_from:
            src_dir = Path(args.src_from)
            if not src_dir.is_dir():
                return fail_out("failed", "update" if existing else "ingest", root_rel_disp, "SOURCE_MISSING", f"--from missing: {args.src_from}", 1, checks=checks)
            try:
                tp_mod.check_no_overlap(src_dir, sroot, "--from")
            except tp_mod.UsageOverlapError as exc:
                return fail_out("failed", "invalid", root_rel_disp, "INVALID_REQUEST", str(exc), 2, checks=checks)

        if existing is None:
            if src_dir is not None:
                op, eff_src = "ingest", src_dir
            else:
                op = "ingest-in-place"
                if not sroot.is_dir():
                    return fail_out("failed", op, root_rel_disp, "SOURCE_MISSING", f"target root missing and no --from: {root_rel_disp}", 1, checks=checks)
                eff_src = sroot
            checks.append(inflight_mod.skip_for_new_ingest())
        else:
            op, eff_src = "update", src_dir  # type: ignore[assignment]
            try:
                checks.append(inflight_mod.check_inflight(repo_root, "skill", skill_id, platforms=args.end, force=args.force))
            except inflight_mod.InFlightError as exc:
                return fail_out("refused", op, root_rel_disp, exc.code, exc.message, 1, checks=checks, run_ids=exc.run_ids)

        # Multi-skill bundle detection
        if not (eff_src / "SKILL.md").is_file() and not (eff_src / "manifest.json").is_file():
            child_skills = sorted(p.name for p in eff_src.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
            if child_skills:
                return fail_out("failed", op, root_rel_disp, "SOURCE_MISSING", f"multi-skill package detected ({child_skills}); specify one skill dir at a time", 1, checks=checks)
            return fail_out("failed", op, root_rel_disp, "SOURCE_MISSING", "missing SKILL.md and manifest.json", 1, checks=checks)

        # Conflict vs invalid ai-skill/v1 (#97二轮勘误 §1)
        mf_col = tp_mod.classify_manifest_collision(eff_src / "manifest.json", "ai-skill/v1")
        if mf_col == "conflict" and not args.confirm_destructive:
            return fail_out("refused", op, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "incompatible manifest.json conflict", 1, checks=checks, conflicts=["manifest.json"])

        gen_manifest: Optional[dict] = None
        if mf_col == "compatible":
            m_src = json.loads((eff_src / "manifest.json").read_text(encoding="utf-8-sig"))
            bad_keys = [k for k in m_src.keys() if k not in ALLOWED_KEYS and not k.startswith("x-")]
            if m_src.get("id") != skill_id or not isinstance(m_src.get("entry"), str) or not m_src["entry"] or bad_keys:
                # Structural invalid ai-skill/v1 -> NOT bypassable by --confirm-destructive
                return fail_out("failed", op, root_rel_disp, "S2", f"invalid ai-skill/v1 manifest (id mismatch, missing entry, or bad_keys={bad_keys})", 1, checks=checks, check="S2")
        else:
            if not (eff_src / "SKILL.md").is_file():
                return fail_out("failed", op, root_rel_disp, "SOURCE_MISSING", "SKILL.md missing", 1, checks=checks)
            gen_manifest = {"schema": "ai-skill/v1", "id": skill_id, "entry": "SKILL.md"}

        old_bytes = tp_mod.read_dir_bytes(sroot) if sroot.is_dir() else {}
        new_bytes = tp_mod.read_dir_bytes(eff_src)
        old_m = json.loads((sroot / "manifest.json").read_text(encoding="utf-8-sig")) if (sroot / "manifest.json").is_file() and mf_col != "conflict" else None
        new_m = gen_manifest if gen_manifest is not None else json.loads((eff_src / "manifest.json").read_text(encoding="utf-8-sig"))
        dest_list = _compute_destructive(old_bytes, new_bytes, old_m, new_m) if op == "update" else []
        if mf_col == "conflict":
            dest_list.append({"action": "overwrite-conflict", "object": "manifest.json", "detail": "incompatible existing manifest.json"})
        if not args.dry_run and dest_list and not args.confirm_destructive:
            return fail_out("refused", op, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "destructive changes require --confirm-destructive", 1, checks=checks, destructive=dest_list)

        if args.dry_run:
            fp_b = seal_mod.read_fingerprint(sroot) if sroot.is_dir() else None
            doc = sum_mod.build_summary(
                schema="ai-skill-update-summary/v1", id_field="skillId", item_id=skill_id, root=root_rel_disp,
                mode="dry-run", status="planned", ok=True, operation=op,
                fp_before=fp_b, fp_after=None, checks=checks, destructive=dest_list,
                registry={"id": skill_id, "path": rel_root, "sha256": {"before": existing["sha256"] if existing else None, "after": None}},
            )
            print(sum_mod.emit_json(doc))
            return 0

        fp_before = seal_mod.read_fingerprint(sroot) if sroot.is_dir() else None
        src_digest_before = tp_mod.dir_digest_map(src_dir) if src_dir is not None else None
        sroot.mkdir(parents=True, exist_ok=True)
        changed_files: list[dict] = []

        if src_dir is not None:
            for rel, data in sorted(new_bytes.items()):
                dst = sroot / rel
                if not dst.is_file() or dst.read_bytes() != data:
                    tp_mod.write_bytes_atomic(dst, data)
                    changed_files.append({"action": "write", "path": rel, "sha256": seal_mod.sha256_bytes(data)})
            if op == "update":
                for rel in sorted(set(old_bytes) - set(new_bytes)):
                    if rel in ("README.md", "SOURCE.json"):
                        continue
                    fp_rm = sroot / rel
                    if fp_rm.is_file():
                        changed_files.append({"action": "remove", "path": rel, "sha256": seal_mod.sha256_file(fp_rm)})
                        fp_rm.unlink()

        if gen_manifest is not None:
            mb = _json_bytes(gen_manifest)
            tp_mod.write_bytes_atomic(sroot / "manifest.json", mb)
            changed_files.append({"action": "write", "path": "manifest.json", "sha256": seal_mod.sha256_bytes(mb)})

        fp_after, seal_changed = seal_mod.seal_root(sroot)
        if seal_changed:
            changed_files.append({"action": "write", "path": "SHA256SUMS", "sha256": fp_after})

        ok_post, post_checks, bad_c, missing_refs = _validate_skill_root(repo_root, sroot, skill_id)
        checks.extend(post_checks)
        if not ok_post:
            code = "REFERENCE_MISSING" if bad_c == "REFERENCE_MISSING" else "POSTCHECK_FAILED"
            return fail_out("failed", op, root_rel_disp, code, f"post-check failed at {bad_c}", 1, checks=checks, check=bad_c, missing=missing_refs or None)

        if src_dir is not None and src_digest_before is not None and tp_mod.dir_digest_map(src_dir) != src_digest_before:
            return fail_out("failed", op, root_rel_disp, "POSTCHECK_FAILED", "--from source modified unexpectedly", 1, checks=checks)

        sha12 = seal_mod.audit_sha12(fp_after)
        if existing is not None:
            new_row = dict(existing)
            new_row["sha256"] = sha12
        else:
            src_id = (new_m.get("source") or {}).get("sourceId") if isinstance(new_m.get("source"), dict) else None
            new_row = {"id": skill_id, "path": rel_root, "sha256": sha12, "state": "active", "sourceId": src_id if isinstance(src_id, str) else None}
        reg_changed = existing != new_row
        if reg_changed:
            treg["skills"], _ = reg_mod.upsert_entry(treg.get("skills") or [], new_row)
            reg_mod.write_json_atomic(treg_path, treg)

        status = "updated" if (changed_files or reg_changed) else "unchanged"
        doc = sum_mod.build_summary(
            schema="ai-skill-update-summary/v1", id_field="skillId", item_id=skill_id, root=root_rel_disp,
            mode="apply", status=status, ok=True, operation=op,
            fp_before=fp_before, fp_after=fp_after, changed_files=changed_files,
            registry={"id": skill_id, "path": rel_root, "sha256": {"before": existing["sha256"] if existing else None, "after": sha12}},
            checks=checks, destructive=dest_list,
            suggested_commit=f"skill-{skill_id}@{sha12}: {op}",
        )
        print(sum_mod.emit_json(doc))
        return 0
    finally:
        lock_ctx.release()


if __name__ == "__main__":
    sys.exit(main())
