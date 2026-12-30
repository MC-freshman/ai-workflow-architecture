# -*- coding: utf-8 -*-
"""Static unit tests for update_agent.py (Map 78 #96 & 二轮勘误)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REAL_REPO = Path(__file__).resolve().parents[3]
UPDATE_AGENT = REAL_REPO / "tool" / "agent-group" / "update_agent.py"


def _make_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    (repo / "tool" / "agent-group").mkdir(parents=True)
    (repo / "tool" / "item-update-common").mkdir(parents=True)
    (repo / "agent").mkdir(parents=True)
    (repo / "software").mkdir(parents=True)
    (repo / "config").mkdir(parents=True)
    for pf in (REAL_REPO / "tool" / "item-update-common").glob("*.py"):
        shutil.copy2(pf, repo / "tool" / "item-update-common" / pf.name)
    shutil.copy2(UPDATE_AGENT, repo / "tool" / "agent-group" / "update_agent.py")
    (repo / "agent" / "registry.json").write_text(json.dumps({"schema": "ai-agent-registry/v2", "version": 1, "agents": []}), encoding="utf-8")
    (repo / "tool" / "registry.json").write_text(json.dumps({"schema": "ai-tool-registry/v2", "version": 1, "skills": [], "packs": [], "workflows": [], "contracts": [], "governance": [], "tools": []}), encoding="utf-8")
    (repo / "config" / "client-map.json").write_text(json.dumps({"schema": "ai-client-map/v1", "clients": [{"id": "codex", "platform": "codex"}]}), encoding="utf-8")
    return repo


def _run(repo: Path, *args: str):
    env = dict(os.environ)
    env["AI_ROOT"] = str(repo)
    env["PYTHONUTF8"] = "1"
    proc = subprocess.run([sys.executable, "-B", str(repo / "tool" / "agent-group" / "update_agent.py"), *args], capture_output=True, text=True, encoding="utf-8", env=env)
    return proc.returncode, json.loads(proc.stdout)


def test_agent_ingest_third_party_and_conflict(tmp_path: Path):
    repo = _make_repo(tmp_path)
    src = tmp_path / "ext-expert"
    (src / "skills" / "sub-skill").mkdir(parents=True)
    (src / "prompt.md").write_text("---\nname: demo-expert\n---\nYou are an expert.\n", encoding="utf-8")
    (src / "skills" / "sub-skill" / "SKILL.md").write_text("# Sub Skill\n", encoding="utf-8")
    orig_prompt = (src / "prompt.md").read_bytes()

    rc, doc = _run(repo, "--agent", "demo-expert", "--from", str(src))
    assert rc == 0, doc
    assert doc["operation"] == "ingest"
    assert any(c["id"] == "inflight" and c["result"] == "skip" for c in doc["checks"])
    # Original prompt untouched; minimal workflow does NOT copy prompt body
    assert (repo / "agent" / "demo-expert" / "prompt.md").read_bytes() == orig_prompt
    wf_md = (repo / "agent" / "demo-expert" / "workflow" / "workflow.md").read_text(encoding="utf-8")
    assert "You are an expert." not in wf_md
    assert (repo / "agent" / "demo-expert" / "skills" / "sub-skill" / "manifest.json").is_file()

    # Incompatible manifest conflict refused
    bad = tmp_path / "bad-expert"
    bad.mkdir()
    (bad / "manifest.json").write_text('{"schema":"other/v9"}', encoding="utf-8")
    (bad / "prompt.md").write_text("hi\n", encoding="utf-8")
    rc_c, doc_c = _run(repo, "--agent", "bad-expert", "--from", str(bad))
    assert rc_c == 1 and doc_c["error"]["code"] == "DESTRUCTIVE_UNCONFIRMED"

    # Invalid ai-agent/v2 CANNOT be bypassed with --confirm-destructive
    inv = tmp_path / "inv-expert"
    inv.mkdir()
    (inv / "manifest.json").write_text('{"schema":"ai-agent/v2","id":"inv-expert"}', encoding="utf-8")
    rc_i, doc_i = _run(repo, "--agent", "inv-expert", "--from", str(inv), "--confirm-destructive")
    assert rc_i == 1 and doc_i["error"]["check"] == "A2"


def test_agent_a6_checks_pack_enabled_not_skill(tmp_path: Path):
    repo = _make_repo(tmp_path)
    (repo / "tool" / "skills" / "sk-one").mkdir(parents=True)
    (repo / "tool" / "skills" / "sk-one" / "SHA256SUMS").write_text("", encoding="utf-8")
    (repo / "tool" / "packs" / "pk-off").mkdir(parents=True)
    (repo / "tool" / "packs" / "pk-off" / "SHA256SUMS").write_text("", encoding="utf-8")
    (repo / "tool" / "registry.json").write_text(json.dumps({
        "schema": "ai-tool-registry/v2", "version": 1,
        "skills": [{"id": "sk-one", "path": "skills/sk-one", "sha256": "0" * 12, "state": "active", "sourceId": None}],
        "packs": [{"id": "pk-off", "path": "packs/pk-off", "sha256": "0" * 12, "state": "active", "enabled": False}],
        "workflows": [], "contracts": [], "governance": [], "tools": [],
    }), encoding="utf-8")
    src = tmp_path / "ref-agent"
    src.mkdir()
    (src / "prompt.md").write_text("hi\n", encoding="utf-8")
    (src / "tool-lock.json").write_text(json.dumps({"schema": "ai-tool-lock/v3", "skills": ["sk-one"], "packs": ["pk-off"]}), encoding="utf-8")
    rc, doc = _run(repo, "--agent", "ref-agent", "--from", str(src))
    assert rc == 1 and doc["error"]["code"] == "REFERENCE_MISSING"
    assert any("pk-off" in m for m in doc["error"]["missing"])
    assert not any("sk-one" in m for m in doc["error"]["missing"])
