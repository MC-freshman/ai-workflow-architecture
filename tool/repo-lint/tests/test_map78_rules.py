# -*- coding: utf-8 -*-
"""Map 78 rule tests: R3 exact exemption, R12 v3/enabled, R18 D1-D7 & anti-self-destruction, R19, R20."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "repo_lint.py"
SPEC = importlib.util.spec_from_file_location("repo_lint_map78", SCRIPT)
repo_lint = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = repo_lint
SPEC.loader.exec_module(repo_lint)

REAL_ROOT = Path(__file__).resolve().parents[3]


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def _seal(root: Path, exclude: tuple[str, ...] = ()) -> str:
    excl = {"SHA256SUMS"} | set(exclude)
    lines = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
            continue
        rel = p.relative_to(root).as_posix()
        if rel in excl:
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        lines.append(f"{h}  {rel}")
    sums = root / "SHA256SUMS"
    with open(sums, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + ("\n" if lines else ""))
    return hashlib.sha256(sums.read_bytes()).hexdigest()


def _minimal_schemas(dst: Path) -> None:
    src = REAL_ROOT / "tool" / "team-group" / "schemas"
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.glob("*.json"):
        (dst / p.name).write_bytes(p.read_bytes())


class Map78RulesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="map78-lint-")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tool = self.root / "tool"
        self.agent = self.root / "agent"
        self.tool.mkdir()
        self.agent.mkdir()
        _write_json(self.tool / "registry.json", {
            "schema": "ai-tool-registry/v2", "version": 1,
            "workflows": [], "packs": [], "skills": [], "tools": [],
        })
        _write_json(self.agent / "registry.json", {
            "schema": "ai-agent-registry/v2", "version": 1, "agents": [],
        })

    def _scan(self):
        return repo_lint.scan(self.tool, self.agent)

    def _codes(self, report, rule=None):
        return [
            (f["rule"], f["code"], f["severity"])
            for f in report["findings"]
            if rule is None or f["rule"] == rule
        ]

    def _make_tool(self, tid: str, extra_files: dict[str, str] | None = None, seal_exclude=()) -> str:
        tdir = self.tool / tid
        tdir.mkdir(parents=True, exist_ok=True)
        _write_json(tdir / "manifest.json", {
            "schema": "ai-tool/v1", "id": tid, "displayName": tid,
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        for rel, body in (extra_files or {}).items():
            p = tdir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(body)
        fp = _seal(tdir, exclude=seal_exclude)
        reg = json.loads((self.tool / "registry.json").read_text(encoding="utf-8"))
        reg["tools"].append({"id": tid, "path": tid, "state": "active", "kind": "tool", "enabled": True, "sha256": fp[:12]})
        _write_json(self.tool / "registry.json", reg)
        return fp

    def _make_skill(self, sid: str, state: str = "active", include_enabled: bool = False, register: bool = True) -> Path:
        sdir = self.tool / "skills" / sid
        sdir.mkdir(parents=True, exist_ok=True)
        _write_json(sdir / "manifest.json", {
            "schema": "ai-skill/v1", "id": sid, "kind": "atomic", "category": "skill",
            "entry": "SKILL.md", "input": {"type": "text"}, "output": {"type": "text"},
            "permissions": ["read-project"], "requires": [], "conflicts": [],
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        with open(sdir / "SKILL.md", "w", encoding="utf-8", newline="\n") as f:
            f.write("# " + sid + "\nMinimal skill.\n")
        fp = _seal(sdir)
        if register:
            row = {"id": sid, "path": f"skills/{sid}", "state": state, "sha256": fp[:12]}
            if include_enabled:
                row["enabled"] = True
            reg = json.loads((self.tool / "registry.json").read_text(encoding="utf-8"))
            reg["skills"].append(row)
            _write_json(self.tool / "registry.json", reg)
        return sdir

    def _make_agent(self, aid: str, tool_lock: dict | None = None, state: str = "active", enabled: bool = True) -> Path:
        adir = self.agent / aid
        (adir / "workflow").mkdir(parents=True, exist_ok=True)
        _write_json(adir / "manifest.json", {
            "schema": "ai-agent/v2", "id": aid, "displayName": aid, "role": "tester",
            "prompt": "prompt.md", "runnerWorkflow": aid, "toolLock": "tool-lock.json",
            "policies": [], "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        with open(adir / "prompt.md", "w", encoding="utf-8", newline="\n") as f:
            f.write("# " + aid + "\n")
        _write_json(adir / "workflow" / "manifest.json", {
            "schema": "ai-workflow/v1", "id": aid, "displayName": aid, "entry": "workflow.yaml",
            "inputSchema": "schemas/input.schema.json", "outputSchema": "schemas/output.schema.json",
            "permissions": {"filesystem": "read-only", "network": "deny", "process": "deny"},
            "dependencies": {}, "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        with open(adir / "workflow" / "workflow.yaml", "w", encoding="utf-8", newline="\n") as f:
            f.write(f"schema: ai-workflow-definition/v1\nid: {aid}\nstages:\n  - id: s1\n    mode: serial\n    workers: []\n")
        for n in ("input", "output"):
            _write_json(adir / "workflow" / "schemas" / f"{n}.schema.json", {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "type": "object", "properties": {"v": {"type": "string"}}, "additionalProperties": False,
            })
        if tool_lock is not None:
            _write_json(adir / "tool-lock.json", tool_lock)
        _seal(adir / "workflow")
        fp = _seal(adir)
        reg = json.loads((self.agent / "registry.json").read_text(encoding="utf-8"))
        reg["agents"].append({"id": aid, "path": aid, "state": state, "enabled": enabled, "sha256": fp[:12]})
        _write_json(self.agent / "registry.json", reg)
        return adir

    def test_r3_exact_exemption_only_allows_team_group_registry(self):
        self._make_tool(
            "team-group",
            extra_files={"registry.json": json.dumps({"schema": "ai-team-registry/v1", "teams": []}) + "\n"},
            seal_exclude=("registry.json",),
        )
        _minimal_schemas(self.tool / "team-group" / "schemas")
        _seal(self.tool / "team-group", exclude=("registry.json",))
        reg = json.loads((self.tool / "registry.json").read_text(encoding="utf-8"))
        reg["tools"][0]["sha256"] = hashlib.sha256((self.tool / "team-group" / "SHA256SUMS").read_bytes()).hexdigest()[:12]
        _write_json(self.tool / "registry.json", reg)
        self._make_tool("other-tool", extra_files={"registry.json": "{}\n"}, seal_exclude=("registry.json",))

        report = self._scan()
        r3_unlisted = [f for f in report["findings"] if f["rule"] == "R3" and f["code"] == "unlisted-file"]
        self.assertEqual(len(r3_unlisted), 1)
        self.assertIn("other-tool", r3_unlisted[0]["path"])
        self.assertFalse(any("team-group" in f["path"] for f in r3_unlisted))

    def test_r18_forbids_sealing_team_group_registry_and_team_in_tool_workflows(self):
        self._make_tool(
            "team-group",
            extra_files={"registry.json": json.dumps({"schema": "ai-team-registry/v1", "teams": []}) + "\n"},
            seal_exclude=(),
        )
        reg = json.loads((self.tool / "registry.json").read_text(encoding="utf-8"))
        reg["workflows"].append({"id": "team-demo", "path": "team-demo", "state": "active", "enabled": True})
        _write_json(self.tool / "registry.json", reg)
        (self.tool / "team-orphan").mkdir()

        report = self._scan()
        r18_codes = {c for _, c, _ in self._codes(report, "R18")}
        self.assertIn("REGISTRY_INCONSISTENT", r18_codes)
        self.assertIn("team-in-tool-workflows", r18_codes)
        self.assertIn("unregistered-team-root", r18_codes)

    def test_r18_temporary_requires_enabled_true_and_source_id(self):
        self._make_tool("team-group", seal_exclude=("registry.json",))
        _minimal_schemas(self.tool / "team-group" / "schemas")
        _seal(self.tool / "team-group", exclude=("registry.json",))
        reg = json.loads((self.tool / "registry.json").read_text(encoding="utf-8"))
        reg["tools"][0]["sha256"] = hashlib.sha256((self.tool / "team-group" / "SHA256SUMS").read_bytes()).hexdigest()[:12]
        _write_json(self.tool / "registry.json", reg)
        _write_json(self.tool / "team-group" / "registry.json", {
            "schema": "ai-team-registry/v1",
            "teams": [
                {"id": "team-temp", "path": "team-temp", "sha256": "0" * 12, "state": "temporary", "enabled": False},
            ],
        })
        report = self._scan()
        self.assertTrue(any(c == "team-registry-schema" for _, c, _ in self._codes(report, "R18")))

    def test_r12_tool_lock_v3_checks_pack_enabled_and_allows_skill_without_enabled(self):
        self._make_skill("reg-skill", state="active", include_enabled=False)
        pdir = self.tool / "packs" / "disabled-pack"
        pdir.mkdir(parents=True, exist_ok=True)
        _write_json(pdir / "manifest.json", {
            "schema": "ai-pack/v1", "id": "disabled-pack", "displayName": "dp",
            "skillIds": ["reg-skill"], "conflicts": [],
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        })
        pfp = _seal(pdir)
        reg = json.loads((self.tool / "registry.json").read_text(encoding="utf-8"))
        reg["packs"].append({"id": "disabled-pack", "path": "packs/disabled-pack", "state": "active", "enabled": False, "sha256": pfp[:12]})
        _write_json(self.tool / "registry.json", reg)

        self._make_agent("tester", tool_lock={
            "schema": "ai-tool-lock/v3",
            "workflows": [],
            "skills": ["reg-skill"],
            "packs": ["disabled-pack"],
            "agents": [],
            "profiles": {},
        })
        report = self._scan()
        r12 = self._codes(report, "R12")
        self.assertTrue(any(c == "disabled-dependency" and s == "error" for _, c, s in r12), r12)
        self.assertFalse(any("reg-skill" in f["message"] for f in report["findings"] if f["rule"] == "R12" and f["severity"] == "error"))

    def test_r19_detects_agent_sha_drift_and_r20_ignores_unregistered_market_skills(self):
        self._make_skill("reg-skill", state="active")
        # Create an unregistered broken market dir that R20 MUST ignore
        market = self.tool / "skills" / "unregistered-market-broken"
        market.mkdir(parents=True, exist_ok=True)
        (market / "manifest.json").write_text("{not-json", encoding="utf-8")

        adir = self._make_agent("demo-agent", tool_lock={
            "schema": "ai-tool-lock/v3", "workflows": [], "skills": [], "packs": [], "agents": [], "profiles": {},
        })
        # Corrupt registry sha256 to verify R19 A7 catches drift
        areg = json.loads((self.agent / "registry.json").read_text(encoding="utf-8"))
        areg["agents"][0]["sha256"] = "0" * 12
        _write_json(self.agent / "registry.json", areg)

        report = self._scan()
        self.assertTrue(any(c == "A7" for _, c, _ in self._codes(report, "R19")))
        self.assertEqual([f for f in report["findings"] if f["rule"] == "R20" and f["severity"] == "error"], [])
        self.assertFalse(any("unregistered-market-broken" in f.get("path", "") for f in report["findings"]))

    def test_manifest_v21_allows_stage_map_peer_lock_tool_lock_and_optional_version(self):
        import jsonschema
        schema_dir = Path(__file__).resolve().parents[1] / "schemas"
        mf_schema = json.loads((schema_dir / "manifest-v2.1.schema.json").read_text(encoding="utf-8"))
        sample_mf = {
            "schema": "ai-workflow/v2.1",
            "id": "team-demo",
            "mode": "pipeline",
            "entry": "workflow.json",
            "stageMap": "stage-map.json",
            "peerLock": "peer-lock.json",
            "toolLock": "tool-lock.json",
            "inputSchema": "schemas/input.schema.json",
            "outputSchema": "schemas/closure.schema.json",
            "permissions": {"filesystem": "project-scoped", "network": "deny", "process": "deny"},
            "dependencies": {},
            "integrity": {"sha256Manifest": "SHA256SUMS"},
        }
        jsonschema.Draft202012Validator(mf_schema).validate(sample_mf)
        for def_name, def_schema_id in (
            ("workflow-definition-v2.schema.json", "ai-workflow-definition/v2"),
            ("workflow-definition-v3.schema.json", "ai-workflow-definition/v3"),
        ):
            ds = json.loads((schema_dir / def_name).read_text(encoding="utf-8"))
            self.assertNotIn("version", ds.get("required", []))
            self.assertEqual(ds["properties"]["schema"]["const"], def_schema_id)


if __name__ == "__main__":
    unittest.main(verbosity=2)
