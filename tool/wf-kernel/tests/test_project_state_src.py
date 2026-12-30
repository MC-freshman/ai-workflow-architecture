# -*- coding: utf-8 -*-
"""Tests for wf-kernel project_state src/psrc/ and built project_state.py artifact."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PKG_ROOT / "src"


def _load_artifact():
    spec = importlib.util.spec_from_file_location("wf_kernel_ps_artifact", PKG_ROOT / "project_state.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ProjectStateSrcAndArtifactTests(unittest.TestCase):
    def test_src_psrc_imports_and_shares_root(self):
        sys.path.insert(0, str(SRC_DIR))
        try:
            from psrc import core, io_lock, records, environment, cli  # noqa: F401
            orig = core.ROOT
            with tempfile.TemporaryDirectory() as td:
                try:
                    core.set_root(td)
                    self.assertEqual(core.ROOT, Path(td))
                    self.assertEqual(io_lock.state_path("demo"), Path(td) / "demo" / "state.json")
                    st = records.init("demo", "codex")
                    self.assertEqual(st["rev"], 0)
                    self.assertEqual(st["owners"], ["codex"])
                    with self.assertRaises(core.Reject) as ctx:
                        records.init("demo", "codex")
                    self.assertEqual(ctx.exception.code, "PROJECT_EXISTS")
                finally:
                    core.set_root(orig)
        finally:
            sys.path.remove(str(SRC_DIR))

    def test_artifact_lifecycle_archive_and_stale_lock_reclaim(self):
        ps = _load_artifact()
        orig = ps.ROOT
        with tempfile.TemporaryDirectory() as td:
            try:
                ps.set_root(td)
                ps.init("p1", "doubao")
                r = ps.commit("p1", 0, "doubao")
                self.assertEqual(r["rev"], 1)
                with self.assertRaises(ps.Reject) as ctx:
                    ps.commit("p1", 0, "doubao")
                self.assertEqual(ctx.exception.code, "STALE_REVISION")
                with self.assertRaises(ps.Reject) as ctx:
                    ps.commit("p1", 1, "not-a-platform")
                self.assertEqual(ctx.exception.code, "ROSTER_INVALID")

                # recordsArchive rollover (keep=2)
                ps.record("p1", "doubao", {"k": 1}, keep=2)
                ps.record("p1", "doubao", {"k": 2}, keep=2)
                ps.record("p1", "doubao", {"k": 3}, keep=2)
                st = ps.load("p1")
                self.assertEqual(len(st["records"]), 2)
                self.assertEqual(st["recordsArchiveCount"], 1)
                self.assertEqual(st["recordsArchive"][0]["payload"], {"k": 1})

                # environment snapshot ensure/upgrade/rollback
                env, created = ps.ensure_environment("p1", [{"id": "wf-runner", "version": "0.16.1"}], "1.8.0", "doubao")
                self.assertTrue(created)
                self.assertEqual(env["rev"], 1)
                env2 = ps.upgrade_environment("p1", [{"id": "wf-runner", "version": "0.16.2"}], "1.8.0", "doubao")
                self.assertEqual(env2["rev"], 2)
                env3 = ps.rollback_environment("p1", "doubao")
                self.assertEqual(env3["pins"][0]["version"], "0.16.1")

                # stale lock reclaim for non-existent dead PID
                lock = Path(td) / "p1" / "commit.lock"
                lock.write_text("999999999", encoding="ascii")
                old_t = time.time() - 300
                os.utime(str(lock), (old_t, old_t))
                self.assertTrue(ps._acquire(lock, tries=3, delay=0.01, stale_seconds=1))
                ps._release(lock)
                self.assertFalse(lock.exists())

                # save format: indent=1, sort_keys=True, no trailing newline
                raw = (Path(td) / "p1" / "state.json").read_bytes()
                self.assertFalse(raw.endswith(b"\n"))
                doc = json.loads(raw.decode("utf-8"))
                self.assertEqual(doc["projectId"], "p1")
            finally:
                ps.set_root(orig)


if __name__ == "__main__":
    unittest.main()
