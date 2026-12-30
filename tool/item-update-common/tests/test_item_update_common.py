# -*- coding: utf-8 -*-
"""Unit tests for tool/item-update-common (Python 3.9+ / pytest)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

COMMON_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = COMMON_ROOT.parents[1]
if str(REPO_ROOT / "tool") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "tool"))

import importlib.util

def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"iuc_{name}", COMMON_ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod

mutex_mod = _load("mutex")
inflight_mod = _load("inflight")
seal_mod = _load("seal")
summary_mod = _load("summary")
tp_mod = _load("third_party")
reg_mod = _load("registry_io")


def test_mutex_contention_and_release(tmp_path: Path):
    if os.name != "nt":
        with pytest.raises(mutex_mod.MutexError) as ei:
            mutex_mod.UpdateMutex(tmp_path).acquire()
        assert ei.value.code == "CAPABILITY_UNAVAILABLE"
        return
    with mutex_mod.UpdateMutex(tmp_path):
        # Cross-process contention must immediately return RESOURCE_BUSY
        code = (
            "import sys, importlib.util\n"
            f"s=importlib.util.spec_from_file_location('m', {str(COMMON_ROOT / 'mutex.py')!r})\n"
            "m=importlib.util.module_from_spec(s)\n"
            "s.loader.exec_module(m)\n"
            "try:\n"
            f"    m.UpdateMutex({str(tmp_path)!r}).acquire()\n"
            "except m.MutexError as e:\n"
            "    print(e.code)\n"
            "    sys.exit(42)\n"
        )
        proc = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, text=True)
        assert proc.returncode == 42
        assert "RESOURCE_BUSY" in proc.stdout
    # Released after context exit -> immediate re-acquire succeeds
    with mutex_mod.UpdateMutex(tmp_path):
        pass


def test_inflight_aggregation_and_fail_closed(tmp_path: Path):
    def fake_ok(repo, plat, kind, ident):
        if plat == "codex":
            return {"ok": True, "platform": "codex", "runs": [{"runId": "r-2", "status": "blocked"}, {"runId": "r-done", "status": "succeeded"}]}
        if plat == "qoder":
            return {"ok": True, "platform": "qoder", "runs": [{"runId": "r-1", "status": "unknown"}]}
        return {"ok": True, "platform": plat, "runs": []}

    with pytest.raises(inflight_mod.InFlightError) as ei:
        inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["codex", "qoder"], query_fn=fake_ok)
    assert ei.value.code == "IN_FLIGHT"
    assert ei.value.run_ids == ["r-1", "r-2"]

    forced = inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["codex", "qoder"], force=True, query_fn=fake_ok)
    assert forced["result"] == "pass"
    assert forced["detail"].startswith("forced: runIds=r-1,r-2")

    def fake_fail(repo, plat, kind, ident):
        raise RuntimeError("boom")

    with pytest.raises(inflight_mod.InFlightError):
        inflight_mod.check_inflight(tmp_path, "workflow", "team-demo", platforms=["codex"], query_fn=fake_fail)

    skipped = inflight_mod.skip_for_new_ingest()
    assert skipped["id"] == "inflight" and skipped["result"] == "skip"


def test_seal_bottom_up_and_exclude(tmp_path: Path):
    sub = tmp_path / "agents" / "alpha"
    sub.mkdir(parents=True)
    (sub / "prompt.md").write_text("hi\n", encoding="utf-8")
    (tmp_path / "registry.json").write_text("{}\n", encoding="utf-8")
    fp, changed = seal_mod.seal_tree_bottom_up(tmp_path, [sub], exclude=["registry.json"])
    assert len(fp) == 64 and changed
    ok, errs = seal_mod.verify_seal(tmp_path, exclude=["registry.json"])
    assert ok, errs
    assert "registry.json" not in (tmp_path / "SHA256SUMS").read_text(encoding="utf-8")
    # Modifying excluded file does not break seal
    (tmp_path / "registry.json").write_text('{"x":1}\n', encoding="utf-8")
    ok2, errs2 = seal_mod.verify_seal(tmp_path, exclude=["registry.json"])
    assert ok2, errs2
    # Idempotent re-seal reports no changes
    fp2, changed2 = seal_mod.seal_tree_bottom_up(tmp_path, [sub], exclude=["registry.json"])
    assert fp2 == fp and changed2 == []


def test_third_party_overlap_and_collision(tmp_path: Path):
    parent = tmp_path / "parent"
    target = parent / "team-x"
    child = target / "inner"
    child.mkdir(parents=True)
    with pytest.raises(tp_mod.UsageOverlapError):
        tp_mod.check_no_overlap(target, target)
    with pytest.raises(tp_mod.UsageOverlapError):
        tp_mod.check_no_overlap(child, target)
    with pytest.raises(tp_mod.UsageOverlapError):
        tp_mod.check_no_overlap(parent, target)
    other = tmp_path / "other"
    other.mkdir()
    tp_mod.check_no_overlap(other, target)

    assert tp_mod.strip_role_stem("reviewer.agent.md") == "reviewer"
    assert tp_mod.strip_role_stem("coder.toml") == "coder"
    assert tp_mod.parse_frontmatter("---\nname: demo\ndescription: hi\n---\nbody\n")["name"] == "demo"

    m_conflict = tmp_path / "c.json"
    m_conflict.write_text('{"schema":"other/v1"}', encoding="utf-8")
    assert tp_mod.classify_manifest_collision(m_conflict, "ai-skill/v1") == "conflict"
    m_compat = tmp_path / "ok.json"
    m_compat.write_text('{"schema":"ai-skill/v1"}', encoding="utf-8")
    assert tp_mod.classify_manifest_collision(m_compat, "ai-skill/v1") == "compatible"
    assert tp_mod.classify_manifest_collision(tmp_path / "missing.json", "ai-skill/v1") == "absent"


def test_summary_digest_and_no_conform_skip():
    doc = summary_mod.build_summary(
        schema="ai-team-update-summary/v1",
        id_field="teamId",
        item_id="team-demo",
        root="tool/team-demo",
        mode="dry-run",
        status="planned",
        ok=True,
        checks=[{"id": "D1", "result": "pass", "detail": "ok"}, {"id": "conform", "result": "skip", "detail": "not-run"}],
    )
    assert all(c["id"] != "conform" for c in doc["checks"])
    assert doc["summaryDigest"] == summary_mod.compute_summary_digest(doc)
    assert doc["suggestedTag"] is None


def test_registry_enabled_semantics(tmp_path: Path):
    assert reg_mod.table_entry_supports_enabled("skill") is False
    assert reg_mod.table_entry_supports_enabled("pack") is True
    assert reg_mod.table_entry_supports_enabled("workflow") is True
    assert reg_mod.table_entry_supports_enabled("agent") is True
    assert reg_mod.table_entry_supports_enabled("team") is True

    # Build tiny fake repo for check_referenced_entry_active
    (tmp_path / "tool" / "skills" / "s1").mkdir(parents=True)
    (tmp_path / "tool" / "skills" / "s1" / "SHA256SUMS").write_text("", encoding="utf-8")
    (tmp_path / "tool" / "packs" / "p1").mkdir(parents=True)
    (tmp_path / "tool" / "packs" / "p1" / "SHA256SUMS").write_text("", encoding="utf-8")
    (tmp_path / "tool" / "registry.json").write_text(json.dumps({
        "skills": [{"id": "s1", "path": "skills/s1", "sha256": "0" * 12, "state": "active", "sourceId": None}],
        "packs": [{"id": "p1", "path": "packs/p1", "sha256": "0" * 12, "state": "active", "enabled": False}],
    }), encoding="utf-8")
    ok_s, _ = reg_mod.check_referenced_entry_active(tmp_path, "skill", "s1")
    assert ok_s is True
    ok_p, msg_p = reg_mod.check_referenced_entry_active(tmp_path, "pack", "p1")
    assert ok_p is False and "disabled" in msg_p


def test_check_skill_dual_habitat(tmp_path: Path):
    good = tmp_path / "good-sk"
    good.mkdir()
    (good / "SKILL.md").write_text(
        "---\nname: good-sk\ndescription: demo\n---\nSee [guide](GUIDE.md) and ignore\n```\n[fake](NOPE.md)\n```\n",
        encoding="utf-8",
    )
    (good / "GUIDE.md").write_text("Back to [top](SKILL.md#sec) and [ext](https://example.com/a.md)\n", encoding="utf-8")
    res_good = tp_mod.check_skill_dual_habitat(good)
    assert res_good["ok"] is True and res_good["warnings"] == []

    bad = tmp_path / "bad-sk"
    bad.mkdir()
    (bad / "SKILL.md").write_text(
        "# No frontmatter\nSee [miss](MISSING.md) and [esc](../good-sk/SKILL.md)\n",
        encoding="utf-8",
    )
    res_bad = tp_mod.check_skill_dual_habitat(bad)
    assert res_bad["ok"] is False
    assert any("frontmatter" in w for w in res_bad["warnings"])
    assert any("broken link MISSING.md" in w for w in res_bad["warnings"])
    assert any("escaping link ../good-sk/SKILL.md" in w for w in res_bad["warnings"])
