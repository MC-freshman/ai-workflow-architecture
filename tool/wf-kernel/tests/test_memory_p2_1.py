# -*- coding: utf-8 -*-
"""P2-1 (#151) isolated unit tests: T1 FTS5 A_rec, T2 invalid_meta softening, T3 terminal sidecar, T4 candidate/v2 & asset proposal."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
KERNEL_PATH = PKG_ROOT / "kernel.py"


def _load_kernel():
    spec = importlib.util.spec_from_file_location("wf_kernel_p2_1", str(KERNEL_PATH))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    mod._prepare_state()
    return mod


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _init_mem(root: Path, extra_page_meta=None):
    root.mkdir(parents=True, exist_ok=True)
    (root / "wiki").mkdir(exist_ok=True)
    (root / "notes" / "arch").mkdir(parents=True, exist_ok=True)
    p1 = "# 原地重封与盲审\n\n架构要求内嵌资源原地重封，G2 独立盲审与租约隔离。run-lock.json 记录 sha256。\n".encode("utf-8")
    p2 = "# 边界样本\n\n回到原地。地重于泰山，| 跨端 | 端接力 |，与锁/并发事件，run锁混合。\n".encode("utf-8")
    p3 = "---\nkind: fact\nstatus: confirmed\nupdated_at: 2026-12-02\n---\n# Arch\n".encode("utf-8")
    (root / "notes" / "arch" / "p1.md").write_bytes(p1)
    (root / "notes" / "arch" / "p2.md").write_bytes(p2)
    (root / "wiki" / "architecture.md").write_bytes(p3)
    pg1 = {"path": "notes/arch/p1.md", "sha256": _sha(p1), "updatedAt": "2026-12-02T00:00:00Z", "links": []}
    if extra_page_meta:
        pg1.update(extra_page_meta)
    idx = {
        "schema": "ai-shared-memory/v1",
        "updatedAt": "2026-12-02T00:00:00Z",
        "root": str(root),
        "rules": {"writeKinds": ["rule", "plan", "trap", "fact"], "evidenceRefRequired": True, "forbidden": ["secret", "token"]},
        "pages": [
            pg1,
            {"path": "notes/arch/p2.md", "sha256": _sha(p2), "updatedAt": "2026-12-02T00:00:00Z", "links": []},
            {"path": "wiki/architecture.md", "sha256": _sha(p3), "updatedAt": "2026-12-02T00:00:00Z", "links": []},
        ],
    }
    raw = (json.dumps(idx, ensure_ascii=False, indent=1) + "\n").encode("utf-8")
    (root / "index.json").write_bytes(raw)
    return _sha(raw)


class MemoryP21Tests(unittest.TestCase):
    def setUp(self):
        self.k = _load_kernel()
        self.td = tempfile.TemporaryDirectory(prefix="mem-p21-")
        self.addCleanup(self.td.cleanup)
        self.base = Path(self.td.name)
        self.mroot = self.base / "memory"
        self.db_path = self.base / "cache" / "memory-fts.db"
        self.now = datetime(2026, 12, 28, 10, 0, 0, tzinfo=timezone.utc)

    def test_T1_fts5_a_rec_rebuild_query_readonly_and_budget(self):
        idx_sha = _init_mem(self.mroot, {"tags": ["kernel", "isolation"], "teamId": "team-sw-dev", "nodeId": "ROUTE_RESEARCH_SPEC"})
        # Read-only miss does NOT create cache
        blk, meta = self.k.recall_memory_block(
            "[client:codex] 原地重封",
            memory_root=self.mroot, db_path=self.db_path, allow_rebuild=False,
        )
        self.assertEqual(blk, "")
        self.assertEqual(meta["status"], "CACHE_MISSING_OR_STALE")
        self.assertFalse(self.db_path.exists())

        # Rebuild works and uses DELETE journal mode (no -wal/-shm)
        ok, st, got_sha = self.k.rebuild_memory_fts(self.mroot, self.db_path)
        self.assertTrue(ok, st)
        self.assertEqual(got_sha, idx_sha)
        self.assertTrue(self.db_path.is_file())
        self.assertFalse(Path(str(self.db_path) + "-wal").exists())
        self.assertFalse(Path(str(self.db_path) + "-shm").exists())

        # Deterministic rebuild byte equality
        db2 = self.base / "cache" / "memory-fts-2.db"
        ok2, _, _ = self.k.rebuild_memory_fts(self.mroot, db2)
        self.assertTrue(ok2)
        self.assertEqual(self.db_path.read_bytes(), db2.read_bytes())

        # Gap sentinel prevents cross-punctuation false positive on 原地重
        hits = self.k.query_memory_fts(self.db_path, "原地重", k=5)
        self.assertEqual([h["path"] for h in hits], ["notes/arch/p1.md"])

        # Unigram CJK column hits single char 锁
        hits_uni = self.k.query_memory_fts(self.db_path, "锁", k=5)
        self.assertEqual([h["path"] for h in hits_uni], ["notes/arch/p2.md"])

        # Recall strips [client:...] and renders exact envelope; mode=ro leaves no wal/shm
        blk, meta = self.k.recall_memory_block(
            "[client:codex] 原地重封 盲审",
            memory_root=self.mroot, db_path=self.db_path, allow_rebuild=False,
            base_prompt="hello", context_budget={"runCap": 2000, "maxFixedTokens": 100, "stageReadings": [{"cap": 1500}]},
        )
        self.assertEqual(meta["status"], "OK")
        self.assertTrue(blk.startswith("<!-- memory-recall/v1 hits="))
        self.assertIn("indexSha256=" + idx_sha[:16], blk)
        self.assertTrue(blk.endswith("<!-- /memory-recall/v1 -->"))
        self.assertFalse(Path(str(self.db_path) + "-wal").exists())
        self.assertFalse(Path(str(self.db_path) + "-shm").exists())

        # Tight budget truncates to zero bytes without raising
        blk_zero, meta_zero = self.k.recall_memory_block(
            "原地重封",
            memory_root=self.mroot, db_path=self.db_path, allow_rebuild=False,
            base_prompt="x" * 300, context_budget={"runCap": 50, "maxFixedTokens": 0, "stageReadings": [{"cap": 50}]},
        )
        self.assertEqual(blk_zero, "")
        self.assertEqual(meta_zero["hits"], 0)

        # Quote injection in MATCH does not crash
        hits_inj = self.k.query_memory_fts(self.db_path, 'no_such_col: "unclosed', k=5)
        self.assertIsInstance(hits_inj, list)

    def test_T2_invalid_meta_softening(self):
        _init_mem(self.mroot, {"tags": ["BAD_TAG!"], "teamId": "not-a-team", "nodeId": "badNode"})
        res = self.k._check_memory_index(self.mroot)
        self.assertFalse(res["ok"])
        self.assertEqual(res["status"], "INDEX_MISMATCH")
        self.assertEqual([m["error"] for m in res["mismatch"]], ["invalid_meta"])
        self.assertFalse(self.k._is_non_meta_mismatch(res))

        # FTS rebuild still succeeds despite invalid_meta
        ok, st, _ = self.k.rebuild_memory_fts(self.mroot, self.db_path)
        self.assertTrue(ok, st)

        # Capture still succeeds despite invalid_meta
        cnt = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-soft", "status": "failed", "errorCode": "TIMEOUT", "workflowId": "wf-s"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(cnt["created"], 1)

        # Valid optional metadata passes cleanly
        _init_mem(self.mroot, {"tags": ["ok-tag"], "teamId": "team-sw-dev", "nodeId": "INTAKE"})
        self.assertTrue(self.k._check_memory_index(self.mroot)["ok"])

    def test_T3_stopped_noise_filter_and_sidecar_hook(self):
        _init_mem(self.mroot)
        # Stopped without error -> ignored (noise)
        c0 = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-user-stop", "status": "stopped"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(c0["created"], 0)
        # Stopped with non-empty error dict -> captured as signalKind='stopped'
        c1 = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-err-stop", "status": "stopped",
             "error": {"code": "UNKNOWN_OUTCOME", "message": "boom"}, "workflowId": "wf-u"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(c1["created"], 1)
        cpath = next((self.mroot / "dreaming" / "candidates").glob("*.json"))
        doc = json.loads(cpath.read_text(encoding="utf-8"))
        self.assertEqual(doc["signalKind"], "stopped")
        self.assertEqual(doc["signature"]["signalKind"], "stopped")
        self.assertEqual(doc["signature"]["errorCode"], "UNKNOWN_OUTCOME")
        self.assertIsNone(doc["evidenceFile"])

        # Sidecar hook in _run_operation: excludes status, fires on rev advance even when ok=False
        runs_root = self.base / "runs"
        rdir = runs_root / "r-hook-1"
        rdir.mkdir(parents=True)
        (rdir / "run-lock.json").write_text(json.dumps({"selection": {"workflow": "workflow:wf-h"}}), encoding="utf-8")
        before = {"status": "running", "stateRevision": 2}
        after = {"status": "failed", "stateRevision": 3, "error": {"code": "GATE_FAILED", "message": "x"}}
        args = SimpleNamespace(end="doubao", run_id="r-hook-1", project=None, client=None)
        res = {"ok": False}
        with mock.patch.object(self.k, "memory_capture_after_run", return_value={"created": 1, "merged": 0, "skippedQueueFull": 0, "skippedRejectedByPolicy": 0}) as mcap:
            self.k._maybe_capture_terminal_sidecar(res, args, runs_root, before, after)
            self.assertEqual(mcap.call_count, 1)
            passed = mcap.call_args.args[0]
            self.assertEqual(passed["workflowId"], "wf-h")
            self.assertEqual(passed["stageId"], "__none__")
            self.assertEqual(passed["evidenceFile"], None)
            self.assertEqual(res["memoryCapture"], {"created": 1, "merged": 0, "skippedQueueFull": 0, "skippedRejectedByPolicy": 0})
        # Same rev does NOT trigger
        res2 = {"ok": True}
        with mock.patch.object(self.k, "memory_capture_after_run") as mcap2:
            self.k._maybe_capture_terminal_sidecar(res2, args, runs_root, {"status": "running", "stateRevision": 3}, after)
            self.assertEqual(mcap2.call_count, 0)
            self.assertNotIn("memoryCapture", res2)

    def test_T4_candidate_v2_category_merge_approve_guard_and_asset_proposal(self):
        _init_mem(self.mroot)
        # Same signature, different proposalCategory -> do NOT merge
        c_trap = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-c1", "status": "failed", "errorCode": "TIMEOUT", "workflowId": "wf-c", "proposalCategory": "trap"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        c_sub = self.k.memory_capture_after_run(
            {"sourceEnd": "doubao", "runId": "r-c2", "status": "failed", "errorCode": "TIMEOUT", "workflowId": "wf-c", "proposalCategory": "subgraph"},
            memory_root=self.mroot, repo_root=REPO_ROOT, now_dt=self.now,
        )
        self.assertEqual(c_trap["created"], 1)
        self.assertEqual(c_sub["created"], 1)
        self.assertEqual(c_sub["merged"], 0)
        docs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((self.mroot / "dreaming" / "candidates").glob("*.json"))]
        sub_doc = next(d for d in docs if d["proposalCategory"] == "subgraph")

        # Reject v1 19-key candidate
        v1 = dict(sub_doc, schema="ai-memory-candidate/v1")
        v1.pop("proposalCategory")
        self.assertIsNotNone(self.k._mem_validate_candidate(v1, repo_root=REPO_ROOT))

        # memory-approve blocks proposalCategory='subgraph' with INVALID_REQUEST
        body = self.base / "body.md"
        body.write_text("content\n", encoding="utf-8")
        args = SimpleNamespace(
            candidate_id=sub_doc["candidateId"], kind="trap", topic="arch", slug="sub-test",
            title="Sub Test", body_file=str(body), memory_root=str(self.mroot),
        )
        fake_stdin = mock.MagicMock()
        fake_stdin.isatty.return_value = True
        with mock.patch.object(sys, "stdin", fake_stdin):
            with self.assertRaises(self.k.ps.Reject) as ctx:
                self.k._mem_run_manual_action("approve", args, now_dt=self.now, repo_root=REPO_ROOT)
            self.assertEqual(ctx.exception.code, "INVALID_REQUEST")

        # ai-asset-proposal/v1 closed 7-key contract
        good_prop = {
            "proposalId": "ap-" + "0123456789abcdef",
            "targetKind": "skill",
            "summary": "Reusable review checklist proposal",
            "evidenceRefs": ["evidence/REVIEW/1/output.json"],
            "status": "proposed",
            "createdAt": "2026-12-28T10:00:00Z",
            "readOnly": True,
        }
        self.assertIsNone(self.k._mem_validate_asset_proposal(good_prop))
        self.assertIsNotNone(self.k._mem_validate_asset_proposal(dict(good_prop, readOnly=False)))
        self.assertIsNotNone(self.k._mem_validate_asset_proposal(dict(good_prop, evidenceRefs=["../escape"])))
        self.assertIsNotNone(self.k._mem_validate_asset_proposal(dict(good_prop, extra=1)))
        # Terminal-only path guard
        with self.assertRaises(self.k.ps.Reject):
            self.k._mem_asset_proposal_target(self.base / "runs", "r-1", good_prop["proposalId"], "running")
        tgt = self.k._mem_asset_proposal_target(self.base / "runs", "r-1", good_prop["proposalId"], "succeeded")
        self.assertTrue(str(tgt).endswith(os.path.join("r-1", "proposals", good_prop["proposalId"] + ".json")))


if __name__ == "__main__":
    unittest.main()
