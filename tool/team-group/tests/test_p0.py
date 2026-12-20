"""P0 单测：分支 ID 唯一、旧 run 兼容、预算熔断。

不建真实 run，只在 runsRoot 下造最小目录验证驱动纯逻辑，跑完即清理。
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
TMPROOT = pathlib.Path(tempfile.mkdtemp(prefix="wfat-p0-"))
CFG_DATA = json.loads((ROOT / "workbuddy" / "bridge" / "workbuddy-config.json").read_text(encoding="utf-8-sig"))
CFG_DATA.update(platformRoot=str(TMPROOT), runsRoot=str(TMPROOT / "runs"), runner=str(ROOT / "tool" / "wf-runner"), toolRoot=str(ROOT / "tool"), agentRoot=str(ROOT / "agent"))
CONFIG = str(TMPROOT / "workbuddy-config.json")
pathlib.Path(CONFIG).write_text(json.dumps(CFG_DATA), encoding="utf-8")
driver = W.Driver(CONFIG)

failures = []


def check(name, condition, detail=""):
    print(("PASS " if condition else "FAIL ") + name + (" " + detail if detail else ""))
    if not condition:
        failures.append(name)


# T1 三个分支 ID 互不相同
ids = [driver._child_id("run-x", "RESEARCH", i) for i in (1, 2, 3)]
check("T1 branch-id-unique", len(set(ids)) == 3, str(ids))
check("T1 branch-id-shape", ids == ["run-x-research-1", "run-x-research-2", "run-x-research-3"])

# T2 旧 run 回退：存在无后缀目录时 index=1 沿用旧格式
legacy = driver.runs / "run-legacy-research"
legacy.mkdir(parents=True, exist_ok=True)
try:
    check("T2 legacy-fallback", driver._child_id("run-legacy", "RESEARCH", 1) == "run-legacy-research")
    check("T2 legacy-branch2", driver._child_id("run-legacy", "RESEARCH", 2) == "run-legacy-research-2")
finally:
    shutil.rmtree(legacy, ignore_errors=True)

# T3 预算熔断：3 个已完成阶段 × 100 > 250（预算来自 run 目录 team/budget.json）
probe = driver.runs / "wfat-budget-probe"
probe.mkdir(parents=True, exist_ok=True)
try:
    (probe / "run-lock.json").write_text(json.dumps({"execution": {}}), encoding="utf-8")
    driver.set_budget("wfat-budget-probe", {"perStage": 100, "total": 250, "maxRepair": 10})
    (probe / "state.json").write_text(json.dumps(
        {"completed": [{"stageId": "A"}, {"stageId": "B"}, {"stageId": "C"}], "status": "running"}),
        encoding="utf-8")
    try:
        driver._budget_guard("wfat-budget-probe")
        check("T3 budget-exceeded", False, "no rejection")
    except W.Rejected as exc:
        check("T3 budget-exceeded", exc.code == "BUDGET_EXCEEDED", exc.code)

    # T4 未超限不抛
    (probe / "state.json").write_text(json.dumps(
        {"completed": [{"stageId": "A"}], "status": "running"}), encoding="utf-8")
    driver._budget_guard("wfat-budget-probe")
    check("T4 budget-under-limit", True)

    # T5 无预算文件且 lock 无 teamBudget 时不限（v1 兼容）
    (probe / "team" / "budget.json").unlink()
    driver._budget_guard("wfat-budget-probe")
    check("T5 budget-absent", True)
finally:
    shutil.rmtree(probe, ignore_errors=True)

print("FAILURES", failures)
shutil.rmtree(TMPROOT, ignore_errors=True)
raise SystemExit(1 if failures else 0)
