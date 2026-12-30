# -*- coding: utf-8 -*-
"""Tests for wf-kernel kernel src/kernel_src/ and built kernel.py artifact."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = PKG_ROOT.parents[1]
SRC_DIR = PKG_ROOT / "src"
KERNEL = PKG_ROOT / "kernel.py"


def _run_kernel(argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(
        [sys.executable, "-B", str(KERNEL)] + argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    out = p.stdout.strip()
    if not out:
        doc = {}
    else:
        try:
            doc = json.loads(out)
        except json.JSONDecodeError:
            doc = json.loads(out.splitlines()[-1])
    return p.returncode, doc, p.stderr


class KernelSrcAndArtifactTests(unittest.TestCase):
    def test_src_bootstrap_order_and_py39_compat(self):
        sys.path.insert(0, str(SRC_DIR))
        try:
            from kernel_src import bootstrap, platform_paths, runner_client, lifecycle, drivers, readonly, env_ops, cli  # noqa: F401
            self.assertTrue(sys.dont_write_bytecode)
            self.assertEqual(bootstrap.BASE, REPO_ROOT.resolve())
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / "lf.txt"
                f.write_text("a\nb\n", encoding="utf-8", newline="\n")
                self.assertEqual(f.read_bytes(), b"a\nb\n")
            order_cfg = json.loads((SRC_DIR / "kernel_src" / "build_order.json").read_text(encoding="utf-8"))
            self.assertEqual(order_cfg["modules"][0], "bootstrap.py")
            self.assertEqual(order_cfg["headerModule"], "bootstrap.py")
            self.assertEqual(order_cfg["docstringModule"], "bootstrap.py")
            self.assertEqual(order_cfg["mainModule"], "cli.py")
        finally:
            sys.path.remove(str(SRC_DIR))

    def test_artifact_select_guard_memcheck_menu_and_run_paths(self):
        # select (no --client on select)
        rc, doc, _ = _run_kernel(["select", "--ident", "game-scope-check", "--mode", "workflow", "--end", "doubao"])
        self.assertEqual(rc, 0, doc)
        self.assertTrue(doc.get("accepted") is True and doc.get("workflow") == "game-scope-check", doc)

        # guard rejects cross-platform path using an isolated policy file
        with tempfile.TemporaryDirectory() as td:
            pol = Path(td) / "policy.json"
            pol.write_text(json.dumps({"writable": ["doubao/runtime"]}), encoding="utf-8")
            rc, doc, _ = _run_kernel(["guard", "--policy", str(pol), "--path", "codex/runtime/runs/x"])
            self.assertNotEqual(rc, 0)
            self.assertEqual(doc.get("verdict"), "DENIED", doc)

        # memory-check on isolated empty memory root (never reads production runtime)
        with tempfile.TemporaryDirectory() as td:
            mroot = Path(td) / "memory"
            (mroot / "wiki").mkdir(parents=True)
            (mroot / "notes").mkdir(parents=True)
            idx = {"schema": "ai-memory-index/v1", "pages": [], "updatedAt": "2026-12-24T00:00:00Z"}
            (mroot / "index.json").write_text(json.dumps(idx), encoding="utf-8")
            rc, doc, _ = _run_kernel(["memory-check", "--memory-root", str(mroot)])
            self.assertIn(rc, (0, 2))
            self.assertIn("status", doc)

        # menu + handoff-summary on isolated empty state-root (never reads production runtime)
        with tempfile.TemporaryDirectory() as td:
            rc, doc, _ = _run_kernel(["menu", "--state-root", td])
            self.assertEqual(rc, 0, doc)
            rc2, doc2, _ = _run_kernel(["handoff-summary", "--project", "missing", "--state-root", td])
            self.assertEqual(rc2, 2, doc2)
            self.assertEqual(doc2.get("code"), "UNKNOWN_PROJECT")

        # _run_paths bypass matrix (PE.2b / #114-3 §3.3)
        spec = importlib.util.spec_from_file_location("wf_kernel_artifact_mod", KERNEL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod._prepare_state()
        orig_root = mod.ps.ROOT
        try:
            def _assert_invalid(st_path, runs_val):
                mod.ps.set_root(st_path)
                class _A:
                    end = "doubao"
                    state_root = str(st_path)
                    runs_root = runs_val
                    project = "p-test"
                with self.assertRaises(mod.ps.Reject) as ctx:
                    mod._run_paths(_A())
                self.assertEqual(ctx.exception.code, "DISPATCH_ROOT_INVALID")

            shared = REPO_ROOT / "share/projects"
            prod_runs = REPO_ROOT / "doubao/runtime/runs"
            base_tmp = REPO_ROOT / "doubao/runtime/tmp/pe2b-test"
            # 1) non-shared state without runs-root
            _assert_invalid(base_tmp / "unpaired-state", None)
            # 2) runs-root alone with shared state-root
            _assert_invalid(shared, str(base_tmp / "runs"))
            # 3) state nested inside runs
            _assert_invalid(base_tmp / "pair/state", str(base_tmp / "pair"))
            # 4) runs nested inside state
            _assert_invalid(base_tmp / "pair", str(base_tmp / "pair/runs"))
            # 5) state == runs
            _assert_invalid(base_tmp / "same", str(base_tmp / "same"))
            # 6) system temp directory
            sys_tmp = Path(tempfile.gettempdir())
            _assert_invalid(sys_tmp / "st-pe2b", str(sys_tmp / "rn-pe2b"))
            # 7) overlap with production runsRoot (equal, child, parent)
            _assert_invalid(base_tmp / "st", str(prod_runs))
            _assert_invalid(base_tmp / "st", str(prod_runs / "sub"))
            _assert_invalid(base_tmp / "st", str(REPO_ROOT / "doubao/runtime"))
            # 8) cross-platform runtime directory
            _assert_invalid(REPO_ROOT / "codex/runtime/tmp/pe2b/st", str(REPO_ROOT / "codex/runtime/tmp/pe2b/rn"))
            # 9) valid paired sibling directories succeed
            mod.ps.set_root(base_tmp / "state")
            class _OkArgs:
                end = "doubao"
                state_root = str(base_tmp / "state")
                runs_root = str(base_tmp / "runs")
                project = "p-test"
            got_runs = mod._run_paths(_OkArgs())
            self.assertEqual(got_runs, (base_tmp / "runs").resolve())
        finally:
            mod.ps.set_root(orig_root)


if __name__ == "__main__":
    unittest.main()
