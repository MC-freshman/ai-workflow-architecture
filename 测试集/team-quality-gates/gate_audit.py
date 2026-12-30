#!/usr/bin/env python3
"""External read-only gate auditor providing g3, review (G2/G8), and g10 subcommands."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

try:
    import yaml
except ImportError as exc:
    sys.stderr.write(f"MISSING_DEPENDENCY: PyYAML required ({exc})\n")
    sys.exit(2)

ALLOWED_SOURCE_KINDS = {
    "objective",
    "acceptance",
    "code-artifact",
    "code-diff",
    "test-command-log",
    "must-verify",
}
ALLOWED_DIMENSIONS = {
    "fact",
    "citation",
    "completeness",
    "source-quality",
    "tool-efficiency",
    "test-coverage",
    "consistency",
}
ALLOWED_SEVERITIES = {"high", "medium", "low"}
ALLOWED_CHECKED_RESULTS = {"pass", "fail", "not-run"}
DEFECT_ID_RE = re.compile(r"^d-[a-z0-9]{4,32}$")
STAGE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
ROUND_FILE_RE = re.compile(r"^round-(\d+)-critique\.json$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def canonical_sha256(value) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load_json_strict(path: Path):
    if not path.is_file():
        raise FileNotFoundError(f"missing file: {path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def norm_target(target: str) -> str:
    t = str(target).strip().replace("\\", "/")
    t = re.sub(r"/+", "/", t)
    while t.startswith("./"):
        t = t[2:]
    t = re.sub(r"(:\d+(?::\d+)?|#L\d+(?:-L?\d+)?)$", "", t)
    return t.lower()


def write_report_and_emit(out: dict, report_path: str = None, rc: int = 0) -> int:
    out["auditor"] = "external-readonly"
    out["engineGate"] = False
    encoded = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
    if report_path:
        rp = Path(report_path)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(encoded, encoding="utf-8")
    sys.stdout.write(encoded)
    return rc


def cmd_g3(args) -> int:
    work_output = Path(args.work_output).resolve()
    script_path = Path(args.script).resolve()
    workdir = Path(args.workdir).resolve()
    if not work_output.is_file():
        raise FileNotFoundError(f"work output missing: {work_output}")
    if not script_path.is_file():
        raise FileNotFoundError(f"script missing: {script_path}")

    subdir = workdir / f"g3-{uuid.uuid4().hex[:12]}"
    subdir.mkdir(parents=True, exist_ok=False)
    shutil.copy2(work_output, subdir / "output.json")
    proc = subprocess.run(
        [sys.executable, "-B", str(script_path)],
        cwd=str(subdir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    check_file = subdir / "expert-work-check.json"
    check_obj = json.loads(check_file.read_text(encoding="utf-8-sig")) if check_file.is_file() else None
    passed = proc.returncode == 0 and isinstance(check_obj, dict) and check_obj.get("status") == "passed"
    failures = [] if passed else ["G3_CHECK_FAILED"]
    out = {
        "subcommand": "g3",
        "ok": passed,
        "status": (check_obj or {}).get("status", "missing-report"),
        "rawExitCode": proc.returncode,
        "findings": (check_obj or {}).get("findings", []),
        "failures": failures,
        "details": {
            "isolatedWorkdir": str(subdir),
            "checkReportPath": str(check_file) if check_file.is_file() else None,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
        },
    }
    return write_report_and_emit(out, args.report, 0 if passed else 1)


def is_author_output_path(path_str: str) -> bool:
    norm = path_str.replace("\\", "/").lower()
    if not norm.endswith("/output.json") and norm != "output.json":
        return False
    return ("evidence/work/" in norm) or ("evidence/report/" in norm)


def cmd_review(args) -> int:
    failures = []
    g2_checks = {}
    g8_checks = {}
    details = {"reasons": []}

    # G2 blind-pack checks
    if args.blind_pack_dir or args.blind_manifest or args.critique:
        if not (args.blind_pack_dir and args.blind_manifest):
            raise ValueError("--blind-pack-dir and --blind-manifest must be provided together")
        bp_dir = Path(args.blind_pack_dir).resolve()
        bm_path = Path(args.blind_manifest).resolve()
        if not bp_dir.is_dir():
            raise FileNotFoundError(f"blind-pack-dir missing: {bp_dir}")
        bm_sha = sha256_file(bm_path)
        manifest = load_json_strict(bm_path)

        if args.critique:
            critique = load_json_strict(Path(args.critique))
            has_bare = isinstance(critique, dict) and "isolationScope" in critique
            has_ext = isinstance(critique, dict) and "x-isolationScope" in critique
            if has_bare and has_ext:
                iso = None
                g2_checks["isolation_scope_format"] = "conflicting"
                failures.append("G2_CONFLICTING_ISOLATION_SCOPE")
            elif has_ext:
                iso = critique.get("x-isolationScope")
                g2_checks["isolation_scope_format"] = "x-isolationScope"
            elif has_bare:
                iso = critique.get("isolationScope")
                g2_checks["isolation_scope_format"] = "isolationScope"
            else:
                iso = None
                g2_checks["isolation_scope_format"] = "missing"
            iso_keys = {"authorDefenseExcluded", "reasoningExcluded", "blindPackRef", "blindPackSha256"}
            fields_ok = isinstance(iso, dict) and iso_keys <= set(iso.keys())
            g2_checks["isolation_fields_present"] = fields_ok
            if not fields_ok:
                failures.append("G2_ISOLATION_FIELDS_MISSING")
                g2_checks["isolation_flags_true"] = False
                g2_checks["blind_pack_sha_matches"] = False
            else:
                flags_ok = (iso.get("authorDefenseExcluded") is True) and (iso.get("reasoningExcluded") is True)
                g2_checks["isolation_flags_true"] = flags_ok
                if not flags_ok:
                    failures.append("G2_ISOLATION_FLAGS_INVALID")
                ref_ok = isinstance(iso.get("blindPackRef"), str) and bool(iso.get("blindPackRef").strip())
                sha_str = iso.get("blindPackSha256")
                sha_ok = ref_ok and isinstance(sha_str, str) and HEX64_RE.match(sha_str.lower()) is not None and sha_str.lower() == bm_sha
                g2_checks["blind_pack_sha_matches"] = sha_ok
                if not sha_ok:
                    failures.append("G2_BLIND_PACK_SHA_MISMATCH")

        files = manifest.get("files") if isinstance(manifest, dict) else None
        hash_ok = isinstance(files, list)
        listed_rels = set()
        author_out_found = False
        if isinstance(files, list):
            for entry in files:
                if not isinstance(entry, dict):
                    hash_ok = False
                    continue
                rel = entry.get("path")
                sk = entry.get("sourceKind")
                if not isinstance(rel, str) or not rel.strip() or sk not in ALLOWED_SOURCE_KINDS:
                    hash_ok = False
                    continue
                rel_norm = rel.replace("\\", "/").lstrip("./")
                if is_author_output_path(rel_norm) or is_author_output_path(str(entry.get("origin", ""))):
                    author_out_found = True
                listed_rels.add(rel_norm)
                fp = (bp_dir / rel_norm).resolve()
                try:
                    fp.relative_to(bp_dir)
                except ValueError:
                    hash_ok = False
                    continue
                if not fp.is_file():
                    hash_ok = False
                    continue
                if sha256_file(fp) != str(entry.get("sha256", "")).lower() or fp.stat().st_size != entry.get("size"):
                    hash_ok = False
        g2_checks["manifest_files_hash_ok"] = hash_ok
        if not hash_ok:
            failures.append("G2_MANIFEST_FILE_HASH_MISMATCH")

        actual_rels = set()
        for f in bp_dir.rglob("*"):
            if f.is_file() and f.resolve() != bm_path:
                actual_rels.add(f.relative_to(bp_dir).as_posix())
        no_unlisted = actual_rels == listed_rels
        g2_checks["no_unlisted_file_in_pack"] = no_unlisted
        if not no_unlisted:
            failures.append("G2_UNLISTED_FILE_IN_PACK")
            details["unlistedFiles"] = sorted(actual_rels - listed_rels)

        g2_checks["no_author_output_in_pack"] = not author_out_found
        if author_out_found:
            failures.append("G2_AUTHOR_OUTPUT_IN_PACK")

    # G8 mustVerify reconciliation
    if args.must_verify_file or args.reconciliation_file:
        if not (args.must_verify_file and args.reconciliation_file):
            raise ValueError("--must-verify-file and --reconciliation-file must be provided together")
        mv_list = load_json_strict(Path(args.must_verify_file))
        rec_obj = load_json_strict(Path(args.reconciliation_file))
        if not isinstance(mv_list, list) or not isinstance(rec_obj, dict) or not isinstance(rec_obj.get("items"), list):
            raise ValueError("invalid must-verify or reconciliation format")
        mv_ids = [x.get("id") for x in mv_list if isinstance(x, dict) and isinstance(x.get("id"), str) and x.get("id").strip()]
        mv_set = set(mv_ids)
        items = rec_obj["items"]
        seen_counts = {}
        ptr_ok = True
        for item in items:
            if not isinstance(item, dict):
                ptr_ok = False
                continue
            mid = item.get("mustVerifyId")
            seen_counts[mid] = seen_counts.get(mid, 0) + 1
            ep = item.get("evidencePath")
            es = item.get("evidenceSha256")
            if not isinstance(ep, str) or not isinstance(es, str) or HEX64_RE.match(es.lower()) is None:
                ptr_ok = False
                continue
            epath = Path(ep)
            if not epath.is_file() or epath.stat().st_size == 0 or sha256_file(epath) != es.lower():
                ptr_ok = False
        uncovered = sorted(mid for mid in mv_set if seen_counts.get(mid, 0) == 0)
        overcovered = sorted(mid for mid, cnt in seen_counts.items() if (mid not in mv_set) or cnt > 1)
        g8_checks["must_verify_covered"] = len(uncovered) == 0
        g8_checks["must_verify_exact_once"] = len(overcovered) == 0
        g8_checks["evidence_pointers_ok"] = ptr_ok
        if uncovered:
            failures.append("G8_MUSTVERIFY_UNCOVERED")
            details["uncovered"] = uncovered
        if overcovered:
            failures.append("G8_MUSTVERIFY_OVERCOVERED")
            details["overcovered"] = overcovered
        if not ptr_ok:
            failures.append("G8_EVIDENCE_POINTER_OR_HASH_INVALID")

    # G8 parent-child lock anti-forgery
    if args.fanout_output:
        if not (args.runs_root and args.expected_parent_run_id):
            raise ValueError("--fanout-output requires --runs-root and --expected-parent-run-id")
        runs_root = Path(args.runs_root).resolve()
        lock_ok = True
        status_ok = True
        for fo_path in args.fanout_output:
            fo_obj = load_json_strict(Path(fo_path))
            for branch in (fo_obj.get("branches") or []):
                cid = branch.get("childRunId")
                b_status = branch.get("status")
                has_v2_lock = "childLockSha256" in branch
                # D6 (#156): un-dispatched cancelled branch carries paired nulls.
                if b_status == "cancelled" and cid is None:
                    if has_v2_lock and branch.get("childLockSha256") is not None:
                        lock_ok = False
                    if branch.get("childRunLockSha256"):
                        lock_ok = False
                    continue
                if not isinstance(cid, str) or not cid:
                    lock_ok = False
                    continue
                c_lock_path = runs_root / str(cid) / "run-lock.json"
                if not c_lock_path.is_file():
                    lock_ok = False
                    continue
                c_lock = load_json_strict(c_lock_path)
                raw_sha = sha256_file(c_lock_path)
                if c_lock.get("parentRunId") != args.expected_parent_run_id:
                    lock_ok = False
                elif has_v2_lock:
                    canon_expected = branch.get("childLockSha256")
                    if not isinstance(canon_expected, str) or not HEX64_RE.match(canon_expected.lower()):
                        lock_ok = False
                    elif canonical_sha256(c_lock) != canon_expected.lower():
                        lock_ok = False
                    file_ref = branch.get("childRunLockFileRef")
                    if file_ref is not None:
                        if not isinstance(file_ref, dict) or str(file_ref.get("sha256", "")).lower() != raw_sha:
                            lock_ok = False
                    if branch.get("childRunLockSha256") is not None:
                        if str(branch.get("childRunLockSha256", "")).lower() != raw_sha:
                            lock_ok = False
                else:
                    expected_sha = str(branch.get("childRunLockSha256", "")).lower()
                    if raw_sha != expected_sha:
                        lock_ok = False
                c_state_path = runs_root / str(cid) / "state.json"
                if c_state_path.is_file():
                    c_state = load_json_strict(c_state_path)
                    st = c_state.get("status")
                    if st in ("succeeded", "failed", "stopped"):
                        if (branch.get("status") == "completed") != (st == "succeeded"):
                            status_ok = False
                if args.expected_impl_root and branch.get("worker") == "implement" and c_state_path.is_file():
                    impl_root = Path(args.expected_impl_root).resolve()
                    c_state = load_json_strict(c_state_path)
                    work_rec = next((r for r in reversed(c_state.get("completed") or []) if r.get("stageId") == "WORK"), None)
                    if work_rec:
                        out_desc = next((o for o in (work_rec.get("outputs") or []) if str(o.get("path", "")).endswith("/output.json")), None)
                        if out_desc:
                            w_obj = load_json_strict(runs_root / str(cid) / out_desc["path"])
                            scope_ok = True
                            for dv in (w_obj.get("deliverables") or []):
                                dp = dv.get("path") if isinstance(dv, dict) else None
                                if not isinstance(dp, str):
                                    scope_ok = False
                                    continue
                                d_abs = Path(dp)
                                if not d_abs.is_absolute():
                                    d_abs = (runs_root / str(cid) / dp).resolve()
                                else:
                                    d_abs = d_abs.resolve()
                                try:
                                    d_abs.relative_to(impl_root)
                                except ValueError:
                                    scope_ok = False
                            g8_checks["impl_write_scope_ok"] = scope_ok
                            if not scope_ok:
                                failures.append("G8_WRITE_SCOPE_ESCAPE")
        g8_checks["child_lock_verified"] = lock_ok
        g8_checks["branch_status_matches"] = status_ok
        if not lock_ok:
            failures.append("G8_CHILD_LOCK_HASH_MISMATCH")
        if not status_ok:
            failures.append("G8_BRANCH_STATUS_MISMATCH")

    # G8 snapshot diff
    if args.snapshot_before or args.snapshot_after:
        if not (args.snapshot_before and args.snapshot_after):
            raise ValueError("--snapshot-before and --snapshot-after must be provided together")
        sb = load_json_strict(Path(args.snapshot_before))
        sa = load_json_strict(Path(args.snapshot_after))
        snap_ok = sb == sa
        g8_checks["forbidden_paths_unchanged"] = snap_ok
        if not snap_ok:
            failures.append("G8_FORBIDDEN_PATH_CHANGED")

    dedup_failures = list(dict.fromkeys(failures))
    all_ok = (len(dedup_failures) == 0) and all(g2_checks.values()) and all(g8_checks.values())
    out = {
        "subcommand": "review",
        "ok": all_ok,
        "hardPass": all_ok,
        "g2Checks": g2_checks,
        "g8Checks": g8_checks,
        "failures": dedup_failures,
        "details": details,
    }
    return write_report_and_emit(out, args.report, 0 if all_ok else 1)


def _evidence_exists_nonempty(ref, base_dir: Path) -> bool:
    if not isinstance(ref, str) or not ref.strip():
        return False
    p = Path(ref)
    if not p.is_absolute():
        p = base_dir / p
    return p.is_file() and p.stat().st_size > 0


def validate_critique_obj(obj: dict, evidence_base_dir: Path) -> tuple:
    """Validate one critique object; returns (failures, blocking_fps)."""
    failures = []
    blocking_fps = set()
    if not isinstance(obj, dict):
        return ["G10_CRITIQUE_SCHEMA_INVALID"], blocking_fps
    status = obj.get("status")
    defects = obj.get("defects")
    checked = obj.get("checked")
    if status not in ("pass", "blocked") or not isinstance(defects, list) or not isinstance(checked, list):
        return ["G10_CRITIQUE_SCHEMA_INVALID"], blocking_fps

    ev_missing = obj.get("evidenceMissing", [])
    if not isinstance(ev_missing, list):
        return ["G10_CRITIQUE_SCHEMA_INVALID"], blocking_fps

    has_blocking = False
    for d in defects:
        if not isinstance(d, dict):
            failures.append("G10_DEFECT_SCHEMA_INVALID")
            continue
        did = d.get("defectId")
        dim = d.get("dimension")
        stg = d.get("stage")
        sev = d.get("severity")
        ev = d.get("evidence")
        fh = d.get("fixHint")
        if (
            not isinstance(did, str) or not DEFECT_ID_RE.match(did)
            or dim not in ALLOWED_DIMENSIONS
            or not isinstance(stg, str) or not STAGE_RE.match(stg)
            or sev not in ALLOWED_SEVERITIES
            or not isinstance(ev, str) or not ev.strip()
            or not isinstance(fh, str) or not fh.strip()
        ):
            failures.append("G10_DEFECT_SCHEMA_INVALID")
            continue
        tgt = d.get("target")
        if not isinstance(tgt, str) or not tgt.strip():
            failures.append("G10_DEFECT_TARGET_MISSING")
            continue
        # Bug C fix: blocking is REQUIRED bool (missing or non-bool fails closed).
        if "blocking" not in d or not isinstance(d.get("blocking"), bool):
            failures.append("G10_BLOCKING_NOT_BOOL")
            continue
        if d["blocking"] is True:
            has_blocking = True
            # Bug B fix: only blocking defects enter circuit-breaker repeat fingerprints.
            blocking_fps.add(f"G10|REVIEW|{dim}|{stg}|{norm_target(tgt)}")

    for c in checked:
        if not isinstance(c, dict):
            failures.append("G10_CHECKED_SCHEMA_INVALID")
            continue
        aid = c.get("acceptanceId")
        res = c.get("result")
        if not isinstance(aid, str) or not aid.strip() or res not in ALLOWED_CHECKED_RESULTS:
            failures.append("G10_CHECKED_SCHEMA_INVALID")
            continue
        if res == "pass" and not _evidence_exists_nonempty(c.get("evidenceRef"), evidence_base_dir):
            failures.append("G10_CHECKED_PASS_EVIDENCE_INVALID")
        elif res == "not-run" and not _evidence_exists_nonempty(c.get("evidenceRef"), evidence_base_dir):
            failures.append("G10_CHECKED_NOT_RUN_EVIDENCE_MISSING")

    expected_blocked = has_blocking or bool(ev_missing)
    if (status == "blocked") != expected_blocked:
        failures.append("G10_STATUS_INVARIANT_VIOLATED")

    return failures, blocking_fps


def build_upgrade_card(run_id: str, rounds: int, max_rounds: int, max_fp_count: int, repeat_limit: int, top_fp: str, budget_max_repair, fail_code: str = None) -> str:
    if fail_code:
        trig = f"熔断触发：G10|触发原因=字段fail-closed({fail_code})|maxRounds={rounds}/{max_rounds}|repeatLimit={max_fp_count}/{repeat_limit}｜同错指纹={top_fp or '-'}"
    else:
        trig = f"熔断触发：G10|maxRounds={rounds}/{max_rounds}|repeatLimit={max_fp_count}/{repeat_limit}｜同错指纹={top_fp or '-'}"
    lines = [
        f"升级卡 G10｜run：{run_id or '-'}",
        f"卡点摘要：REVIEW 外层循环触发熔断/升级（轮次 {rounds}/{max_rounds}，同错阻断 {max_fp_count}/{repeat_limit}）",
        "已排除方案：继续自动返工修复（已达熔断阈值或存在 fail-closed 缺陷）",
        "默认推荐与代价对比：默认推荐 A 人工裁决返工范围或终止；强行放行将跳过未解决缺陷",
        "一句话选项：A 定向返工重审｜B 调整范围后重跑｜C 终止当前 run",
        f"{trig}（注：budget.maxRepair={budget_max_repair} 仅预算展示，不参与熔断判定）",
        "选定项：",
        "拍板人：",
        "时间：",
        "残余未决项：",
        "无超时自动默认；不 submit REVIEW、不 stop run；未明确回复有效选项字母不算拍板",
    ]
    return "\n".join(lines) + "\n"


def cmd_g10(args) -> int:
    if args.expect_committed and args.expect_uncommitted:
        raise ValueError("--expect-committed and --expect-uncommitted are mutually exclusive")
    if (args.expect_committed or args.expect_uncommitted) and not args.parent_run_dir:
        raise ValueError("--expect-committed/--expect-uncommitted requires --parent-run-dir")

    team_yaml = yaml.safe_load((Path(args.team_root) / "team.yaml").read_text(encoding="utf-8-sig"))
    max_rounds = int(team_yaml["critique"]["maxRounds"])
    repeat_limit = int(team_yaml["critique"]["repeatLimit"])
    budget_max_repair = team_yaml["budget"]["maxRepair"]

    rounds_dir = Path(args.rounds_dir).resolve()
    if not rounds_dir.is_dir():
        raise FileNotFoundError(f"rounds-dir missing: {rounds_dir}")
    ev_base = Path(args.evidence_base_dir).resolve() if args.evidence_base_dir else rounds_dir

    round_map = {}
    for p in rounds_dir.iterdir():
        if p.is_file():
            m = ROUND_FILE_RE.match(p.name)
            if m:
                round_map[int(m.group(1))] = p

    failures = []
    reasons = []
    count_by_fp = {}
    last_status = ""
    last_obj = None
    last_file = None

    if not round_map:
        failures.append("G10_NO_ROUNDS_EVIDENCE")
        reasons.append("no round-<n>-critique.json files found")
        rounds = 0
    else:
        nums = sorted(round_map.keys())
        if nums != list(range(1, len(nums) + 1)):
            failures.append("G10_ROUND_SEQUENCE_GAP")
            reasons.append(f"non-contiguous round numbers: {nums}")
        rounds = len(nums)
        for n in nums:
            fp = round_map[n]
            obj = load_json_strict(fp)
            r_fails, r_fps = validate_critique_obj(obj, ev_base)
            failures.extend(r_fails)
            for key in r_fps:
                count_by_fp[key] = count_by_fp.get(key, 0) + 1
            if n == nums[-1]:
                last_obj = obj
                last_file = fp
                last_status = obj.get("status", "") if isinstance(obj, dict) and isinstance(obj.get("status"), str) else ""

    schema_or_inv_ok = len(failures) == 0
    max_fp_count = max(count_by_fp.values(), default=0)
    top_fp = max(count_by_fp.items(), key=lambda kv: kv[1])[0] if count_by_fp else ""

    # Bug A fix: round == maxRounds only trips when lastStatus != "pass".
    trip_rounds = (last_status != "pass") and (rounds >= max_rounds) and (rounds > 0)
    trip_repeat = max_fp_count >= repeat_limit
    escalate = trip_rounds or trip_repeat
    needs_rework = schema_or_inv_ok and (not escalate) and (last_status != "pass")
    ready_to_submit = schema_or_inv_ok and (not escalate) and (last_status == "pass") and (not needs_rework)

    if not schema_or_inv_ok:
        reasons.append("critique schema/invariant check failed")
    if trip_rounds:
        reasons.append(f"rounds {rounds} >= maxRounds {max_rounds} with lastStatus={last_status}")
    if trip_repeat:
        reasons.append(f"blocking fingerprint repeated {max_fp_count} >= repeatLimit {repeat_limit}: {top_fp}")
    if needs_rework:
        reasons.append(f"lastStatus={last_status}; rework required before submit")

    # Commit reconciliation (Patch F: deep JSON equality)
    committed_checked = False
    committed_equal = None
    committed_sha = None
    last_sha = sha256_file(last_file) if last_file is not None else None
    commit_ok = True
    parent_run_id = "-"

    if args.parent_run_dir:
        pdir = Path(args.parent_run_dir).resolve()
        parent_run_id = pdir.name
        state_obj = load_json_strict(pdir / "state.json")
        rev_entries = [r for r in (state_obj.get("completed") or []) if isinstance(r, dict) and r.get("stageId") == "REVIEW"]
        committed_obj = None
        if rev_entries:
            latest_rev = max(rev_entries, key=lambda r: int(r.get("attempt") or 0))
            out_desc = next(
                (o for o in (latest_rev.get("outputs") or []) if isinstance(o, dict) and str(o.get("path", "")).endswith("/output.json")),
                None,
            )
            if out_desc is not None:
                cpath = pdir / out_desc["path"]
                committed_obj = load_json_strict(cpath)
                committed_sha = sha256_file(cpath)

        if args.expect_committed:
            if committed_obj is None:
                raise ValueError("--expect-committed requested but no committed REVIEW output.json exists")
            committed_checked = True
            committed_equal = committed_obj == last_obj
            if (not committed_equal) or last_status != "pass":
                commit_ok = False
                failures.append("G10_COMMITTED_CHECK_FAILED")
                reasons.append("committed REVIEW output does not match last pass critique")
        elif args.expect_uncommitted:
            if committed_obj is None:
                committed_checked = False
                committed_equal = None
            else:
                committed_checked = True
                committed_equal = committed_obj == last_obj
                if committed_equal:
                    commit_ok = False
                    failures.append("G10_UNCOMMITTED_CHECK_FAILED")
                    reasons.append("committed REVIEW output unexpectedly equals latest uncommitted critique")

    dedup_failures = list(dict.fromkeys(failures))
    upgrade_card = ""
    card_path_written = None
    card_sha = None
    if escalate or (not schema_or_inv_ok):
        first_fail = dedup_failures[0] if (not escalate and dedup_failures) else None
        upgrade_card = build_upgrade_card(
            parent_run_id, rounds, max_rounds, max_fp_count, repeat_limit, top_fp, budget_max_repair, fail_code=first_fail
        )
        if args.out_escalation_card:
            cp = Path(args.out_escalation_card)
            cp.parent.mkdir(parents=True, exist_ok=True)
            cp.write_text(upgrade_card, encoding="utf-8")
            card_path_written = str(cp)
            card_sha = sha256_file(cp)

    rc = 0 if (ready_to_submit and commit_ok) else 1
    out = {
        "subcommand": "g10",
        "schemaOrInvariantOk": schema_or_inv_ok,
        "escalate": escalate,
        "lastStatus": last_status,
        "needsRework": needs_rework,
        "rounds": rounds,
        "maxRounds": max_rounds,
        "repeatLimit": repeat_limit,
        "budgetMaxRepair": budget_max_repair,
        "maxSameFingerprintCount": max_fp_count,
        "tripRounds": trip_rounds,
        "tripRepeat": trip_repeat,
        "countByFingerprint": count_by_fp,
        "committedChecked": committed_checked,
        "committedEqual": committed_equal,
        "failures": dedup_failures,
        "upgradeCardDraft": upgrade_card,
        "suggestedExitState": {
            "status": "blocked",
            "exitState": "escalated",
            "escalation": {
                "cardPath": card_path_written,
                "cardSha256": card_sha,
                "maxRounds": max_rounds,
                "repeatLimit": repeat_limit,
                "budgetMaxRepairDisplayOnly": budget_max_repair,
                "topFingerprint": top_fp,
            },
        }
        if (escalate or not schema_or_inv_ok)
        else None,
        "details": {
            "committedOutputSha256": committed_sha,
            "lastCritiqueSha256": last_sha,
            "reasons": reasons,
        },
    }
    return write_report_and_emit(out, args.report, rc)


def main() -> int:
    parser = argparse.ArgumentParser(description="External read-only gate auditor (g3, review, g10).")
    sub = parser.add_subparsers(dest="subcommand")

    p_g3 = sub.add_parser("g3")
    p_g3.add_argument("--work-output", required=True)
    p_g3.add_argument("--script", required=True)
    p_g3.add_argument("--workdir", required=True)
    p_g3.add_argument("--report", default=None)

    p_rev = sub.add_parser("review")
    p_rev.add_argument("--critique", default=None)
    p_rev.add_argument("--blind-pack-dir", default=None)
    p_rev.add_argument("--blind-manifest", default=None)
    p_rev.add_argument("--must-verify-file", default=None)
    p_rev.add_argument("--reconciliation-file", default=None)
    p_rev.add_argument("--fanout-output", action="append", default=[])
    p_rev.add_argument("--runs-root", default=None)
    p_rev.add_argument("--expected-parent-run-id", default=None)
    p_rev.add_argument("--expected-impl-root", default=None)
    p_rev.add_argument("--snapshot-before", default=None)
    p_rev.add_argument("--snapshot-after", default=None)
    p_rev.add_argument("--report", default=None)

    p_g10 = sub.add_parser("g10")
    p_g10.add_argument("--team-root", required=True)
    p_g10.add_argument("--rounds-dir", required=True)
    p_g10.add_argument("--parent-run-dir", default=None)
    p_g10.add_argument("--expect-uncommitted", action="store_true")
    p_g10.add_argument("--expect-committed", action="store_true")
    p_g10.add_argument("--out-escalation-card", default=None)
    p_g10.add_argument("--report", default=None)
    p_g10.add_argument("--evidence-base-dir", default=None)

    args = parser.parse_args()
    if not args.subcommand:
        sys.stderr.write("INVALID_ARGS: subcommand required (g3, review, g10)\n")
        return 2
    try:
        if args.subcommand == "g3":
            return cmd_g3(args)
        if args.subcommand == "review":
            return cmd_review(args)
        if args.subcommand == "g10":
            return cmd_g10(args)
        sys.stderr.write(f"UNKNOWN_SUBCOMMAND: {args.subcommand}\n")
        return 2
    except (OSError, ValueError, KeyError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"INPUT_ERROR: {exc}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
