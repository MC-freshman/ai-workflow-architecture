# -*- coding: utf-8 -*-
"""Q4 branch matrix tests for #141 S2 (P0-3): environment-bridge --ident default=None cleanup."""
from __future__ import annotations

import argparse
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
BRIDGE = PKG_ROOT / "bridge.py"


def _run_bridge(argv):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.run(
        [sys.executable, "-B", str(BRIDGE)] + argv,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    out = p.stdout.strip()
    doc = json.loads(out.splitlines()[-1]) if out else {}
    return p.returncode, doc, p.stderr


class BridgeIdentDefaultCleanupTests(unittest.TestCase):
    def setUp(self):
        self.tmp_base = REPO_ROOT / "doubao" / "runtime" / "tmp" / "p0-3-bridge-ident"
        if self.tmp_base.exists():
            shutil.rmtree(self.tmp_base)
        self.state_root = self.tmp_base / "state"
        self.state_root.mkdir(parents=True, exist_ok=True)
        self.profile_file = self.tmp_base / "profile.json"
        self.profile_file.write_text(
            json.dumps({"domain": "software", "allowedExperts": [], "allowedTeams": []}),
            encoding="utf-8",
        )

    def tearDown(self):
        if self.tmp_base.exists():
            shutil.rmtree(self.tmp_base)

    def _assert_bridge_invalid(self, rc, doc):
        self.assertEqual(rc, 2, doc)
        self.assertIs(doc.get("ok"), False, doc)
        err = (doc.get("machine") or {}).get("error") or {}
        self.assertEqual(err.get("code"), "INVALID_REQUEST", doc)

    def test_bridge_argv_never_forwards_none(self):
        sys.path.insert(0, str(SRC_DIR))
        try:
            from bridge_src import paths_client, subproc, verbs

            cli_src = (SRC_DIR / "bridge_src" / "cli.py").read_text(encoding="utf-8")
            self.assertEqual(cli_src.count("default='expert-task'"), 0)

            seen = []

            def fake_kernel(argv):
                seen.append(list(argv))
                self.assertNotIn(None, argv)
                self.assertNotIn("None", argv)
                return ({"ok": True}, 0)

            with mock.patch.object(subproc, "_kernel", side_effect=fake_kernel), \
                 mock.patch.object(paths_client, "_emit_obj"):
                # rollback ignores missing --ident even when --profile is also passed
                ns_rb = argparse.Namespace(
                    action="rollback", project="p1", ident=None, end="doubao",
                    follow_current=False, profile=str(self.profile_file), state_root=None,
                )
                self.assertEqual(verbs.cmd_env(ns_rb), 0)
                self.assertEqual(seen[-1], ["env-rollback", "--project", "p1", "--end", "doubao"])

                # profile omits --ident when None and forwards conditionally
                ns_prof = argparse.Namespace(
                    action="view", project="p1", ident=None, end="doubao",
                    follow_current=False, profile=str(self.profile_file), state_root=None,
                )
                self.assertEqual(verbs.cmd_env(ns_prof), 0)
                self.assertNotIn("--ident", seen[-1])

                # upgrade-check --project omits --ident when None
                ns_uc = argparse.Namespace(
                    shell=None, project="p1", ident=None, end="doubao",
                    session="s1", state_root=None,
                )
                self.assertEqual(verbs.cmd_upgrade_check(ns_uc), 0)
                self.assertNotIn("--ident", seen[-1])

                # env view with --follow-current omits --ident
                ns_fc = argparse.Namespace(
                    action="view", project="p1", ident=None, end="doubao",
                    follow_current=True, profile=None, state_root=None,
                )
                self.assertEqual(verbs.cmd_env(ns_fc), 0)
                self.assertNotIn("--ident", seen[-1])
                self.assertIn("--follow-current", seen[-1])

                # env upgrade without --ident rejected locally
                ns_up = argparse.Namespace(
                    action="upgrade", project="p1", ident=None, end="doubao",
                    follow_current=False, profile=None, state_root=None,
                )
                with self.assertRaises(paths_client.CliError) as ctx:
                    verbs.cmd_env(ns_up)
                self.assertEqual(ctx.exception.code, "INVALID_REQUEST")

                # upgrade-apply --project without --ident rejected locally
                ns_ua = argparse.Namespace(
                    shell=None, rollback=False, source=None, renderer=None,
                    overwrite_tamper=False, retire_shadows=False,
                    project="p1", ident=None, end="doubao", state_root=None,
                )
                with self.assertRaises(paths_client.CliError) as ctx2:
                    verbs.cmd_upgrade_apply(ns_ua)
                self.assertEqual(ctx2.exception.code, "INVALID_REQUEST")
        finally:
            if str(SRC_DIR) in sys.path:
                sys.path.remove(str(SRC_DIR))

    def test_bridge_artifact_cli_matrix_exit_codes(self):
        # env view without --ident or --follow-current -> exit 2
        rc, doc, _ = _run_bridge([
            "env", "--project", "p-b1", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_bridge_invalid(rc, doc)

        # env upgrade without --ident -> exit 2
        rc, doc, _ = _run_bridge([
            "env", "--project", "p-b1", "--action", "upgrade", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_bridge_invalid(rc, doc)

        # upgrade-apply --project without --ident -> exit 2
        rc, doc, _ = _run_bridge([
            "upgrade-apply", "--project", "p-b1", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_bridge_invalid(rc, doc)

        # env --follow-current without --ident -> exit 0
        rc, doc, err = _run_bridge([
            "env", "--project", "p-bfollow", "--follow-current", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))

        # upgrade-check --project on follow-current without --ident -> exit 0
        rc, doc, err = _run_bridge([
            "upgrade-check", "--project", "p-bfollow", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))
        self.assertIs((doc.get("machine") or {}).get("prompt"), False, doc)

        # env --profile on uninitialized project without --ident -> kernel exit 3 mapped to bridge exit 2
        rc, doc, _ = _run_bridge([
            "env", "--project", "p-bprof-new", "--profile", str(self.profile_file),
            "--end", "doubao", "--state-root", str(self.state_root),
        ])
        self._assert_bridge_invalid(rc, doc)

        # upgrade-check --project on pinned project without --ident -> kernel exit 3 mapped to bridge exit 2
        rc, doc, err = _run_bridge([
            "env", "--project", "p-bpinned", "--ident", "game-scope-check", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self.assertEqual(rc, 0, (doc, err))
        rc, doc, _ = _run_bridge([
            "upgrade-check", "--project", "p-bpinned", "--end", "doubao",
            "--state-root", str(self.state_root),
        ])
        self._assert_bridge_invalid(rc, doc)

        # upgrade-check --shell forbids --ident -> exit 2
        rc, doc, _ = _run_bridge([
            "upgrade-check", "--shell", "codex", "--ident", "game-scope-check",
        ])
        self._assert_bridge_invalid(rc, doc)


if __name__ == "__main__":
    unittest.main()
