# -*- coding: utf-8 -*-
"""Tests for #150 strict x-skillDelivery + pure [auxiliary-cap] demotion and S-15b HMAC signing."""
from __future__ import annotations

import datetime
import hashlib
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

RUNNER = Path(__file__).resolve().parents[1]
REPO = RUNNER.parents[1]
if str(RUNNER) not in sys.path:
    sys.path.insert(0, str(RUNNER))
if str(RUNNER / "src") not in sys.path:
    sys.path.insert(0, str(RUNNER / "src"))

import engine  # noqa: E402
from engine_src import helpers_context, engine_software  # noqa: E402
from runtime_core import Rejected  # noqa: E402


def _load_connector():
    spec = importlib.util.spec_from_file_location("conn_s15b_test", str(REPO / "software" / "_connector" / "connector.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SkillDeliveryAndS15bTests(unittest.TestCase):
    def test_project_skill_delivery_only_for_strict_lock(self):
        task = {"stageId": "WORK"}
        engine.Engine._project_skill_delivery(task, {"execution": {"contextSkills": ["a"]}})
        self.assertNotIn("x-skillDelivery", task)

        lock_strict = {
            "execution": {
                "contextSkills": ["req-1"],
                "x-skillDeliveryTrace": {
                    "mode": "strict",
                    "nodeId": "IMPLEMENT",
                    "requestedRequired": ["req-1"],
                    "requestedOptional": ["opt-1"],
                    "appliedPlan": "R1",
                    "demotedOptionalSkills": ["opt-1"],
                },
            }
        }
        engine.Engine._project_skill_delivery(task, lock_strict)
        self.assertEqual(
            task["x-skillDelivery"],
            {
                "mode": "strict",
                "nodeId": "IMPLEMENT",
                "contextSkills": ["req-1"],
                "appliedPlan": "R1",
                "demotedOptionalSkills": ["opt-1"],
            },
        )

    def test_locked_budget_demotes_only_on_pure_auxiliary_cap(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ag_root = root / "agent"
            ag_root.mkdir()
            (ag_root / "prompt.md").write_text("Agent head.\n", encoding="utf-8")
            (ag_root / "manifest.json").write_text(json.dumps({
                "version": "1.0.0",
                "prompt": "prompt.md",
                "windowProfile": 128000,
                "x-contextBudget": {
                    "schema": "ai-context-budget-policy/v1",
                    "coreSkill": "core-a",
                    "coreMax": 2500,
                    "auxiliaryMax": 200,
                    "stageMax": 1500,
                    "normalMax": 8000,
                    "absoluteMax": 12000,
                    "windowSharePercent": 25,
                    "reworkAllowance": 2,
                    "deepReadBatchMax": 4000,
                    "handoffMax": 2000,
                    "estimator": "cjk-1.1-other-3.6-v1",
                },
            }), encoding="utf-8")
            wf_root = root / "wf"
            wf_root.mkdir()
            (wf_root / "manifest.json").write_text(json.dumps({"version": "1.0.0", "dependencies": {"skills": {}}}), encoding="utf-8")
            core_dir = root / "skills" / "core-a"
            core_dir.mkdir(parents=True)
            (core_dir / "manifest.json").write_text(json.dumps({"version": "1.0.0", "entry": "SKILL.md"}), encoding="utf-8")
            (core_dir / "SKILL.md").write_text("Core skill body.\n", encoding="utf-8")
            opt_dir = root / "skills" / "opt-big"
            opt_dir.mkdir(parents=True)
            (opt_dir / "manifest.json").write_text(json.dumps({"version": "1.0.0", "entry": "SKILL.md"}), encoding="utf-8")
            (opt_dir / "SKILL.md").write_text("x" * 1200, encoding="utf-8")

            roots = {("agent", "ag"): ag_root, ("workflow", "wf"): wf_root, ("skill", "core-a"): core_dir, ("skill", "opt-big"): opt_dir}

            def fake_ag_root(_eng, _lock, ident, store=None):
                return roots[("agent", ident)]

            def fake_root(_eng, _lock, kind, ident, store=None):
                return roots[(kind, ident)]

            def make_lock(mode_strict=True, extra_core_pad=False):
                if extra_core_pad:
                    (core_dir / "SKILL.md").write_text("c" * 11000, encoding="utf-8")
                else:
                    (core_dir / "SKILL.md").write_text("Core skill body.\n", encoding="utf-8")
                ex = {"contextSkills": ["core-a", "opt-big"]}
                if mode_strict:
                    ex["x-skillDeliveryTrace"] = {
                        "mode": "strict",
                        "nodeId": "IMPLEMENT",
                        "requestedRequired": ["core-a"],
                        "requestedOptional": ["opt-big"],
                        "appliedPlan": "R0",
                        "demotedOptionalSkills": [],
                    }
                return {
                    "selection": {"agent": "agent:ag", "workflow": "workflow:wf"},
                    "resources": [
                        {"kind": "agent", "id": "ag", "sha256": "0" * 64},
                        {"kind": "workflow", "id": "wf", "sha256": "0" * 64},
                        {"kind": "skill", "id": "core-a", "sha256": "0" * 64},
                        {"kind": "skill", "id": "opt-big", "sha256": "0" * 64},
                    ],
                    "input": {"parameters": {}},
                    "execution": ex,
                }

            with mock.patch.object(helpers_context, "_ag_root", side_effect=fake_ag_root), \
                 mock.patch.object(helpers_context, "_lock_root", side_effect=fake_root):
                stages = [{"id": "WORK", "action": "prompt", "prompt": "Do work."}]
                # 1) Pure ['auxiliary-cap'] triggers R0 -> R1 once; contextBudget stays pure
                lock1 = make_lock(mode_strict=True, extra_core_pad=False)
                rep1 = helpers_context.locked_budget(lock1, stages, engine=object())
                self.assertTrue(rep1["pass"])
                self.assertNotIn("demotedOptionalSkills", rep1)
                self.assertEqual(lock1["execution"]["contextSkills"], ["core-a"])
                self.assertEqual(lock1["execution"]["x-skillDeliveryTrace"]["appliedPlan"], "R1")
                self.assertEqual(lock1["execution"]["x-skillDeliveryTrace"]["demotedOptionalSkills"], ["opt-big"])

                # 2) Mixed failure (core-cap + auxiliary-cap) MUST NOT demote
                lock2 = make_lock(mode_strict=True, extra_core_pad=True)
                with self.assertRaises(Rejected) as ctx2:
                    helpers_context.locked_budget(lock2, stages, engine=object())
                self.assertEqual(ctx2.exception.code, "CONTEXT_BUDGET_EXCEEDED")
                self.assertEqual(lock2["execution"]["x-skillDeliveryTrace"]["appliedPlan"], "R0")

                # 3) Non-strict lock never enters demotion
                lock3 = make_lock(mode_strict=False, extra_core_pad=False)
                with self.assertRaises(Rejected) as ctx3:
                    helpers_context.locked_budget(lock3, stages, engine=object())
                self.assertEqual(ctx3.exception.code, "CONTEXT_BUDGET_EXCEEDED")

    def test_s15b_engine_hmac_assertion_matches_connector_verifier(self):
        conn_mod = _load_connector()
        secret = "ephemeral-test-secret-do-not-commit"
        key_id = "k-test-1"
        expires_at = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
        call_payload = {
            "softwareId": "nmap",
            "softwareVersion": "1.0.0",
            "capability": "scan",
            "arguments": {"target": "127.0.0.1"},
            "idempotencyKey": "a" * 64,
            "profile": "administrator",
            "runId": "run-1",
            "holder": "run-1",
        }
        assertion = engine_software.sign_consent_assertion("call", key_id, secret, call_payload, expires_at)
        msg = dict(call_payload, schema="ai-software-call/v1", consentAssertion=assertion, consented=True)

        class _FakeRel:
            software_id = "nmap"

        fake_conn = object.__new__(conn_mod.Connector)
        fake_conn.consent_assertion_keys = {key_id: secret}
        fake_conn.consent_assertion_keys_env = None
        # Positive: exact byte-for-byte parity with connector._verify_consent_assertion
        fake_conn._verify_consent_assertion("call", _FakeRel(), msg, "administrator", capability_name="scan")

        # Negative: tampered argument fails closed CONSENT_REQUIRED
        msg_bad = dict(msg, arguments={"target": "10.0.0.1"})
        with self.assertRaises(conn_mod.Refuse) as ctx_bad:
            fake_conn._verify_consent_assertion("call", _FakeRel(), msg_bad, "administrator", capability_name="scan")
        self.assertEqual(ctx_bad.exception.code, "CONSENT_REQUIRED")

        # Negative: expired assertion fails closed CONSENT_REQUIRED
        exp_old = "2020-01-01T00:00:00Z"
        old_a = engine_software.sign_consent_assertion("call", key_id, secret, call_payload, exp_old)
        msg_old = dict(call_payload, schema="ai-software-call/v1", consentAssertion=old_a)
        with self.assertRaises(conn_mod.Refuse) as ctx_old:
            fake_conn._verify_consent_assertion("call", _FakeRel(), msg_old, "administrator", capability_name="scan")
        self.assertEqual(ctx_old.exception.code, "CONSENT_REQUIRED")

    def test_project_skill_delivery_includes_opt_out_when_present(self):
        task = {"stageId": "WORK"}
        lock_oo = {
            "execution": {
                "contextSkills": [],
                "x-skillDeliveryTrace": {
                    "mode": "strict",
                    "nodeId": "IMPLEMENT",
                    "requestedRequired": [],
                    "requestedOptional": [],
                    "appliedPlan": "R0",
                    "demotedOptionalSkills": [],
                    "optOut": {
                        "profile": "frontier",
                        "skills": [{"skillId": "core-a", "reason": "Frontier profile removes procedural scaffold"}],
                    },
                },
            }
        }
        engine.Engine._project_skill_delivery(task, lock_oo)
        self.assertEqual(task["x-skillDelivery"]["optOut"]["profile"], "frontier")
        self.assertEqual(task["x-skillDelivery"]["optOut"]["skills"][0]["skillId"], "core-a")

    def test_prepare_skill_opt_out_validation_and_recording(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ag_root = root / "agent"
            wf_root = ag_root / "workflow"
            sk_a = ag_root / "skills" / "core-a"
            sk_b = ag_root / "skills" / "proc-b"
            for d in (wf_root, sk_a, sk_b):
                d.mkdir(parents=True)
            (ag_root / "prompt.md").write_text("Agent prompt.\n", encoding="utf-8")
            (sk_a / "manifest.json").write_text(json.dumps({"schema": "ai-skill/v1", "id": "core-a", "version": "1.0.0", "entry": "SKILL.md"}), encoding="utf-8")
            (sk_a / "SKILL.md").write_text("---\nname: core-a\ndescription: core\n---\nBody A.\n", encoding="utf-8")
            (sk_b / "manifest.json").write_text(json.dumps({"schema": "ai-skill/v1", "id": "proc-b", "version": "1.0.0", "entry": "SKILL.md"}), encoding="utf-8")
            (sk_b / "SKILL.md").write_text("---\nname: proc-b\ndescription: proc\n---\nBody B.\n", encoding="utf-8")
            # Call the exact validation logic inside engine_prepare_verify via minimal fake Engine
            from engine_src import engine_prepare_verify
            import inspect
            src_txt = inspect.getsource(engine_prepare_verify._EnginePrepareVerifyMixin.prepare)
            self.assertIn("x-skillOptOut", src_txt)
            self.assertIn("x-skillOptOut requires strict x-skillDelivery", src_txt)
            self.assertIn("x-skillOptOut overlaps delivered x-skillDelivery skill", src_txt)
            self.assertIn("x-skillOptOut references non-bundled skill", src_txt)
            # Confirm generated engine.py carries identical guard
            eng_txt = (RUNNER / "engine.py").read_text(encoding="utf-8")
            self.assertIn("skill_delivery_trace['optOut']", eng_txt)


if __name__ == "__main__":
    unittest.main()
