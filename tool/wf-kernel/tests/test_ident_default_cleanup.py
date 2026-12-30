# -*- coding: utf-8 -*-
"""Q4 branch matrix tests for #141 S2 (P0-3): wf-kernel --ident default=None cleanup."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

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
    doc = json.loads(out.splitlines()[-1]) if out else {}
    return p.returncode, doc, p.stderr


class KernelIdentDefaultCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp_base = REPO_ROOT / "doubao" / "runtime" / "tmp" / "p0-3-kernel-ident"
        if self.tmp_base.exists():
            shutil.rmtree(self.tmp_base)
        self.state_root = self.tmp_base / "state"
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.profile_file = self.tmp_base / "profile.json"
        self.profile_file.write_text(
            json.dumps({"domain": {"id": "software"}, "experts": [], "teams": []}),
            encoding="utf-8",
        )

    def tearDown(self):
        if self.tmp_base.exists():
            shutil.rmtree(self.tmp_base)

    def _assert_invalid_request(self, rc, doc, command):
        self.assertEqual(rc, 3, (command, rc, doc))
        self.assertEqual(doc.get("command"), command, doc)
        self.assertIs(doc.get("ok"), False, doc)
        self.assertEqual((doc.get("error") or {}).get("code"), "INVALID_REQUEST", doc)

    def test_kernel_cli_missing_ident_matrix_and_no_side_effect(self):
        # 1) env without --follow-current and without --ident -> exit 3, no project dir created
        rc, doc, err = _run_kernel([
            "env", "--project", "p-env-no-ident", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_invalid_request(rc, doc, "env")
        self.assertFalse((self.state_root / "p-env-no-ident").exists(), err)
        self.assertEqual(list(self.state_root.iterdir()), [])

        # 2) env with --follow-current and without --ident -> allowed (exit 0)
        rc, doc, err = _run_kernel([
            "env", "--project", "p-follow", "--end", "doubao", "--follow-current",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))
        self.assertEqual((doc.get("environment") or {}).get("mode"), "follow-current", doc)

        # 3) upgrade-check on follow-current without --ident -> allowed (exit 0, prompt False)
        rc, doc, err = _run_kernel([
            "upgrade-check", "--project", "p-follow", "--end", "doubao", "--session", "s1",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))
        self.assertIs(doc.get("prompt"), False, doc)
        self.assertEqual(doc.get("reason"), "follow-current", doc)

        # 4) env-upgrade without --ident -> exit 3
        rc, doc, _ = _run_kernel([
            "env-upgrade", "--project", "p-follow", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_invalid_request(rc, doc, "env-upgrade")

        # 5) upgrade-apply without --ident -> exit 3
        rc, doc, _ = _run_kernel([
            "upgrade-apply", "--project", "p-follow", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_invalid_request(rc, doc, "upgrade-apply")

        # 6) profile on uninitialized project without --ident -> exit 3, no project created
        rc, doc, _ = _run_kernel([
            "profile", "--project", "p-prof-new", "--file", str(self.profile_file),
            "--end", "doubao", "--state-root", str(self.state_root),
        ])
        self._assert_invalid_request(rc, doc, "profile")
        self.assertFalse((self.state_root / "p-prof-new").exists())

        # 7) profile on initialized environment without --ident -> allowed (exit 0)
        rc, doc, err = _run_kernel([
            "profile", "--project", "p-follow", "--file", str(self.profile_file),
            "--end", "doubao", "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))
        self.assertEqual(doc.get("command"), "profile", doc)

        # 8) upgrade-check on missing project -> existing exit 2 preserved
        rc, doc, _ = _run_kernel([
            "upgrade-check", "--project", "p-missing", "--end", "doubao", "--session", "s1",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 2, doc)

        # 9) upgrade-check on pinned project without --ident -> exit 3
        rc, doc, err = _run_kernel([
            "env", "--project", "p-pinned", "--ident", "game-scope-check", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))
        rc, doc, _ = _run_kernel([
            "upgrade-check", "--project", "p-pinned", "--end", "doubao", "--session", "s1",
            "--state-root", str(self.state_root),
        ])
        self._assert_invalid_request(rc, doc, "upgrade-check")

    def test_kernel_unit_guards_skip_ps_init_and_keep_se_pipeline_defaults(self):
        sys.path.insert(0, str(PKG_ROOT))
        sys.path.insert(0, str(SRC_DIR))
        try:
            from kernel_src import env_ops, platform_paths
            import argparse

            platform_paths._prepare_state()
            fake_ps = mock.Mock()
            fake_ps.Reject = platform_paths.ps.Reject
            fake_ps.environment.side_effect = platform_paths.ps.Reject("UNKNOWN_PROJECT", "missing")
            fake_ps.read.return_value = {"environment": None}

            with mock.patch.object(platform_paths, "ps", fake_ps):
                ns_env = argparse.Namespace(project="x", ident=None, end="doubao", follow_current=False)
                self.assertEqual(env_ops.cmd_env(ns_env), 3)
                fake_ps.init.assert_not_called()

                ns_prof = argparse.Namespace(project="x", ident=None, end="doubao", file=str(self.profile_file))
                self.assertEqual(env_ops.cmd_profile(ns_prof), 3)
                fake_ps.init.assert_not_called()

                ns_uc = argparse.Namespace(project="x", ident=None, end="doubao", session="s1")
                self.assertEqual(env_ops.cmd_upgrade_check(ns_uc), 2)

            # Confirm select/pipeline kept default='se-pipeline'
            cli_src = (SRC_DIR / "kernel_src" / "cli.py").read_text(encoding="utf-8")
            self.assertEqual(cli_src.count("default='se-pipeline'"), 2)
            self.assertEqual(cli_src.count("default='expert-task'"), 0)
        finally:
            if str(SRC_DIR) in sys.path:
                sys.path.remove(str(SRC_DIR))
            if str(PKG_ROOT) in sys.path:
                sys.path.remove(str(PKG_ROOT))


if __name__ == "__main__":
    unittest.main()
