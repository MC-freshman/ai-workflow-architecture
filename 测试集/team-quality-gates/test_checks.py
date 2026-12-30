#!/usr/bin/env python3
"""Unit tests (19 mandatory points) for team-quality-gates external read-only scripts."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

HERE = Path(__file__).resolve().parent
LINT_PY = HERE / "team_spec_lint.py"
G9_PY = HERE / "g9_receipt_check.py"
AUDIT_PY = HERE / "gate_audit.py"


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, obj, indent=2):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=indent) + "\n", encoding="utf-8")


def run_py(script: Path, args: list):
    return subprocess.run(
        [sys.executable, "-B", str(script)] + [str(a) for a in args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )


def make_card_text(name: str, extra_body: str = "", sec6: str = "- `references`：无\n- `scripts`：无\n", fm_extra: str = "", h2_list=None, lines_pad: int = 0) -> str:
    h2s = h2_list or [
        "## 1. 触发与边界",
        "## 2. 目标与输入",
        "## 3. 步骤与检查",
        "## 4. 交付物与验收",
        "## 5. 权限与升级",
        "## 6. 引用与脚本",
    ]
    pad = "\n" + "\n".join(f"- 补充条款 {i}" for i in range(lines_pad)) if lines_pad else ""
    return (
        "---\n"
        f"name: {name}\n"
        "description: 通用技能测试摘要\n"
        "whenToUse:\n"
        "  - 满足触发条件时\n"
        "notFor:\n"
        "  - 不适用场景时\n"
        f"{fm_extra}"
        "---\n"
        f"{h2s[0]}\n触发条目见 frontmatter。\n"
        f"{h2s[1]}\n目标与输入说明。\n"
        f"{h2s[2]}\n步骤说明。{extra_body}{pad}\n"
        f"{h2s[3]}\n交付与验收说明。\n"
        f"{h2s[4]}\n权限与升级说明。\n"
        f"{h2s[5]}\n{sec6}"
    )


def make_team(tmp_path: Path, skill_id="sk-alpha", router=False, sec6=None, extra_body="", fm_extra="", h2_list=None, lines_pad=0, roles_override=None, stage_skills_obj=None, max_rounds=3, repeat_limit=2, max_repair=3):
    troot = tmp_path / "team-demo"
    troot.mkdir(parents=True, exist_ok=True)
    roles = roles_override or [{"name": "worker-a", "agent": "agent-a", "canWrite": False}]
    team_yaml = {
        "schema": "ai-team/v1",
        "id": "demo",
        "version": "1.0.0",
        "roles": roles,
        "graph": [{"stage": "INTAKE"}, {"stage": "BUILD"}, {"stage": "REVIEW"}],
        "stages": {
            "INTAKE": {"worker": "worker-a"},
            "BUILD": {"worker": "worker-a"},
            "REVIEW": {"worker": "worker-a"},
        },
        "budget": {"perStage": 8000, "total": 120000, "maxRepair": max_repair, "warnAtPercent": 80},
        "critique": {"dimensions": ["fact", "completeness"], "maxRounds": max_rounds, "repeatLimit": repeat_limit},
    }
    (troot / "team.yaml").write_text(yaml.safe_dump(team_yaml, allow_unicode=True), encoding="utf-8")
    write_json(troot / "stage-map.json", {"agents": {"worker-a": "agent-a"}})

    sk_dir = troot / "agents" / "agent-a" / "skills" / skill_id
    sk_dir.mkdir(parents=True, exist_ok=True)
    write_json(sk_dir / "manifest.json", {"id": skill_id, "version": "1.0.0", "entry": "SKILL.md"})
    (sk_dir / "SHA256SUMS").write_text("dummy\n", encoding="utf-8")
    card_txt = make_card_text(skill_id, extra_body=extra_body, sec6=sec6 or "- `references`：无\n- `scripts`：无\n", fm_extra=fm_extra, h2_list=h2_list, lines_pad=lines_pad)
    if router:
        (sk_dir / "SKILL.md").write_text("---\nname: upstream-orig\n---\nOriginal bytes\n", encoding="utf-8")
        (sk_dir / "SOURCE.json").write_text('{"origin":"upstream"}\n', encoding="utf-8")
        (sk_dir / "SKILL-ROUTER.md").write_text(card_txt, encoding="utf-8")
    else:
        (sk_dir / "SKILL.md").write_text(card_txt, encoding="utf-8")

    # Add workflow.yaml with standard scenario
    awf = troot / "agents" / "agent-a" / "workflow" / "workflow.yaml"
    awf.parent.mkdir(parents=True, exist_ok=True)
    awf.write_text(yaml.safe_dump({"scenarios": {"standard": {"skills": [f"{skill_id}@1.0.0"]}}}), encoding="utf-8")

    if stage_skills_obj is not None:
        write_json(troot / "stage-skills.json", stage_skills_obj)
    elif stage_skills_obj is None:
        write_json(troot / "stage-skills.json", {
            "schema": "ai-team-stage-skills/v1",
            "team": "demo",
            "stages": {"BUILD": {"requiredSkills": [skill_id], "optionalSkills": []}},
        })

    baseline = {}
    for f in [sk_dir / "SKILL.md", sk_dir / "manifest.json"]:
        baseline[f.relative_to(troot).as_posix()] = sha256_file(f)
    return troot, sk_dir, baseline


def make_child_run(base: Path, run_id: str, parent_id: str, context_skills: list, receipt_obj, attempt=1, tamper_receipt_only=False):
    rdir = base / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    lock_obj = {
        "parentRunId": parent_id,
        "execution": {"contextSkills": context_skills},
    }
    write_json(rdir / "run-lock.json", lock_obj)
    rec_rel = f"evidence/WORK/{attempt}/skill-receipt.json"
    rec_path = rdir / rec_rel
    write_json(rec_path, receipt_obj)
    rec_sha = sha256_file(rec_path)
    rec_size = rec_path.stat().st_size
    if tamper_receipt_only:
        rec_path.write_text(rec_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    out_rel = f"evidence/WORK/{attempt}/output.json"
    out_path = rdir / out_rel
    write_json(out_path, {"stage": "BUILD", "status": "pass"})
    state_obj = {
        "status": "succeeded",
        "completed": [
            {
                "stageId": "WORK",
                "attempt": attempt,
                "outputs": [
                    {"path": out_rel, "sha256": sha256_file(out_path), "size": out_path.stat().st_size},
                    {"path": rec_rel, "sha256": rec_sha, "size": rec_size},
                ],
            }
        ],
    }
    write_json(rdir / "state.json", state_obj)
    return rdir, sha256_file(rdir / "run-lock.json"), rec_path


def make_critique(status="pass", defects=None, checked=None, ev_missing=None, iso=None):
    obj = {
        "status": status,
        "defects": defects if defects is not None else [],
        "checked": checked if checked is not None else [],
    }
    if ev_missing is not None:
        obj["evidenceMissing"] = ev_missing
    if iso is not None:
        obj["isolationScope"] = iso
    return obj


# 1. team_spec_lint positive case (roles without id key)
def test_01_spec_lint_positive(tmp_path):
    troot, _, baseline = make_team(tmp_path)
    tlist = tmp_path / "targets.json"
    bfile = tmp_path / "baseline.json"
    write_json(tlist, ["sk-alpha"])
    write_json(bfile, baseline)
    r = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--baseline-json", bfile])
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["ok"] is True and out["failures"] == []


# 2. stage-skills.json negative cases (9 invalid variants)
@pytest.mark.parametrize("bad_ss", [
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": ["sk-alpha"], "optionalSkills": []}}, "extra": 1},
    {"schema": "ai-team-stage-skills/v1", "team": "wrong", "stages": {"BUILD": {"requiredSkills": ["sk-alpha"], "optionalSkills": []}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"FANOUT_1": {"requiredSkills": ["sk-alpha"], "optionalSkills": []}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"required": ["sk-alpha"], "optional": []}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": [], "optionalSkills": []}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": ["a", "b", "c"], "optionalSkills": []}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": ["sk-alpha@1.0.0"], "optionalSkills": []}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": ["sk-alpha"], "optionalSkills": ["sk-alpha"]}}},
    {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": ["sk-missing"], "optionalSkills": []}}},
])
def test_02_stage_skills_negatives(tmp_path, bad_ss):
    troot, _, _ = make_team(tmp_path, stage_skills_obj=bad_ss)
    tlist = tmp_path / "targets.json"
    write_json(tlist, [])
    r = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r.returncode == 1
    assert "STAGE_SKILLS_INVALID" in json.loads(r.stdout)["failures"]


# 3. frontmatter negatives
@pytest.mark.parametrize("fm_mod", ["missing_notFor", "empty_notFor", "extra_key", "bad_name", "when_over_5"])
def test_03_frontmatter_negatives(tmp_path, fm_mod):
    troot, sk_dir, _ = make_team(tmp_path)
    sk_md = sk_dir / "SKILL.md"
    txt = make_card_text("sk-alpha")
    if fm_mod == "missing_notFor":
        txt = txt.replace("notFor:\n  - 不适用场景时\n", "")
    elif fm_mod == "empty_notFor":
        txt = txt.replace("notFor:\n  - 不适用场景时\n", "notFor: []\n")
    elif fm_mod == "extra_key":
        txt = txt.replace("notFor:\n", "extraKey: true\nnotFor:\n")
    elif fm_mod == "bad_name":
        txt = txt.replace("name: sk-alpha", "name: other-id")
    elif fm_mod == "when_over_5":
        txt = txt.replace("  - 满足触发条件时\n", "".join(f"  - 条件{i}\n" for i in range(6)))
    sk_md.write_text(txt, encoding="utf-8")
    tlist = tmp_path / "targets.json"
    write_json(tlist, ["sk-alpha"])
    r = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r.returncode == 1
    assert json.loads(r.stdout)["ok"] is False


# 4. six H2 and fenced code blocks
def test_04_six_h2_and_fences(tmp_path):
    extra = "\n```markdown\n## 1. 假标题\n```\n~~~\n## 2. 也是假标题\n~~~\n"
    troot, sk_dir, _ = make_team(tmp_path, extra_body=extra)
    tlist = tmp_path / "targets.json"
    write_json(tlist, ["sk-alpha"])
    assert run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist]).returncode == 0

    bad_h2 = [
        "## 2. 目标与输入",
        "## 1. 触发与边界",
        "## 3. 步骤与检查",
        "## 4. 交付物与验收",
        "## 5. 权限与升级",
        "## 6. 引用与脚本",
    ]
    (sk_dir / "SKILL.md").write_text(make_card_text("sk-alpha", h2_list=bad_h2), encoding="utf-8")
    r_bad = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_bad.returncode == 1 and "SIX_H2_INVALID" in json.loads(r_bad.stdout)["failures"]


# 5. line count hard limit 500 / soft warn 160
def test_05_line_limits(tmp_path):
    troot, sk_dir, _ = make_team(tmp_path, lines_pad=190)
    tlist = tmp_path / "targets.json"
    write_json(tlist, ["sk-alpha"])
    r_warn = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_warn.returncode == 0
    assert any("CARD_OVER_160_SOFT" in w for w in json.loads(r_warn.stdout)["warnings"])

    (sk_dir / "SKILL.md").write_text(make_card_text("sk-alpha", lines_pad=500), encoding="utf-8")
    r_fail = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_fail.returncode == 1 and "CARD_OVER_500_LINES" in json.loads(r_fail.stdout)["failures"]


# 6. section 6 anti-false-positive + references/ and scripts/ rules
def test_06_section6_refs_and_scripts(tmp_path):
    troot, sk_dir, _ = make_team(tmp_path)
    (sk_dir / "licenses").mkdir()
    (sk_dir / "licenses" / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (sk_dir / "SOURCE.json").write_text("{}\n", encoding="utf-8")
    tlist = tmp_path / "targets.json"
    write_json(tlist, ["sk-alpha"])
    assert run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist]).returncode == 0

    # Non-flat references/
    (sk_dir / "references" / "nested").mkdir(parents=True)
    r_nest = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_nest.returncode == 1 and "REFERENCES_NOT_FLAT_MD" in json.loads(r_nest.stdout)["failures"]

    # Clean flat references + scripts check
    (sk_dir / "references" / "nested").rmdir()
    (sk_dir / "references" / "guide.md").write_text("info\n", encoding="utf-8")
    (sk_dir / "scripts").mkdir()
    (sk_dir / "scripts" / "check.py").write_text("print('ok')\n", encoding="utf-8")
    bad_sec6 = "- `references/guide.md`：说明\n- `scripts/check.py`：仅命令 python check.py\n"
    (sk_dir / "SKILL.md").write_text(make_card_text("sk-alpha", sec6=bad_sec6), encoding="utf-8")
    r_sc_bad = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_sc_bad.returncode == 1 and "SCRIPTS_INDEX_INCOMPLETE" in json.loads(r_sc_bad.stdout)["failures"]

    good_sec6 = "- `references/guide.md`：按需读\n- `scripts/check.py`：python scripts/check.py，期望退出码 0，产物 report.json\n"
    (sk_dir / "SKILL.md").write_text(make_card_text("sk-alpha", sec6=good_sec6), encoding="utf-8")
    assert run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist]).returncode == 0


# 7. C-class router & baseline-json (including missing key -> rc=1, missing flag -> rc=2)
def test_07_c_class_and_baseline(tmp_path):
    troot, sk_dir, baseline = make_team(tmp_path, skill_id="sk-c", router=True)
    tlist = tmp_path / "targets.json"
    bfile = tmp_path / "baseline.json"
    write_json(tlist, ["sk-c"])

    # Missing --baseline-json for C-class -> rc 2
    assert run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist]).returncode == 2

    # Dict value format {"sha256": ...} accepted
    write_json(bfile, {k: {"sha256": v} for k, v in baseline.items()})
    assert run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--baseline-json", bfile]).returncode == 0

    # Missing key in baseline -> FAIL BASELINE_ENTRY_MISSING rc 1
    incomplete = dict(baseline)
    incomplete.pop(next(iter(incomplete)))
    write_json(bfile, incomplete)
    r_miss = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--baseline-json", bfile])
    assert r_miss.returncode == 1 and "BASELINE_ENTRY_MISSING" in json.loads(r_miss.stdout)["failures"]

    # Tamper original SKILL.md byte -> C_ORIGINAL_BYTES_CHANGED
    write_json(bfile, baseline)
    (sk_dir / "SKILL.md").write_text((sk_dir / "SKILL.md").read_text(encoding="utf-8") + "!", encoding="utf-8")
    r_chg = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--baseline-json", bfile])
    assert r_chg.returncode == 1 and "C_ORIGINAL_BYTES_CHANGED" in json.loads(r_chg.stdout)["failures"]


# 8. absent stage-skills.json now skips cleanly (outer-layer upgrade must not break teams without it)
def test_08_skip_stage_skills(tmp_path):
    troot, _, _ = make_team(tmp_path)
    (troot / "stage-skills.json").unlink()
    tlist = tmp_path / "targets.json"
    write_json(tlist, [])
    r1 = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r1.returncode == 0, r1.stdout + r1.stderr
    out1 = json.loads(r1.stdout)
    assert out1["checks"]["stage_skills_present"] is False
    assert out1["checks"]["stage_skills_skipped"] is True
    assert out1["failures"] == []
    r2 = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--skip-stage-skills"])
    assert r2.returncode == 0


# 9. g9 report mode + enforce positive + empty appliedSkills allowed (E123-2)
def test_09_g9_report_and_empty_applied(tmp_path):
    ss = tmp_path / "stage-skills.json"
    write_json(ss, {
        "schema": "ai-team-stage-skills/v1",
        "team": "demo",
        "stages": {
            "BUILD": {"requiredSkills": ["sk-a"], "optionalSkills": ["sk-b"]},
            "OPT": {"requiredSkills": [], "optionalSkills": ["sk-b"]},
        },
    })
    rdir, lock_sha, _ = make_child_run(
        tmp_path, "c1", "p1", ["sk-a@1.0.0", "sk-b@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-a"], "skippedSkills": [{"skillId": "sk-b", "reason": "未触及此可选分支"}]},
    )
    r_rep = run_py(G9_PY, ["--run-dir", rdir, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lock_sha, "--stage-skills", ss])
    assert r_rep.returncode == 0
    obj = json.loads(r_rep.stdout)
    assert obj["mode"] == "report" and obj["reportScope"] == "stage" and obj["gateVerdict"] == "REPORT_ONLY" and obj["completed"] is True
    for forbidden in ("ok", "pass", "passed", "gatePass"):
        assert forbidden not in obj
    assert all(obj["checks"].values())

    r_enf = run_py(G9_PY, ["--run-dir", rdir, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lock_sha, "--stage-skills", ss, "--enforce"])
    assert r_enf.returncode == 0 and json.loads(r_enf.stdout)["ok"] is True

    # E123-2: appliedSkills == [] permitted when requiredSkills == []
    rdir2, lock_sha2, _ = make_child_run(
        tmp_path, "c2", "p1", ["sk-b@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "OPT", "appliedSkills": [], "skippedSkills": [{"skillId": "sk-b", "reason": "本轮纯路由检查无需应用"}]},
    )
    r_empty = run_py(G9_PY, ["--run-dir", rdir2, "--expected-stage", "OPT", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lock_sha2, "--stage-skills", ss, "--enforce"])
    assert r_empty.returncode == 0 and json.loads(r_empty.stdout)["ok"] is True


# 10. g9 comprehensive negatives (report rc=0, enforce rc=1, word-boundary todo)
@pytest.mark.parametrize("case,expected_code", [
    ("applied_not_in_ctx", "APPLIED_NOT_IN_CONTEXT"),
    ("missing_accounted", "CONTEXT_NOT_ACCOUNTED"),
    ("bad_reason_tbd", "SKIPPED_REASON_INVALID"),
    ("bad_stage", "RECEIPT_STAGE_MISMATCH"),
    ("req_skipped", "REQUIRED_SKILL_NOT_APPLIED"),
    ("req_undelivered", "SKILL_NOT_DELIVERED"),
    ("overlap", "APPLIED_SKIPPED_OVERLAP"),
    ("hash_mismatch", "RECEIPT_HASH_MISMATCH"),
    ("no_work_output", "RECEIPT_NOT_IN_WORK_OUTPUTS"),
    ("bad_parent", "PARENT_RUN_ID_MISMATCH"),
    ("bad_lock_sha", "CHILD_RUN_LOCK_SHA_MISMATCH"),
])
def test_10_g9_negatives(tmp_path, case, expected_code):
    ss = tmp_path / "stage-skills.json"
    req_list = ["sk-a"] if case != "req_undelivered" else ["sk-a", "sk-uninjected"]
    write_json(ss, {"schema": "ai-team-stage-skills/v1", "team": "demo", "stages": {"BUILD": {"requiredSkills": req_list, "optionalSkills": []}}})
    rec = {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-a"], "skippedSkills": [{"skillId": "sk-b", "reason": "autodoctor check skipped"}]}
    if case == "applied_not_in_ctx":
        rec["appliedSkills"].append("sk-ghost")
    elif case == "missing_accounted":
        rec["skippedSkills"] = []
    elif case == "bad_reason_tbd":
        rec["skippedSkills"][0]["reason"] = "TBD later"
    elif case == "bad_stage":
        rec["stage"] = "WORK"
    elif case == "req_skipped":
        rec["appliedSkills"] = []
        rec["skippedSkills"].append({"skillId": "sk-a", "reason": "主动跳过必填技能"})
    elif case == "overlap":
        rec["skippedSkills"].append({"skillId": "sk-a", "reason": "重复声明测试"})

    rdir, lock_sha, _ = make_child_run(tmp_path, "cn", "p1", ["sk-a@1.0.0", "sk-b@1.0.0"], rec, tamper_receipt_only=(case == "hash_mismatch"))
    if case == "no_work_output":
        st = json.loads((rdir / "state.json").read_text(encoding="utf-8"))
        st["completed"][0]["outputs"] = [st["completed"][0]["outputs"][0]]
        write_json(rdir / "state.json", st)
    exp_parent = "other-parent" if case == "bad_parent" else "p1"
    exp_sha = ("0" * 64) if case == "bad_lock_sha" else lock_sha

    r_rep = run_py(G9_PY, ["--run-dir", rdir, "--expected-stage", "BUILD", "--expected-parent-run-id", exp_parent, "--child-run-lock-sha256", exp_sha, "--stage-skills", ss])
    assert r_rep.returncode == 0
    assert expected_code in json.loads(r_rep.stdout)["failures"]

    r_enf = run_py(G9_PY, ["--run-dir", rdir, "--expected-stage", "BUILD", "--expected-parent-run-id", exp_parent, "--child-run-lock-sha256", exp_sha, "--stage-skills", ss, "--enforce"])
    assert r_enf.returncode == 1
    assert expected_code in json.loads(r_enf.stdout)["failures"]


# 11. g9 bad input rc=2 and --closure mode
def test_11_g9_bad_input_and_closure(tmp_path):
    r_bad = run_py(G9_PY, ["--run-dir", tmp_path / "nope", "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", "a" * 64, "--stage-skills", tmp_path / "ss.json"])
    assert r_bad.returncode == 2 and r_bad.stderr.strip()

    c1, _, _ = make_child_run(tmp_path, "c1", "p1", ["sk-a@1.0.0"], {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-a"], "skippedSkills": []})
    c2, _, _ = make_child_run(tmp_path, "c2", "p1", ["sk-b@1.0.0"], {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-b"], "skippedSkills": []})
    pdir = tmp_path / "p1"
    pdir.mkdir()
    cand_ok = tmp_path / "cl-ok.json"
    write_json(cand_ok, {"contextSkills": ["sk-a", "sk-b"]})
    r_ok = run_py(G9_PY, ["--closure", "--parent-run-dir", pdir, "--child-run-dir", c1, "--child-run-dir", c2, "--closure-candidate", cand_ok])
    assert r_ok.returncode == 0
    obj_ok = json.loads(r_ok.stdout)
    assert obj_ok["mode"] == "report" and obj_ok["reportScope"] == "closure" and obj_ok["gateVerdict"] == "REPORT_ONLY" and "ok" not in obj_ok
    assert obj_ok["checks"]["closure_context_skills_match"] is True

    cand_bad = tmp_path / "cl-bad.json"
    write_json(cand_bad, {"contextSkills": ["sk-a", "sk-b", "sk-extra"]})
    r_mismatch = run_py(G9_PY, ["--closure", "--parent-run-dir", pdir, "--child-run-dir", c1, "--child-run-dir", c2, "--closure-candidate", cand_bad])
    assert r_mismatch.returncode == 0 and "CLOSURE_CONTEXT_SKILLS_MISMATCH" in json.loads(r_mismatch.stdout)["failures"]


# 12. g10 thresholds, normalization (incl. :line:col), four top-level keys, budget.maxRepair ignored
def test_12_g10_thresholds_and_normalization(tmp_path):
    troot, _, _ = make_team(tmp_path, max_rounds=3, repeat_limit=2, max_repair=1)
    rdir = tmp_path / "rounds"
    rdir.mkdir()
    write_json(rdir / "round-1-critique.json", make_critique("pass"))
    r1 = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rdir])
    assert r1.returncode == 0
    o1 = json.loads(r1.stdout)
    assert o1["schemaOrInvariantOk"] is True and o1["escalate"] is False and o1["lastStatus"] == "pass" and o1["needsRework"] is False
    assert o1["budgetMaxRepair"] == 1

    # 2 rounds same normalized blocking fingerprint (incl. :line:col)
    rrep = tmp_path / "rrep"
    rrep.mkdir()
    write_json(rrep / "round-1-critique.json", make_critique("blocked", [{"defectId": "d-0001", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e1", "fixHint": "f1", "target": "./work/Foo.py#L10", "blocking": True}]))
    write_json(rrep / "round-2-critique.json", make_critique("blocked", [{"defectId": "d-0002", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e2", "fixHint": "f2", "target": "work/foo.py:99:5", "blocking": True}]))
    card_out = tmp_path / "card.txt"
    r2 = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rrep, "--out-escalation-card", card_out])
    assert r2.returncode == 1
    o2 = json.loads(r2.stdout)
    assert o2["tripRepeat"] is True and o2["escalate"] is True and o2["needsRework"] is False
    assert "熔断触发" in card_out.read_text(encoding="utf-8") and "仅预算展示" in card_out.read_text(encoding="utf-8")

    # 3 distinct blocked rounds -> tripRounds True; 2 distinct blocked -> needsRework True
    r3d = tmp_path / "r3"
    r3d.mkdir()
    for i in (1, 2):
        write_json(r3d / f"round-{i}-critique.json", make_critique("blocked", [{"defectId": f"d-00{i}a", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e", "fixHint": "f", "target": f"work/f{i}.py", "blocking": True}]))
    r_mid = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", r3d])
    assert r_mid.returncode == 1
    om = json.loads(r_mid.stdout)
    assert om["tripRounds"] is False and om["escalate"] is False and om["needsRework"] is True

    write_json(r3d / "round-3-critique.json", make_critique("blocked", [{"defectId": "d-003a", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e", "fixHint": "f", "target": "work/f3.py", "blocking": True}]))
    r_end = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", r3d])
    assert r_end.returncode == 1
    assert json.loads(r_end.stdout)["tripRounds"] is True


# 13. g10 fail-closed schema/invariant/evidence checks + rc 2
def test_13_g10_fail_closed(tmp_path):
    troot, _, _ = make_team(tmp_path)
    empty_file = tmp_path / "empty.log"
    empty_file.write_text("", encoding="utf-8")

    cases = [
        ("pass_with_blocking", make_critique("pass", [{"defectId": "d-0001", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e", "fixHint": "f", "target": "a.py", "blocking": True}]), "G10_STATUS_INVARIANT_VIOLATED"),
        ("blocked_no_reason", make_critique("blocked", [], ev_missing=[]), "G10_STATUS_INVARIANT_VIOLATED"),
        ("missing_target", make_critique("blocked", [{"defectId": "d-0001", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e", "fixHint": "f", "blocking": True}]), "G10_DEFECT_TARGET_MISSING"),
        ("bad_dim", make_critique("blocked", [{"defectId": "d-0001", "dimension": "security", "stage": "IMPLEMENT", "severity": "high", "evidence": "e", "fixHint": "f", "target": "a.py", "blocking": True}]), "G10_DEFECT_SCHEMA_INVALID"),
        ("bad_defect_id", make_critique("blocked", [{"defectId": "bad", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e", "fixHint": "f", "target": "a.py", "blocking": True}]), "G10_DEFECT_SCHEMA_INVALID"),
        ("bad_stage", make_critique("blocked", [{"defectId": "d-0001", "dimension": "fact", "stage": "impl", "severity": "high", "evidence": "e", "fixHint": "f", "target": "a.py", "blocking": True}]), "G10_DEFECT_SCHEMA_INVALID"),
        ("pass_empty_ev", make_critique("pass", checked=[{"acceptanceId": "A1", "result": "pass", "evidenceRef": str(empty_file)}]), "G10_CHECKED_PASS_EVIDENCE_INVALID"),
        ("notrun_no_ev", make_critique("pass", checked=[{"acceptanceId": "A1", "result": "not-run"}]), "G10_CHECKED_NOT_RUN_EVIDENCE_MISSING"),
    ]
    for name, cobj, code in cases:
        rd = tmp_path / name
        rd.mkdir()
        write_json(rd / "round-1-critique.json", cobj)
        r = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd])
        assert r.returncode == 1, name
        out = json.loads(r.stdout)
        assert out["schemaOrInvariantOk"] is False and code in out["failures"], (name, out)

    # Usage error -> rc 2
    rd_ok = tmp_path / "ok"
    rd_ok.mkdir()
    write_json(rd_ok / "round-1-critique.json", make_critique("pass"))
    assert run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd_ok, "--expect-committed"]).returncode == 2


# 14. g10 Patch F deep JSON equality
def test_14_g10_patch_f_deep_equality(tmp_path):
    troot, _, _ = make_team(tmp_path)
    rd = tmp_path / "rounds"
    rd.mkdir()
    obj = make_critique("pass")
    (rd / "round-1-critique.json").write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")

    pdir = tmp_path / "parent"
    out_rel = "evidence/REVIEW/1/output.json"
    out_path = pdir / out_rel
    write_json(out_path, obj, indent=4)
    write_json(pdir / "state.json", {"status": "running", "completed": [{"stageId": "REVIEW", "attempt": 1, "outputs": [{"path": out_rel, "sha256": sha256_file(out_path), "size": out_path.stat().st_size}]}]})

    r_eq = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd, "--parent-run-dir", pdir, "--expect-committed"])
    assert r_eq.returncode == 0
    assert json.loads(r_eq.stdout)["committedEqual"] is True

    # --expect-uncommitted fails when equal
    r_ueq = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd, "--parent-run-dir", pdir, "--expect-uncommitted"])
    assert r_ueq.returncode == 1 and "G10_UNCOMMITTED_CHECK_FAILED" in json.loads(r_ueq.stdout)["failures"]

    # --expect-uncommitted passes when no REVIEW committed yet
    pdir2 = tmp_path / "parent-empty"
    write_json(pdir2 / "state.json", {"status": "waiting-for-input", "completed": []})
    r_none = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd, "--parent-run-dir", pdir2, "--expect-uncommitted"])
    assert r_none.returncode == 0 and json.loads(r_none.stdout)["committedChecked"] is False


# 15. review (G2/G8) positive and negative cases
def test_15_review_g2_and_g8(tmp_path):
    bp = tmp_path / "blind"
    bp.mkdir()
    code_f = bp / "app.py"
    code_f.write_text("def f(): return 1\n", encoding="utf-8")
    bm = bp / "blind-manifest.json"
    write_json(bm, {"files": [{"path": "app.py", "sha256": sha256_file(code_f), "size": code_f.stat().st_size, "sourceKind": "code-artifact"}]})
    bm_sha = sha256_file(bm)

    crit = tmp_path / "critique.json"
    write_json(crit, make_critique("pass", iso={"authorDefenseExcluded": True, "reasoningExcluded": True, "blindPackRef": str(bm), "blindPackSha256": bm_sha}))
    mv = tmp_path / "mv.json"
    write_json(mv, [{"id": "AC1", "claim": "returns 1"}])
    ev = tmp_path / "pytest.log"
    ev.write_text("1 passed\n", encoding="utf-8")
    rec = tmp_path / "rec.json"
    write_json(rec, {"items": [{"mustVerifyId": "AC1", "evidencePath": str(ev), "evidenceSha256": sha256_file(ev), "responsibleStage": "IMPLEMENT"}]})

    runs = tmp_path / "runs"
    cdir, lock_sha, _ = make_child_run(runs, "child-1", "parent-x", ["sk-a@1.0.0"], {"schema": "ai-skill-receipt/v1", "stage": "IMPLEMENT", "appliedSkills": ["sk-a"], "skippedSkills": []})
    fo = tmp_path / "fanout.json"
    write_json(fo, {"branches": [{"branch": 1, "stage": "IMPLEMENT", "worker": "implement", "childRunId": "child-1", "childRunLockSha256": lock_sha, "status": "completed"}]})

    r_ok = run_py(AUDIT_PY, ["review", "--critique", crit, "--blind-pack-dir", bp, "--blind-manifest", bm, "--must-verify-file", mv, "--reconciliation-file", rec, "--fanout-output", fo, "--runs-root", runs, "--expected-parent-run-id", "parent-x"])
    assert r_ok.returncode == 0 and json.loads(r_ok.stdout)["ok"] is True

    # Negative: bad childRunLockSha256
    write_json(fo, {"branches": [{"branch": 1, "stage": "IMPLEMENT", "worker": "implement", "childRunId": "child-1", "childRunLockSha256": "1" * 64, "status": "completed"}]})
    r_bad_lock = run_py(AUDIT_PY, ["review", "--fanout-output", fo, "--runs-root", runs, "--expected-parent-run-id", "parent-x"])
    assert r_bad_lock.returncode == 1 and "G8_CHILD_LOCK_HASH_MISMATCH" in json.loads(r_bad_lock.stdout)["failures"]

    # Negative: author output in pack & unlisted file
    (bp / "extra.txt").write_text("oops\n", encoding="utf-8")
    r_unl = run_py(AUDIT_PY, ["review", "--critique", crit, "--blind-pack-dir", bp, "--blind-manifest", bm])
    assert r_unl.returncode == 1 and "G2_UNLISTED_FILE_IN_PACK" in json.loads(r_unl.stdout)["failures"]


def test_15b_review_g8_v2_canonical_child_lock(tmp_path):
    runs = tmp_path / "runs"
    cdir, _, _ = make_child_run(runs, "child-v2", "parent-v2", ["sk-a@1.0.0"], {"schema": "ai-skill-receipt/v1", "stage": "IMPLEMENT", "appliedSkills": ["sk-a"], "skippedSkills": []})
    lock_path = cdir / "run-lock.json"
    lock_obj = json.loads(lock_path.read_text(encoding="utf-8"))
    # Rewrite with non-canonical formatting so raw bytes sha256 != canonical sha256.
    lock_path.write_bytes((json.dumps(lock_obj, ensure_ascii=False, indent=4, sort_keys=False) + "\n").encode("utf-8"))
    raw_sha = sha256_file(lock_path)
    canon_bytes = json.dumps(lock_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    import hashlib
    canon_sha = hashlib.sha256(canon_bytes).hexdigest()
    assert raw_sha != canon_sha

    fo = tmp_path / "fanout-v2.json"
    # Positive: v2 childLockSha256 (canonical) + childRunLockFileRef.sha256 (raw bytes) + paired null cancelled branch
    write_json(fo, {"branches": [
        {"branch": 1, "stage": "IMPLEMENT", "worker": "implement", "childRunId": "child-v2", "childLockSha256": canon_sha, "childRunLockFileRef": {"path": "child-v2/run-lock.json", "sha256": raw_sha}, "status": "completed"},
        {"branch": 2, "stage": "SPEC", "worker": "spec", "childRunId": None, "childLockSha256": None, "status": "cancelled", "error": "upstream stopped"},
    ]})
    r_ok = run_py(AUDIT_PY, ["review", "--fanout-output", fo, "--runs-root", runs, "--expected-parent-run-id", "parent-v2"])
    assert r_ok.returncode == 0 and json.loads(r_ok.stdout)["ok"] is True

    # Negative: raw sha passed in childLockSha256 must fail on non-canonical lock JSON
    write_json(fo, {"branches": [{"branch": 1, "stage": "IMPLEMENT", "worker": "implement", "childRunId": "child-v2", "childLockSha256": raw_sha, "status": "completed"}]})
    r_raw = run_py(AUDIT_PY, ["review", "--fanout-output", fo, "--runs-root", runs, "--expected-parent-run-id", "parent-v2"])
    assert r_raw.returncode == 1 and "G8_CHILD_LOCK_HASH_MISMATCH" in json.loads(r_raw.stdout)["failures"]

    # Negative: mismatched childRunLockFileRef.sha256 must fail
    write_json(fo, {"branches": [{"branch": 1, "stage": "IMPLEMENT", "worker": "implement", "childRunId": "child-v2", "childLockSha256": canon_sha, "childRunLockFileRef": {"path": "child-v2/run-lock.json", "sha256": "2" * 64}, "status": "completed"}]})
    r_ref = run_py(AUDIT_PY, ["review", "--fanout-output", fo, "--runs-root", runs, "--expected-parent-run-id", "parent-v2"])
    assert r_ref.returncode == 1 and "G8_CHILD_LOCK_HASH_MISMATCH" in json.loads(r_ref.stdout)["failures"]

    # Negative: half-null cancelled branch must fail
    write_json(fo, {"branches": [{"branch": 2, "stage": "SPEC", "worker": "spec", "childRunId": None, "childLockSha256": canon_sha, "status": "cancelled", "error": "bad"}]})
    r_half = run_py(AUDIT_PY, ["review", "--fanout-output", fo, "--runs-root", runs, "--expected-parent-run-id", "parent-v2"])
    assert r_half.returncode == 1 and "G8_CHILD_LOCK_HASH_MISMATCH" in json.loads(r_half.stdout)["failures"]


# 16. g3 isolated re-run (does not touch source directory)
def test_16_g3_isolated_rerun(tmp_path):
    script = tmp_path / "mock_check.py"
    script.write_text(
        "import json, pathlib, sys\n"
        "d = json.loads(pathlib.Path('output.json').read_text(encoding='utf-8'))\n"
        "bad = 'tbd' in json.dumps(d).lower()\n"
        "pathlib.Path('expert-work-check.json').write_text(json.dumps({'status': 'failed' if bad else 'passed', 'findings': ['TBD'] if bad else []}), encoding='utf-8')\n"
        "sys.exit(1 if bad else 0)\n",
        encoding="utf-8",
    )
    src_dir = tmp_path / "src"
    out_ok = src_dir / "output.json"
    write_json(out_ok, {"status": "pass", "deliverables": [{"name": "a", "path": "a.py", "status": "delivered"}]})
    before = sorted(p.name for p in src_dir.iterdir())
    r_ok = run_py(AUDIT_PY, ["g3", "--work-output", out_ok, "--script", script, "--workdir", tmp_path / "w"])
    assert r_ok.returncode == 0 and json.loads(r_ok.stdout)["ok"] is True
    assert sorted(p.name for p in src_dir.iterdir()) == before

    out_bad = tmp_path / "bad_output.json"
    write_json(out_bad, {"status": "pass", "summary": "TBD"})
    r_bad = run_py(AUDIT_PY, ["g3", "--work-output", out_bad, "--script", script, "--workdir", tmp_path / "w"])
    assert r_bad.returncode == 1 and json.loads(r_bad.stdout)["ok"] is False


# 17. Bug A regression (E123-1): R1/R2 distinct blocking defects, R3 pass -> must NOT trip rounds
def test_17_g10_bug_a_round3_pass_not_tripped(tmp_path):
    troot, _, _ = make_team(tmp_path, max_rounds=3, repeat_limit=2)
    rd = tmp_path / "r"
    rd.mkdir()
    write_json(rd / "round-1-critique.json", make_critique("blocked", [{"defectId": "d-a001", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e1", "fixHint": "f1", "target": "work/alpha.py", "blocking": True}]))
    write_json(rd / "round-2-critique.json", make_critique("blocked", [{"defectId": "d-a002", "dimension": "completeness", "stage": "IMPLEMENT", "severity": "high", "evidence": "e2", "fixHint": "f2", "target": "work/beta.py", "blocking": True}]))
    write_json(rd / "round-3-critique.json", make_critique("pass", []))
    r = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd])
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["tripRounds"] is False and out["schemaOrInvariantOk"] is True and out["escalate"] is False and out["lastStatus"] == "pass" and out["needsRework"] is False


# 18. Bug B regression (E123-1): repeated non-blocking nit must NOT trip repeatLimit
def test_18_g10_bug_b_non_blocking_repeat_not_tripped(tmp_path):
    troot, _, _ = make_team(tmp_path, max_rounds=3, repeat_limit=2)
    rd = tmp_path / "r"
    rd.mkdir()
    write_json(rd / "round-1-critique.json", make_critique("blocked", [
        {"defectId": "d-b001", "dimension": "fact", "stage": "IMPLEMENT", "severity": "high", "evidence": "e1", "fixHint": "f1", "target": "work/core.py", "blocking": True},
        {"defectId": "d-b002", "dimension": "consistency", "stage": "IMPLEMENT", "severity": "low", "evidence": "style", "fixHint": "optional", "target": "work/nit.py", "blocking": False},
    ]))
    write_json(rd / "round-2-critique.json", make_critique("pass", [
        {"defectId": "d-b003", "dimension": "consistency", "stage": "IMPLEMENT", "severity": "low", "evidence": "style", "fixHint": "optional", "target": "work/nit.py", "blocking": False},
    ]))
    r = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd])
    assert r.returncode == 0, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["tripRepeat"] is False and out["escalate"] is False and out["needsRework"] is False


# 19. Bug C regression (E123-1): missing blocking field must fail closed
def test_19_g10_bug_c_missing_blocking_fails_closed(tmp_path):
    troot, _, _ = make_team(tmp_path, max_rounds=3, repeat_limit=2)
    rd = tmp_path / "r"
    rd.mkdir()
    write_json(rd / "round-1-critique.json", make_critique("pass", [
        {"defectId": "d-c001", "dimension": "fact", "stage": "IMPLEMENT", "severity": "low", "evidence": "e", "fixHint": "f", "target": "work/x.py"},
    ]))
    r = run_py(AUDIT_PY, ["g10", "--team-root", troot, "--rounds-dir", rd])
    assert r.returncode == 1, r.stdout + r.stderr
    out = json.loads(r.stdout)
    assert out["schemaOrInvariantOk"] is False and "G10_BLOCKING_NOT_BOOL" in out["failures"]


# --- Track 1 Map #126 additions: v2 stage-skills, catalogLoaded, non-bundling assertions ---

def _make_v2_team_with_catalog(tmp_path: Path, skill_a_body: str = None, skill_b_body: str = None):
    troot = tmp_path / "team-v2"
    troot.mkdir(parents=True, exist_ok=True)
    team_yaml = {
        "schema": "ai-team/v1",
        "id": "v2demo",
        "version": "1.0.0",
        "roles": [{"name": "worker-a", "agent": "agent-a", "canWrite": False}],
        "graph": [{"stage": "INTAKE"}, {"stage": "BUILD"}, {"stage": "REVIEW"}],
        "stages": {"INTAKE": {"worker": "worker-a"}, "BUILD": {"worker": "worker-a"}, "REVIEW": {"worker": "worker-a"}},
        "budget": {"perStage": 8000, "total": 120000, "maxRepair": 3, "warnAtPercent": 80},
        "critique": {"dimensions": ["fact"], "maxRounds": 3, "repeatLimit": 2},
    }
    (troot / "team.yaml").write_text(yaml.safe_dump(team_yaml, allow_unicode=True), encoding="utf-8")
    write_json(troot / "stage-map.json", {"agents": {"worker-a": "agent-a"}})
    sk_root = troot / "agents" / "agent-a" / "skills"
    bodies = {
        "sk-core": skill_a_body or "---\nname: core-display\ndescription: core skill description\n---\n核心步骤说明：必须先核验输入再输出交付。\n",
        "sk-opt": "---\nname: opt-display\ndescription: opt skill description\n---\n可选增强说明：仅在需要深度分析时启用。\n",
        "sk-cat": skill_b_body or "---\nname: cat-display\ndescription: catalog menu description text\n---\n正文独家段落：请按目录结构逐条核对边界并记录来源哈希。\n",
        "sk-extra": "---\nname: extra-display\ndescription: extra skill description\n---\n额外未列允许集技能正文，仅作常驻越界负例测试。\n",
    }
    shas = {}
    for sid, txt in bodies.items():
        sd = sk_root / sid
        sd.mkdir(parents=True, exist_ok=True)
        write_json(sd / "manifest.json", {"id": sid, "version": "1.0.0", "entry": "SKILL.md"})
        (sd / "SKILL.md").write_text(txt, encoding="utf-8")
        (sd / "SHA256SUMS").write_text("dummy\n", encoding="utf-8")
        shas[sid] = sha256_file(sd / "SKILL.md")

    awf = troot / "agents" / "agent-a" / "workflow" / "workflow.yaml"
    awf.parent.mkdir(parents=True, exist_ok=True)
    awf.write_text(yaml.safe_dump({
        "scenarios": {
            "standard": {"skills": ["sk-core@1.0.0", "sk-opt@1.0.0"]},
            "task-02": {"skills": ["sk-core@1.0.0", "sk-cat@1.0.0"]},
        }
    }), encoding="utf-8")
    ss_obj = {
        "schema": "ai-team-stage-skills/v2",
        "team": "v2demo",
        "stages": {
            "BUILD": {
                "defaultScenario": "standard",
                "scenarios": {
                    "standard": {"expectedRequired": ["sk-core"], "expectedAllowed": ["sk-opt"]},
                    "task-02": {"expectedRequired": ["sk-core", "sk-cat"], "expectedAllowed": ["sk-opt"]},
                },
            }
        },
    }
    write_json(troot / "stage-skills.json", ss_obj)
    return troot, sk_root, shas


def _make_catalog_run(tmp_path: Path, run_id: str, troot: Path, shas: dict, scenario, context_skills: list, receipt_obj: dict, omit_snapshot=False, corrupt_snapshot=False):
    rdir = tmp_path / run_id
    rdir.mkdir(parents=True, exist_ok=True)
    snap_obj = {
        "schema": "ai-skill-menu-snapshot/v1",
        "skills": [
            {"id": "sk-core", "name": "core-display", "description": "core skill description", "entryRel": "SKILL.md", "sha256": shas["sk-core"], "contentManifestSha256": "0" * 64, "disableModelInvocation": False},
            {"id": "sk-opt", "name": "opt-display", "description": "opt skill description", "entryRel": "SKILL.md", "sha256": shas["sk-opt"], "contentManifestSha256": "0" * 64, "disableModelInvocation": False},
            {"id": "sk-cat", "name": "cat-display", "description": "catalog menu description text", "entryRel": "SKILL.md", "sha256": shas["sk-cat"], "contentManifestSha256": "0" * 64, "disableModelInvocation": False},
        ],
    }
    snap_path = rdir / "catalog" / "menu-snapshot.json"
    write_json(snap_path, snap_obj)
    cat_sha = sha256_file(snap_path)
    if omit_snapshot:
        snap_path.unlink()
    elif corrupt_snapshot:
        snap_path.write_text(snap_path.read_text(encoding="utf-8") + " ", encoding="utf-8")

    lock_obj = {
        "parentRunId": "p1",
        "selection": {"agent": "agent-a@1.0.0"},
        "execution": {"contextSkills": context_skills, "catalogSha256": cat_sha},
    }
    if scenario is not None:
        lock_obj["execution"]["scenario"] = scenario
    write_json(rdir / "run-lock.json", lock_obj)

    rec_rel = "evidence/WORK/1/skill-receipt.json"
    rec_path = rdir / rec_rel
    write_json(rec_path, receipt_obj)
    out_rel = "evidence/WORK/1/output.json"
    out_path = rdir / out_rel
    write_json(out_path, {"status": "pass"})
    write_json(rdir / "state.json", {
        "status": "succeeded",
        "completed": [{
            "stageId": "WORK",
            "attempt": 1,
            "outputs": [
                {"path": out_rel, "sha256": sha256_file(out_path), "size": out_path.stat().st_size},
                {"path": rec_rel, "sha256": sha256_file(rec_path), "size": rec_path.stat().st_size},
            ],
        }],
    })
    return rdir, sha256_file(rdir / "run-lock.json")


# 20. team_spec_lint v2 positive & negative cases
def test_20_spec_lint_v2_pos_and_neg(tmp_path):
    troot, _, _ = _make_v2_team_with_catalog(tmp_path)
    tlist = tmp_path / "targets.json"
    write_json(tlist, [])
    r_ok = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert json.loads(r_ok.stdout)["details"]["stageSkillsSchema"] == "ai-team-stage-skills/v2"

    # Negative: unknown scenario not in workflow.yaml
    ss_bad = json.loads((troot / "stage-skills.json").read_text(encoding="utf-8"))
    ss_bad["stages"]["BUILD"]["scenarios"]["no-such-scn"] = {"expectedRequired": [], "expectedAllowed": []}
    write_json(troot / "stage-skills.json", ss_bad)
    r_bad = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist])
    assert r_bad.returncode == 1 and "STAGE_SKILLS_INVALID" in json.loads(r_bad.stdout)["failures"]


# 21. g9 v2 + catalogLoaded positive (with & without catalogLoaded, plus defaultScenario fallback)
def test_21_g9_v2_catalog_loaded_positive(tmp_path):
    troot, _, shas = _make_v2_team_with_catalog(tmp_path)
    ss = troot / "stage-skills.json"

    # (a) WITH catalogLoaded satisfying expectedRequired sk-cat on task-02
    rdir1, lsha1 = _make_catalog_run(
        tmp_path, "cv1", troot, shas, "task-02", ["sk-core@1.0.0"],
        {
            "schema": "ai-skill-receipt/v1",
            "stage": "BUILD",
            "appliedSkills": ["sk-core"],
            "skippedSkills": [],
            "catalogLoaded": [{
                "id": "sk-cat",
                "sha256": shas["sk-cat"],
                "purpose": "按需读取边界核对指引",
                "evidenceQuote": "正文独家段落：请按目录结构逐条核对边界并记录来源哈希。",
            }],
        },
    )
    r1 = run_py(G9_PY, ["--run-dir", rdir1, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha1, "--stage-skills", ss, "--enforce"])
    assert r1.returncode == 0, r1.stdout + r1.stderr
    assert json.loads(r1.stdout)["ok"] is True

    # (b) WITHOUT catalogLoaded: explicit scenario="standard" passes enforce;
    #     scenario=None under v2 records scenarioFromLock=None, scenarioFallbackUsed=True, SCENARIO_FALLBACK_FORBIDDEN (#150 correction A)
    rdir2, lsha2 = _make_catalog_run(
        tmp_path, "cv2", troot, shas, "standard", ["sk-core@1.0.0", "sk-opt@1.0.0"],
        {
            "schema": "ai-skill-receipt/v1",
            "stage": "BUILD",
            "appliedSkills": ["sk-core"],
            "skippedSkills": [{"skillId": "sk-opt", "reason": "本轮无需深度分析"}],
        },
    )
    r2 = run_py(G9_PY, ["--run-dir", rdir2, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha2, "--stage-skills", ss, "--enforce"])
    assert r2.returncode == 0, r2.stdout + r2.stderr
    o2 = json.loads(r2.stdout)
    assert o2["ok"] is True and o2["details"]["resolvedScenario"] == "standard" and o2["details"]["scenarioFromLock"] == "standard" and o2["details"]["scenarioFallbackUsed"] is False

    rdir2_fb, lsha2_fb = _make_catalog_run(
        tmp_path, "cv2-fb", troot, shas, None, ["sk-core@1.0.0", "sk-opt@1.0.0"],
        {
            "schema": "ai-skill-receipt/v1",
            "stage": "BUILD",
            "appliedSkills": ["sk-core"],
            "skippedSkills": [{"skillId": "sk-opt", "reason": "本轮无需深度分析"}],
        },
    )
    r2_rep = run_py(G9_PY, ["--run-dir", rdir2_fb, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha2_fb, "--stage-skills", ss])
    assert r2_rep.returncode == 0
    o2_rep = json.loads(r2_rep.stdout)
    assert o2_rep["completed"] is True and "ok" not in o2_rep
    assert o2_rep["details"]["scenarioFromLock"] is None and o2_rep["details"]["scenarioFallbackUsed"] is True
    assert "SCENARIO_FALLBACK_FORBIDDEN" in o2_rep["failures"]
    r2_enf = run_py(G9_PY, ["--run-dir", rdir2_fb, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha2_fb, "--stage-skills", ss, "--enforce"])
    assert r2_enf.returncode == 1
    assert "SCENARIO_FALLBACK_FORBIDDEN" in json.loads(r2_enf.stdout)["failures"]


# 22. g9 catalogLoaded negatives & v2 expectedAllowed / skipped required
@pytest.mark.parametrize("case,err_code", [
    ("quote_not_in_body", "CATALOG_EVIDENCE_QUOTE_MISMATCH"),
    ("quote_only_desc", "CATALOG_EVIDENCE_QUOTE_MISMATCH"),
    ("quote_too_short", "RECEIPT_FORMAT_INVALID"),
    ("not_in_menu", "CATALOG_SKILL_NOT_IN_MENU"),
    ("hash_mismatch", "CATALOG_HASH_MISMATCH"),
    ("disk_tamper", "CATALOG_DISK_HASH_MISMATCH"),
    ("overlap_context", "CATALOG_OVERLAP_CONTEXT"),
    ("snapshot_missing", "CATALOG_SNAPSHOT_INVALID"),
    ("snapshot_corrupt", "CATALOG_SNAPSHOT_INVALID"),
    ("unexpected_context", "UNEXPECTED_CONTEXT_SKILL"),
    ("req_in_skipped", "REQUIRED_SKILL_NOT_APPLIED"),
])
def test_22_g9_v2_catalog_negatives(tmp_path, case, err_code):
    troot, sk_root, shas = _make_v2_team_with_catalog(tmp_path)
    ss = troot / "stage-skills.json"
    ctx = ["sk-core@1.0.0"]
    applied = ["sk-core"]
    skipped = []
    cat = [{
        "id": "sk-cat",
        "sha256": shas["sk-cat"],
        "purpose": "按需读取测试",
        "evidenceQuote": "正文独家段落：请按目录结构逐条核对边界并记录来源哈希。",
    }]
    scn = "task-02"
    if case == "quote_not_in_body":
        cat[0]["evidenceQuote"] = "完全不存在于技能正文里的一段伪造引文句子。"
    elif case == "quote_only_desc":
        cat[0]["evidenceQuote"] = "catalog menu description text"
    elif case == "quote_too_short":
        cat[0]["evidenceQuote"] = "太短"
    elif case == "not_in_menu":
        cat[0]["id"] = "sk-ghost"
    elif case == "hash_mismatch":
        cat[0]["sha256"] = "f" * 64
    elif case == "disk_tamper":
        (sk_root / "sk-cat" / "SKILL.md").write_text("tampered content\n", encoding="utf-8")
    elif case == "overlap_context":
        ctx = ["sk-core@1.0.0", "sk-cat@1.0.0"]
        applied = ["sk-core", "sk-cat"]
    elif case == "unexpected_context":
        ctx = ["sk-core@1.0.0", "sk-extra@1.0.0"]
        applied = ["sk-core", "sk-extra"]
    elif case == "req_in_skipped":
        ctx = ["sk-core@1.0.0", "sk-cat@1.0.0"]
        applied = ["sk-core"]
        skipped = [{"skillId": "sk-cat", "reason": "误跳过必选技能"}]
        cat = []

    rdir, lsha = _make_catalog_run(
        tmp_path, f"cn-{case}", troot, shas, scn, ctx,
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": applied, "skippedSkills": skipped, "catalogLoaded": cat},
        omit_snapshot=(case == "snapshot_missing"),
        corrupt_snapshot=(case == "snapshot_corrupt"),
    )
    # Report mode: rc=0, completed=True, NO ok, failures non-empty!
    r_rep = run_py(G9_PY, ["--run-dir", rdir, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha, "--stage-skills", ss])
    assert r_rep.returncode == 0
    o_rep = json.loads(r_rep.stdout)
    assert o_rep["completed"] is True and "ok" not in o_rep and err_code in o_rep["failures"], (case, o_rep)

    r_enf = run_py(G9_PY, ["--run-dir", rdir, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha, "--stage-skills", ss, "--enforce"])
    assert r_enf.returncode == 1
    assert err_code in json.loads(r_enf.stdout)["failures"]


# 23. g9 rejects nonexistent --report-only flag with rc=2 (CLI truth check)
def test_23_g9_no_report_only_flag():
    r = run_py(G9_PY, ["--report-only"])
    assert r.returncode == 2


# 24. Non-bundling static grep: zero hardcoded team-sw-dev / sw-dev in scripts or schemas
def test_24_zero_hardcoded_team_names():
    targets = [LINT_PY, G9_PY, AUDIT_PY] + sorted((HERE / "schemas").glob("*.json"))
    assert len(targets) == 7
    for p in targets:
        txt = p.read_text(encoding="utf-8")
        assert "team-sw-dev" not in txt, f"Hardcoded team-sw-dev in {p}"
        assert "sw-dev" not in txt, f"Hardcoded sw-dev in {p}"


# 25. host-invocations-v1 schema + G9 dmi=true sidecar enforcement & STAGE_NOT_IN_STAGE_SKILLS
def test_25_host_invocations_sidecar_and_stage_undeclared(tmp_path):
    from jsonschema import Draft202012Validator, FormatChecker

    schema = json.loads((HERE / "schemas" / "host-invocations-v1.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    val = Draft202012Validator(schema, format_checker=FormatChecker())

    troot, _, shas = _make_v2_team_with_catalog(tmp_path)
    ss = troot / "stage-skills.json"

    # Undeclared stage under v2 triggers STAGE_NOT_IN_STAGE_SKILLS
    rdir_u, lsha_u = _make_catalog_run(
        tmp_path, "undec", troot, shas, "standard", [],
        {"schema": "ai-skill-receipt/v1", "stage": "NO_SUCH_STAGE", "appliedSkills": [], "skippedSkills": []},
    )
    ru = run_py(G9_PY, ["--run-dir", rdir_u, "--expected-stage", "NO_SUCH_STAGE", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha_u, "--stage-skills", ss, "--enforce"])
    assert ru.returncode == 1
    assert "STAGE_NOT_IN_STAGE_SKILLS" in json.loads(ru.stdout)["failures"]

    # Mark sk-cat as disableModelInvocation=True in menu snapshot and inject trace nodeId into lock
    rdir_d, _ = _make_catalog_run(
        tmp_path, "dmi", troot, shas, "task-02", ["sk-core@1.0.0"],
        {
            "schema": "ai-skill-receipt/v1",
            "stage": "BUILD",
            "appliedSkills": ["sk-core"],
            "skippedSkills": [],
            "catalogLoaded": [{
                "id": "sk-cat",
                "sha256": shas["sk-cat"],
                "purpose": "用户显式调用测试",
                "evidenceQuote": "正文独家段落：请按目录结构逐条核对边界并记录来源哈希。",
            }],
        },
    )
    snap_p = rdir_d / "catalog" / "menu-snapshot.json"
    snap = json.loads(snap_p.read_text(encoding="utf-8"))
    for row in snap["skills"]:
        if row["id"] == "sk-cat":
            row["disableModelInvocation"] = True
    write_json(snap_p, snap)
    lock_p = rdir_d / "run-lock.json"
    lock = json.loads(lock_p.read_text(encoding="utf-8"))
    lock["runId"] = "run-dmi-1"
    lock["execution"]["catalogSha256"] = sha256_file(snap_p)
    lock["execution"]["x-skillDeliveryTrace"] = {"nodeId": "BUILD"}
    write_json(lock_p, lock)
    lsha_d = sha256_file(lock_p)

    # Missing sidecar -> CATALOG_NOT_MODEL_INVOCABLE (report rc=0, enforce rc=1)
    rd_rep = run_py(G9_PY, ["--run-dir", rdir_d, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha_d, "--stage-skills", ss])
    assert rd_rep.returncode == 0
    assert "CATALOG_NOT_MODEL_INVOCABLE" in json.loads(rd_rep.stdout)["failures"]
    rd_enf = run_py(G9_PY, ["--run-dir", rdir_d, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha_d, "--stage-skills", ss, "--enforce"])
    assert rd_enf.returncode == 1
    assert "CATALOG_NOT_MODEL_INVOCABLE" in json.loads(rd_enf.stdout)["failures"]

    # Valid sidecar -> passes schema AND G9 enforce rc=0
    sidecar = {
        "schema": "ai-host-invocations/v1",
        "runId": "run-dmi-1",
        "nodeId": "BUILD",
        "attempt": 1,
        "invocations": [{
            "skillId": "sk-cat",
            "entrySha256": shas["sk-cat"],
            "actor": "user",
            "invocationSource": "user-explicit",
            "userDirectiveSha256": "1" * 64,
            "invokedAt": "2026-12-28T12:00:00Z",
        }],
    }
    assert list(val.iter_errors(sidecar)) == []
    sc_path = rdir_d / "evidence" / "host-invocations" / "BUILD-attempt1-1.json"
    write_json(sc_path, sidecar)
    rd_ok = run_py(G9_PY, ["--run-dir", rdir_d, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", lsha_d, "--stage-skills", ss, "--host-invocation-log", sc_path, "--enforce"])
    assert rd_ok.returncode == 0, rd_ok.stdout + rd_ok.stderr
    assert json.loads(rd_ok.stdout)["ok"] is True


# 26. team_spec_lint --team-graph 3-way consistency positive & negative
def test_26_spec_lint_team_graph_consistency(tmp_path):
    troot, _, _ = _make_v2_team_with_catalog(tmp_path)
    tlist = tmp_path / "targets.json"
    write_json(tlist, [])
    graph_ok = {
        "nodes": [{
            "id": "BUILD",
            "kind": "subgraph",
            "target": {"scenario": {"value": "standard"}},
            "skillDelivery": {"mode": "strict", "required": ["sk-core"], "optional": ["sk-opt"]},
        }]
    }
    gp = tmp_path / "team-graph.json"
    write_json(gp, graph_ok)
    r_ok = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--team-graph", gp])
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr

    # Mismatch required -> rc=1, STAGE_SKILLS_INVALID
    graph_bad = {
        "nodes": [{
            "id": "BUILD",
            "kind": "subgraph",
            "target": {"scenario": {"value": "standard"}},
            "skillDelivery": {"mode": "strict", "required": [], "optional": ["sk-opt"]},
        }]
    }
    write_json(gp, graph_bad)
    r_bad = run_py(LINT_PY, ["--team-root", troot, "--target-list", tlist, "--team-graph", gp])
    assert r_bad.returncode == 1
    out_bad = json.loads(r_bad.stdout)
    assert "STAGE_SKILLS_INVALID" in out_bad["failures"]
    assert any("SKILL_DELIVERY_REQUIRED_MISMATCH" in e for e in out_bad["details"]["teamGraphErrors"])


# 27. g9 --expect-null-parent-run-id positive, negative, and mutual-exclusion (M158-S1)
def test_27_g9_expect_null_parent_run_id(tmp_path):
    ss = tmp_path / "stage-skills.json"
    write_json(ss, {
        "schema": "ai-team-stage-skills/v1",
        "team": "demo",
        "stages": {"BUILD": {"requiredSkills": ["sk-a"], "optionalSkills": []}},
    })
    rdir_null, lock_sha_null, _ = make_child_run(
        tmp_path, "cn1", None, ["sk-a@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-a"], "skippedSkills": []},
    )
    # Positive: parentRunId=null with --expect-null-parent-run-id -> enforce rc=0
    r_ok = run_py(G9_PY, [
        "--run-dir", rdir_null, "--expected-stage", "BUILD",
        "--expect-null-parent-run-id", "--child-run-lock-sha256", lock_sha_null,
        "--stage-skills", ss, "--enforce",
    ])
    assert r_ok.returncode == 0, r_ok.stdout + r_ok.stderr
    assert json.loads(r_ok.stdout)["ok"] is True

    # Negative: non-null parentRunId with --expect-null-parent-run-id -> PARENT_RUN_ID_MISMATCH
    rdir_nonnull, lock_sha_nonnull, _ = make_child_run(
        tmp_path, "cn2", "p1", ["sk-a@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-a"], "skippedSkills": []},
    )
    r_bad = run_py(G9_PY, [
        "--run-dir", rdir_nonnull, "--expected-stage", "BUILD",
        "--expect-null-parent-run-id", "--child-run-lock-sha256", lock_sha_nonnull,
        "--stage-skills", ss, "--enforce",
    ])
    assert r_bad.returncode == 1
    assert "PARENT_RUN_ID_MISMATCH" in json.loads(r_bad.stdout)["failures"]

    # Negative: missing parentRunId key -> PARENT_RUN_ID_MISMATCH
    lp = rdir_null / "run-lock.json"
    ld = json.loads(lp.read_text(encoding="utf-8"))
    del ld["parentRunId"]
    write_json(lp, ld)
    r_miss = run_py(G9_PY, [
        "--run-dir", rdir_null, "--expected-stage", "BUILD",
        "--expect-null-parent-run-id", "--child-run-lock-sha256", sha256_file(lp),
        "--stage-skills", ss, "--enforce",
    ])
    assert r_miss.returncode == 1
    assert "PARENT_RUN_ID_MISMATCH" in json.loads(r_miss.stdout)["failures"]

    # Mutual exclusion & required one-of -> rc=2
    assert run_py(G9_PY, [
        "--run-dir", rdir_nonnull, "--expected-stage", "BUILD",
        "--expected-parent-run-id", "p1", "--expect-null-parent-run-id",
        "--child-run-lock-sha256", lock_sha_nonnull, "--stage-skills", ss,
    ]).returncode == 2
    assert run_py(G9_PY, [
        "--run-dir", rdir_nonnull, "--expected-stage", "BUILD",
        "--child-run-lock-sha256", lock_sha_nonnull, "--stage-skills", ss,
    ]).returncode == 2


# 28. gate_audit.py review --critique supports x-isolationScope and rejects conflict (M158-S1)
def test_28_gate_audit_x_isolation_scope(tmp_path):
    bp = tmp_path / "bp"
    bp.mkdir()
    art = bp / "code.py"
    art.write_text("print('ok')\n", encoding="utf-8")
    bm = bp / "blind-pack-manifest.json"
    write_json(bm, {"files": [{"path": "code.py", "sourceKind": "code-artifact", "sha256": sha256_file(art), "size": art.stat().st_size}]})
    bm_sha = sha256_file(bm)
    iso = {"authorDefenseExcluded": True, "reasoningExcluded": True, "blindPackRef": "blind-pack-manifest.json", "blindPackSha256": bm_sha}

    c_ext = tmp_path / "crit-ext.json"
    write_json(c_ext, {"status": "pass", "defects": [], "x-isolationScope": iso})
    r_ext = run_py(AUDIT_PY, ["review", "--blind-pack-dir", bp, "--blind-manifest", bm, "--critique", c_ext])
    assert r_ext.returncode == 0, r_ext.stdout + r_ext.stderr
    assert json.loads(r_ext.stdout)["ok"] is True

    c_both = tmp_path / "crit-both.json"
    write_json(c_both, {"status": "pass", "defects": [], "isolationScope": iso, "x-isolationScope": iso})
    r_both = run_py(AUDIT_PY, ["review", "--blind-pack-dir", bp, "--blind-manifest", bm, "--critique", c_both])
    assert r_both.returncode == 1
    assert "G2_CONFLICTING_ISOLATION_SCOPE" in json.loads(r_both.stdout)["failures"]


# 29. g9_receipt_check.py explicit non-silent x-skillOptOut (Principle #9 FreeHand)
def test_29_g9_skill_opt_out_positive_and_negative(tmp_path):
    ss = tmp_path / "stage-skills.json"
    write_json(ss, {
        "schema": "ai-team-stage-skills/v2",
        "team": "demo",
        "stages": {
            "BUILD": {
                "defaultScenario": "standard",
                "scenarios": {
                    "standard": {"expectedRequired": ["sk-core", "sk-proc"], "expectedAllowed": ["sk-opt"]},
                },
            }
        },
    })

    def set_trace(rdir: Path, opt_out, scenario="standard"):
        lp = rdir / "run-lock.json"
        ld = json.loads(lp.read_text(encoding="utf-8"))
        ld["execution"]["scenario"] = scenario
        trace = {
            "mode": "strict",
            "nodeId": "BUILD",
            "requestedRequired": [],
            "requestedOptional": [],
            "appliedPlan": "R0",
            "demotedOptionalSkills": [],
        }
        if opt_out is not None:
            trace["optOut"] = opt_out
        ld["execution"]["x-skillDeliveryTrace"] = trace
        write_json(lp, ld)
        return sha256_file(lp)

    # 1) Partial opt-out: sk-proc opted out, sk-core delivered & applied -> PASS
    r1, _, _ = make_child_run(
        tmp_path, "oo1", "p1", ["sk-core@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-core"], "skippedSkills": []},
    )
    sha1 = set_trace(r1, {"profile": "frontier", "skills": [{"skillId": "sk-proc", "reason": "Frontier profile omits procedural task scaffold"}]})
    res1 = run_py(G9_PY, ["--run-dir", r1, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", sha1, "--stage-skills", ss, "--enforce"])
    assert res1.returncode == 0, res1.stdout + res1.stderr
    d1 = json.loads(res1.stdout)
    assert d1["ok"] is True
    assert d1["checks"]["opt_out_valid"] is True
    assert d1["details"]["optedOutSkills"] == ["sk-proc"]
    assert d1["details"]["effectiveRequiredSkills"] == ["sk-core"]

    # 2) Full opt-out: both sk-core & sk-proc opted out, empty context & receipt -> PASS
    r2, _, _ = make_child_run(
        tmp_path, "oo2", "p1", [],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": [], "skippedSkills": []},
    )
    sha2 = set_trace(r2, {"profile": "frontier", "skills": [
        {"skillId": "sk-core", "reason": "Frontier model uses outcome contract instead of core skill"},
        {"skillId": "sk-proc", "reason": "Frontier model removes procedural scaffold"},
    ]})
    res2 = run_py(G9_PY, ["--run-dir", r2, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", sha2, "--stage-skills", ss, "--enforce"])
    assert res2.returncode == 0, res2.stdout + res2.stderr
    assert json.loads(res2.stdout)["ok"] is True

    # 3) Silent omission (no optOut) MUST still fail closed SKILL_NOT_DELIVERED
    r3, _, _ = make_child_run(
        tmp_path, "oo3", "p1", ["sk-core@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-core"], "skippedSkills": []},
    )
    sha3 = set_trace(r3, None)
    res3 = run_py(G9_PY, ["--run-dir", r3, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", sha3, "--stage-skills", ss, "--enforce"])
    assert res3.returncode == 1
    assert "SKILL_NOT_DELIVERED" in json.loads(res3.stdout)["failures"]

    # 4) Overlap between optOut and delivered context/applied -> OPTOUT_OVERLAP_DELIVERED
    r4, _, _ = make_child_run(
        tmp_path, "oo4", "p1", ["sk-core@1.0.0", "sk-proc@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-core", "sk-proc"], "skippedSkills": []},
    )
    sha4 = set_trace(r4, {"profile": "frontier", "skills": [{"skillId": "sk-proc", "reason": "Conflicting opt-out and delivery"}]})
    res4 = run_py(G9_PY, ["--run-dir", r4, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", sha4, "--stage-skills", ss, "--enforce"])
    assert res4.returncode == 1
    assert "OPTOUT_OVERLAP_DELIVERED" in json.loads(res4.stdout)["failures"]

    # 5) Undeclared phantom skill in optOut -> OPTOUT_UNDECLARED_SKILL
    r5, _, _ = make_child_run(
        tmp_path, "oo5", "p1", ["sk-core@1.0.0", "sk-proc@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-core", "sk-proc"], "skippedSkills": []},
    )
    sha5 = set_trace(r5, {"profile": "frontier", "skills": [{"skillId": "sk-ghost", "reason": "Trying to opt out undeclared skill"}]})
    res5 = run_py(G9_PY, ["--run-dir", r5, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", sha5, "--stage-skills", ss, "--enforce"])
    assert res5.returncode == 1
    assert "OPTOUT_UNDECLARED_SKILL" in json.loads(res5.stdout)["failures"]

    # 6) Placeholder reason -> OPTOUT_INVALID + SKILL_NOT_DELIVERED
    r6, _, _ = make_child_run(
        tmp_path, "oo6", "p1", ["sk-core@1.0.0"],
        {"schema": "ai-skill-receipt/v1", "stage": "BUILD", "appliedSkills": ["sk-core"], "skippedSkills": []},
    )
    sha6 = set_trace(r6, {"profile": "frontier", "skills": [{"skillId": "sk-proc", "reason": "TODO later"}]})
    res6 = run_py(G9_PY, ["--run-dir", r6, "--expected-stage", "BUILD", "--expected-parent-run-id", "p1", "--child-run-lock-sha256", sha6, "--stage-skills", ss, "--enforce"])
    assert res6.returncode == 1
    f6 = json.loads(res6.stdout)["failures"]
    assert "OPTOUT_INVALID" in f6 and "SKILL_NOT_DELIVERED" in f6
