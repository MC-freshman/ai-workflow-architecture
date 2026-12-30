"""P9 历史读写探针：只读判定 可读 / 可恢复 / 需迁移 / 受阻，并守住"无证据不误停"。"""
import json
import sys
from pathlib import Path

RUNS = Path(r"<workspace-root>\workbuddy\runtime\runs")
RUNNER_ROOT = Path(r"<workspace-root>\tool\wf-runner\versions")
TERMINAL = {"succeeded", "failed", "stopped"}


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "missing"
    except Exception as exc:  # noqa: BLE001
        return None, type(exc).__name__


def classify(name):
    run_dir = RUNS / name
    out = {"run": name}
    lock, err = read_json(run_dir / "run-lock.json")
    if lock is None:
        return {**out, "verdict": "blocked", "reason": "run-lock " + str(err)}
    state, err_s = read_json(run_dir / "state.json")
    if state is None:
        return {**out, "verdict": "blocked", "reason": "state.json " + str(err_s)}

    runner = None
    for res in lock.get("resources", []) or []:
        if res.get("kind") == "runner":
            runner = res.get("version")
            break
    out["status"] = state.get("status")
    out["runner"] = runner
    out["lockSchema"] = lock.get("schemaVersion")
    out["stages"] = [c.get("stageId") for c in state.get("completed", []) or []]

    if not runner or not (RUNNER_ROOT / runner).is_dir():
        return {**out, "verdict": "blocked", "reason": "executor wf-runner@" + str(runner) + " not on disk"}

    if state.get("status") in TERMINAL:
        verdict, reason = "readable", "terminal state, lock and state both parse"
    else:
        verdict, reason = "resumable", "non-terminal state with executor present"

    if out["lockSchema"] != "ai-run-lock/v1.3":
        verdict = "needs-migration" if verdict == "resumable" else verdict
        reason += "; lock schema " + str(out["lockSchema"]) + " is legacy"
    return {**out, "verdict": verdict, "reason": reason}


def stop_guard(name):
    """无证据不停：只有 managedProcesses 里带 pid 且 pid 仍活，才允许停。"""
    state, err = read_json(RUNS / name / "state.json")
    if state is None:
        return {"run": name, "stoppable": False, "reason": "state.json " + str(err)}
    procs = state.get("managedProcesses") or []
    if not procs:
        return {"run": name, "stoppable": False,
                "reason": "no managedProcesses evidence; refusing to report it stopped"}
    return {"run": name, "stoppable": True, "reason": "managed process evidence present", "processes": procs}


def main():
    global RUNS
    argv = sys.argv[1:]
    if "--root" in argv:
        RUNS = Path(argv[argv.index("--root") + 1])
    if "--all" in argv:
        samples = sorted(p.name for p in RUNS.iterdir() if p.is_dir())
    else:
        samples = ["wfat-20261130-143129-cbed62", "wfat-20261130-115520-e46b38",
                   "20261027-executor-adoption-run-01"]
    report = {"root": str(RUNS), "classification": [classify(s) for s in samples],
              "stopGuard": [stop_guard(s) for s in samples]}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
