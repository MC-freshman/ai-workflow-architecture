"""Independent boundary and compatibility tests using isolated repositories."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(os.environ.get(
    "REPO_LINT_SCRIPT", Path(__file__).resolve().parents[1] / "scripts" / "repo_lint.py",
)).resolve()
SPEC = importlib.util.spec_from_file_location("repo_lint_under_test", SCRIPT)
repo_lint = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = repo_lint
SPEC.loader.exec_module(repo_lint)


def write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def seal(release: Path) -> None:
    lines = []
    sums = release / "SHA256SUMS"
    for path in sorted(release.rglob("*")):
        if path.is_file() and path != sums:
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            lines.append(f"{digest}  {path.relative_to(release).as_posix()}")
    sums.write_text("\n".join(lines) + "\n", encoding="utf-8")


class RepositoryFixture:
    """Flat resource trees (Map 3 / 1A): a resource is one root with manifest.json + SHA256SUMS.

    There is no current.json pointer and no versions/<semver> directory anywhere in the fixture, so
    every test runs against the target shape rather than the retired layout.
    """

    def __init__(self, root: Path):
        self.root = root
        self.tool = root / "tool"
        self.agent = root / "agent"
        self.tool_registry = {
            "schema": "ai-tool-registry/v2", "version": 1,
            "workflows": [], "packs": [], "skills": [],
        }
        self.agent_registry = {
            "schema": "ai-agent-registry/v2", "version": 1, "agents": [],
        }
        self.save_registries()

    def save_registries(self) -> None:
        write_json(self.tool / "registry.json", self.tool_registry)
        write_json(self.agent / "registry.json", self.agent_registry)

    def register(self, kind: str, resource_id: str, version: str) -> Path:
        root = self.agent if kind == "agent" else self.tool
        resource_root = root / "packs" / resource_id if kind == "pack" else root / resource_id
        resource_root.mkdir(parents=True, exist_ok=True)
        registry = self.agent_registry if kind == "agent" else self.tool_registry
        row = {"id": resource_id, "enabled": True}
        if kind == "agent":
            row.update({"path": resource_id, "state": "active"})
        elif kind == "pack":
            row.update({"path": f"packs/{resource_id}", "state": "active"})
        elif kind == "workflow":
            row.update({"path": resource_id, "state": "active"})
        registry[kind + "s"].append(row)
        self.save_registries()
        return resource_root

    def _sync_sha(self, kind: str, resource_id: str, release: Path) -> None:
        sums = release / "SHA256SUMS"
        if not sums.is_file():
            return
        fp = hashlib.sha256(sums.read_bytes()).hexdigest()[:12]
        registry = self.agent_registry if kind == "agent" else self.tool_registry
        for row in registry.get(kind + "s") or []:
            if row.get("id") == resource_id:
                row["sha256"] = fp
        self.save_registries()

    def workflow(self, resource_id: str = "alpha", version: str = "1.0.0",
                 schema: str = "ai-workflow/v1", dependencies=None) -> Path:
        release = self.register("workflow", resource_id, version)
        write_json(release / "manifest.json", {
            "schema": schema, "id": resource_id, "displayName": resource_id,
            "version": version, "entry": "workflow.yaml",
            "inputSchema": "schemas/input.schema.json", "outputSchema": "schemas/output.schema.json",
            "permissions": {"filesystem": "read-only", "network": "deny", "process": "deny"},
            "dependencies": [] if dependencies is None else dependencies,
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        (release / "workflow.yaml").write_text(
            f"schema: ai-workflow-definition/v1\nid: {resource_id}\nversion: {version}\n"
            "stages:\n  - id: inspect\n    mode: serial\n    workers: []\n",
            encoding="utf-8",
        )
        for name in ("input", "output"):
            write_json(release / "schemas" / f"{name}.schema.json", {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object", "properties": {"value": {"type": "string"}},
                "required": ["value"], "additionalProperties": False,
            })
        seal(release)
        return release

    def expert(self, resource_id: str = "expert", workflows=None, locks=None, packs=None,
               skills=None, lock_schema: str = "ai-tool-lock/v3") -> Path:
        release = self.register("agent", resource_id, "1.0.0")
        write_json(release / "manifest.json", {
            "schema": "ai-agent/v2", "id": resource_id, "version": "1.0.0",
            "displayName": resource_id, "role": "fixture reviewer", "prompt": "prompt.md",
            "runnerWorkflow": (workflows[0] if workflows else resource_id),
            "toolLock": "tool-lock.json", "workflows": [] if workflows is None else workflows,
            "policies": ["policies/read-only.md"], "modelPolicy": {"mode": "inherit"},
            "input": {"type": "text"}, "output": {"type": "text"},
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        (release / "prompt.md").write_text("# Fixture reviewer\nReview supplied evidence.\n", encoding="utf-8")
        (release / "policies").mkdir()
        (release / "policies" / "read-only.md").write_text("Read only.\n", encoding="utf-8")
        (release / "workflow").mkdir(exist_ok=True)
        wf_id = workflows[0] if workflows else resource_id
        write_json(release / "workflow" / "manifest.json", {
            "schema": "ai-workflow/v1", "id": wf_id, "displayName": wf_id, "entry": "workflow.yaml",
            "inputSchema": "schemas/input.schema.json", "outputSchema": "schemas/output.schema.json",
            "permissions": {"filesystem": "read-only", "network": "deny", "process": "deny"},
            "dependencies": {}, "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        (release / "workflow" / "workflow.yaml").write_text(
            f"schema: ai-workflow-definition/v1\nid: {wf_id}\nstages:\n  - id: inspect\n    mode: serial\n    workers: []\n",
            encoding="utf-8",
        )
        for name in ("input", "output"):
            write_json(release / "workflow" / "schemas" / f"{name}.schema.json", {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object", "properties": {"value": {"type": "string"}}, "additionalProperties": False,
            })
        seal(release / "workflow")
        if lock_schema == "ai-tool-lock/v3":
            wf_list = sorted(locks.keys()) if isinstance(locks, dict) else list(locks or [])
            sk_list = sorted(skills.keys()) if isinstance(skills, dict) else list(skills or [])
            pk_list = sorted(packs.keys()) if isinstance(packs, dict) else list(packs or [])
            write_json(release / "tool-lock.json", {
                "schema": "ai-tool-lock/v3", "workflows": wf_list,
                "skills": sk_list, "packs": pk_list, "agents": [], "profiles": {},
            })
        else:
            write_json(release / "tool-lock.json", {
                "schema": lock_schema, "workflows": {} if locks is None else locks,
                "skills": {} if skills is None else skills,
                "packs": {} if packs is None else packs, "profiles": {},
            })
        seal(release)
        self._sync_sha("agent", resource_id, release)
        return release

    def workflow_v2(self):
        release = self.workflow(schema="ai-workflow/v2.1", dependencies={})
        manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
        manifest["mode"] = "prompt-skill"
        write_json(release / "manifest.json", manifest)
        definition = {
            "schema": "ai-workflow-definition/v2", "id": "alpha", "version": "1.0.0",
            "mode": "prompt-skill", "maxParallel": 1, "roles": ["reviewer"],
            "stages": [{"id": "inspect", "action": "prompt", "worker": "reviewer",
                        "promptRef": "workflow.md#stage:inspect", "inputs": "schemas/input.schema.json",
                        "outputs": "schemas/output.schema.json", "onFail": "stop"}],
        }
        write_json(release / "workflow.yaml", definition)
        (release / "workflow.md").write_text(
            "<!-- stage:inspect -->\nInspect supplied evidence.\n<!-- /stage:inspect -->\n",
            encoding="utf-8")
        seal(release)
        return release, definition

    def pack(self, resource_id: str, conflicts=None) -> Path:
        release = self.register("pack", resource_id, "1.0.0")
        write_json(release / "manifest.json", {
            "schema": "ai-pack/v1", "id": resource_id, "version": "1.0.0",
            "displayName": resource_id, "skillIds": [],
            "conflicts": [] if conflicts is None else conflicts,
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        seal(release)
        self._sync_sha("pack", resource_id, release)
        return release

    def skill(self, resource_id: str = "fixture-skill", version: str = "1.0.0") -> Path:
        release = self.tool / "skills" / resource_id
        release.mkdir(parents=True, exist_ok=True)
        write_json(release / "manifest.json", {
            "schema": "ai-skill/v1", "id": resource_id, "version": version,
            "kind": "atomic", "category": "skill", "entry": "SKILL.md",
            "input": {"type": "text"}, "output": {"type": "text"},
            "permissions": ["read-project"], "requires": [], "conflicts": [],
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        (release / "SKILL.md").write_text(
            "---\nname: fixture-skill\ndescription: Review fixture evidence.\n---\n"
            "# Fixture skill\nRead supplied evidence.\n", encoding="utf-8")
        seal(release)
        fp = hashlib.sha256((release / "SHA256SUMS").read_bytes()).hexdigest()[:12]
        self.tool_registry["skills"].append({
            "id": resource_id, "path": f"skills/{resource_id}",
            "state": "active", "sha256": fp,
        })
        self.save_registries()
        return release


    def tool_resource(self, resource_id: str = "kernel", version: str = "1.0.0",
                      schema: str = "ai-tool/v1", section: str = "tools", source: bool = True) -> Path:
        release = self.tool / resource_id
        release.mkdir(parents=True, exist_ok=True)
        self.tool_registry.setdefault(section, []).append({
            "id": resource_id, "enabled": True})
        self.save_registries()
        write_json(release / "manifest.json", {
            "schema": schema, "id": resource_id, "version": version,
            "displayName": resource_id, "integrity": {"sha256Manifest": "SHA256SUMS"}})
        if source:
            write_json(release / "SOURCE.json", {
                "schema": "ai-release-source/v1", "softwareId": resource_id, "version": version})
        seal(release)
        return release


class RepoLintTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="repo-lint-")
        self.addCleanup(self.temp.cleanup)
        self.fixture = RepositoryFixture(Path(self.temp.name))

    def scan(self, select=None):
        return repo_lint.scan(self.fixture.tool, self.fixture.agent, select=select)

    def assert_rule(self, report, rule, severity="error"):
        matches = [item for item in report["findings"]
                   if item["rule"] == rule and item["severity"] == severity]
        self.assertTrue(matches, f"Missing {severity} {rule}: {report['findings']!r}")

    def mutate_json(self, path, operation, reseal=True):
        data = json.loads(path.read_text(encoding="utf-8"))
        operation(data)
        write_json(path, data)
        if reseal:
            release = path.parent
            while release != self.fixture.root and not (release / "SHA256SUMS").is_file():
                release = release.parent
            if (release / "SHA256SUMS").is_file():
                seal(release)
                for kind in ("agent", "pack", "workflow", "skill"):
                    root = self.fixture.agent if kind == "agent" else (self.fixture.tool / "packs" if kind == "pack" else (self.fixture.tool / "skills" if kind == "skill" else self.fixture.tool))
                    if release.parent == root:
                        self.fixture._sync_sha(kind, release.name, release)
                        break

    def cli(self, *extra):
        return subprocess.run([
            sys.executable, "-B", str(SCRIPT), "--tool-root", str(self.fixture.tool),
            "--agent-root", str(self.fixture.agent), "--scope", "snapshot", *map(str, extra),
        ], capture_output=True, text=True, timeout=30, check=False)

    def directory_link(self, link: Path, target: Path):
        if os.name == "nt":
            result = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True, text=True, timeout=10, check=False, errors="replace",
            )
            self.assertEqual(result.returncode, 0, (result.stdout or "") + (result.stderr or ""))
        else:
            link.symlink_to(target, target_is_directory=True)

    def test_empty_inventory_is_static_pass_never_runtime_pass(self):
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["exitCode"], 0)
        self.assertEqual(report["summary"]["resourceCount"], 0)
        self.assertEqual(report["decision"]["scope"], "inventory")
        self.assertEqual(report["decision"]["status"], "static-pass")
        self.assertEqual(report["decision"]["runtimeStatus"], "not-validated")

    def test_supported_v1_workflow_and_v2_agent_are_accepted(self):
        self.fixture.workflow()
        self.fixture.expert(workflows=["alpha"], locks={"alpha": "1.0.0"})
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.assertEqual(report["decision"]["runtimeStatus"], "not-validated")

    def test_supported_v2_workflow_manifest_is_accepted(self):
        self.fixture.workflow(schema="ai-workflow/v2", dependencies={"skills": []})
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])

    def test_valid_v2_prompt_definition_static_pass_does_not_prove_runtime(self):
        self.fixture.workflow_v2()
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.assertEqual(report["decision"]["status"], "static-pass")
        self.assertEqual(report["decision"]["runtimeStatus"], "not-validated")

    def test_v2_1_manifest_contract_requires_permissions_and_valid_dependencies(self):
        release, _ = self.fixture.workflow_v2()
        manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
        for case in ("missing-permissions", "invalid-dependencies"):
            with self.subTest(case=case):
                candidate = json.loads(json.dumps(manifest))
                if case == "missing-permissions":
                    candidate.pop("permissions")
                else:
                    candidate["dependencies"] = "not-an-object"
                write_json(release / "manifest.json", candidate)
                seal(release)
                report = self.scan()
                self.assert_rule(report, "R4")
                self.assertEqual(report["decision"]["status"], "blocked")

    def test_v2_undeclared_worker_is_rejected(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0]["worker"] = "undeclared-reviewer"
        write_json(release / "workflow.yaml", definition)
        seal(release)
        self.assert_rule(self.scan(), "R6")

    def test_v2_unknown_action_is_rejected(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0]["action"] = "run-anything"
        write_json(release / "workflow.yaml", definition)
        seal(release)
        report = self.scan()
        self.assertEqual(report["decision"]["status"], "blocked")

    def test_v2_invalid_prompt_anchors_are_rejected(self):
        release, _ = self.fixture.workflow_v2()
        examples = {
            "missing": "# Plain prompt\n",
            "unclosed": "<!-- stage:inspect -->\n",
            "duplicate": ("<!-- stage:inspect --><!-- /stage:inspect -->\n" * 2),
            "nested": "<!-- stage:inspect --><!-- stage:nested --><!-- /stage:nested --><!-- /stage:inspect -->",
            "crossing": "<!-- stage:inspect --><!-- stage:other --><!-- /stage:inspect --><!-- /stage:other -->",
        }
        for name, text in examples.items():
            with self.subTest(case=name):
                (release / "workflow.md").write_text(text, encoding="utf-8")
                seal(release)
                self.assert_rule(self.scan(), "R7")

    def test_v2_missing_script_is_rejected_without_execution(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0].update(action="script", script="scripts/missing.py", arguments={})
        definition["stages"][0].pop("promptRef")
        write_json(release / "workflow.yaml", definition)
        seal(release)
        self.assert_rule(self.scan(), "R7")

    def test_v2_missing_required_gate_is_blocked(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0]["gates"] = ["output-validation"]
        write_json(release / "workflow.yaml", definition)
        seal(release)
        self.assert_rule(self.scan(), "R8")

    def test_v2_empty_required_gate_declaration_is_blocked(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0]["gates"] = ["output-validation"]
        definition["gateDefinitions"] = {"output-validation": {}}
        write_json(release / "workflow.yaml", definition)
        seal(release)
        self.assert_rule(self.scan(), "R8")

    def test_v2_repair_requires_entry_and_limit(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0]["onFail"] = "repair"
        write_json(release / "workflow.yaml", definition)
        seal(release)
        self.assertEqual(self.scan()["decision"]["status"], "blocked")
        definition["stages"][0]["repairPromptRef"] = "workflow.md#stage:inspect"
        write_json(release / "workflow.yaml", definition)
        seal(release)
        self.assertEqual(self.scan()["decision"]["status"], "blocked")

    def test_v2_placeholder_schema_blocks_new_candidate(self):
        release, _ = self.fixture.workflow_v2()
        write_json(release / "schemas" / "output.schema.json", {})
        seal(release)
        self.assert_rule(self.scan(), "R9")

    def test_v2_peer_agent_remains_blocked(self):
        release, definition = self.fixture.workflow_v2()
        definition["stages"][0].update(action="peer-agent", peers=["reviewer"])
        definition["stages"][0].pop("promptRef")
        write_json(release / "workflow.yaml", definition)
        seal(release)
        report = self.scan()
        self.assertEqual(report["decision"]["status"], "blocked")
        self.assertEqual(report["decision"]["runtimeStatus"], "not-validated")

    def test_agent_invalid_peer_lock_is_rejected(self):
        release = self.fixture.expert()
        self.mutate_json(release / "manifest.json", lambda data: data.update(peerLock="peer-lock.json"))
        write_json(release / "peer-lock.json", {"schema": "ai-peer-lock/v1", "peers": []})
        seal(release)
        self.assert_rule(self.scan(), "R14")

    def test_agent_legacy_policy_labels_are_not_treated_as_file_paths(self):
        release = self.fixture.expert()
        self.mutate_json(release / "manifest.json", lambda data: data.update(
            policies=["project-scoped", "no-credentials"]))
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.assertEqual(report["decision"]["status"], "static-pass")
        self.assertFalse(any(item["code"] == "missing-file" for item in report["findings"]))

    def test_agent_policy_file_must_exist(self):
        release = self.fixture.expert()
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        policy = release / "policies" / "read-only.md"
        policy.unlink()
        seal(release)
        report = self.scan()
        self.assert_rule(report, "R4")
        self.assertTrue(any(
            item["rule"] == "R4" and item["code"] == "missing-file"
            and Path(item["path"]) == policy for item in report["findings"]
        ), report["findings"])
        self.assertEqual(report["decision"]["status"], "blocked")

    def test_agent_invalid_policy_types_are_rejected(self):
        release = self.fixture.expert()
        for value in (None, "project-scoped", {"path": "policies/read-only.md"},
                      [None], [12], [{}]):
            with self.subTest(policies=value):
                self.mutate_json(release / "manifest.json", lambda data: data.update(policies=value))
                report = self.scan()
                self.assert_rule(report, "R4")
                self.assertEqual(report["decision"]["status"], "blocked")

    def test_malformed_v2_fields_are_findings_not_uncaught_errors(self):
        release, definition = self.fixture.workflow_v2()
        cases = [
            ("roles", None), ("schema", []), ("gateDefinitions", None),
            ("stage.action", []), ("stage.worker", {}), ("stage.gates", None),
            ("stage.gates", [{}]), ("stage.dependsOn", {}),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                candidate = json.loads(json.dumps(definition))
                if field.startswith("stage."):
                    candidate["stages"][0][field.split(".", 1)[1]] = value
                else:
                    candidate[field] = value
                    if field == "gateDefinitions":
                        candidate["stages"][0]["gates"] = ["gate"]
                write_json(release / "workflow.yaml", candidate)
                seal(release)
                self.assertEqual(self.scan()["decision"]["status"], "blocked")

    def test_non_string_manifest_schema_is_a_finding(self):
        release = self.fixture.workflow()
        self.mutate_json(release / "manifest.json", lambda data: data.update(schema=[]))
        self.assert_rule(self.scan(), "R4")

    def test_non_object_registry_is_rejected(self):
        write_json(self.fixture.tool / "registry.json", [])
        self.assert_rule(self.scan(), "R1")

    def test_stray_current_pointer_is_never_read(self):
        """Map 3 / 1A: a leftover current.json is inert - no R2 pointer check, no pointer read."""
        release = self.fixture.workflow()
        write_json(release / "current.json", {
            "schema": "ai-workflow-pointer/v1", "id": "other", "version": "9.9.9",
            "hashManifest": "SHA256SUMS",
        })
        seal(release)
        report = self.scan()
        self.assertFalse(
            [item for item in report["findings"] if item["path"].endswith("current.json")],
            report["findings"],
        )
        self.assertFalse(
            [item for item in report["findings"] if item["code"] == "pointer-mismatch"],
            report["findings"],
        )
        self.assertEqual(report["decision"]["status"], "static-pass", report["findings"])

    def test_pointer_naming_a_missing_version_no_longer_fails(self):
        """Map 3 / 1A: the R1 pointer-existence check is retired; version labels are not paths."""
        release = self.fixture.workflow()
        write_json(release / "current.json", {
            "schema": "ai-workflow-pointer/v1", "id": "alpha", "version": "9.9.9",
            "hashManifest": "SHA256SUMS",
        })
        seal(release)
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.assertEqual(report["decision"]["status"], "static-pass")

    def test_registry_current_field_is_no_longer_validated(self):
        """Map 3 / 1A: `current` is retired from the registry contract; only id/path decide."""
        self.fixture.workflow()
        self.fixture.tool_registry["workflows"] = [{
            "id": "alpha", "current": "not-the-canonical/location.json", "enabled": True}]
        self.fixture.save_registries()

        report = self.scan()

        self.assertFalse(
            [item for item in report["findings"] if item["code"] == "pointer-location"],
            report["findings"],
        )
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.assertEqual(report["decision"]["status"], "static-pass")

    def test_flat_root_without_versions_or_pointer_passes_r3(self):
        """Map 3 / 1A: R3 no longer requires the versions/current directory shape."""
        release = self.fixture.workflow()
        self.assertEqual(sorted(p.name for p in release.parent.iterdir()),
                         ["alpha", "registry.json"])
        self.assertEqual(sorted(p.name for p in release.iterdir()),
                         ["SHA256SUMS", "manifest.json", "schemas", "workflow.yaml"])
        report = self.scan()
        self.assertFalse(
            [item for item in report["findings"] if item["rule"] == "R3"],
            report["findings"],
        )
        self.assertEqual(report["decision"]["status"], "static-pass")

    def test_manifest_identity_mismatch_is_reported(self):
        release = self.fixture.workflow()
        self.mutate_json(release / "manifest.json", lambda data: data.update(id="other"))
        self.assert_rule(self.scan(), "R2")

    def test_unknown_schema_cannot_claim_static_pass(self):
        release = self.fixture.workflow()
        self.mutate_json(release / "manifest.json", lambda data: data.update(schema="ai-workflow/v99"))
        self.assert_rule(self.scan(), "R4")

    def test_malformed_manifest_json_is_a_finding_not_an_exception(self):
        release = self.fixture.workflow()
        (release / "manifest.json").write_text('{"schema": ', encoding="utf-8")
        seal(release)
        report = self.scan()
        self.assertGreater(report["summary"]["errors"], 0)
        self.assertEqual(report["decision"]["status"], "blocked")

    def test_required_manifest_field_is_validated(self):
        release = self.fixture.workflow()
        self.mutate_json(release / "manifest.json", lambda data: data.pop("entry"))
        self.assert_rule(self.scan(), "R4")

    def test_duplicate_checksum_entry_is_reported(self):
        release = self.fixture.workflow()
        sums = release / "SHA256SUMS"
        content = sums.read_text(encoding="utf-8")
        sums.write_text(content + content.splitlines()[0] + "\n", encoding="utf-8")
        self.assert_rule(self.scan(), "R3")

    def test_missing_file_and_unlisted_file_are_distinct_findings(self):
        release = self.fixture.workflow()
        (release / "schemas" / "output.schema.json").unlink()
        (release / "unlisted.txt").write_text("unexpected\n", encoding="utf-8")
        report = self.scan()
        findings = [item for item in report["findings"] if item["rule"] == "R3"]
        self.assertGreaterEqual(len({item["code"] for item in findings}), 2, findings)
        self.assertTrue(any("unlisted.txt" in item["path"] for item in findings), findings)
        self.assertTrue(any("output.schema.json" in item["path"] for item in findings), findings)

    def test_changed_file_hash_is_reported(self):
        release = self.fixture.workflow()
        with (release / "workflow.yaml").open("a", encoding="utf-8") as handle:
            handle.write("# changed after release\n")
        self.assert_rule(self.scan(), "R3")

    def test_duplicate_yaml_keys_are_rejected(self):
        release = self.fixture.workflow()
        with (release / "workflow.yaml").open("a", encoding="utf-8") as handle:
            handle.write("stages: []\n")
        seal(release)
        self.assert_rule(self.scan(), "R5")

    def test_yaml_recursive_alias_is_rejected_without_recursing(self):
        release = self.fixture.workflow()
        (release / "workflow.yaml").write_text(
            "schema: ai-workflow-definition/v1\nid: alpha\nversion: 1.0.0\n"
            "stages: &cycle\n  - *cycle\n", encoding="utf-8")
        seal(release)
        self.assert_rule(self.scan(), "R5")

    def test_stage_cycle_is_rejected(self):
        release = self.fixture.workflow()
        (release / "workflow.yaml").write_text(
            "schema: ai-workflow-definition/v1\nid: alpha\nversion: 1.0.0\nstages:\n"
            "  - id: first\n    workers: []\n    dependsOn: [second]\n"
            "  - id: second\n    workers: []\n    dependsOn: [first]\n", encoding="utf-8")
        seal(release)
        self.assert_rule(self.scan(), "R5")

    def test_schema_invalid_and_legacy_placeholder_are_different_severities(self):
        release = self.fixture.workflow()
        write_json(release / "schemas" / "input.schema.json", {"type": "not-a-json-schema-type"})
        write_json(release / "schemas" / "output.schema.json", {})
        seal(release)
        report = self.scan()
        self.assert_rule(report, "R9", "error")
        self.assert_rule(report, "R9", "warning")

    def test_registry_paths_reject_parent_and_windows_absolute_forms(self):
        """`entry.path` locates the resource root and keeps the old traversal guards."""
        for bad_path in ("../escape", r"..\escape",
                         "C:/escape", r"C:\escape",
                         r"\\server\share"):
            with self.subTest(path=bad_path):
                self.fixture.tool_registry["workflows"] = [
                    {"id": "escape", "path": bad_path, "enabled": True}]
                self.fixture.save_registries()
                report = self.scan()
                self.assert_rule(report, "R1")
                self.assertEqual(report["decision"]["status"], "blocked")

    def test_checksum_path_cannot_escape_release(self):
        release = self.fixture.workflow()
        outside = self.fixture.root / "outside.txt"
        outside.write_text("external sentinel\n", encoding="utf-8")
        digest = hashlib.sha256(outside.read_bytes()).hexdigest()
        sums = release / "SHA256SUMS"
        with sums.open("a", encoding="utf-8") as handle:
            handle.write(f"{digest}  ../../../../outside.txt\n")
        self.assert_rule(self.scan(), "R3")
        self.assertEqual(outside.read_text(encoding="utf-8"), "external sentinel\n")

    def test_registry_junction_cannot_escape_shared_root(self):
        outside = self.fixture.root / "external"
        outside.mkdir()
        write_json(outside / "manifest.json", {
            "schema": "ai-workflow/v1", "id": "escaped", "version": "1.0.0",
        })
        self.directory_link(self.fixture.tool / "escaped", outside)
        self.fixture.tool_registry["workflows"].append({
            "id": "escaped", "enabled": True,
        })
        self.fixture.save_registries()
        self.assert_rule(self.scan(), "R1")

    def test_shared_repository_root_cannot_be_a_junction(self):
        alias = self.fixture.root / "tool-alias"
        self.directory_link(alias, self.fixture.tool)
        report = repo_lint.scan(alias, self.fixture.agent)
        self.assert_rule(report, "R1")
        self.assertEqual(report["decision"]["status"], "blocked")

    def test_published_cache_is_reported_even_when_in_checksum_list(self):
        release = self.fixture.workflow()
        (release / "__pycache__").mkdir()
        (release / "__pycache__" / "module.pyc").write_bytes(b"fixture cache")
        seal(release)
        self.assert_rule(self.scan(), "R11")

    def test_missing_exact_locked_workflow_version_is_reported(self):
        """Map 78 P4: ai-tool-lock/v3 rejects unregistered workflow id and legacy v2 dict."""
        self.fixture.workflow()
        self.fixture.expert(workflows=["alpha"], locks=["ghost-workflow"])
        self.assert_rule(self.scan(), "R12")

    def test_allowed_workflow_requires_tool_lock_coverage(self):
        """Map 78 P4: ai-tool-lock/v2 dict is rejected as tool-lock-schema."""
        self.fixture.workflow()
        self.fixture.expert(workflows=["alpha"], locks={"alpha": "1.0.0"}, lock_schema="ai-tool-lock/v2")
        self.assert_rule(self.scan(), "R12")

    def test_floating_tool_lock_is_rejected(self):
        """Map 78 P4: ai-tool-lock/v3 rejects non-id strings (e.g. 'alpha@current')."""
        self.fixture.workflow()
        self.fixture.expert(workflows=["alpha"], locks=["alpha@current"])
        self.assert_rule(self.scan(), "R12")

    def test_catalog_skill_is_discovered_and_exact_lock_is_accepted(self):
        self.fixture.skill()
        self.fixture.expert(skills=["fixture-skill"])
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.assertEqual(report["summary"]["resourceCount"], 2)

    def test_missing_exact_skill_version_is_reported(self):
        self.fixture.skill()
        self.fixture.expert(skills=["ghost-skill"])
        self.assert_rule(self.scan("agent:expert@1.0.0"), "R12")

    def test_conflicting_packs_block_only_the_combined_dependency_closure(self):
        self.fixture.pack("pack-a", conflicts=["pack-b"])
        self.fixture.pack("pack-b")
        self.assertEqual(self.scan()["summary"]["errors"], 0)
        self.fixture.expert(packs=["pack-a", "pack-b"])
        self.assertEqual(self.scan("agent:expert@1.0.0")["summary"]["errors"], 0)

    def test_unpinned_pack_requires_consuming_skill_lock(self):
        """Map 78 P4: pack skillIds-only passes; retired skillVersions/pinning fail R12."""
        self.fixture.skill()
        pack = self.fixture.pack("selector-pack")
        self.mutate_json(pack / "manifest.json", lambda data: data.update(skillIds=["fixture-skill"]))
        report = self.scan()
        self.assertEqual(report["summary"]["errors"], 0, report["findings"])
        self.mutate_json(pack / "manifest.json", lambda data: data.update(skillVersions={"fixture-skill": "1.0.0"}))
        self.assertTrue(any(f["code"] == "pack-legacy-field" for f in self.scan()["findings"]))

    def test_agent_must_authorize_transitive_workflow_dependency(self):
        """Map 78 P4: non-empty manifest.dependencies on non-engine workflows is retired (R12 error)."""
        self.fixture.workflow("beta")
        self.fixture.workflow("alpha", dependencies={"workflows": {"beta": "1.0.0"}})
        report = self.scan()
        self.assertTrue(any(f["code"] == "legacy-dependencies-nonempty" for f in report["findings"]))

    def test_selection_is_not_blocked_by_unrelated_invalid_resource(self):
        self.fixture.workflow("alpha")
        release = self.fixture.workflow("legacy")
        self.mutate_json(release / "manifest.json", lambda data: data.update(schema="ai-workflow/v999"))
        self.assertGreater(self.scan()["summary"]["errors"], 0)
        report = self.scan("workflow:alpha@1.0.0")
        self.assertEqual(report["decision"]["blockingFindings"], [], report["findings"])
        self.assertEqual(report["decision"]["scope"], "selection")
        self.assertEqual(report["decision"]["status"], "static-pass")

    def test_selection_skips_unrelated_release_integrity_walk(self):
        self.fixture.workflow("alpha")
        unrelated = self.fixture.workflow("legacy")
        (unrelated / "unlisted.txt").write_text("unrelated integrity defect\n", encoding="utf-8")

        full = self.scan()
        selected = self.scan("workflow:alpha@1.0.0")

        self.assert_rule(full, "R3")
        self.assertFalse(
            any(item["rule"] == "R3" and item["id"] == "legacy" for item in selected["findings"]),
            selected["findings"],
        )
        self.assertEqual(selected["summary"]["resourceCount"], 1)
        self.assertLess(selected["summary"]["checkedFiles"], full["summary"]["checkedFiles"])
        self.assertEqual(selected["decision"]["status"], "static-pass", selected["findings"])

    def test_selection_reports_unrelated_manifest_identity_guard_as_preexisting(self):
        self.fixture.workflow("alpha")
        unrelated = self.fixture.workflow("legacy")
        self.mutate_json(unrelated / "manifest.json", lambda data: data.update(id="forged"))

        report = self.scan("workflow:alpha@1.0.0")

        self.assert_rule(report, "R2")
        self.assertEqual(report["decision"]["blockingFindings"], [], report["findings"])
        self.assertEqual(report["decision"]["status"], "static-pass")
        self.assertTrue(
            any(item["rule"] == "R2" and item["id"] == "legacy"
                and item["code"] == "manifest-mismatch" for item in report["decision"]["preExisting"]),
            report["decision"]["preExisting"],
        )

    def test_selection_reports_unrelated_workflow_definition_guard_as_preexisting(self):
        self.fixture.workflow("alpha")
        unrelated = self.fixture.workflow("legacy")
        (unrelated / "workflow.yaml").write_text(
            "schema: ai-workflow-definition/v1\nid: forged\nversion: 1.0.0\nstages: []\n",
            encoding="utf-8",
        )
        seal(unrelated)

        report = self.scan("workflow:alpha@1.0.0")

        self.assert_rule(report, "R2")
        self.assertEqual(report["decision"]["blockingFindings"], [], report["findings"])
        self.assertEqual(report["decision"]["status"], "static-pass")
        self.assertTrue(
            any(item["rule"] == "R2" and item["id"] == "legacy"
                and item["code"] == "definition-mismatch" for item in report["decision"]["preExisting"]),
            report["decision"]["preExisting"],
        )

    def test_definition_version_label_is_not_identity_drift(self):
        """Map 3 / 1A: manifest.version is a label; only the definition id is an identity guard."""
        self.fixture.workflow("alpha")
        unrelated = self.fixture.workflow("legacy")
        (unrelated / "workflow.yaml").write_text(
            "schema: ai-workflow-definition/v1\nid: legacy\nversion: 9.9.9\nstages: []\n",
            encoding="utf-8",
        )
        seal(unrelated)

        report = self.scan("workflow:alpha@1.0.0")

        self.assertFalse(
            [item for item in report["findings"] if item["rule"] == "R2"],
            report["findings"],
        )
        self.assertEqual(report["decision"]["status"], "static-pass", report["findings"])

    def test_selection_blocks_when_the_candidate_itself_carries_r2(self):
        release = self.fixture.workflow("alpha")
        self.mutate_json(release / "manifest.json", lambda data: data.update(id="forged"))

        report = self.scan("workflow:alpha@1.0.0")

        self.assertEqual(report["decision"]["status"], "blocked")
        self.assertTrue(
            any(item["rule"] == "R2" and item["id"] == "alpha"
                for item in report["decision"]["blockingFindings"]),
            report["decision"]["blockingFindings"],
        )
        self.assertEqual(report["decision"]["preExisting"], [])

    def test_tool_selection_accepts_a_tools_section_resource(self):
        self.fixture.tool_resource("kernel")

        report = self.scan("tool:kernel@1.0.0")

        self.assertEqual(report["decision"]["scope"], "selection")
        self.assertEqual(report["decision"]["status"], "static-pass", report["findings"])
        self.assertEqual(report["summary"]["resourceCount"], 1)

    def test_governance_section_entry_resolves_to_its_resource_root(self):
        """Map 3 / 1A: the governance pointer-schema check is retired; the section still registers
        the resource and a stray pointer no longer decides anything."""
        self.fixture.tool_resource("ops", section="governance")
        ok = self.scan("tool:ops@1.0.0")
        self.assertEqual(ok["decision"]["status"], "static-pass", ok["findings"])

        write_json(self.fixture.tool / "ops" / "current.json", {
            "schema": "ai-tool-pointer/v1", "id": "ops", "version": "1.0.0",
            "hashManifest": "SHA256SUMS"})
        seal(self.fixture.tool / "ops")
        after = self.scan("tool:ops@1.0.0")

        self.assertEqual(after["decision"]["status"], "static-pass", after["findings"])
        self.assertFalse(
            [item for item in after["findings"] if item["code"] == "pointer-mismatch"],
            after["findings"],
        )

    def test_scanner_resolves_a_root_without_a_registry_scan(self):
        """Map 3/78: flat root resolves directly without discover() or registry scan."""
        self.fixture.workflow("alpha")

        scanner = repo_lint.Scanner(self.fixture.tool, self.fixture.agent)
        scanner.release("workflow", "alpha", "1.0.0")

        errors = [finding for finding in scanner.findings if finding["severity"] == "error"]
        self.assertEqual(errors, [], errors)
        self.assertTrue(scanner.resources[("workflow", "alpha", "1.0.0")]["path"])
        self.assertEqual(scanner.closure(("workflow", "alpha", "1.0.0")),
                         {("workflow", "alpha", "1.0.0")})

    def test_scanner_rejects_a_missing_root_and_a_label_mismatch_without_discovery(self):
        scanner = repo_lint.Scanner(self.fixture.tool, self.fixture.agent)
        scanner.release("workflow", "ghost", "1.0.0")
        self.assertFalse(Path(scanner.resources[("workflow", "ghost", "1.0.0")]["path"]).is_dir())
        self.assertTrue([finding for finding in scanner.findings
                         if finding["severity"] == "error" and finding["code"] == "missing-file"])

        self.fixture.workflow("alpha")
        mismatch = repo_lint.Scanner(self.fixture.tool, self.fixture.agent)
        mismatch.release("workflow", "alpha", "9.9.9")
        self.assertTrue([finding for finding in mismatch.findings
                         if finding["code"] == "manifest-mismatch"])

    def test_tool_new_release_requires_source_json(self):
        self.fixture.tool_resource("kernel", source=False)
        target = self.fixture.root / "tool-new-release.json"

        result = self.cli("--select", "tool:kernel@1.0.0",
                          "--new-release", "tool:kernel@1.0.0", "--report", target)

        self.assertEqual(result.returncode, 1, result.stderr + result.stdout)
        report = json.loads(target.read_text(encoding="utf-8"))
        self.assertTrue(
            any(item["rule"] == "R16" and item["code"] == "new-release-source-missing"
                for item in report["decision"]["blockingFindings"]),
            report["decision"]["blockingFindings"],
        )

    def test_cli_exit_codes_for_clean_warning_and_error(self):
        target = self.fixture.root / "report.json"
        clean = self.cli("--report", target)
        self.assertEqual(clean.returncode, 0, clean.stderr + clean.stdout)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["summary"]["exitCode"], 0)
        release = self.fixture.workflow()
        write_json(release / "schemas" / "output.schema.json", {})
        seal(release)
        warning_target = self.fixture.root / "warning-report.json"
        warning = self.cli("--report", warning_target)
        # 0.3.0 runner policy: warnings do not fail the process; only blockers do.
        self.assertEqual(warning.returncode, 0, warning.stderr + warning.stdout)
        report = json.loads(warning_target.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["exitCode"], 2)
        self.assertEqual(report["processExitPolicy"], "blockers-only")
        self.mutate_json(release / "manifest.json", lambda data: data.update(schema="ai-workflow/v999"))
        error = self.cli("--report", self.fixture.root / "error-report.json")
        self.assertEqual(error.returncode, 1, error.stderr + error.stdout)

    def test_cli_refuses_reports_within_shared_repositories(self):
        for root in (self.fixture.tool, self.fixture.agent):
            with self.subTest(root=root):
                target = root / "generated-report.json"
                result = self.cli("--report", target)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(target.exists(), result.stderr + result.stdout)
        safe_json = self.fixture.root / "safe-report.json"
        markdown = self.fixture.tool / "generated-report.md"
        result = self.cli("--report", safe_json, "--markdown", markdown)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(markdown.exists())

    def test_cli_rejects_report_junction_pointing_into_shared_repository(self):
        alias = self.fixture.root / "report-alias"
        self.directory_link(alias, self.fixture.tool)
        result = self.cli("--report", alias / "generated.json")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.fixture.tool / "generated.json").exists())

    def test_shipped_schemas_parse_and_report_satisfies_output_contract(self):
        root = SCRIPT.resolve().parents[1]
        for path in (root / 'schemas').glob('*.schema.json'):
            schema = repo_lint.read_json(path)
            repo_lint.jsonschema.Draft202012Validator.check_schema(schema)
        report = self.scan()
        # main() enriches the scanner report with the runner-facing fields; simulate them here.
        report["scope"] = "snapshot"
        report["processExitPolicy"] = "blockers-only"
        report["sharedWriteProbe"] = {"applied": False}
        repo_lint.jsonschema.validate(report, repo_lint.read_json(root / 'schemas' / 'output.schema.json'))

    def test_cli_rejects_duplicate_output_paths_before_writing(self):
        target = self.fixture.root / 'duplicate-output.json'
        result = self.cli('--report', target, '--markdown', target)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(target.exists())


class R17InjectionBudgetTests(unittest.TestCase):
    """The delivered-context budget: what the runner would put in the window, per scenario."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.fixture = RepositoryFixture(Path(self.temp.name))

    def scan(self):
        return repo_lint.scan(self.fixture.tool, self.fixture.agent)

    def mutate_json(self, path, operation, reseal=True):
        data = json.loads(path.read_text(encoding='utf-8'))
        operation(data)
        write_json(path, data)
        if reseal:
            seal(path.parent)

    def codes(self, report, severity=None):
        return {(item['code'], item['severity']) for item in report['findings']
                if item['rule'] == 'R17' and severity is None or
                (item['rule'] == 'R17' and severity and item['severity'] == severity)}

    def big_skill(self, resource_id='big-card', characters=55_000) -> Path:
        release = self.fixture.skill(resource_id)
        (release / 'SKILL.md').write_text('# card\n' + 'x' * characters, encoding='utf-8')
        seal(release)
        return release

    def v3_workflow(self, declared, scenarios, prompt_stages=3, resource_id='alpha') -> Path:
        release = self.fixture.workflow(resource_id=resource_id, schema='ai-workflow/v2',
                                        dependencies={'skills': {name: '1.0.0' for name in declared}})
        stages = [{'id': 's%d' % index, 'action': 'prompt', 'worker': 'reviewer',
                   'promptRef': 'workflow.md#stage:s%d' % index} for index in range(prompt_stages)]
        default = sorted(scenarios)[0]
        write_json(release / 'workflow.yaml', {
            'schema': 'ai-workflow-definition/v3', 'id': resource_id, 'version': '1.0.0',
            'mode': 'pipeline', 'maxParallel': 1, 'roles': ['reviewer'],
            'requiredStages': [stages[0]['id']], 'stages': stages,
            'defaultScenario': default, 'scenarios': scenarios,
        })
        (release / 'workflow.md').write_text(''.join(
            '<!-- stage:%s -->\nDo the stage.\n<!-- /stage:%s -->\n' % (stage['id'], stage['id'])
            for stage in stages), encoding='utf-8')
        seal(release)
        return release

    def expert(self, packs=None, skills=None, profile=None) -> Path:
        release = self.fixture.agent / 'expert'
        if not release.is_dir():
            release = self.fixture.expert(workflows=['alpha'], locks={'alpha': '1.0.0'},
                                          packs=packs, skills=skills)
        def configure(data):
            lock = json.loads((release / 'tool-lock.json').read_text(encoding='utf-8'))
            lock['packs'] = dict(packs or {})
            lock['skills'] = dict(skills or {})
            write_json(release / 'tool-lock.json', lock)
            if profile is not None:
                data['windowProfile'] = profile
        self.mutate_json(release / 'manifest.json', configure)
        return release

    def test_pinned_pack_that_crosses_the_cap_blocks(self):
        """Map 78: self-contained agent budget checks bundled skills inside agent/<id>/."""
        self.big_skill()
        self.v3_workflow(['big-card'], {'named': {'skills': ['big-card@1.0.0']}})
        expert = self.expert()
        bs = expert / 'skills' / 'big-card'
        bs.mkdir(parents=True, exist_ok=True)
        write_json(bs / 'manifest.json', {'schema': 'ai-skill/v1', 'id': 'big-card', 'entry': 'SKILL.md'})
        (bs / 'SKILL.md').write_text('# card\n' + 'x' * 180000, encoding='utf-8')
        seal(bs)
        write_json(expert / 'workflow' / 'manifest.json', {
            'schema': 'ai-workflow/v2', 'id': 'alpha', 'entry': 'workflow.yaml',
            'inputSchema': 'schemas/input.schema.json', 'outputSchema': 'schemas/output.schema.json',
            'permissions': {'filesystem': 'read-only', 'network': 'deny', 'process': 'deny'},
            'dependencies': {}, 'integrity': {'sha256Manifest': 'SHA256SUMS'},
        })
        write_json(expert / 'workflow' / 'workflow.yaml', {
            'schema': 'ai-workflow-definition/v3', 'id': 'alpha', 'version': '1.0.0',
            'mode': 'pipeline', 'maxParallel': 1, 'roles': ['reviewer'],
            'requiredStages': ['s0'], 'defaultScenario': 'named',
            'scenarios': {'named': {'skills': ['big-card']}},
            'stages': [{'id': 's0', 'action': 'prompt', 'worker': 'reviewer', 'promptRef': 'workflow.md#stage:s0'}],
        })
        (expert / 'workflow' / 'workflow.md').write_text('<!-- stage:s0 -->\nDo.\n<!-- /stage:s0 -->\n', encoding='utf-8')
        seal(expert / 'workflow')
        seal(expert)
        self.fixture._sync_sha('agent', 'expert', expert)
        report = self.scan()
        self.assertIn(('injection-budget-exceeded', 'error'), self.codes(report))

    def test_pinned_pack_that_still_fits_is_a_warning_not_a_blocker(self):
        expert = self.expert()
        self.assertNotIn(('injection-budget-exceeded', 'error'), self.codes(self.scan()))

    def test_window_profile_raises_the_cap_for_the_same_bytes(self):
        expert = self.expert()
        self.assertNotIn(('injection-budget-exceeded', 'error'), self.codes(self.scan()))
        self.mutate_json(expert / 'manifest.json', lambda d: d.update(windowProfile='1m'))
        self.assertNotIn(('injection-budget-exceeded', 'error'), self.codes(self.scan()))

    def test_scenario_that_names_no_skills_is_blamed_for_the_full_delivery(self):
        expert = self.expert()
        bs = expert / 'skills' / 'big-card'
        bs.mkdir(parents=True, exist_ok=True)
        write_json(bs / 'manifest.json', {'schema': 'ai-skill/v1', 'id': 'big-card', 'entry': 'SKILL.md'})
        (bs / 'SKILL.md').write_text('# card\n' + 'x' * 180000, encoding='utf-8')
        seal(bs)
        write_json(expert / 'workflow' / 'workflow.yaml', {
            'schema': 'ai-workflow-definition/v3', 'id': 'alpha', 'version': '1.0.0',
            'mode': 'pipeline', 'maxParallel': 1, 'roles': ['reviewer'],
            'requiredStages': ['s0'], 'defaultScenario': 'empty',
            'scenarios': {'empty': {}, 'named': {'skills': ['big-card']}},
            'stages': [{'id': 's0', 'action': 'prompt', 'worker': 'reviewer', 'promptRef': 'workflow.md#stage:s0'}],
        })
        (expert / 'workflow' / 'workflow.md').write_text('<!-- stage:s0 -->\nDo.\n<!-- /stage:s0 -->\n', encoding='utf-8')
        seal(expert / 'workflow')
        seal(expert)
        self.fixture._sync_sha('agent', 'expert', expert)
        report = self.scan()
        self.assertIn(('injection-budget-exceeded', 'error'), self.codes(report))

    def test_unknown_window_profile_is_rejected_rather_than_defaulted(self):
        self.expert(profile='4m')
        self.assertIn(('content-budget-unresolved', 'error'), self.codes(self.scan()))

    def test_token_measure_is_a_declared_formula_not_a_tokenizer_claim(self):
        ascii_only = repo_lint.estimate_context_tokens('a' * 3600)
        cjk = repo_lint.estimate_context_tokens('文' * 3600)
        self.assertEqual(ascii_only, 1000)
        self.assertEqual(cjk, 3960)
        self.assertEqual(repo_lint.estimate_context_tokens(''), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
