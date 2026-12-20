"""Selftests for P7 probe capture and P8 drift rule lane.

Covers the acceptance chain: probe once -> change the input and probe again -> a notice
record appears -> only one record is kept -> a first look is never judged as drift.
"""

import contextlib
import io
import json
import os
import tempfile
import unittest

from environment_probe import cli
from environment_probe.probe import ProbeError, normalize_probe, resolve_state_dir
from tests.support import base_probe, run_cli, write_json

FIVE_KEYS = ["capturedAt", "harness", "interpreters", "mcp", "native"]


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")

    def probe(self, fixture, name, trigger="run-start"):
        path = write_json(self.tmp.name, name, fixture)
        return run_cli("probe", "--state-dir", self.state, "--trigger", trigger, "--fixture", path)

    def diff(self, now=None):
        argv = ["diff", "--state-dir", self.state]
        if now:
            argv.extend(["--now", now])
        return run_cli(*argv)

    def probe_path(self, which="current"):
        return os.path.join(self.state, "probe", which + ".json")

    def drift_files(self):
        directory = os.path.join(self.state, "drift")
        return sorted(os.listdir(directory)) if os.path.isdir(directory) else []

    def test_probe_record_has_exactly_five_keys(self):
        code, payload, _ = self.probe(base_probe(), "f1.json", "session-start")
        self.assertEqual(code, 0)
        record = payload["record"]
        self.assertEqual(sorted(record), FIVE_KEYS)
        self.assertEqual(record["harness"], "qoder@1.2.3")
        self.assertEqual(record["native"], sorted(record["native"]))
        self.assertIsNone(payload["paths"]["previous"])
        with open(self.probe_path("current"), "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle), record)
        self.assertFalse(os.path.exists(self.probe_path("previous")))

    def test_same_command_serves_three_triggers(self):
        for index, trigger in enumerate(("session-start", "run-start", "pre-upgrade")):
            code, payload, _ = self.probe(base_probe(), "trigger-%d.json" % index, trigger)
            self.assertEqual(code, 0, trigger)
            self.assertEqual(payload["trigger"], trigger)
        # current + at most one previous (T7)
        self.assertTrue(os.path.exists(self.probe_path("current")))
        self.assertTrue(os.path.exists(self.probe_path("previous")))

    def test_probe_rejects_out_of_scope_keys_and_paths(self):
        bad = base_probe()
        bad["platform"] = "qoder"
        code, payload, _ = self.probe(bad, "bad-key.json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["code"], "CAPABILITY_UNAVAILABLE")
        self.assertEqual(payload["reason"], "probe_failed")

        bad = base_probe()
        bad["mcp"] = {"playwright": "C:\\tools\\mcp.exe"}
        code, payload, _ = self.probe(bad, "bad-path.json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["reason"], "probe_failed")

        bad = base_probe()
        bad["native"] = ["repo-lint@0.3.0"]  # no kind prefix
        code, payload, _ = self.probe(bad, "bad-native.json")
        self.assertEqual(code, 2)
        self.assertEqual(payload["reason"], "probe_failed")

    def test_native_is_sorted_even_when_input_is_not(self):
        fixture = base_probe()
        fixture["native"] = ["workflow:game-pipeline@1.2.0", "skill:repo-lint@0.3.0"]
        code, payload, _ = self.probe(fixture, "unsorted.json")
        self.assertEqual(code, 0)
        self.assertEqual(
            payload["record"]["native"],
            ["skill:repo-lint@0.3.0", "workflow:game-pipeline@1.2.0"],
        )

    def test_first_look_is_never_judged_as_drift(self):
        code, _, _ = self.probe(base_probe(), "f1.json")
        self.assertEqual(code, 0)
        code, payload, _ = self.diff()
        self.assertEqual(code, 0)
        self.assertTrue(payload["firstLook"])
        self.assertIsNone(payload["record"])
        self.assertEqual(self.drift_files(), [])
        code, status, _ = run_cli("status", "--state-dir", self.state)
        self.assertEqual(code, 0)
        self.assertIsNone(status["latestDrift"])

    def test_second_probe_produces_notice_record_and_keeps_one(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        changed = base_probe()
        changed["capturedAt"] = "2026-12-11T11:00:00+08:00"
        changed["interpreters"]["python"] = "3.10.0"
        changed["mcp"]["playwright"] = "ready@1.1.0"
        changed["native"].append("agent:helper@1.0.0")
        self.assertEqual(self.probe(changed, "f2.json")[0], 0)

        code, payload, _ = self.diff(now="2026-12-11T11:05:00+08:00")
        self.assertEqual(code, 0)
        self.assertFalse(payload["firstLook"])
        record = payload["record"]
        # five keys, reason only on blocking
        self.assertEqual(sorted(record), ["changes", "comparedTo", "detectedAt", "impact"])
        self.assertEqual(record["impact"], "notice")
        self.assertEqual(record["detectedAt"], "2026-12-11T11:05:00+08:00")
        self.assertEqual(record["comparedTo"], "2026-12-11T10:00:00+08:00")
        notes = {(item["category"], item["id"]): item for item in record["changes"]}
        self.assertEqual(
            notes[("interpreters", "python")]["note"], "version-difference"
        )
        self.assertEqual(notes[("interpreters", "python")]["impact"], "notice")
        self.assertEqual(notes[("mcp", "playwright")]["impact"], "notice")
        self.assertEqual(notes[("native", "agent:helper")]["note"], "capability-added")
        # only the latest record exists
        self.assertEqual(self.drift_files(), ["latest.json"])

        third = base_probe()
        third["capturedAt"] = "2026-12-11T12:00:00+08:00"
        third["interpreters"]["python"] = "3.11.4"
        third["mcp"]["playwright"] = "ready@1.1.0"
        third["native"].append("agent:helper@1.0.0")
        self.assertEqual(self.probe(third, "f3.json")[0], 0)
        code, payload, _ = self.diff()
        self.assertEqual(code, 0)
        self.assertEqual(payload["record"]["comparedTo"], "2026-12-11T11:00:00+08:00")
        self.assertEqual(self.drift_files(), ["latest.json"])
        with open(os.path.join(self.state, "drift", "latest.json"), "r", encoding="utf-8") as handle:
            stored = json.load(handle)
        self.assertEqual(stored, payload["record"])

    def test_removed_capability_is_blocking_with_reason(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        shrunk = base_probe()
        shrunk["capturedAt"] = "2026-12-11T11:00:00+08:00"
        del shrunk["interpreters"]["node"]
        self.assertEqual(self.probe(shrunk, "f2.json")[0], 0)
        code, payload, _ = self.diff()
        self.assertEqual(code, 0)
        record = payload["record"]
        self.assertEqual(record["impact"], "blocking")
        self.assertEqual(sorted(record), ["changes", "comparedTo", "detectedAt", "impact", "reason"])
        self.assertIn("interpreters:node", record["reason"])

    def test_unavailable_mcp_status_is_blocking(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        broken = base_probe()
        broken["capturedAt"] = "2026-12-11T11:00:00+08:00"
        broken["mcp"]["playwright"] = "stopped"
        self.assertEqual(self.probe(broken, "f2.json")[0], 0)
        code, payload, _ = self.diff()
        self.assertEqual(code, 0)
        record = payload["record"]
        self.assertEqual(record["impact"], "blocking")
        self.assertIn("mcp:playwright", record["reason"])

    def test_harness_and_version_bumps_stay_notice(self):
        self.assertEqual(self.probe(base_probe(), "f1.json")[0], 0)
        bumped = base_probe()
        bumped["capturedAt"] = "2026-12-11T11:00:00+08:00"
        bumped["harness"] = "qoder@1.2.4"
        bumped["native"][0] = "skill:repo-lint@0.3.1"
        self.assertEqual(self.probe(bumped, "f2.json")[0], 0)
        code, payload, _ = self.diff()
        self.assertEqual(code, 0)
        record = payload["record"]
        self.assertEqual(record["impact"], "notice")
        notes = {(item["category"], item["id"]): item["note"] for item in record["changes"]}
        self.assertEqual(notes[("harness", "harness")], "harness-difference")
        self.assertEqual(notes[("native", "skill:repo-lint")], "version-difference")

    def test_state_dir_refuses_share_area(self):
        shared = os.path.join(self.tmp.name, "share", "state")
        with self.assertRaises(ProbeError):
            resolve_state_dir(shared)
        code, payload, _ = run_cli(
            "probe",
            "--state-dir",
            shared,
            "--trigger",
            "run-start",
            "--fixture",
            write_json(self.tmp.name, "f1.json", base_probe()),
        )
        self.assertEqual(code, 2)
        self.assertEqual(payload["reason"], "probe_failed")

    def test_invalid_trigger_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                cli.main(["probe", "--state-dir", self.state, "--trigger", "bogus"])
        self.assertEqual(caught.exception.code, 2)

    def test_normalize_probe_rejects_duplicates(self):
        fixture = base_probe()
        fixture["native"] = ["skill:repo-lint@0.3.0", "skill:repo-lint@0.3.0"]
        with self.assertRaises(ProbeError):
            normalize_probe(fixture)


if __name__ == "__main__":
    unittest.main()