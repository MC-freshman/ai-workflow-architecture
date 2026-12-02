"""P2 试点验证：team-group REVIEW 死锁的前后对比。

用法：python test_deadlock.py <driver.py> <case>
  case = blocked-with-output   有 REVIEW 输出但未进入 completed（死锁场景）
  case = no-output             完全没有 REVIEW 输出（负例，必须继续拒绝）

不启动引擎、不写共享仓：只构造 runs 目录与 state/plan 文件，直接调用
review_state / repair 两个方法。
"""
import importlib.util
import json
import sys
import tempfile
from pathlib import Path


def load(path):
    spec = importlib.util.spec_from_file_location("drv_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build_root(case):
    root = Path(tempfile.mkdtemp(prefix="p2-deadlock-"))
    run_id = "t-run"
    base = root / run_id
    (base / "evidence" / "REVIEW" / "1").mkdir(parents=True)
    (base / "plan.json").write_text(json.dumps({
        "stages": [
            {"id": "REVIEW", "gates": []},
            {"id": "ARCHITECT", "gates": []},
        ],
        "teamBudget": {"maxRepair": 10},
        "critique": {"repeatLimit": 3},
    }), encoding="utf-8")
    state = {
        "runId": run_id,
        "status": "running",
        "completed": [],
        "activeAttempt": {"stageId": "REVIEW", "attempt": 1, "action": "prompt"},
    }
    if case == "pass-completed":
        state["completed"] = [{"stageId": "REVIEW", "attempt": 1}]
        state["activeAttempt"] = {"stageId": "CLOSURE", "attempt": 1, "action": "prompt"}
        (base / "evidence" / "REVIEW" / "1" / "output.json").write_text(json.dumps({
            "status": "pass", "defects": [], "checked": [],
        }), encoding="utf-8")
    (base / "state.json").write_text(json.dumps(state), encoding="utf-8")
    if case == "blocked-with-output":
        (base / "evidence" / "REVIEW" / "1" / "output.json").write_text(json.dumps({
            "status": "blocked",
            "defects": [{"defectId": "d-x0001", "stage": "ARCHITECT", "severity": "high"}],
            "checked": [],
        }), encoding="utf-8")
    return root, run_id


def main():
    driver_path, case = sys.argv[1], sys.argv[2]
    module = load(driver_path)
    root, run_id = build_root(case)
    drv = module.Driver.__new__(module.Driver)
    drv.runs = root
    out = {"driver": driver_path, "case": case}
    try:
        out["review_state"] = drv.review_state(run_id)
    except Exception as exc:  # noqa: BLE001
        out["review_state"] = {"raised": type(exc).__name__, "message": str(exc)}
    try:
        out["repair"] = drv.repair(run_id)
    except Exception as exc:  # noqa: BLE001
        out["repair"] = {"raised": type(exc).__name__,
                         "code": getattr(exc, "code", None), "message": str(exc)}
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
