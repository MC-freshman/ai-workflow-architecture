# -*- coding: utf-8 -*-
"""Config-driven harness-adapters tests: only temp workspaces and fake homes."""
import argparse
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True

REPO_SOURCE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_SOURCE / "tool" / "harness-adapters"))
import projector as adapter  # noqa: E402


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode())


def read(path):
    return json.loads(path.read_bytes())


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def skill_descriptor(shell_id, platform, root, path, shadows, retire=None, blocking=True,
                     dispatch="delegated"):
    artifacts = ["wf/SKILL.md", "wfa/SKILL.md", "wfat/SKILL.md"]
    if shell_id == "codex":
        artifacts += [entry + "/agents/openai.yaml" for entry in ("wf", "wfa", "wfat")]
    desc = {
        "shellId": shell_id,
        "client": shell_id,
        "platform": platform,
        "dispatch": dispatch,
        "targets": [{"root": root, "path": path, "role": "primary"}],
        "projection": {"forms": ["skill"], "artifacts": artifacts},
        "writeSet": [{"root": root, "path": path + "/" + name} for name in artifacts],
        "preflight": [{"id": "frontmatter", "rule": "统一补齐 YAML frontmatter", "blocking": False}],
        "shadowPaths": shadows,
        "rollbackSlot": {"root": "repo", "path": "inbox/backup/harness-shell-vault/" + shell_id},
        "reload": {"kind": "new-session", "hint": "新开 " + shell_id + " 会话"},
        "activation": {
            "signal": "新会话由 /wf、/wfa 或 /wfat 产生 codex/runtime/runs 证据且 objective 带 [client:" + shell_id + "]",
            "status": "unverified",
        },
    }
    if retire is not None:
        desc["preflight"].append({
            "id": "retire-shadows", "rule": "先消除用户级遮蔽，再开新会话验证",
            "blocking": blocking, "paths": retire,
        })
    return desc


class ConfigDrivenTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="适配器 config test ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "home"
        self.base = self.root / "repo"
        self.home.mkdir()
        self.base.mkdir()
        self.package = self.base / "tool/harness-adapters"
        for name in ("tool/harness-adapters", "tool/wf-kernel", "config"):
            shutil.copytree(REPO_SOURCE / name, self.base / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in ("agent", "software"):
            (self.base / name).mkdir()
        shutil.copyfile(REPO_SOURCE / "AGENTS.md", self.base / "AGENTS.md")
        # The fixture workspace is self-contained: declare the synthetic
        # "codex" platform used by these cases even when the live workspace
        # (e.g. the local-only starter) omits it.
        map_path = self.base / "config/client-map.json"
        map_doc = read(map_path)
        if "codex" not in map_doc.get("platforms", []):
            map_doc["platforms"].append("codex")
            save(map_path, map_doc)
        for context in (
            patch.dict(os.environ, AI_ROOT=str(self.base), USERPROFILE=str(self.home), HOME=str(self.home)),
            patch.object(Path, "home", return_value=self.home),
            patch.multiple(adapter, BASE=self.base, ADAPTER_DIR=self.package,
                           MANIFEST_PATH=self.package / "manifest.json", SUMS_PATH=self.package / "SHA256SUMS",
                           SOURCE_DIR=self.package / "source", HOSTS_DIR=self.package / "hosts"),
        ):
            context.start()
            self.addCleanup(context.stop)
        self.guard = patch.object(adapter, "_guard_writes")
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def seal(self):
        lines = []
        for path in sorted(self.package.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.package).as_posix()
            if rel == "SHA256SUMS" or "__pycache__" in path.parts:
                continue
            lines.append(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + rel)
        save(self.package / "SHA256SUMS", ("\n".join(lines) + "\n").encode())

    def upgrade_source(self):
        source = self.package / "source/entry-rules.md"
        save(source, source.read_bytes() + "测试用新规则。\n".encode())
        self.seal()

    def client_map(self):
        return read(self.base / "config/client-map.json")

    def add_client(self, shell_id, platform, root, path, shadows=(), retire=None,
                   dispatch="delegated"):
        doc = self.client_map()
        if platform not in doc.get("platforms", []):
            doc["platforms"].append(platform)
        if not any(row["client"] == shell_id for row in doc["clients"]):
            doc["clients"].append({
                "client": shell_id, "platform": platform, "dispatch": dispatch,
                "status": "active", "displayName": shell_id.title(),
            })
        save(self.base / "config/client-map.json", doc)
        desc = skill_descriptor(shell_id, platform, root, path, list(shadows), retire,
                                dispatch=dispatch)
        save(self.package / "hosts" / (shell_id + ".json"), desc)
        self.seal()
        return desc

    def install(self, shell, plan=None, rollback=False, shadows=False, take_ownership=False):
        plan = None if rollback else plan or adapter.plan(shell)
        hashes = {} if rollback else plan["to"]
        args = argparse.Namespace(
            shell=shell, rollback=rollback, overwrite_tamper=False,
            retire_shadows=shadows, source=hashes.get("sourceSha256"),
            renderer=hashes.get("rendererSha256"), take_ownership=take_ownership,
        )
        with patch.object(sys, "stdin", io.StringIO(json.dumps(plan))):
            return adapter._install(args)

    def test_antigravity_shaped_descriptor_full_lifecycle(self):
        shadows = [{"root": "user-home", "path": ".gemini/config/skills/" + entry}
                   for entry in ("wf", "wfa", "wfat")]
        self.add_client("antigravity", "codex", "repo", ".agents/skills", shadows, shadows)
        # Old borrowed shadows present in the fake home only.
        for entry in ("wf", "wfa", "wfat"):
            save(self.home / ".gemini/config/skills" / entry / "SKILL.md",
                 ("---\nname: " + entry + "\n---\n来源标记：`[client:codex]`\n").encode())
        save(self.home / ".gemini/config/skills/unrelated/keep.md", b"keep")

        desc = adapter._descriptor("antigravity")
        self.assertEqual(desc["activation"]["status"], "unverified")
        view = adapter.plan("antigravity")
        self.assertEqual(view["from"]["status"], "absent")
        self.assertTrue(view["riskFlags"]["retireShadows"])
        self.assertEqual(len([s for s in view["shadows"] if s["path"].startswith(".gemini/")]), 3)
        before = snapshot(self.root)
        with self.assertRaises(adapter.ProjectorError):
            self.install("antigravity", view, shadows=False)
        self.assertEqual(snapshot(self.root), before)
        result = self.install("antigravity", adapter.plan("antigravity"), shadows=True)
        self.assertTrue(result["ok"])
        for entry in ("wf", "wfa", "wfat"):
            body = (self.base / ".agents/skills" / entry / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("client: antigravity", body)
            self.assertIn("platform: codex", body)
            self.assertFalse((self.home / ".gemini/config/skills" / entry).exists())
        self.assertEqual((self.home / ".gemini/config/skills/unrelated/keep.md").read_bytes(), b"keep")
        self.assertTrue((self.base / ".sunmao/receipts/antigravity.json").is_file())

        doc = adapter.validate()
        rows = {r["shellId"]: r for r in doc["rows"] if r["role"] == "primary"}
        self.assertEqual(rows["antigravity"]["status"], "in-sync")
        self.assertEqual(rows["antigravity"]["root"], "repo")
        after_install = snapshot(self.base / ".agents")

        self.upgrade_source()
        stale = adapter.plan("antigravity")
        self.assertEqual(stale["from"]["status"], "stale-upstream")
        self.assertFalse(stale["riskFlags"]["retireShadows"])
        self.install("antigravity", stale)
        self.assertNotEqual(snapshot(self.base / ".agents"), after_install)
        restored = self.install("antigravity", rollback=True)
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["status"], "stale-upstream")
        self.assertEqual(snapshot(self.base / ".agents"), after_install)

    def _make_dir_link(self, link, target):
        if os.name == "nt":
            import subprocess
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                           check=True, capture_output=True)
        else:
            os.symlink(str(target), str(link), target_is_directory=True)

        def drop_link():
            if os.path.lexists(link):
                if os.name == "nt":
                    os.rmdir(link)
                else:
                    os.unlink(link)
        self.addCleanup(drop_link)
        return drop_link

    def test_codex_foreign_home_junction_receipts_stay_in_repo(self):
        if not any(row["client"] == "codex" for row in self.client_map()["clients"]):
            self.add_client("codex", "codex", "repo",
                            "codex/chatgpt/userdata/codex-home/skills", dispatch="runnable")
        foreign_home = self.root / "foreign-codex-home"
        save(foreign_home / "harness-adapters/receipt.json", b'{"foreign":"must-not-be-read-or-written"}')
        foreign_before = snapshot(foreign_home)

        link = self.home / ".codex"
        drop_link = self._make_dir_link(link, foreign_home)
        repo_receipt = (self.base / ".sunmao/receipts/codex.json").resolve()

        # Receipts live in the workspace, never behind the user-home junction.
        self.assertEqual(adapter._receipt_path("codex"), repo_receipt)
        self.assertEqual(adapter._receipt_path("zcode"), (self.base / ".sunmao/receipts/zcode.json").resolve())
        view = adapter.validate()
        self.assertIsInstance(view["ok"], bool)

        # Non-codex foreign junction is also workspace-scoped and never touches the link target.
        other_link = self.home / ".zcode"
        drop_other = self._make_dir_link(other_link, foreign_home)
        try:
            self.assertEqual(adapter._receipt_path("zcode"), (self.base / ".sunmao/receipts/zcode.json").resolve())
        finally:
            drop_other()
            self.assertFalse(os.path.lexists(other_link))

        # Applying codex in this workspace never touches the foreign junction target.
        self.install("codex", adapter.plan("codex"))
        self.assertTrue(repo_receipt.is_file())
        self.assertEqual(snapshot(foreign_home), foreign_before)
        self.assertTrue(os.path.lexists(link))

        # Junction pointing at this repo's own codex-home resolves to the same workspace receipt.
        drop_link()
        own_home = self.base / "codex/chatgpt/userdata/codex-home"
        self._make_dir_link(link, own_home)
        self.assertEqual(adapter._receipt_path("codex"), repo_receipt)
        self.assertEqual(snapshot(foreign_home), foreign_before)

    def _second_workspace(self, name="repo-b"):
        other = self.root / name
        other.mkdir()
        shutil.copytree(self.base / "config", other / "config", ignore=shutil.ignore_patterns("__pycache__"))
        for folder in ("agent", "software"):
            (other / folder).mkdir()
        shutil.copyfile(REPO_SOURCE / "AGENTS.md", other / "AGENTS.md")
        return other

    def test_workspace_receipts_never_collide_across_workspaces(self):
        self.add_client("alpha", "codex", "repo", ".alpha/skills")
        self.install("alpha", adapter.plan("alpha"))
        receipt_a = self.base / ".sunmao/receipts/alpha.json"
        self.assertTrue(receipt_a.is_file())
        self.assertFalse((self.home / ".alpha/harness-adapters/receipt.json").exists())
        bytes_a = receipt_a.read_bytes()

        other = self._second_workspace()
        with patch.object(adapter, "BASE", other):
            self.assertEqual(adapter._receipt_path("alpha"), (other / ".sunmao/receipts/alpha.json").resolve())
            self.install("alpha", adapter.plan("alpha"))
            receipt_b = other / ".sunmao/receipts/alpha.json"
            self.assertTrue(receipt_b.is_file())
            self.assertNotEqual(receipt_b.resolve(), receipt_a.resolve())
            rows = {r["shellId"]: r for r in adapter.validate(["alpha"])["rows"] if r["role"] == "primary"}
            self.assertEqual(rows["alpha"]["status"], "in-sync")

        # Installing in workspace B never rewrote workspace A's receipt.
        self.assertEqual(receipt_a.read_bytes(), bytes_a)
        rows = {r["shellId"]: r for r in adapter.validate(["alpha"])["rows"] if r["role"] == "primary"}
        self.assertEqual(rows["alpha"]["status"], "in-sync")
        # Corrupting workspace A's receipt leaves workspace B untouched.
        receipt_a.write_bytes(b'{"shellId":"alpha","corrupt":true}')
        with patch.object(adapter, "BASE", other):
            rows = {r["shellId"]: r for r in adapter.validate(["alpha"])["rows"] if r["role"] == "primary"}
            self.assertEqual(rows["alpha"]["status"], "in-sync")

    def test_owner_lock_blocks_cross_workspace_user_home_overwrite_and_retire(self):
        self.add_client("mytool", "codex", "user-home", ".mytool/skills")
        self.install("mytool", adapter.plan("mytool"))
        owner_path = self.home / ".mytool/harness-adapters/owner.json"
        self.assertTrue(owner_path.is_file())
        owner_a = read(owner_path)
        self.assertEqual(owner_a, {"schema": "sunmao-host-owner/v1",
                                   "workspaceRoot": str(self.base.resolve()), "shellId": "mytool"})

        other = self._second_workspace()
        before_home = snapshot(self.home)
        with patch.object(adapter, "BASE", other):
            plan_b = adapter.plan("mytool")
            with self.assertRaises(adapter.ProjectorError) as ctx:
                self.install("mytool", plan_b)
            self.assertEqual(ctx.exception.code, "WORKSPACE_OWNERSHIP_CONFLICT")
            self.assertFalse((other / ".sunmao/receipts/mytool.json").exists())
        self.assertEqual(snapshot(self.home), before_home)

        with patch.object(adapter, "BASE", other):
            self.install("mytool", plan_b, take_ownership=True)
            self.assertTrue((other / ".sunmao/receipts/mytool.json").is_file())
        owner_b = read(owner_path)
        self.assertEqual(owner_b["workspaceRoot"], str(other.resolve()))
        self.assertEqual(owner_b["shellId"], "mytool")

        # A different workspace cannot retire user-home shadows owned by someone else.
        shadow = [{"root": "user-home", "path": ".shadowtool/legacy/wf"}]
        self.add_client("shadowtool", "codex", "repo", ".shadowtool/skills", shadow, shadow)
        shutil.copyfile(self.base / "config/client-map.json", other / "config/client-map.json")
        save(self.home / ".shadowtool/legacy/wf/SKILL.md", b"---\nname: wf\n---\nold\n")
        shadow_owner = self.home / ".shadowtool/harness-adapters/owner.json"
        save(shadow_owner, {"schema": "sunmao-host-owner/v1",
                            "workspaceRoot": str(self.base.resolve()), "shellId": "shadowtool"})
        before_retire = snapshot(self.home)
        with patch.object(adapter, "BASE", other):
            with self.assertRaises(adapter.ProjectorError) as ctx:
                self.install("shadowtool", adapter.plan("shadowtool"), shadows=True)
            self.assertEqual(ctx.exception.code, "WORKSPACE_OWNERSHIP_CONFLICT")
        self.assertEqual(snapshot(self.home), before_retire)
        with patch.object(adapter, "BASE", other):
            self.install("shadowtool", adapter.plan("shadowtool"), shadows=True, take_ownership=True)
        self.assertFalse((self.home / ".shadowtool/legacy/wf").exists())
        self.assertEqual(read(shadow_owner)["workspaceRoot"], str(other.resolve()))

    def test_workspace_instance_descriptor_works_without_resealing_engine_package(self):
        doc = self.client_map()
        doc["clients"].append({"client": "custom", "platform": "codex", "dispatch": "delegated",
                               "status": "active", "displayName": "Custom"})
        save(self.base / "config/client-map.json", doc)
        sums_before = (self.package / "SHA256SUMS").read_bytes()
        desc = skill_descriptor("custom", "codex", "repo", ".custom/skills", [])
        save(self.base / "hosts/custom.json", desc)
        self.assertEqual(adapter._descriptor_path("custom"), self.base / "hosts/custom.json")
        self.assertFalse((self.package / "hosts/custom.json").exists())
        self.assertEqual((self.package / "SHA256SUMS").read_bytes(), sums_before)

        view = adapter.plan("custom")
        self.assertEqual(view["shellId"], "custom")
        self.assertEqual(view["from"]["status"], "absent")
        result = self.install("custom", view)
        self.assertTrue(result["ok"])
        self.assertEqual((self.package / "SHA256SUMS").read_bytes(), sums_before)
        rows = {r["shellId"]: r for r in adapter.validate(["custom"])["rows"] if r["role"] == "primary"}
        self.assertEqual(rows["custom"]["status"], "in-sync")
        self.assertTrue((self.base / ".sunmao/receipts/custom.json").is_file())

    def test_user_home_skill_primary_installs_in_fake_home(self):
        self.add_client("mytool", "codex", "user-home", ".mytool/skills")
        view = adapter.plan("mytool")
        self.assertEqual(view["from"]["status"], "absent")
        self.install("mytool", view)
        for entry in ("wf", "wfa", "wfat"):
            body = (self.home / ".mytool/skills" / entry / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("client: mytool", body)
        self.assertTrue((self.base / ".sunmao/receipts/mytool.json").is_file())
        doc = adapter.validate()
        rows = {r["shellId"]: r for r in doc["rows"] if r["role"] == "primary"}
        self.assertEqual(rows["mytool"]["status"], "in-sync")
        self.assertEqual(rows["mytool"]["root"], "user-home")

    def test_rejects_dangerous_primary_namespaces(self):
        doc = self.client_map()
        doc["clients"].append({"client": "antigravity", "platform": "codex",
                               "dispatch": "delegated", "status": "active"})
        bad = [
            ("repo", "tool/skills"),
            ("repo", "agent/skills"),
            ("repo", "software/skills"),
            ("repo", "config/skills"),
            ("repo", "share/skills"),
            ("repo", "architecture-manager/skills"),
            ("repo", "inbox/skills"),
            ("repo", "docs/skills"),
            ("repo", "versions/skills"),
            ("repo", ".git/hooks"),
            ("repo", "foo/runtime/skills"),
            ("repo", "foo/Runtime/skills"),
            ("repo", ".foo/Runtime/skills"),
            ("repo", "TOOL/skills"),
            ("repo", "../evil"),
            ("repo", "/absolute/skills"),
            ("repo", "foo\\bar"),
            ("repo", "C:/skills"),
            ("user-home", ".ssh/skills"),
            ("user-home", ".gnupg/skills"),
            ("user-home", ".aws/skills"),
            ("user-home", ".kube/skills"),
            ("user-home", ".docker/skills"),
            ("user-home", ".config/gcloud/skills"),
            ("user-home", ".config/GCloud/skills"),
            ("user-home", ".npm/skills"),
            ("user-home", ".cargo/skills"),
            ("user-home", ".rustup/skills"),
            ("user-home", ".git/skills"),
            ("user-home", "foo/runtime/skills"),
            ("user-home", ".gemini/runtime/skills"),
            ("user-home", "../evil"),
        ]
        for root, path in bad:
            with self.subTest(root=root, path=path):
                desc = skill_descriptor("antigravity", "codex", root, path, [])
                with self.assertRaises(adapter.ProjectorError) as ctx:
                    adapter._validate_descriptor(desc, "antigravity", doc)
                self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

    def test_rejects_dangerous_shadow_paths(self):
        doc = self.client_map()
        doc["clients"].append({"client": "antigravity", "platform": "codex",
                               "dispatch": "delegated", "status": "active"})
        bad = [
            ("user-home", ".ssh/old"),
            ("user-home", ".config/gcloud/old"),
            ("user-home", ".config/GCloud/old"),
            ("repo", "tool/old"),
            ("repo", ".git/old"),
            ("user-home", "foo/runtime/skills/wf"),
            ("repo", "foo/Runtime/old"),
            ("repo", "../escape"),
            ("repo", "/absolute/old"),
            ("repo", "foo\\bar"),
        ]
        for root, path in bad:
            with self.subTest(root=root, path=path):
                desc = skill_descriptor("antigravity", "codex", "repo", ".agents/skills",
                                        [{"root": root, "path": path}])
                with self.assertRaises(adapter.ProjectorError) as ctx:
                    adapter._validate_descriptor(desc, "antigravity", doc)
                self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

    def test_rejects_overlapping_managed_targets_and_shadows(self):
        doc = self.client_map()
        doc["clients"].extend([
            {"client": "agents", "platform": "codex", "dispatch": "delegated",
             "status": "active"},
            {"client": "antigravity", "platform": "codex", "dispatch": "delegated",
             "status": "active"},
        ])
        agents = skill_descriptor("agents", "codex", "repo", ".agents/skills", [])
        adapter._validate_descriptor(agents, "agents", doc)
        overlap = skill_descriptor("antigravity", "codex", "repo", ".agents/skills", [])
        adapter._validate_descriptor(overlap, "antigravity", doc)
        all_desc = {"agents": agents, "antigravity": overlap}
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._check_cross_shell(all_desc)
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

        shadow_overlap = skill_descriptor(
            "antigravity", "codex", "repo", ".anti/skills",
            [{"root": "repo", "path": ".agents/skills/wf"}])
        adapter._validate_descriptor(shadow_overlap, "antigravity", doc)
        all_desc["antigravity"] = shadow_overlap
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._check_cross_shell(all_desc)
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

    def test_retire_shadows_scope_rules(self):
        doc = self.client_map()
        doc["clients"].append({"client": "antigravity", "platform": "codex",
                               "dispatch": "delegated", "status": "active"})
        shadows = [
            {"root": "user-home", "path": ".gemini/config/skills/wf"},
            {"root": "user-home", "path": ".gemini/config/skills/wfa"},
            {"root": "repo", "path": ".agents/legacy"},
        ]
        base = skill_descriptor("antigravity", "codex", "repo", ".agents/skills", shadows)

        def bad(retire, blocking=True, shadow_list=None):
            desc = dict(base)
            desc["shadowPaths"] = shadows if shadow_list is None else shadow_list
            desc["preflight"] = [{"id": "frontmatter", "rule": "统一补齐 YAML frontmatter", "blocking": False},
                                 {"id": "retire-shadows", "rule": "先消除用户级遮蔽，再开新会话验证",
                                  "blocking": blocking, "paths": retire}]
            return desc

        # repo-rooted path is refused even when it is listed in shadowPaths.
        cases = [
            ([{"root": "repo", "path": ".agents/legacy"}], True),
            ([{"root": "user-home", "path": ".gemini/config/skills/wf"}], False),
            ([{"root": "user-home", "path": ".gemini/config/skills/other"}], True),
            ([], True),
        ]
        for retire, blocking in cases:
            with self.subTest(retire=retire, blocking=blocking):
                with self.assertRaises(adapter.ProjectorError) as ctx:
                    adapter._validate_descriptor(bad(retire, blocking), "antigravity", doc)
                self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

        good = bad([{"root": "user-home", "path": ".gemini/config/skills/wf"}])
        self.assertIs(adapter._validate_descriptor(good, "antigravity", doc), good)

    def test_safe_dot_namespace_accepts_known_client_namespaces(self):
        for path in (".agents/skills", ".claude/skills", ".cursor/skills", ".windsurf/skills",
                     ".cline/skills", ".gemini/config/skills"):
            self.assertTrue(adapter._safe_dot_namespace(path), path)
        for path in (".ssh/skills", ".config/gcloud/x", ".git/hooks", "tool/skills",
                     "../evil", "relative/skills", ".gemini/runtime/skills"):
            self.assertFalse(adapter._safe_dot_namespace(path), path)

    def test_case_aliased_cross_shell_overlap_rejected(self):
        first = skill_descriptor("agents", "codex", "repo", ".agents/Skills", [])
        second = skill_descriptor("bee", "codex", "repo", ".agents/skills", [])
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._check_cross_shell({"agents": first, "bee": second})
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")
        self.assertIn("overlap", ctx.exception.message)

        shadowed = skill_descriptor("bee", "codex", "repo", ".bee/skills",
                                    [{"root": "repo", "path": ".agents/skills/wf"}])
        with self.assertRaises(adapter.ProjectorError) as ctx:
            adapter._check_cross_shell({"agents": first, "bee": shadowed})
        self.assertEqual(ctx.exception.code, "VERSION_CONFLICT")

    def test_existing_mapped_descriptors_still_validate(self):
        doc = self.client_map()
        expected_shells = [row["client"] for row in doc["clients"]
                           if row["status"] == "active"
                           and row["dispatch"] in ("runnable", "delegated")]
        descriptors = adapter._descriptors()
        self.assertEqual([d["shellId"] for d in descriptors], expected_shells)
        for desc in descriptors:
            self.assertIs(adapter._validate_descriptor(desc, desc["shellId"]), desc)
            for item in desc["preflight"]:
                if item.get("id") == "retire-shadows":
                    self.assertTrue(item["blocking"])
        if "zcode" in expected_shells:
            zcode = adapter._descriptor("zcode")
            retire = [item for item in zcode["preflight"] if item["id"] == "retire-shadows"]
            self.assertEqual(len(retire), 1)
            self.assertTrue(retire[0]["blocking"])
        result = adapter.validate()
        self.assertEqual(set(result["descriptors"]),
                         set(expected_shells) | {"architecture-manager"})
        self.assertEqual({r["shellId"] for r in result["rows"]},
                         set(result["descriptors"]))
        self.assertEqual(len([r for r in result["rows"] if r["role"] == "primary"]),
                         len(expected_shells))
        self.assertEqual(len([r for r in result["rows"] if r["role"] == "control-only"]), 1)
        self.assertNotIn("error", result)


if __name__ == "__main__":
    unittest.main()
