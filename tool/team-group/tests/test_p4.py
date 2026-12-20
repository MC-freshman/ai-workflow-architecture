"""P4 单测：评审缺陷定位、10 轮上限、重复缺陷熔断。

用假 run 目录验证驱动逻辑，不建真实 run。
"""
import json
import pathlib
import shutil
import sys
import tempfile

RELEASE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RELEASE))

import wfat_driver as W  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[3]
TMPROOT = pathlib.Path(tempfile.mkdtemp(prefix="wfat-p4-"))
CFG_DATA = json.loads((ROOT / "workbuddy" / "bridge" / "workbuddy-config.json").read_text(encoding="utf-8-sig"))
CFG_DATA.update(platformRoot=str(TMPROOT), runsRoot=str(TMPROOT / "runs"), runner=str(ROOT / "tool" / "wf-runner"), toolRoot=str(ROOT / "tool"), agentRoot=str(ROOT / "agent"))
CONFIG = str(TMPROOT / "workbuddy-config.json")
pathlib.Path(CONFIG).write_text(json.dumps(CFG_DATA), encoding="utf-8")
driver = W.Driver(CONFIG)
RUN = "wfat-p4-probe"
failures = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (" " + detail if detail else ""))
    if not cond:
        failures.append(name)


def setup(defects, attempt=1):
    root = driver.runs / RUN
    if root.exists():
        shutil.rmtree(root)
    (root / "team").mkdir(parents=True)
    (root / "evidence" / "REVIEW" / str(attempt)).mkdir(parents=True)
    (root / "plan.json").write_text(json.dumps(
        {"stages": [{"id": "REVIEW", "worker": "audit", "action": "prompt"}]}), encoding="utf-8")
    (root / "state.json").write_text(json.dumps(
        {"runId": RUN, "status": "running", "stateRevision": 5,
         "completed": [{"stageId": "REVIEW", "attempt": attempt, "outputs": []}]}), encoding="utf-8")
    (root / "evidence" / "REVIEW" / str(attempt) / "output.json").write_text(
        json.dumps({"status": "blocked", "defects": defects, "checked": []}), encoding="utf-8")
    (root / "team" / "stage-map.json").write_text(json.dumps(
        {"teamBudget": {"maxRepair": 10}, "critique": {"repeatLimit": 3}}), encoding="utf-8")


try:
    # T1 缺陷按 stage 归组
    setup([
        {"defectId": "d-aaa1", "dimension": "test-coverage", "stage": "IMPLEMENT", "severity": "high",
         "evidence": "case 3 failed", "fixHint": "fix calc"},
        {"defectId": "d-bbb2", "dimension": "completeness", "stage": "ARCHITECT", "severity": "medium",
         "evidence": "missing interface", "fixHint": "declare it"},
    ])
    out = driver.repair(RUN)
    check("T1 round-1", out["round"] == 1, str(out["round"]))
    check("T1 targets-grouped",
          out["targets"] == {"IMPLEMENT": ["d-aaa1"], "ARCHITECT": ["d-bbb2"]}, str(out["targets"]))
    check("T1 reviewed-blocked", out["reviewStatus"] == "blocked")

    # T2 同一 defect 连续 3 轮 -> REPAIR_STUCK
    codes = []
    for _ in range(3):
        try:
            driver.repair(RUN)
            codes.append("ok")
        except W.Rejected as exc:
            codes.append(exc.code)
    check("T2 stuck-detected", codes[-1] == "REPAIR_STUCK", str(codes))

    # T3 轮次上限：换新缺陷跑到第 10 轮后 REPAIR_EXHAUSTED
    setup([{"defectId": "d-ccc%d" % i, "dimension": "fact", "stage": "IMPLEMENT",
            "severity": "high", "evidence": "e", "fixHint": "f"} for i in range(1, 13)])
    last = None
    for i in range(10):
        (driver.runs / RUN / "evidence" / "REVIEW" / "1" / "output.json").write_text(json.dumps(
            {"status": "blocked",
             "defects": [{"defectId": "d-ccc%d" % (i + 1), "dimension": "fact", "stage": "IMPLEMENT",
                          "severity": "high", "evidence": "e", "fixHint": "f"}],
             "checked": []}), encoding="utf-8")
        try:
            last = driver.repair(RUN)
        except W.Rejected as exc:
            last = exc.code
            break
    check("T3 tenth-round", isinstance(last, dict) and last["round"] == 10, str(last))
    (driver.runs / RUN / "evidence" / "REVIEW" / "1" / "output.json").write_text(json.dumps(
        {"status": "blocked",
         "defects": [{"defectId": "d-new1", "dimension": "fact", "stage": "IMPLEMENT",
                      "severity": "high", "evidence": "e", "fixHint": "f"}], "checked": []}),
        encoding="utf-8")
    try:
        driver.repair(RUN)
        check("T3 exhausted", False, "no rejection")
    except W.Rejected as exc:
        check("T3 exhausted", exc.code == "REPAIR_EXHAUSTED", exc.code)

    # T4 评审已通过时不做修复
    setup([])
    (driver.runs / RUN / "evidence" / "REVIEW" / "1" / "output.json").write_text(json.dumps(
        {"status": "pass", "defects": [], "checked": []}), encoding="utf-8")
    out = driver.repair(RUN)
    check("T4 pass-noop", out["targets"] == {} and out["reviewStatus"] == "pass", str(out))
finally:
    shutil.rmtree(driver.runs / RUN, ignore_errors=True)

print("FAILURES", failures)
shutil.rmtree(TMPROOT, ignore_errors=True)
raise SystemExit(1 if failures else 0)
