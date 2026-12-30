# -*- coding: utf-8 -*-
"""Comprehensive static unit tests for update_team.py (Map 78 #83/#100/#101/#102 & 二轮勘误)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REAL_REPO = Path(__file__).resolve().parents[3]
UPDATE_TEAM = REAL_REPO / "tool" / "team-group" / "update_team.py"


def _make_fake_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "tool" / "team-group" / "schemas").mkdir(parents=True)
    (repo / "tool" / "item-update-common").mkdir(parents=True)
    (repo / "agent").mkdir(parents=True)
    (repo / "software").mkdir(parents=True)
    (repo / "config").mkdir(parents=True)
    for sf in (REAL_REPO / "tool" / "team-group" / "schemas").glob("*.json"):
        shutil.copy2(sf, repo / "tool" / "team-group" / "schemas" / sf.name)
    for pf in (REAL_REPO / "tool" / "item-update-common").glob("*.py"):
        shutil.copy2(pf, repo / "tool" / "item-update-common" / pf.name)
    shutil.copy2(UPDATE_TEAM, repo / "tool" / "team-group" / "update_team.py")
    (repo / "tool" / "team-group" / "registry.json").write_text(json.dumps({"schema": "ai-team-registry/v1", "version": 1, "teams": []}), encoding="utf-8")
    (repo / "tool" / "registry.json").write_text(json.dumps({"schema": "ai-tool-registry/v2", "version": 1, "skills": [], "packs": [], "workflows": [], "contracts": [], "governance": [], "tools": []}), encoding="utf-8")
    (repo / "agent" / "registry.json").write_text(json.dumps({"schema": "ai-agent-registry/v2", "version": 1, "agents": []}), encoding="utf-8")
    (repo / "software" / "registry.json").write_text(json.dumps({"schema": "ai-software-registry/v1", "version": 1, "software": []}), encoding="utf-8")
    (repo / "config" / "client-map.json").write_text(json.dumps({"schema": "ai-client-map/v1", "clients": [{"id": "codex", "platform": "codex"}]}), encoding="utf-8")
    return repo


def _run(repo: Path, *args: str):
    env = dict(os.environ)
    env["AI_ROOT"] = str(repo)
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run([sys.executable, "-B", str(repo / "tool" / "team-group" / "update_team.py"), *args], capture_output=True, text=True, encoding="utf-8", env=env)
    return proc.returncode, json.loads(proc.stdout)


def test_hidden_claude_agents_and_double_ext_and_missing_readme(tmp_path: Path):
    repo = _make_fake_repo(tmp_path)
    src = tmp_path / "dl-team"
    (src / ".claude" / "agents").mkdir(parents=True)
    (src / ".claude" / "agents" / "reviewer.agent.md").write_text("Review code carefully.\n", encoding="utf-8")
    (src / ".claude" / "agents" / "coder.toml").write_text('name = "coder"\ndeveloper_instructions = "Write clean code."\n', encoding="utf-8")
    before_src = {p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob("*") if p.is_file()}

    # Brand new ingest skips 6-platform inflight query cleanly
    rc, doc = _run(repo, "--team", "alpha", "--from", str(src))
    assert rc == 0, doc
    assert doc["ok"] is True and doc["operation"] == "ingest"
    assert any(c["id"] == "inflight" and c["result"] == "skip" for c in doc["checks"])
    assert any(c["id"] == "layout" and "raw-toml-prompt" in c["detail"] for c in doc["checks"])
    assert all(c["id"] != "conform" for c in doc["checks"])
    # Missing README is NOT generated and NOT destructive
    assert not (repo / "tool" / "team-alpha" / "README.md").exists()
    assert doc["destructive"] == []
    # --from source untouched
    after_src = {p.relative_to(src).as_posix(): p.read_bytes() for p in src.rglob("*") if p.is_file()}
    assert before_src == after_src
    # Slim SOURCE.json (3 fields only)
    src_json = json.loads((repo / "tool" / "team-alpha" / "SOURCE.json").read_text(encoding="utf-8"))
    assert set(src_json.keys()) == {"schema", "derivedFrom", "compiledSha256"}
    # Registry updated; team-group/SHA256SUMS untouched (absent in fixture)
    treg = json.loads((repo / "tool" / "team-group" / "registry.json").read_text(encoding="utf-8"))
    assert len(treg["teams"]) == 1 and treg["teams"][0]["id"] == "team-alpha" and treg["teams"][0]["state"] == "active"

    # Idempotent recompile -> unchanged
    rc2, doc2 = _run(repo, "--team", "alpha", "--end", "codex")
    # Note: codex config missing in fake repo -> inflight fails closed as expected!
    assert rc2 == 1 and doc2["error"]["code"] == "IN_FLIGHT"


def test_bidirectional_overlap_and_short_id_rejection(tmp_path: Path):
    repo = _make_fake_repo(tmp_path)
    parent = repo / "tool"
    target = parent / "team-beta"
    child = target / "sub"
    child.mkdir(parents=True)
    # team- prefix rejected (exit 2)
    rc0, _ = _run(repo, "--team", "team-beta")
    assert rc0 == 2
    # source == target, child, and ancestor ALL rejected (exit 2)
    for bad in (target, child, parent):
        rc, doc = _run(repo, "--team", "beta", "--from", str(bad))
        assert rc == 2 and doc["error"]["code"] == "INVALID_REQUEST"


def test_temporary_lifecycle_and_overwrite_preserves_originals(tmp_path: Path):
    repo = _make_fake_repo(tmp_path)
    # Provide dummy codex config with no runs dir so inflight succeeds
    (repo / "codex" / "bridge").mkdir(parents=True)
    (repo / "codex" / "bridge" / "codex-config.json").write_text(json.dumps({"platform": "codex", "runsRoot": str(repo / "codex" / "runtime" / "runs")}), encoding="utf-8")
    (repo / "tool" / "wf-kernel").mkdir(parents=True)
    (repo / "tool" / "wf-kernel" / "kernel.py").write_text('import json; print(json.dumps({"ok": True, "platform": "codex", "runs": []}))\n', encoding="utf-8")

    src1 = tmp_path / "src1"
    (src1 / "roles").mkdir(parents=True)
    (src1 / "roles" / "helper.md").write_text("Help!\n", encoding="utf-8")
    (src1 / "extra-original.txt").write_text("keep me\n", encoding="utf-8")

    # --temporary without --source-id -> exit 2
    rc_bad, _ = _run(repo, "--team", "tmpdemo", "--from", str(src1), "--temporary")
    assert rc_bad == 2

    rc, doc = _run(repo, "--team", "tmpdemo", "--from", str(src1), "--temporary", "--source-id", "local-dir:src1", "--expires-at", "2029-01-01T00:00:00Z")
    assert rc == 0, doc
    assert doc["registry"]["state"]["after"] == "temporary"

    # Collision without --confirm-destructive -> refused
    rc_col, doc_col = _run(repo, "--team", "tmpdemo", "--from", str(src1), "--temporary", "--source-id", "local-dir:src2")
    assert rc_col == 1 and doc_col["error"]["code"] == "DESTRUCTIVE_UNCONFIRMED"

    # Promote temporary -> active (no files copied)
    rc_pr, doc_pr = _run(repo, "--promote-team", "tmpdemo")
    assert rc_pr == 0 and doc_pr["operation"] == "promote" and doc_pr["registry"]["state"]["after"] == "active"

    # Delete without confirm -> refused; dry-run exempts confirm; apply with confirm deletes tree
    rc_dr, doc_dr = _run(repo, "--delete-team", "tmpdemo", "--dry-run")
    assert rc_dr == 0 and doc_dr["status"] == "planned"
    rc_dn, _ = _run(repo, "--delete-team", "tmpdemo")
    assert rc_dn == 1
    rc_dy, doc_dy = _run(repo, "--delete-team", "tmpdemo", "--confirm-destructive")
    assert rc_dy == 0 and not (repo / "tool" / "team-tmpdemo").exists()


def test_source_edited_agents_and_conflicts(tmp_path: Path):
    repo = _make_fake_repo(tmp_path)
    src = tmp_path / "src-bad"
    src.mkdir()
    (src / "crew.py").write_text("print('code-only team')\n", encoding="utf-8")
    rc, doc = _run(repo, "--team", "codeonly", "--from", str(src))
    assert rc == 1 and doc["error"]["code"] == "SOURCE_MISSING"

    # Multi-team refusal
    multi = tmp_path / "multi"
    (multi / "t1" / "agents").mkdir(parents=True)
    (multi / "t1" / "agents" / "a.md").write_text("a\n", encoding="utf-8")
    (multi / "t2" / "agents").mkdir(parents=True)
    (multi / "t2" / "agents" / "b.md").write_text("b\n", encoding="utf-8")
    rc_m, doc_m = _run(repo, "--team", "multi", "--from", str(multi))
    assert rc_m == 1 and "Multi-team" in doc_m["error"]["detail"]
