"""P8 争用测试：两个进程对同一项目、同一期望修订同时提交。"""
import json
import subprocess
import sys
from pathlib import Path

PY = sys.executable
SCRIPT = r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p6\project_state.py"


def run(*args):
    proc = subprocess.run([PY, "-B", SCRIPT, *args], capture_output=True)
    text = proc.stdout.decode("utf-8", "replace").strip() or proc.stderr.decode("utf-8", "replace").strip()
    try:
        body = json.loads(text)
    except ValueError:
        body = {"raw": text}
    body["exit"] = proc.returncode
    return body


def main():
    pid = "p-race"
    run("init", pid, "workbuddy")
    first = run("commit", pid, "0", "workbuddy")
    print(json.dumps({"step": "baseline-commit", "result": first}, ensure_ascii=False))

    proc_a = subprocess.Popen([PY, "-B", SCRIPT, "commit", pid, "1", "workbuddy"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    proc_b = subprocess.Popen([PY, "-B", SCRIPT, "commit", pid, "1", "workbuddy"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    out_a = proc_a.communicate()[0].decode("utf-8", "replace").strip()
    out_b = proc_b.communicate()[0].decode("utf-8", "replace").strip()
    print(json.dumps({"step": "race", "a": out_a, "b": out_b,
                      "aExit": proc_a.returncode, "bExit": proc_b.returncode}, ensure_ascii=False))

    state = json.loads(Path(rf"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p6\projects\{pid}\state.json")
                       .read_text(encoding="utf-8"))
    print(json.dumps({"step": "final-state", "rev": state["rev"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
