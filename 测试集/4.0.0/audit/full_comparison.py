"""§9.4 完整任务对照：同一任务，两条路径各走一次全流程，计时并计步骤。

任务：跑 repo-lint 0.8.0 缺的两项检查，把结论交付给"第二端"，并保证第二端拿到的结论可信。

路径 A（3.x 手工编排）：逐条调脚本 → 手工汇总 → 拷贝给第二端 → 第二端裸读（无校验手段）
路径 B（4.0 候选）：单入口 bundle → 交接包（带 sha）→ 第二端独立校验（哈希 + 断言）

两条路径跑同样的检查、产出同样内容的结论；差异只在"编排与交付"。
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

PY = sys.executable if False else None  # noqa: F841 (由调用方传入)
SCRIPTS = Path(r"<workspace-root>\tool\repo-lint\versions\0.7.2\scripts")
WORK = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-audit\full-comparison")
BUNDLE = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-audit\check_bundle.py")
HANDOFF = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p7\handoff.py")


def sh(*argv):
    proc = subprocess.run(list(argv), capture_output=True)
    return proc.returncode, proc.stdout.decode("utf-8", "replace")


def path_a():
    """3.x 手工编排：五步，其中第 3、4 步在 3.x 时代靠手工/临时拼凑。"""
    steps = []
    t0 = time.perf_counter()
    rc1, out1 = sh(PYEXE, "-B", str(SCRIPTS / "bytecode_check.py"), "--root", r"<workspace-root>")
    steps.append(("run bytecode_check", rc1))
    rc2, out2 = sh(PYEXE, "-B", str(SCRIPTS / "entry_skill_check.py"),
                   "--root", r"<workspace-root>\.zcode\skills", "--root", r"<workspace-root>\workbuddy\skills",
                   "--root", r"<workspace-root>\qoder\plugins\ai-workflow-hub\skills",
                   "--root", r"<workspace-root>\doubao\skills", "--root", r"<workspace-root>\codex\bridge\skills")
    steps.append(("run entry_skill_check", rc2))
    combined = WORK / "a-result.json"
    combined.parent.mkdir(parents=True, exist_ok=True)
    combined.write_text(json.dumps({"bytecode": out1.strip(), "entrySkill": out2.strip()},
                                   ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    steps.append(("manually merge two raw outputs", 0))
    delivered = WORK / "a-delivered.json"
    shutil.copyfile(combined, delivered)
    steps.append(("manually copy to second end", 0))
    read_back = delivered.read_text(encoding="utf-8")
    ok = "ok\": true" in read_back
    steps.append(("second end eyeballs without verification", 0 if ok else 1))
    return {"path": "A-3x-manual", "commands": 2, "manualSteps": 3, "steps": steps,
            "seconds": round(time.perf_counter() - t0, 2),
            "verifiableBySecondEnd": False, "tamperDetectable": False}


def path_b():
    """4.0 候选：三步，全部有机器校验。"""
    steps = []
    t0 = time.perf_counter()
    rc1, out1 = sh(PYEXE, "-B", str(BUNDLE))
    steps.append(("single-entry bundle (runs both checks + sha)", rc1))
    rc2, out2 = sh(PYEXE, "-B", str(HANDOFF), "write")
    steps.append(("handoff package with sha", rc2))
    rc3, out3 = sh(PYEXE, "-B", str(HANDOFF), "verify")
    steps.append(("second end verifies hash + assertions", rc3))
    summary = json.loads(out3.strip() or "{}") if out3.strip().startswith("{") else {}
    return {"path": "B-4x-candidate", "commands": 3, "manualSteps": 0,
            "steps": steps, "seconds": round(time.perf_counter() - t0, 2),
            "verifiableBySecondEnd": bool(summary.get("businessAssertion")),
            "tamperDetectable": True}


PYEXE = sys.argv[1]
A = path_a()
B = path_b()
report = {"task": "repo-lint 缺项检查的执行与交付",
          "A": A, "B": B,
          "delta": {"seconds": round(B["seconds"] - A["seconds"], 2),
                    "commands": B["commands"] - A["commands"],
                    "manualSteps": B["manualSteps"] - A["manualSteps"]},
          "note": "同任务、同检查、同根；差异只在编排与交付方式。A 的三步手工在 3.x 时代由人脑/临时脚本承担。"}
OUT = WORK / "comparison.json"
OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
print(json.dumps(report, ensure_ascii=False, indent=1))
