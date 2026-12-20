"""P2: the environment summary is copied, not recomputed.

Pure-function tests only: no platform provider, no business task, no file hashing.

Map 3 / 1A: a run-lock resource row is exactly {kind, id, sha256} (no version, no path), so an
identity in the summary is the bare id -- never ``id@version`` -- and the scanner row is located
by kind=workflow/id=repo-lint instead of by a stored path.
"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine import environment_summary, lock_resources  # noqa: E402
from runtime_core import Rejected  # noqa: E402

LOCK = {
    "selection": {"agent": None, "workflow": "workflow:alpha", "runner": "runner:wf-runner",
                  "environment": []},
    "resources": [
        {"kind": "workflow", "id": "alpha", "sha256": "1" * 64},
        {"kind": "runner", "id": "wf-runner", "sha256": "2" * 64},
        {"kind": "contracts", "id": "runtime-contracts", "sha256": "3" * 64},
        {"kind": "workflow", "id": "repo-lint", "sha256": "4" * 64},
        {"kind": "skill", "id": "a", "sha256": "5" * 64},
        {"kind": "pack", "id": "b", "sha256": "6" * 64},
    ],
}
PLAN = {"stages": [{"id": "inspect", "action": "prompt"}], "manifest": {"requiredProfiles": []}}
CAPABILITIES = {"descriptor": {
    "schema": "ai-platform-descriptor/v2",
    "actions": {"prompt": {"supported": True}},
    "profiles": {},
    "operations": ["prepare", "next", "submit", "stop"],
}}
CONFIG = {"platformRoot": "E:/platform", "capabilities": "E:/platform/bridge/capabilities.json",
          "scannerRelease": "E:/repo/tool/repo-lint"}


def without_scanner_row(lock):
    return dict(lock, resources=[row for row in lock["resources"]
                                 if not (row["kind"] == "workflow" and row["id"] == "repo-lint")])


class EnvironmentSummaryTest(unittest.TestCase):
    def summary(self, capabilities=CAPABILITIES, config=CONFIG, plan=PLAN, lock=LOCK):
        return environment_summary(lock, plan, capabilities, "a" * 64, config)

    def test_identities_are_copied_from_the_lock(self):
        summary = self.summary()
        self.assertEqual(summary["versions"], {
            "agent": None,
            "workflow": "alpha",
            "skills": ["a"],
            "packs": ["b"],
            "runner": "wf-runner",
            "contracts": "runtime-contracts",
            "scanner": "repo-lint",
        })

    def test_the_scanner_is_located_by_kind_and_id_not_by_a_configured_path(self):
        summary = self.summary(config=dict(CONFIG, scannerRelease="E:/elsewhere/repo-lint"))
        self.assertEqual(summary["versions"]["scanner"], "repo-lint")
        text = json.dumps(summary, ensure_ascii=False)
        self.assertNotIn("elsewhere", text)

    def test_scanner_is_omitted_when_the_lock_has_no_row(self):
        summary = self.summary(lock=without_scanner_row(LOCK))
        self.assertNotIn("scanner", summary["versions"])

    def test_required_lists_plan_actions_and_profiles(self):
        summary = self.summary()
        self.assertEqual(summary["capabilities"]["required"], ["action:prompt"])

    def test_unavailable_equals_the_capability_gap(self):
        plan = {"stages": [{"id": "inspect", "action": "prompt"}],
                "manifest": {"requiredProfiles": ["renderer"]}}
        summary = self.summary(plan=plan)
        self.assertEqual(summary["capabilities"]["unavailable"],
                         [{"id": "profile:renderer", "reason": "CAPABILITY_UNAVAILABLE"}])

    def test_legacy_platform_reports_no_gap(self):
        summary = self.summary(capabilities={})
        self.assertEqual(summary["capabilities"]["unavailable"], [])

    def test_reference_is_relative_and_copies_the_digest(self):
        summary = self.summary()
        self.assertEqual(summary["references"], [{
            "id": "platform-capabilities",
            "path": "bridge/capabilities.json",
            "sha256": "a" * 64,
        }])

    def test_reference_never_carries_an_absolute_path(self):
        summary = self.summary(config=dict(CONFIG, platformRoot="D:/other"))
        self.assertEqual(summary["references"][0]["path"], "capabilities.json")
        text = json.dumps(summary, ensure_ascii=False)
        self.assertNotIn("E:/", text)
        self.assertNotIn("\\\\", text)

    def test_no_undecided_collection_keys(self):
        text = json.dumps(self.summary(), ensure_ascii=False).lower()
        for forbidden in ("model", "harness", "score", "grading", "compression"):
            self.assertNotIn(forbidden, text)


class LockRowShapeTest(unittest.TestCase):
    """Map 3 §2: resources[] rows are exactly {kind, id, sha256} with sha256 = the row's content
    digest (sha256(SHA256SUMS) for a resource root, the file digest for an environment row)."""

    RESOLVED = [
        {"key": "workflow:alpha", "kind": "workflow", "id": "alpha", "version": "1.0.0",
         "path": "E:/repo/tool/alpha", "manifestSha256": "a" * 64, "contentManifestSha256": "b" * 64,
         "resolvedFrom": {"kind": "resource-root", "path": "E:/repo/tool/alpha/SHA256SUMS", "sha256": "b" * 64},
         "dependencies": [{"key": "skill:a", "version": "1.0.0", "source": {}}]},
        {"key": "skill:a", "kind": "skill", "id": "a", "version": "1.0.0",
         "path": "E:/repo/tool/skills/a", "manifestSha256": "c" * 64, "contentManifestSha256": "d" * 64,
         "resolvedFrom": {}, "dependencies": []},
        {"key": "interpreter:python", "kind": "interpreter", "id": "python", "version": "3.13.7",
         "path": "E:/repo/codex/runtime/env.json", "manifestSha256": "e" * 64, "contentManifestSha256": "e" * 64,
         "resolvedFrom": {}, "dependencies": []},
    ]

    def test_every_row_is_exactly_kind_id_sha256(self):
        rows = lock_resources(self.RESOLVED)
        self.assertEqual([set(row) for row in rows], [{"kind", "id", "sha256"}] * 3)
        self.assertEqual(rows, [
            {"kind": "workflow", "id": "alpha", "sha256": "b" * 64},
            {"kind": "skill", "id": "a", "sha256": "d" * 64},
            {"kind": "interpreter", "id": "python", "sha256": "e" * 64},
        ])
        text = json.dumps(rows, ensure_ascii=False)
        for forbidden in ("version", "path", "manifestSha256", "resolvedFrom", "dependencies"):
            self.assertNotIn('"' + forbidden + '"', text)

    def test_one_identity_cannot_be_written_twice(self):
        with self.assertRaises(Rejected) as caught:
            lock_resources(self.RESOLVED + [dict(self.RESOLVED[0], contentManifestSha256="f" * 64)])
        self.assertEqual(caught.exception.code, "INVALID_REQUEST")


if __name__ == "__main__":
    unittest.main()
