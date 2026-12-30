# -*- coding: utf-8 -*-
"""Static unit tests for update_skill.py (Map 78 #97 & 二轮勘误)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REAL_REPO = Path(__file__).resolve().parents[3]
UPDATE_SKILL = REAL_REPO / "tool" / "skill-group" / "update_skill.py"


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "tool" / "skill-group").mkdir(parents=True)
    (repo / "tool" / "item-update-common").mkdir(parents=True)
    (repo / "tool" / "skills").mkdir(parents=True)
    (repo / "agent").mkdir(parents=True)
    (repo / "software").mkdir(parents=True)
    (repo / "config").mkdir(parents=True)
    for pf in (REAL_REPO / "tool" / "item-update-common").glob("*.py"):
        shutil.copy2(pf, repo / "tool" / "item-update-common" / pf.name)
    shutil.copy2(UPDATE_SKILL, repo / "tool" / "skill-group" / "update_skill.py")
    (repo / "tool" / "registry.json").write_text(json.dumps({"schema": "ai-tool-registry/v2", "version": 1, "skills": [], "packs": [], "workflows": [], "contracts": [], "governance": [], "tools": []}), encoding="utf-8")
    (repo / "config" / "client-map.json").write_text(json.dumps({"schema": "ai-client-map/v1", "clients": [{"id": "codex", "platform": "codex"}]}), encoding="utf-8")
    return repo


def _run(repo: Path, *args: str):
    env = dict(os.environ)
    env["AI_ROOT"] = str(repo)
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run([sys.executable, "-B", str(repo / "tool" / "skill-group" / "update_skill.py"), *args], capture_output=True, text=True, encoding="utf-8", env=env)
    return proc.returncode, json.loads(proc.stdout)


def test_skill_ingest_inplace_multi_and_conflict_vs_invalid(tmp_path: Path):
    repo = _make_repo(tmp_path)
    # In-place ingest with bare SKILL.md (frontmatter name intentionally differs -> untouched!)
    inplace = repo / "tool" / "skills" / "demo-skill"
    inplace.mkdir(parents=True)
    raw_skill = b"---\nname: CompletelyDifferentName\n---\n# Body\n"
    (inplace / "SKILL.md").write_bytes(raw_skill)
    rc, doc = _run(repo, "--skill", "demo-skill")
    assert rc == 0, doc
    assert doc["operation"] == "ingest-in-place"
    assert (inplace / "SKILL.md").read_bytes() == raw_skill
    assert (inplace / "manifest.json").is_file()
    p7 = [c for c in doc["checks"] if c.get("id") == "P7"]
    assert len(p7) == 1 and p7[0]["result"] == "pass" and "advisory:" in p7[0]["detail"]

    # Multi-skill bundle rejected
    multi = tmp_path / "multi-sk"
    (multi / "s1").mkdir(parents=True)
    (multi / "s1" / "SKILL.md").write_text("# 1\n", encoding="utf-8")
    (multi / "s2").mkdir(parents=True)
    (multi / "s2" / "SKILL.md").write_text("# 2\n", encoding="utf-8")
    rc_m, doc_m = _run(repo, "--skill", "multi-sk", "--from", str(multi))
    assert rc_m == 1 and "multi-skill" in doc_m["error"]["detail"]

    # Non-ai-skill/v1 manifest -> conflict (DESTRUCTIVE_UNCONFIRMED)
    conf = tmp_path / "conf-sk"
    conf.mkdir()
    (conf / "manifest.json").write_text('{"schema":"other/v1"}', encoding="utf-8")
    (conf / "SKILL.md").write_text("# X\n", encoding="utf-8")
    rc_c, doc_c = _run(repo, "--skill", "conf-sk", "--from", str(conf))
    assert rc_c == 1 and doc_c["error"]["code"] == "DESTRUCTIVE_UNCONFIRMED"

    # Invalid ai-skill/v1 -> structural fail-closed, CANNOT bypass with --confirm-destructive
    inv = tmp_path / "inv-sk"
    inv.mkdir()
    (inv / "manifest.json").write_text('{"schema":"ai-skill/v1","id":"wrong-id","entry":"SKILL.md"}', encoding="utf-8")
    (inv / "SKILL.md").write_text("# Y\n", encoding="utf-8")
    rc_i, doc_i = _run(repo, "--skill", "inv-sk", "--from", str(inv), "--confirm-destructive")
    assert rc_i == 1 and doc_i["error"]["check"] == "S2"

    # Unregistered delete refused
    rc_d, doc_d = _run(repo, "--delete-skill", "not-registered", "--confirm-destructive")
    assert rc_d == 1 and doc_d["error"]["code"] == "REGISTRY_INCONSISTENT"
