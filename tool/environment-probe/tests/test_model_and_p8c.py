"""Selftests for P8b model lane and P8c failure handling.

Covers: suspected-drift one-line notice, CAPABILITY_UNAVAILABLE + reason
(probe_failed / missing_capability / render_failed), read-only behavior, the four approval
actions with authorizer + reason, the auto re-render trial (deterministic, trial-marked,
previous kept), the re-probe trial (failure recorded only) and the local status query.
"""

import hashlib
import json
import os
import tempfile
import unittest

from tests.support import base_probe, environment_snapshot, run_cli, write_json


def _snapshot(directory):
    digests = {}
    for root, _, files in os.walk(directory):
        for name in files:
            full = os.path.join(root, name)
            with open(full, "rb") as handle:
                digests[os.path.relpath(full, directory)] = hashlib.sha256(handle.read()).hexdigest()
    return digests


class ModelLaneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")

    def probe(self, fixture, name, trigger="run-start"):
        path = write_json(self.tmp.name, name, fixture)
        return run_cli("probe", "--state-dir", self.state, "--trigger", trigger, "--fixture", path)

    def model(self, extra=()):
        return run_cli("model", "--state-dir", self.state, *extra)

    def test_aligned_requires_produce_no_notification(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        env = write_json(
            self.tmp.name,
            "env.json",
            environment_snapshot(
                requires={
                    "native": ["skill:repo-lint@0.3.0"],
                    "interpreters": ["python@3.9.13"],
                    "mcp": ["playwright@1.0.0"],
                }
            ),
        )
        code, payload, _ = self.model(["--environment", env])
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "aligned")
        self.assertIsNone(payload["notification"])
        self.assertEqual(payload["findings"], [])

    def test_version_difference_yields_one_line_notice(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        bumped = base_probe()
        bumped["capturedAt"] = "2026-12-11T11:00:00+08:00"
        bumped["interpreters"]["python"] = "3.10.0"
        self.assertEqual(self.probe(bumped, "f2.json")[0], 0)
        env = write_json(
            self.tmp.name,
            "env.json",
            environment_snapshot(requires={"interpreters": ["python@3.9.13"]}),
        )
        code, payload, _ = self.model(["--environment", env])
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "notice")
        notice = payload["notification"]
        self.assertTrue(notice.startswith("疑似环境变化"))
        self.assertIn("依据 requires", notice)
        self.assertNotIn("\n", notice)
        self.assertLessEqual(len(notice), 80)
        self.assertIsNone(payload["envelope"])

    def test_missing_capability_returns_capability_unavailable(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        env = write_json(
            self.tmp.name,
            "env.json",
            environment_snapshot(requires={"interpreters": ["ruby@3.2.0"]}),
        )
        code, payload, _ = self.model(["--environment", env])
        self.assertEqual(code, 2)
        self.assertEqual(payload["status"], "unavailable")
        envelope = payload["envelope"]
        self.assertEqual(envelope["code"], "CAPABILITY_UNAVAILABLE")
        self.assertEqual(envelope["reason"], "missing_capability")
        self.assertIn("疑似", envelope["message"])
        self.assertIn("ruby", envelope["message"])
        self.assertFalse(envelope["retryable"])

    def test_unavailable_mcp_status_is_missing_capability(self):
        broken = base_probe()
        broken["mcp"]["playwright"] = "stopped"
        self.assertEqual(self.probe(broken, "f1.json")[0], 0)
        env = write_json(
            self.tmp.name,
            "env.json",
            environment_snapshot(requires={"mcp": ["playwright@1.0.0"]}),
        )
        code, payload, _ = self.model(["--environment", env])
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["reason"], "missing_capability")

    def test_probe_failed_when_no_probe_exists(self):
        code, payload, _ = self.model()
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["reason"], "probe_failed")

    def test_render_failed_when_manifest_unreadable(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        bad = os.path.join(self.tmp.name, "bad-manifest.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("not json")
        code, payload, _ = self.model(["--render-manifest", bad])
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["reason"], "render_failed")

        missing = os.path.join(self.tmp.name, "missing-manifest.json")
        code, payload, _ = self.model(["--render-manifest", missing])
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["reason"], "render_failed")

    def test_render_version_drift_and_pin_mismatch_stay_notice(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        manifest = write_json(
            self.tmp.name,
            "render-manifest.json",
            {
                "schema": "environment-render-manifest/v1",
                "trial": True,
                "artifacts": [
                    {"kind": "native", "id": "skill:repo-lint", "version": "0.2.0", "path": "a.json"}
                ],
            },
        )
        lock = write_json(
            self.tmp.name,
            "run-lock.json",
            {"resources": [{"kind": "skill", "id": "repo-lint", "version": "0.3.0"}]},
        )
        code, payload, _ = self.model(
            ["--render-manifest", manifest, "--run-lock", lock]
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "notice")
        bases = {item["basis"] for item in payload["findings"]}
        self.assertIn("render", bases)
        self.assertIn("run-lock", bases)
        self.assertLessEqual(len(payload["notification"]), 80)

    def test_model_lane_reports_but_never_changes(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        env = write_json(
            self.tmp.name,
            "env.json",
            environment_snapshot(requires={"interpreters": ["python@9.9.9"]}),
        )
        before = _snapshot(self.state)
        code, payload, _ = self.model(["--environment", env])
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "notice")
        self.assertEqual(_snapshot(self.state), before)

    def test_invalid_environment_is_invalid_request(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        bad = os.path.join(self.tmp.name, "bad-env.json")
        with open(bad, "w", encoding="utf-8") as handle:
            handle.write("{broken")
        code, payload, _ = self.model(["--environment", bad])
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["code"], "INVALID_REQUEST")
        self.assertNotIn("reason", payload["envelope"])


class FailureHandlingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")

    def probe(self, fixture, name, trigger="run-start"):
        path = write_json(self.tmp.name, name, fixture)
        return run_cli("probe", "--state-dir", self.state, "--trigger", trigger, "--fixture", path)

    def test_four_approval_actions_recorded_with_authorizer_and_reason(self):
        for kind in ("reselect", "skip", "fix-environment", "stop"):
            code, payload, _ = run_cli(
                "action",
                "--state-dir",
                self.state,
                "--kind",
                kind,
                "--approver",
                "user",
                "--reason",
                "%s 原因" % kind,
                "--now",
                "2026-12-11T12:00:00+08:00",
            )
            self.assertEqual(code, 0)
            self.assertEqual(payload["record"]["action"], kind)
            self.assertEqual(payload["record"]["approver"], "user")
            self.assertEqual(payload["record"]["reason"], "%s 原因" % kind)
            expected = "unverified" if kind == "skip" else "unchanged"
            self.assertEqual(payload["record"]["verification"], expected)
        with open(os.path.join(self.state, "actions.json"), "r", encoding="utf-8") as handle:
            history = json.load(handle)
        self.assertEqual([item["action"] for item in history],
                         ["reselect", "skip", "fix-environment", "stop"])

    def test_action_requires_authorizer_and_reason(self):
        code, payload, _ = run_cli(
            "action", "--state-dir", self.state, "--kind", "stop", "--approver", "   ", "--reason", "x"
        )
        self.assertEqual(code, 2)
        self.assertEqual(payload["code"], "INVALID_REQUEST")
        code, payload, _ = run_cli(
            "action", "--state-dir", self.state, "--kind", "stop", "--approver", "user", "--reason", " "
        )
        self.assertEqual(code, 2)
        self.assertEqual(payload["code"], "INVALID_REQUEST")

    def test_action_recorded_into_run_package(self):
        run_dir = os.path.join(self.tmp.name, "run-1")
        code, payload, _ = run_cli(
            "action",
            "--state-dir",
            self.state,
            "--run-dir",
            run_dir,
            "--kind",
            "stop",
            "--approver",
            "user",
            "--reason",
            "疑似能力缺失",
        )
        self.assertEqual(code, 0)
        target = os.path.join(run_dir, "environment-approvals.json")
        self.assertTrue(os.path.exists(target))
        with open(target, "r", encoding="utf-8") as handle:
            history = json.load(handle)
        self.assertEqual(history[0]["action"], "stop")
        self.assertEqual(history[0]["approver"], "user")

    def test_rerender_trial_marks_trial_and_keeps_previous(self):
        spec1 = write_json(
            self.tmp.name,
            "spec1.json",
            {
                "rendererVersion": "0.1.0",
                "artifacts": [
                    {"kind": "native", "id": "skill:repo-lint", "version": "0.3.0",
                     "path": "skills/repo-lint.json", "content": "{\"v\": 1}"},
                    {"kind": "mcp", "id": "playwright", "version": "1.0.0",
                     "path": "mcp/playwright.json", "content": "{\"v\": 1}"},
                ],
            },
        )
        code, payload, _ = run_cli("rerender", "--state-dir", self.state, "--spec", spec1)
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "rendered")
        manifest = payload["manifest"]
        self.assertTrue(manifest["trial"])
        self.assertIsNone(payload["previousPath"])
        artifact = os.path.join(self.state, "render", "skills", "repo-lint.json")
        self.assertTrue(os.path.exists(artifact))

        spec2 = write_json(
            self.tmp.name,
            "spec2.json",
            {
                "rendererVersion": "0.1.0",
                "artifacts": [
                    {"kind": "native", "id": "skill:repo-lint", "version": "0.3.1",
                     "path": "skills/repo-lint.json", "content": "{\"v\": 2}"},
                ],
            },
        )
        code, payload, _ = run_cli("rerender", "--state-dir", self.state, "--spec", spec2)
        self.assertEqual(code, 0)
        self.assertIsNotNone(payload["previousPath"])
        with open(payload["previousPath"], "r", encoding="utf-8") as handle:
            previous = json.load(handle)
        previous_versions = {row["id"]: row["version"] for row in previous["artifacts"]}
        self.assertEqual(previous_versions["skill:repo-lint"], "0.3.0")
        with open(artifact, "r", encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "{\"v\": 2}")
        self.assertTrue(payload["manifest"]["trial"])

        # deterministic: the same spec yields the same spec digest
        code, payload_again, _ = run_cli("rerender", "--state-dir", self.state, "--spec", spec2)
        self.assertEqual(code, 0)
        self.assertEqual(
            payload_again["manifest"]["specSha256"], payload["manifest"]["specSha256"]
        )

    def test_rerender_failure_returns_render_failed_and_keeps_previous(self):
        spec = write_json(
            self.tmp.name,
            "spec.json",
            {
                "artifacts": [
                    {"kind": "native", "id": "skill:a", "version": "1.0.0",
                     "path": "a.json", "content": "{}"},
                ]
            },
        )
        self.assertEqual(
            run_cli("rerender", "--state-dir", self.state, "--spec", spec)[0], 0
        )
        manifest_path = os.path.join(self.state, "render", "render-manifest.json")
        with open(manifest_path, "rb") as handle:
            before = handle.read()

        broken = write_json(
            self.tmp.name,
            "broken.json",
            {"artifacts": [{"kind": "native", "id": "skill:a", "version": "1.0.0"}]},
        )
        code, payload, _ = run_cli("rerender", "--state-dir", self.state, "--spec", broken)
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["reason"], "render_failed")
        with open(manifest_path, "rb") as handle:
            self.assertEqual(handle.read(), before)

        escape = write_json(
            self.tmp.name,
            "escape.json",
            {
                "artifacts": [
                    {"kind": "native", "id": "skill:a", "version": "1.0.0",
                     "path": "../outside.json", "content": "{}"},
                ]
            },
        )
        code, payload, _ = run_cli("rerender", "--state-dir", self.state, "--spec", escape)
        self.assertEqual(code, 2)
        self.assertEqual(payload["envelope"]["reason"], "render_failed")

    def test_rerender_non_deterministic_is_not_automatic(self):
        spec = write_json(
            self.tmp.name,
            "spec.json",
            {
                "deterministic": False,
                "artifacts": [
                    {"kind": "native", "id": "skill:a", "version": "1.0.0",
                     "path": "a.json", "content": "{}"},
                ],
            },
        )
        code, payload, _ = run_cli("rerender", "--state-dir", self.state, "--spec", spec)
        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "manual")
        self.assertFalse(
            os.path.exists(os.path.join(self.state, "render", "render-manifest.json"))
        )

    def test_reprobe_failure_is_only_recorded(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        current_path = os.path.join(self.state, "probe", "current.json")
        with open(current_path, "rb") as handle:
            before = handle.read()
        code, payload, _ = run_cli("reprobe", "--state-dir", self.state)
        self.assertEqual(code, 0)  # 补探失败只记不拒 run
        self.assertFalse(payload["ok"])
        self.assertIsNone(payload["envelope"])
        with open(current_path, "rb") as handle:
            self.assertEqual(handle.read(), before)
        events = os.path.join(self.state, "events", "reprobe.jsonl")
        with open(events, "r", encoding="utf-8") as handle:
            lines = [json.loads(line) for line in handle if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertFalse(lines[0]["ok"])
        self.assertTrue(lines[0]["trial"])

    def test_reprobe_success_updates_probe(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        fixture = base_probe()
        fixture["capturedAt"] = "2026-12-11T13:00:00+08:00"
        path = write_json(self.tmp.name, "f2.json", fixture)
        code, payload, _ = run_cli("reprobe", "--state-dir", self.state, "--fixture", path)
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])
        with open(os.path.join(self.state, "probe", "current.json"), "r", encoding="utf-8") as handle:
            current = json.load(handle)
        self.assertEqual(current["capturedAt"], "2026-12-11T13:00:00+08:00")
        self.assertTrue(os.path.exists(os.path.join(self.state, "probe", "previous.json")))

    def test_status_lists_the_latest_single_drift(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        changed = base_probe()
        changed["capturedAt"] = "2026-12-11T11:00:00+08:00"
        changed["interpreters"]["python"] = "3.10.0"
        self.assertEqual(self.probe(changed, "f2.json")[0], 0)
        self.assertEqual(run_cli("diff", "--state-dir", self.state)[0], 0)
        code, payload, _ = run_cli("status", "--state-dir", self.state)
        self.assertEqual(code, 0)
        latest = payload["latestDrift"]
        self.assertIsInstance(latest, dict)
        self.assertEqual(latest["impact"], "notice")
        drift_dir = os.path.join(self.state, "drift")
        self.assertEqual(sorted(os.listdir(drift_dir)), ["latest.json"])


if __name__ == "__main__":
    unittest.main()