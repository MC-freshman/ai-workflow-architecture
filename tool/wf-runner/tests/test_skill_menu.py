# -*- coding: utf-8 -*-
"""Tests for wf-runner Level 1 <available_skills> menu, independent menuMax budget, and release_hash enforcement."""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))
if str(PKG_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(PKG_ROOT / "src"))

import context_budget  # noqa: E402
from engine_src import helpers_context  # noqa: E402
from runtime_core import Rejected  # noqa: E402


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _seal_dir(root: Path) -> str:
    rows = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and p != root / "SHA256SUMS" and "__pycache__" not in p.parts and p.suffix != ".pyc":
            rel = p.relative_to(root).as_posix()
            rows.append(f"{_sha256_bytes(p.read_bytes())}  {rel}")
    data = ("\n".join(rows) + "\n").encode("utf-8")
    (root / "SHA256SUMS").write_bytes(data)
    return _sha256_bytes(data)


def _make_skill(skills_dir: Path, sid: str, skill_md: str, version: str = "1.0.0", seal: bool = True):
    d = skills_dir / sid
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_text(
        json.dumps({"id": sid, "version": version, "entry": "SKILL.md"}),
        encoding="utf-8",
    )
    (d / "SKILL.md").write_text(skill_md, encoding="utf-8")
    pkg_sha = _seal_dir(d) if seal else ""
    return d, pkg_sha, _sha256_bytes((d / "SKILL.md").read_bytes())


class _FakeEngine:
    def __init__(self, agent_root: Path):
        self._agent_root = agent_root

    def resource_root(self, kind, ident):
        if kind == "agent":
            return self._agent_root
        raise AssertionError(f"unexpected resource_root({kind}, {ident})")


class _FakeStore:
    def __init__(self, root: Path):
        self.root = root


class SkillMenuAndBudgetTests(unittest.TestCase):
    def test_independent_menu_does_not_bloat_core_or_break_legacy_policy(self):
        legacy_policy = dict(context_budget.DEFAULT, coreSkill="core-sk")
        self.assertNotIn("menuMax", legacy_policy)
        # Head + coreSkill sits right under coreMax=2500
        head = "头" * 1000
        core = "核" * 1000
        menu = "<available_skills>" + ("菜" * 1200) + "</available_skills>"
        rep = context_budget.evaluate(head, {"core-sk": core}, [{"id": "WORK", "action": "prompt", "prompt": "run"}], policy=legacy_policy, window_tokens=256000, menu=menu)
        self.assertTrue(rep["pass"], rep["failures"])
        self.assertEqual(rep["coreTokens"], context_budget.estimate(head + "\n\n" + core))
        self.assertEqual(rep["menuTokens"], context_budget.estimate(menu))
        self.assertEqual(rep["menuMax"], context_budget.DEFAULT_MENU_MAX)
        self.assertGreater(rep["stageReadings"][0]["fixedTokens"], rep["coreTokens"])

        # Menu exceeding default menuMax=2500 fails closed with menu-cap
        big_menu = "超" * 2600
        rep_big = context_budget.evaluate(head, {"core-sk": core}, [{"id": "WORK", "action": "prompt", "prompt": "run"}], policy=legacy_policy, window_tokens=256000, menu=big_menu)
        self.assertFalse(rep_big["pass"])
        self.assertIn("menu-cap", rep_big["failures"])

        # Policy trying to weaken menuMax (>2500) raises ValueError
        bad_pol = dict(legacy_policy, menuMax=3000)
        with self.assertRaises(ValueError):
            context_budget.evaluate(head, {"core-sk": core}, [{"id": "WORK", "action": "prompt", "prompt": "run"}], policy=bad_pol, window_tokens=256000)

    def test_menu_snapshot_render_skip_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            agent_root = root / "agent-a"
            skills_dir = agent_root / "skills"
            _make_skill(
                skills_dir, "matt-proto",
                "---\nname: proto-display\ndescription: Prototype workflow\n---\nBody text for prototype skill.\n",
            )
            _make_skill(
                skills_dir, "explicit-sk",
                "---\nname: explicit-only\ndescription: Manual setup skill\ndisable-model-invocation: true\n---\nSetup body.\n",
            )
            _make_skill(skills_dir, "companion-doc", "# No frontmatter companion doc\n")
            _make_skill(skills_dir, "unsealed-sk", "---\nname: x\ndescription: y\n---\nno seal\n", seal=False)

            lock = {"selection": {"agent": "agent:agent-a", "workflow": "workflow:wf", "runner": "runner:wf-runner", "environment": []}, "execution": {}}
            # Monkeypatch _agent_root_for_lock via helpers_plan
            import engine_src.helpers_plan as hp
            orig = hp._agent_root_for_lock
            hp._agent_root_for_lock = lambda eng, lk, ident: agent_root
            try:
                eng = _FakeEngine(agent_root)
                res = helpers_context.build_menu_snapshot(eng, lock)
                self.assertIsNotNone(res)
                ids = [r["id"] for r in res["snapshot"]["skills"]]
                self.assertEqual(ids, ["explicit-sk", "matt-proto"])
                skipped_map = {r["id"]: r["reason"] for r in res["skipped"]}
                self.assertEqual(skipped_map["companion-doc"], "non-entry-missing-name-or-description")
                self.assertEqual(skipped_map["unsealed-sk"], "missing-sha256sums")

                run_dir = root / "run1"
                (run_dir / "catalog").mkdir(parents=True)
                snap_path = run_dir / "catalog" / "menu-snapshot.json"
                snap_path.write_text(json.dumps(res["snapshot"], ensure_ascii=False), encoding="utf-8")
                lock["execution"]["catalogSha256"] = _sha256_bytes(snap_path.read_bytes())

                xml = helpers_context.menu_document_for_lock(_FakeStore(run_dir), lock, eng)
                self.assertIn('<available_skills base="' + skills_dir.resolve().as_posix() + '" paths="relative-to-base">', xml)
                self.assertIn("<id>matt-proto</id>", xml)
                self.assertIn("<name>proto-display</name>", xml)
                self.assertIn("<dir>matt-proto</dir>", xml)
                self.assertIn("<path>matt-proto/SKILL.md</path>", xml)
                self.assertIn('model-invocable="false"', xml)
                # Ensure full skills_dir appears exactly once (root base attr), not repeated per skill
                self.assertEqual(xml.count(skills_dir.resolve().as_posix()), 1)
                import xml.etree.ElementTree as ET
                ET.fromstring(xml)
                # Ensure snapshot itself carries zero host absolute paths
                self.assertNotIn(str(root), snap_path.read_text(encoding="utf-8"))

                # Tamper SKILL.md -> INTEGRITY_MISMATCH via release_hash
                (skills_dir / "matt-proto" / "SKILL.md").write_text("tampered!\n", encoding="utf-8")
                with self.assertRaises(Rejected) as ctx:
                    helpers_context.menu_document_for_lock(_FakeStore(run_dir), lock, eng)
                self.assertEqual(ctx.exception.code, "INTEGRITY_MISMATCH")

                # Re-seal and drop unlisted file -> INTEGRITY_MISMATCH
                _seal_dir(skills_dir / "matt-proto")
                (skills_dir / "matt-proto" / "sneaky.txt").write_text("extra\n", encoding="utf-8")
                with self.assertRaises(Rejected) as ctx2:
                    helpers_context.menu_document_for_lock(_FakeStore(run_dir), lock, eng)
                self.assertEqual(ctx2.exception.code, "INTEGRITY_MISMATCH")
            finally:
                hp._agent_root_for_lock = orig

    def test_menu_xml_base_factoring_is_path_length_insensitive(self):
        import xml.etree.ElementTree as ET
        import engine_src.helpers_plan as hp
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            short_agent = root / "a"
            deep_agent = root / "very-long-workspace-root-segment" / "team-R&D" / "platform-workbuddy" / "runtime" / "store" / "items" / "workflow" / "team-sw-dev" / ("b" * 64) / "agents" / "software-engineer"
            for ag_root in (short_agent, deep_agent):
                for i in range(13):
                    sid = f"skill-sample-{i:02d}"
                    _make_skill(
                        ag_root / "skills", sid,
                        f"---\nname: {sid}\ndescription: Sample description for testing skill menu token growth {i}.\n---\nBody {i}.\n",
                    )
            orig = hp._agent_root_for_lock
            try:
                totals = {}
                for label, ag_root in (("short", short_agent), ("deep", deep_agent)):
                    hp._agent_root_for_lock = lambda eng, lk, ident, r=ag_root: r
                    lock = {"selection": {"agent": "agent:software-engineer", "workflow": "workflow:wf", "runner": "runner:wf-runner", "environment": []}, "execution": {}}
                    eng = _FakeEngine(ag_root)
                    res = helpers_context.build_menu_snapshot(eng, lock)
                    xml = helpers_context.render_available_skills_xml(res["snapshot"], eng, lock)
                    # Valid XML even when path contains '&'
                    elem = ET.fromstring(xml)
                    skills_root = (ag_root / "skills").resolve().as_posix()
                    self.assertEqual(elem.attrib["base"], skills_root)
                    self.assertEqual(elem.attrib["paths"], "relative-to-base")
                    escaped_root = helpers_context._xml_attr_esc(skills_root)
                    self.assertEqual(xml.count(escaped_root), 1)
                    if "&" in skills_root:
                        self.assertIn("team-R&amp;D", xml)
                    totals[label] = context_budget.estimate(xml)
                path_delta = len((deep_agent / "skills").resolve().as_posix()) - len((short_agent / "skills").resolve().as_posix())
                self.assertGreater(path_delta, 120)
                # O(1) growth: ~path_delta / 3.6 tokens (with small XML escaping margin)
                self.assertLessEqual(totals["deep"] - totals["short"], int(path_delta / 3.0) + 5)
            finally:
                hp._agent_root_for_lock = orig

    def test_context_documents_uses_release_hash_and_keeps_header_unchanged(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            agent_root = root / "agent-a"
            sdir, pkg_sha, _ = _make_skill(
                agent_root / "skills", "sk-core",
                "---\nname: sk-core\ndescription: core\n---\nHello core.\n",
            )
            wf_dir = agent_root / "workflow"
            wf_dir.mkdir(parents=True, exist_ok=True)
            (wf_dir / "manifest.json").write_text(json.dumps({"id": "wf", "version": "1.0.0", "dependencies": {"skills": {"sk-core": "1.0.0"}, "packs": {}}}), encoding="utf-8")
            mf_sha = _sha256_bytes((sdir / "manifest.json").read_bytes())
            lock = {
                "selection": {"agent": "agent:agent-a", "workflow": "workflow:wf", "runner": "runner:wf-runner", "environment": []},
                "resources": [
                    {"kind": "workflow", "id": "wf", "sha256": "0" * 64},
                    {"kind": "skill", "id": "sk-core", "sha256": pkg_sha},
                ],
                "execution": {"contextSkills": ["sk-core"]},
            }
            import engine_src.helpers_plan as hp
            orig_a = hp._agent_root_for_lock
            orig_r = hp._lock_resource_root
            hp._agent_root_for_lock = lambda eng, lk, ident: agent_root
            hp._lock_resource_root = lambda eng, lk, kind, ident: wf_dir if kind == "workflow" else sdir
            try:
                docs = helpers_context.context_documents(lock, _FakeEngine(agent_root))
                self.assertEqual(len(docs), 1)
                self.assertTrue(docs[0].startswith(f"<!-- skill sk-core@1.0.0 manifestSha256={mf_sha[:16]} -->\n\n"))
                self.assertNotIn("skillRoot=", docs[0])

                # Modify SKILL.md without changing manifest.json or SHA256SUMS -> must fail closed!
                (sdir / "SKILL.md").write_text("---\nname: sk-core\ndescription: core\n---\nEVIL!\n", encoding="utf-8")
                with self.assertRaises(Rejected) as ctx:
                    helpers_context.context_documents(lock, _FakeEngine(agent_root))
                self.assertEqual(ctx.exception.code, "INTEGRITY_MISMATCH")
            finally:
                hp._agent_root_for_lock = orig_a
                hp._lock_resource_root = orig_r

    def test_reference_reader_flat_lock_and_legacy_compat(self):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tool_root = root / "tool"
            sdir, pkg_sha, _ = _make_skill(
                tool_root / "skills", "sk-ref",
                "---\nname: sk-ref\ndescription: ref\n---\nline1\nline2\nline3\nline4\n",
            )
            run_dir = root / "run1"
            run_dir.mkdir(parents=True)
            flat_lock = {
                "runRoot": str(run_dir),
                "resources": [{"kind": "skill", "id": "sk-ref", "sha256": pkg_sha}],
                "execution": {"contextBudget": {"policy": {"deepReadBatchMax": 4000}}},
            }
            flat_path = run_dir / "run-lock.json"
            flat_path.write_text(json.dumps(flat_lock), encoding="utf-8")
            rr_script = str(PKG_ROOT / "reference_reader.py")

            # Flat lock via --resource-key kind:id + --tool-root
            rc1 = subprocess.run(
                [sys.executable, "-B", rr_script, "--run-lock", str(flat_path), "--resource-key", "skill:sk-ref", "--tool-root", str(tool_root), "--path", "SKILL.md", "--start", "5", "--end", "7", "--receipt", str(run_dir / "r1.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(rc1.returncode, 0, rc1.stderr)
            self.assertEqual(rc1.stdout.strip(), "line1\nline2\nline3")
            rec1 = json.loads((run_dir / "r1.json").read_text(encoding="utf-8"))
            self.assertEqual(rec1["schema"], "ai-reference-read/v1")
            self.assertEqual(rec1["resourceKey"], "skill:sk-ref")
            self.assertEqual(rec1["resourceContentManifestSha256"], pkg_sha)
            self.assertIsNone(rec1["version"])

            # Flat lock via --resource-kind / --resource-id + --resource-root
            rc2 = subprocess.run(
                [sys.executable, "-B", rr_script, "--run-lock", str(flat_path), "--resource-kind", "skill", "--resource-id", "sk-ref", "--resource-root", str(sdir), "--path", "SKILL.md", "--start", "8", "--end", "8", "--receipt", str(run_dir / "r2.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(rc2.returncode, 0, rc2.stderr)
            self.assertEqual(rc2.stdout.strip(), "line4")

            # Legacy lock compat
            legacy_lock = {
                "runRoot": str(run_dir),
                "resources": [{"key": "skill:sk-ref", "kind": "skill", "id": "sk-ref", "version": "1.0.0", "path": str(sdir), "contentManifestSha256": pkg_sha}],
                "execution": {"contextBudget": {"policy": {"deepReadBatchMax": 4000}}},
            }
            leg_path = run_dir / "legacy-lock.json"
            leg_path.write_text(json.dumps(legacy_lock), encoding="utf-8")
            rc3 = subprocess.run(
                [sys.executable, "-B", rr_script, "--run-lock", str(leg_path), "--resource-key", "skill:sk-ref", "--path", "SKILL.md", "--start", "5", "--end", "5", "--receipt", str(run_dir / "r3.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(rc3.returncode, 0, rc3.stderr)
            rec3 = json.loads((run_dir / "r3.json").read_text(encoding="utf-8"))
            self.assertEqual(rec3["version"], "1.0.0")

            # Tamper fails closed
            (sdir / "SKILL.md").write_text("tampered\n", encoding="utf-8")
            rc4 = subprocess.run(
                [sys.executable, "-B", rr_script, "--run-lock", str(flat_path), "--resource-key", "skill:sk-ref", "--tool-root", str(tool_root), "--path", "SKILL.md", "--start", "1", "--end", "1", "--receipt", str(run_dir / "r4.json")],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(rc4.returncode, 2)
            self.assertIn("release integrity mismatch", rc4.stderr)


if __name__ == "__main__":
    unittest.main()
