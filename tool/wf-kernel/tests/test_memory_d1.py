# -*- coding: utf-8 -*-
"""D1 tests for #113 memory flywheel capture/dedup/lock/lazy-expiry: T01-T15 + T38."""
from __future__ import annotations

import ast
from datetime import datetime, timedelta, timezone
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
KERNEL_PATH = PKG_ROOT / "kernel.py"
SHARE_MEM = REPO_ROOT / "share" / "memory"


def _load_kernel():
    spec = importlib.util.spec_from_file_location("wf_kernel_d1", KERNEL_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod._prepare_state()
    return mod


def _init_iso_memory(root: Path, wipe_forbidden: bool = False):
    root.mkdir(parents=True, exist_ok=True)
    (root / "wiki").mkdir(exist_ok=True)
    (root / "notes" / "architecture").mkdir(parents=True, exist_ok=True)
    wiki_b = b"---\nkind: fact\nstatus: confirmed\nupdated_at: 2026-12-02\n---\n# Arch\n"
    (root / "wiki" / "architecture.md").write_bytes(wiki_b)
    idx = {
        "schema": "ai-shared-memory/v1",
        "updatedAt": "2026-12-02T18:23:22+0800",
        "root": str(root),
        "rules": {
            "writeKinds": ["rule", "plan", "trap", "fact"],
            "evidenceRefRequired": True,
            "forbidden": [] if wipe_forbidden else ["password", "secret", "token"],
        },
        "pages": [{
            "path": "wiki/architecture.md",
            "sha256": hashlib.sha256(wiki_b).hexdigest(),
            "updatedAt": "2026-12-02T18:23:22+0800",
            "links": [],
        }],
    }
    (root / "index.json").write_bytes((json.dumps(idx, ensure_ascii=False, indent=1) + "\n").encode("utf-8"))


class MemoryD1Tests(unittest.TestCase):
    def setUp(self):
        self.k = _load_kernel()
        self.td = tempfile.TemporaryDirectory(prefix="mem-d1-")
        self.addCleanup(self.td.cleanup)
        self.mroot = Path(self.td.name) / "memory"
        _init_iso_memory(self.mroot)
        self.now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)

    def _cands(self):
        cdir = self.mroot / "dreaming" / "candidates"
        if not cdir.is_dir():
            return []
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(cdir.glob("*.json"))]

    def test_T01_capture_run_failed_creates_valid_proposed(self):
        cnt = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-fail-1", "status": "failed",
             "errorCode": "GATE_FAILED", "workflowId": "game-scope-check", "stageId": "EXECUTE"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(cnt, {"created": 1, "merged": 0, "skippedQueueFull": 0, "skippedRejectedByPolicy": 0})
        cs = self._cands()
        self.assertEqual(len(cs), 1)
        c = cs[0]
        self.assertEqual(len(c), 20)
        self.assertEqual(c["proposalCategory"], "trap")
        self.assertEqual(c["status"], "proposed")
        self.assertEqual(c["signalKind"], "run_failed")
        self.assertEqual(len(c["candidateId"]), 26)
        self.assertIsNone(self.k._mem_validate_candidate(c, repo_root=REPO_ROOT))
        # Binary LF check (no BOM, no CR, single trailing LF)
        raw = next((self.mroot / "dreaming" / "candidates").glob("*.json")).read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", raw)
        self.assertTrue(raw.endswith(b"\n") and not raw.endswith(b"\n\n"))

    def test_T02_capture_ignores_succeeded_and_stage_failed_event(self):
        for bad_status in ("succeeded", "stopped", "running", "waiting-for-input"):
            cnt = self.k.memory_capture_after_run(
                {"sourceEnd": "doubao", "runId": "r-ok", "status": bad_status},
                memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
            )
            self.assertEqual(cnt["created"], 0)
        # Repair-exhausted run failed -> hadRepair=True, maxAttempt>=2
        cnt = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-rep", "status": "failed",
             "errorCode": "GATE_FAILED", "workflowId": "wf-a", "stageId": "S1",
             "hadRepair": True, "maxAttempt": 3},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(cnt["created"], 1)
        c = self._cands()[0]
        self.assertTrue(c["hadRepair"])
        self.assertEqual(c["maxAttempt"], 3)

    def test_T03_capture_never_reads_platform_runtime(self):
        # Verify kernel readonly query functions do NOT call memory_capture_after_run
        src = KERNEL_PATH.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in ("cmd_status", "cmd_inflight_query", "cmd_verify", "cmd_memcheck"):
                self.assertNotIn("memory_capture_after_run", ast.unparse(node), node.name)
        # Passing a runtime path in evidenceFile is rejected without touching disk
        cnt = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-rt", "status": "failed",
             "evidenceFile": {"path": "doubao/runtime/runs/x/state.json", "sha256": "a" * 64}},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(cnt["skippedRejectedByPolicy"], 1)
        self.assertEqual(self._cands(), [])

    def test_T04_T05_T06_dedup_merge_archive_and_unique_candidate_id(self):
        self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-1", "status": "failed",
             "errorCode": "TIMEOUT", "workflowId": "wf1", "stageId": "S1"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        first = self._cands()[0]
        later = self.now + timedelta(hours=2)
        cnt2 = self.k.memory_capture_after_run(
            {"sourceEnd": "codex", "runId": "r-2", "status": "failed",
             "errorCode": "TIMEOUT", "workflowId": "wf1", "stageId": "S1"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=later,
        )
        self.assertEqual(cnt2["merged"], 1)
        merged = self._cands()[0]
        # Only occurrences and lastSeen changed; all other 17 keys + summarySha256 identical!
        self.assertEqual(merged["occurrences"], 2)
        self.assertEqual(merged["lastSeen"], self.k._mem_utc_now(later))
        for key in self.k.CANDIDATE_KEYS:
            if key not in ("occurrences", "lastSeen"):
                self.assertEqual(merged[key], first[key], key)
        # Archive (reject) first candidate -> new same-signature gets brand-new 26-char id
        cpath = self.mroot / "dreaming" / "candidates" / (first["candidateId"] + ".json")
        archived = dict(merged, status="rejected", approver="tty-human", decidedAt=self.k._mem_utc_now(later), reason="dup-test")
        cpath.write_bytes(self.k._mem_serialize_json_lf(self.k._mem_ordered_candidate(archived)))
        old_bytes = cpath.read_bytes()
        cnt3 = self.k.memory_capture_after_run(
            {"sourceEnd": "qoder", "runId": "r-3", "status": "failed",
             "errorCode": "TIMEOUT", "workflowId": "wf1", "stageId": "S1"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=later + timedelta(minutes=5),
        )
        self.assertEqual(cnt3["created"], 1)
        self.assertEqual(cpath.read_bytes(), old_bytes)
        self.assertEqual(len(self._cands()), 2)
        ids = [x["candidateId"] for x in self._cands()]
        self.assertEqual(len(set(ids)), 2)
        for cid in ids:
            self.assertEqual(len(cid), 26)
            self.assertIsNotNone(self.k.R1_CANDIDATE_ID.fullmatch(cid))

    def test_T07_T08_queue_cap_50_merge_allowed_and_run_cap_3(self):
        # Fill queue to 50 proposed with distinct signatures across 17 runs (max 3 per run)
        for i in range(50):
            cnt = self.k.memory_capture_after_run(
                {"sourceEnd": "doubao", "runId": f"run-{i // 3}", "status": "failed",
                 "errorCode": "EXECUTION_FAILED", "workflowId": f"wf-{i}", "stageId": "S1"},
                memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
            )
            self.assertEqual(cnt["created"], 1)
        # 51st new signature rejected as skippedQueueFull
        full = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "run-extra", "status": "failed",
             "errorCode": "EXECUTION_FAILED", "workflowId": "wf-51", "stageId": "S1"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(full["skippedQueueFull"], 1)
        # Existing signature STILL merges when queue is full!
        m = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "run-extra", "status": "failed",
             "errorCode": "EXECUTION_FAILED", "workflowId": "wf-0", "stageId": "S1"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(m["merged"], 1)
        # Single-run cap 3: 4th distinct item from same run rejected
        mroot2 = Path(self.td.name) / "mem2"
        _init_iso_memory(mroot2)
        items = [{"errorCode": "EXECUTION_FAILED", "workflowId": f"w-{j}", "stageId": "S1"} for j in range(4)]
        c4 = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-cap", "status": "failed", "items": items},
            memory_root=mroot2, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(c4["created"], 3)
        self.assertEqual(c4["skippedRejectedByPolicy"], 1)

    def test_T09_lazy_expire_proposed_and_stale_after_14d(self):
        old_dt = self.now - timedelta(days=15)
        self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-old-p", "status": "failed", "workflowId": "old-p"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=old_dt,
        )
        self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-old-s", "status": "failed", "workflowId": "old-s"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=old_dt,
        )
        cs = self._cands()
        # Flip second to stale
        c2 = dict(cs[1], status="stale", approver=None, decidedAt=self.k._mem_utc_now(old_dt), reason="evidence-missing-or-hash-mismatch")
        (self.mroot / "dreaming" / "candidates" / (c2["candidateId"] + ".json")).write_bytes(
            self.k._mem_serialize_json_lf(self.k._mem_ordered_candidate(c2))
        )
        # Next capture triggers Phase A lazy expiry
        self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-new", "status": "failed", "workflowId": "new-w"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        statuses = {c["signature"]["workflowId"]: c["status"] for c in self._cands()}
        self.assertEqual(statuses["old-p"], "expired")
        self.assertEqual(statuses["old-s"], "expired")
        self.assertEqual(statuses["new-w"], "proposed")
        decs = self.k._mem_read_decisions(self.mroot)
        self.assertEqual(len(decs), 2)
        self.assertTrue(all(d["action"] == "expire" and d["reason"] == "ttl-expired" and d["approver"] is None for d in decs))

    def test_T10_T11_T12_T13_forbidden_union_path_ban_and_invariants(self):
        # T10: wipe index.json.rules.forbidden -> BUILTIN_FORBIDDEN still blocks!
        _init_iso_memory(self.mroot, wipe_forbidden=True)
        cnt = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-sec", "status": "failed", "workflowId": "my-secret-wf"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(cnt["skippedRejectedByPolicy"], 1)
        # T11: path bans
        for bad_path in ("/etc/passwd", "C:/foo/bar", "a/../b", "doubao/runtime/x", "~/x"):
            self.assertIsNotNone(self.k._mem_validate_evidence_file({"path": bad_path, "sha256": "a" * 64}, REPO_ROOT), bad_path)
        # T12 & T13: extra field & signature/hadRepair mismatch fail-closed
        self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-inv", "status": "failed", "workflowId": "wf-i"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        c = self._cands()[0]
        self.assertIsNotNone(self.k._mem_validate_candidate(dict(c, extraField=1)))
        bad_sig = dict(c["signature"], hadRepair=True)
        self.assertIsNotNone(self.k._mem_validate_candidate(dict(c, signature=bad_sig)))
        self.assertIsNotNone(self.k._mem_validate_candidate(dict(c, maxAttempt=2, hadRepair=False)))

    def test_T14_sidecar_dirty_index_and_lock_timeout_never_raise(self):
        (self.mroot / "wiki" / "architecture.md").write_text("tampered", encoding="utf-8")
        cnt = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-dirty", "status": "failed"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(cnt["skippedRejectedByPolicy"], 1)
        _init_iso_memory(self.mroot)
        with mock.patch.object(self.k.ps, "_acquire", return_value=False):
            cnt2 = self.k.memory_capture_after_run(
                {"sourceEnd": "doubao", "runId": "r-lock", "status": "failed"},
                memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
            )
            self.assertEqual(cnt2["skippedRejectedByPolicy"], 1)

    def test_T15_T38_existing_share_memory_untouched_and_backup_restore_verified(self):
        bak = Path(os.environ["TEMP"]) / "pd1-backup-share-memory-20261224"
        if not bak.is_dir():
            self.skipTest("backup directory not present")
        manifest_path = bak / "BACKUP-MANIFEST.json"
        comp_path = bak / "BACKUP-MANIFEST.json.sha256"
        expected_msha = comp_path.read_text(encoding="utf-8").split()[0]
        actual_msha = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
        self.assertEqual(actual_msha, expected_msha)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for rel, meta in manifest["files"].items():
            live = SHARE_MEM / rel
            self.assertTrue(live.is_file(), rel)
            self.assertEqual(hashlib.sha256(live.read_bytes()).hexdigest(), meta["sha256"], rel)


if __name__ == "__main__":
    unittest.main()
