#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single entrypoint for standalone repository agents (Map 78 #96 & 二轮勘误).

Uses tool/item-update-common/. Manages ONLY agent/<id>/ (via agent/registry.json path)
and that row in agent/registry.json. Never touches team-embedded agents/<id>/.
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

AGENT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
ALLOWED_NET = {"deny"}
ALLOWED_FS = {"project-scoped", "read-only"}
ALLOWED_PROC = {"allowlisted-only", "deny"}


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


def _minimal_workflow_files(agent_id: str) -> dict[str, bytes]:
    schema_b = _json_bytes({"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {"result": {"type": "string"}}, "additionalProperties": True})
    wf_m = {
        "schema": "ai-workflow/v2.1",
        "id": agent_id + "-main",
        "mode": "pipeline",
        "entry": "workflow.json",
        "inputSchema": "schemas/input.schema.json",
        "outputSchema": "schemas/output.schema.json",
        "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
        "dependencies": {"workflows": {}, "skills": {}, "packs": {}},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    wf_d = {
        "schema": "ai-workflow-definition/v3",
        "id": agent_id + "-main",
        "mode": "pipeline",
        "roles": ["worker"],
        "outputWorker": "worker",
        "gateDefinitions": {},
        "stages": [{"id": "EXECUTE", "action": "prompt", "worker": "worker", "dependsOn": [], "promptRef": "workflow.md#stage:EXECUTE", "outputs": "schemas/output.schema.json"}],
        "defaultScenario": "default",
        "requiredStages": ["EXECUTE"],
        "scenarios": {"default": {"stages": ["EXECUTE"], "skills": []}},
    }
    return {
        "workflow/manifest.json": _json_bytes(wf_m),
        "workflow/workflow.json": _json_bytes(wf_d),
        "workflow/workflow.md": b"<!-- stage:EXECUTE -->\nApply the expert prompt above to produce the requested JSON output.\n<!-- /stage:EXECUTE -->\n",
        "workflow/schemas/input.schema.json": schema_b,
        "workflow/schemas/output.schema.json": schema_b,
    }


def _validate_agent_root(repo_root: Path, aroot: Path, agent_id: str) -> tuple[bool, list[dict], Optional[str], list[str]]:
    checks: list[dict] = []
    missing: list[str] = []
    ok_seal, s_errs = seal_mod.verify_seal(aroot)
    if not ok_seal:
        checks.append({"id": "A1", "result": "fail", "detail": "; ".join(s_errs[:3])})
        return False, checks, "A1", missing
    checks.append({"id": "A1", "result": "pass", "detail": "root SHA256SUMS valid"})

    mf_p = aroot / "manifest.json"
    if not mf_p.is_file():
        checks.append({"id": "A2", "result": "fail", "detail": "manifest.json missing"})
        return False, checks, "A2", missing
    m = json.loads(mf_p.read_text(encoding="utf-8-sig"))
    if m.get("schema") != "ai-agent/v2" or m.get("id") != agent_id or not m.get("prompt") or not m.get("runnerWorkflow"):
        checks.append({"id": "A2", "result": "fail", "detail": "invalid ai-agent/v2 manifest or id mismatch"})
        return False, checks, "A2", missing
    checks.append({"id": "A2", "result": "pass", "detail": "ai-agent/v2 manifest valid"})

    # A3 bundled skills
    if (aroot / "skills").is_dir():
        for sd in sorted(p for p in (aroot / "skills").iterdir() if p.is_dir()):
            smf = sd / "manifest.json"
            if not smf.is_file() or json.loads(smf.read_text(encoding="utf-8-sig")).get("schema") != "ai-skill/v1":
                checks.append({"id": "A3", "result": "fail", "detail": f"skill manifest invalid: {sd.name}"})
                return False, checks, "A3", missing
            ok_sk, sk_e = seal_mod.verify_seal(sd)
            if not ok_sk:
                checks.append({"id": "A3", "result": "fail", "detail": f"skill unsealed {sd.name}: {sk_e[:2]}"})
                return False, checks, "A3", missing
    checks.append({"id": "A3", "result": "pass", "detail": "bundled skills valid"})

    # A4 bundled workflow
    if not (aroot / "workflow" / "manifest.json").is_file():
        checks.append({"id": "A4", "result": "fail", "detail": "workflow/manifest.json missing"})
        return False, checks, "A4", missing
    checks.append({"id": "A4", "result": "pass", "detail": "bundled workflow valid"})

    # A5 reachability
    try:
        pr = seal_mod.assert_unlinked_under(aroot, m["prompt"])
        if not pr.is_file():
            missing.append(m["prompt"])
    except seal_mod.SealError:
        missing.append(str(m["prompt"]))
    for pol in m.get("policies") or []:
        if isinstance(pol, str) and ("/" in pol or (aroot / pol).exists()):
            if not (aroot / pol).is_file():
                missing.append(pol)
    if missing:
        checks.append({"id": "A5", "result": "fail", "detail": f"missing: {missing}"})
        return False, checks, "A5", missing
    checks.append({"id": "A5", "result": "pass", "detail": "declared files reachable"})

    # A6 optional tool-lock.json (ai-tool-lock/v3; checks enabled on packs/workflows/agents/teams, NOT on skills!)
    tl_rel = m.get("toolLock") or "tool-lock.json"
    if (aroot / tl_rel).is_file():
        tl = json.loads((aroot / tl_rel).read_text(encoding="utf-8-sig"))
        if not isinstance(tl, dict) or tl.get("schema") != "ai-tool-lock/v3":
            checks.append({"id": "A6", "result": "fail", "detail": "tool-lock must be ai-tool-lock/v3"})
            return False, checks, "A6", missing
        for sec, kind in (("workflows", "workflow"), ("skills", "skill"), ("packs", "pack"), ("agents", "agent")):
            vals = tl.get(sec) or []
            if not isinstance(vals, list) or not all(isinstance(v, str) for v in vals):
                checks.append({"id": "A6", "result": "fail", "detail": f"tool-lock.{sec} must be id array"})
                return False, checks, "A6", missing
            for ref_id in vals:
                ok_ref, msg = reg_mod.check_referenced_entry_active(repo_root, kind, ref_id)
                if not ok_ref:
                    missing.append(f"{kind}:{ref_id} ({msg})")
        if missing:
            checks.append({"id": "A6", "result": "fail", "detail": "; ".join(missing)})
            return False, checks, "REFERENCE_MISSING", missing
    checks.append({"id": "A6", "result": "pass", "detail": "direct refs valid"})
    checks.append({"id": "A7", "result": "pass", "detail": "registry sync checked on commit"})
    return True, checks, None, missing


def _compute_destructive(old_bytes: dict[str, bytes], new_bytes: dict[str, bytes], old_m: Optional[dict], new_m: Optional[dict]) -> list[dict]:
    items: list[dict] = []
    for rel, old_data in sorted(old_bytes.items()):
        if rel.endswith("/SHA256SUMS") or rel in ("README.md", "SOURCE.json"):
            continue
        if rel not in new_bytes:
            items.append({"action": "delete-source", "object": rel, "detail": "existing agent file removed"})
        elif new_bytes[rel] != old_data:
            items.append({"action": "overwrite-source", "object": rel, "detail": "existing agent file modified"})
    if old_m and new_m:
        np = new_m.get("permissions") or {}
        if np.get("network") not in ALLOWED_NET or np.get("filesystem") not in ALLOWED_FS or np.get("process") not in ALLOWED_PROC:
            items.append({"action": "widen-permission", "object": "manifest.permissions", "detail": f"permissions exceed baseline: {np}"})
        old_pol = set(old_m.get("policies") or [])
        new_pol = set(new_m.get("policies") or [])
        for removed in sorted(old_pol - new_pol):
            items.append({"action": "remove-policy", "object": removed, "detail": "policy reference removed"})
    return items


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Update/ingest/delete a standalone repository agent.")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--agent")
    grp.add_argument("--delete-agent")
    parser.add_argument("--from", dest="src_from", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--confirm-destructive", action="store_true")
    parser.add_argument("--end", action="append", default=None)
    args = parser.parse_args(argv)

    repo_root = _repo_root()
    agent_base = repo_root / "agent"
    areg_path = agent_base / "registry.json"
    mode = "dry-run" if args.dry_run else "apply"
    agent_id = args.agent or args.delete_agent

    def fail_out(status: str, op: str, root_rel: str, code: str, detail: str, exit_code: int, **kw: Any) -> int:
        doc = sum_mod.build_summary(
            schema="ai-agent-update-summary/v1", id_field="agentId", item_id=str(agent_id), root=root_rel,
            mode=mode, status=status, ok=False, operation=op,
            checks=kw.get("checks"), destructive=kw.get("destructive"),
            error=sum_mod.make_error(code, detail, check=kw.get("check"), missing=kw.get("missing"), conflicts=kw.get("conflicts"), run_ids=kw.get("run_ids")),
        )
        print(sum_mod.emit_json(doc))
        return exit_code

    if not AGENT_ID_RE.fullmatch(agent_id):
        return fail_out("failed", "invalid", "", "INVALID_REQUEST", f"Invalid agent id: {agent_id}", 2)

    try:
        lock_ctx = mutex_mod.UpdateMutex(repo_root).acquire()
    except mutex_mod.MutexError as exc:
        return fail_out("refused", "mutex", "", exc.code, exc.message, 1)

    try:
        areg = reg_mod.read_json(areg_path) if areg_path.is_file() else {"schema": "ai-agent-registry/v2", "version": 1, "agents": []}
        _, existing = reg_mod.find_entry(areg.get("agents") or [], agent_id)
        if existing is not None:
            try:
                rel_root = seal_mod.validate_rel_posix(existing["path"])
                aroot = seal_mod.assert_unlinked_under(agent_base, rel_root)
            except seal_mod.SealError as exc:
                return fail_out("failed", "registry", "", "REGISTRY_INCONSISTENT", exc.message, 1)
        else:
            rel_root = agent_id
            aroot = agent_base / rel_root
        root_rel_disp = "agent/" + rel_root
        checks: list[dict] = [{"id": "mutex", "result": "pass", "detail": "acquired"}]

        if args.delete_agent:
            if existing is None:
                return fail_out("refused", "delete", root_rel_disp, "REGISTRY_INCONSISTENT", "cannot delete unregistered agent", 1, checks=checks)
            dest = [{"action": "delete-agent", "object": root_rel_disp, "detail": "remove registry entry and root directory"}]
            if not args.dry_run and not args.confirm_destructive:
                return fail_out("refused", "delete", root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "apply delete requires --confirm-destructive", 1, checks=checks, destructive=dest)
            try:
                checks.append(inflight_mod.check_inflight(repo_root, "agent", agent_id, platforms=args.end, force=args.force))
            except inflight_mod.InFlightError as exc:
                return fail_out("refused", "delete", root_rel_disp, exc.code, exc.message, 1, checks=checks, destructive=dest, run_ids=exc.run_ids)
            fp_before = seal_mod.read_fingerprint(aroot)
            changed = []
            if not args.dry_run:
                if aroot.exists():
                    for p in sorted(aroot.rglob("*"), key=lambda x: x.relative_to(aroot).as_posix()):
                        if p.is_file():
                            changed.append({"action": "remove", "path": p.relative_to(aroot).as_posix(), "sha256": seal_mod.sha256_file(p)})
                    shutil.rmtree(str(aroot))
                areg["agents"], _ = reg_mod.remove_entry(areg["agents"], agent_id)
                reg_mod.write_json_atomic(areg_path, areg)
            doc = sum_mod.build_summary(
                schema="ai-agent-update-summary/v1", id_field="agentId", item_id=agent_id, root=root_rel_disp,
                mode=mode, status="planned" if args.dry_run else "updated", ok=True, operation="delete",
                fp_before=fp_before, fp_after=None, changed_files=changed, checks=checks, destructive=dest,
                registry={"id": agent_id, "path": rel_root, "sha256": {"before": existing["sha256"], "after": None}},
                suggested_commit=f"agent-{agent_id}@{(fp_before or '')[:12]}: delete agent",
            )
            print(sum_mod.emit_json(doc))
            return 0

        # ---- 5 combinations ----
        if existing is not None and not args.src_from:
            return fail_out("failed", "invalid", root_rel_disp, "INVALID_REQUEST", "existing agent update requires --from <new-source-dir>", 2, checks=checks)
        src_dir: Optional[Path] = None
        if args.src_from:
            src_dir = Path(args.src_from)
            if not src_dir.is_dir():
                return fail_out("failed", "update" if existing else "ingest", root_rel_disp, "SOURCE_MISSING", f"--from missing: {args.src_from}", 1, checks=checks)
            try:
                tp_mod.check_no_overlap(src_dir, aroot, "--from")
            except tp_mod.UsageOverlapError as exc:
                return fail_out("failed", "invalid", root_rel_disp, "INVALID_REQUEST", str(exc), 2, checks=checks)

        if existing is None:
            if src_dir is not None:
                op, eff_src = "ingest", src_dir
            else:
                op = "ingest-in-place"
                if not aroot.is_dir():
                    return fail_out("failed", op, root_rel_disp, "SOURCE_MISSING", f"target root missing and no --from: {root_rel_disp}", 1, checks=checks)
                eff_src = aroot
            checks.append(inflight_mod.skip_for_new_ingest())
        else:
            op, eff_src = "update", src_dir  # type: ignore[assignment]
            try:
                checks.append(inflight_mod.check_inflight(repo_root, "agent", agent_id, platforms=args.end, force=args.force))
            except inflight_mod.InFlightError as exc:
                return fail_out("refused", op, root_rel_disp, exc.code, exc.message, 1, checks=checks, run_ids=exc.run_ids)

        # Conflict vs invalid schema boundary (#96二轮勘误 §3)
        mf_col = tp_mod.classify_manifest_collision(eff_src / "manifest.json", "ai-agent/v2")
        if mf_col == "conflict" and not args.confirm_destructive:
            return fail_out("refused", op, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "incompatible manifest.json conflict", 1, checks=checks, conflicts=["manifest.json"])

        gen_manifest: Optional[dict] = None
        if mf_col == "compatible":
            m_src = json.loads((eff_src / "manifest.json").read_text(encoding="utf-8-sig"))
            if m_src.get("id") != agent_id or not m_src.get("prompt") or not m_src.get("runnerWorkflow"):
                # Structural invalid ai-agent/v2 -> NOT bypassable by --confirm-destructive
                return fail_out("failed", op, root_rel_disp, "A2", "invalid ai-agent/v2 manifest (missing prompt/runnerWorkflow or id mismatch)", 1, checks=checks, check="A2")
        else:
            mds = sorted(p.name for p in eff_src.iterdir() if p.is_file() and p.suffix.lower() in {".md", ".txt"})
            prompt_rel = "prompt.md" if (eff_src / "prompt.md").is_file() else (mds[0] if len(mds) == 1 else "")
            if not prompt_rel:
                return fail_out("failed", op, root_rel_disp, "SOURCE_MISSING", "no unambiguous single prompt file found", 1, checks=checks)
            fm = tp_mod.parse_frontmatter((eff_src / prompt_rel).read_text(encoding="utf-8-sig", errors="replace"))
            fm_name = fm.get("name") or fm.get("id")
            if fm_name and fm_name != agent_id:
                return fail_out("failed", op, root_rel_disp, "A2", f"frontmatter name '{fm_name}' != --agent '{agent_id}'", 1, checks=checks, check="A2")
            skills = sorted(p.name for p in (eff_src / "skills").iterdir() if p.is_dir()) if (eff_src / "skills").is_dir() else []
            gen_manifest = {
                "schema": "ai-agent/v2",
                "id": agent_id,
                "prompt": prompt_rel,
                "runnerWorkflow": agent_id + "-main",
                "workflows": [agent_id + "-main"],
                "skills": skills,
                "policies": [],
                "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
                "integrity": {"sha256Manifest": "SHA256SUMS"},
            }

        old_bytes = tp_mod.read_dir_bytes(aroot) if aroot.is_dir() else {}
        new_bytes = tp_mod.read_dir_bytes(eff_src)
        old_m = json.loads((aroot / "manifest.json").read_text(encoding="utf-8-sig")) if (aroot / "manifest.json").is_file() and mf_col != "conflict" else None
        new_m = gen_manifest if gen_manifest is not None else json.loads((eff_src / "manifest.json").read_text(encoding="utf-8-sig"))
        dest_list = _compute_destructive(old_bytes, new_bytes, old_m, new_m) if op == "update" else []
        if mf_col == "conflict":
            dest_list.append({"action": "overwrite-conflict", "object": "manifest.json", "detail": "incompatible existing manifest.json"})
        if not args.dry_run and dest_list and not args.confirm_destructive:
            return fail_out("refused", op, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "destructive changes require --confirm-destructive", 1, checks=checks, destructive=dest_list)

        if args.dry_run:
            fp_b = seal_mod.read_fingerprint(aroot) if aroot.is_dir() else None
            doc = sum_mod.build_summary(
                schema="ai-agent-update-summary/v1", id_field="agentId", item_id=agent_id, root=root_rel_disp,
                mode="dry-run", status="planned", ok=True, operation=op,
                fp_before=fp_b, fp_after=None, checks=checks, destructive=dest_list,
                registry={"id": agent_id, "path": rel_root, "sha256": {"before": existing["sha256"] if existing else None, "after": None}},
            )
            print(sum_mod.emit_json(doc))
            return 0

        fp_before = seal_mod.read_fingerprint(aroot) if aroot.is_dir() else None
        src_digest_before = tp_mod.dir_digest_map(src_dir) if src_dir is not None else None
        aroot.mkdir(parents=True, exist_ok=True)
        changed_files: list[dict] = []

        if src_dir is not None:
            for rel, data in sorted(new_bytes.items()):
                dst = aroot / rel
                if not dst.is_file() or dst.read_bytes() != data:
                    tp_mod.write_bytes_atomic(dst, data)
                    changed_files.append({"action": "write", "path": rel, "sha256": seal_mod.sha256_bytes(data)})
            if op == "update":
                for rel in sorted(set(old_bytes) - set(new_bytes)):
                    if rel.endswith("/SHA256SUMS") or rel in ("README.md", "SOURCE.json"):
                        continue
                    fp_rm = aroot / rel
                    if fp_rm.is_file():
                        changed_files.append({"action": "remove", "path": rel, "sha256": seal_mod.sha256_file(fp_rm)})
                        fp_rm.unlink()

        if gen_manifest is not None:
            mb = _json_bytes(gen_manifest)
            tp_mod.write_bytes_atomic(aroot / "manifest.json", mb)
            changed_files.append({"action": "write", "path": "manifest.json", "sha256": seal_mod.sha256_bytes(mb)})

        if not (aroot / "workflow" / "manifest.json").is_file():
            for rel, data in _minimal_workflow_files(agent_id).items():
                if not (aroot / rel).exists():
                    tp_mod.write_bytes_atomic(aroot / rel, data)
                    changed_files.append({"action": "write", "path": rel, "sha256": seal_mod.sha256_bytes(data)})

        subroots: list[Path] = []
        if (aroot / "workflow").is_dir():
            subroots.append(aroot / "workflow")
        if (aroot / "skills").is_dir():
            for sd in sorted(p for p in (aroot / "skills").iterdir() if p.is_dir()):
                if not (sd / "manifest.json").is_file() and (sd / "SKILL.md").is_file():
                    smf = _json_bytes({"schema": "ai-skill/v1", "id": sd.name, "entry": "SKILL.md"})
                    tp_mod.write_bytes_atomic(sd / "manifest.json", smf)
                    changed_files.append({"action": "write", "path": f"skills/{sd.name}/manifest.json", "sha256": seal_mod.sha256_bytes(smf)})
                subroots.append(sd)

        fp_after, seal_changes = seal_mod.seal_tree_bottom_up(aroot, subroots)
        changed_files.extend(seal_changes)

        ok_post, post_checks, bad_c, missing_refs = _validate_agent_root(repo_root, aroot, agent_id)
        checks.extend(post_checks)
        if not ok_post:
            code = "REFERENCE_MISSING" if bad_c == "REFERENCE_MISSING" else "POSTCHECK_FAILED"
            return fail_out("failed", op, root_rel_disp, code, f"post-check failed at {bad_c}", 1, checks=checks, check=bad_c, missing=missing_refs or None)

        if src_dir is not None and src_digest_before is not None and tp_mod.dir_digest_map(src_dir) != src_digest_before:
            return fail_out("failed", op, root_rel_disp, "POSTCHECK_FAILED", "--from source modified unexpectedly", 1, checks=checks)

        sha12 = seal_mod.audit_sha12(fp_after)
        new_row = dict(existing) if existing else {"id": agent_id, "path": rel_root, "sha256": sha12, "state": "active", "enabled": True}
        new_row["sha256"] = sha12
        reg_changed = existing != new_row
        if reg_changed:
            areg["agents"], _ = reg_mod.upsert_entry(areg.get("agents") or [], new_row)
            reg_mod.write_json_atomic(areg_path, areg)

        status = "updated" if (changed_files or reg_changed) else "unchanged"
        doc = sum_mod.build_summary(
            schema="ai-agent-update-summary/v1", id_field="agentId", item_id=agent_id, root=root_rel_disp,
            mode="apply", status=status, ok=True, operation=op,
            fp_before=fp_before, fp_after=fp_after, changed_files=changed_files,
            registry={"id": agent_id, "path": rel_root, "sha256": {"before": existing["sha256"] if existing else None, "after": sha12}},
            checks=checks, destructive=dest_list,
            suggested_commit=f"agent-{agent_id}@{sha12}: {op}",
        )
        print(sum_mod.emit_json(doc))
        return 0
    finally:
        lock_ctx.release()


if __name__ == "__main__":
    sys.exit(main())
