"""P12 最后一条：受损环境可隔离替换。

流程：基线 selftest → 制造真实损坏 → 证明 selftest 变红 → 隔离损坏件 → 按配方重建 → selftest 复绿 → 核对。
全部在 runtime/tmp 内，不碰任何已登记环境。
"""
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p12")
TARGET = BASE / "replace-drill"
VENV = TARGET / "venv"
QUARANTINE = TARGET / "quarantine"
OUT = BASE / "replace-drill-result.json"


def py():
    return VENV / "Scripts" / "python.exe"


def selftest():
    exe = py()
    if not exe.is_file():
        return {"exit": 127, "out": "python missing"}
    proc = subprocess.run([str(exe), "-c",
                           "import sys; assert sys.prefix != sys.base_prefix; print(sys.version.split()[0])"],
                          capture_output=True, text=True, encoding="utf-8")
    return {"exit": proc.returncode, "out": (proc.stdout or proc.stderr or "").strip()[-120:]}


def count():
    return sum(1 for p in VENV.rglob("*") if p.is_file()) if VENV.is_dir() else 0


def main():
    if TARGET.exists():
        shutil.rmtree(TARGET)
    QUARANTINE.mkdir(parents=True)

    # 1. 基线
    build = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(VENV)],
                           capture_output=True, text=True, encoding="utf-8")
    base = selftest()
    base_files = count()

    # 2. 制造真实损坏：删掉 pyvenv.cfg（venv 的识别标记）
    cfg = VENV / "pyvenv.cfg"
    removed = False
    if cfg.is_file():
        cfg.unlink()
        removed = True
    damaged = selftest()

    # 3. 隔离损坏件（移动，不删除）
    moved = False
    if VENV.is_dir():
        shutil.move(str(VENV), str(QUARANTINE / "venv-damaged"))
        moved = True

    # 4. 按配方重建
    rebuild = subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(VENV)],
                             capture_output=True, text=True, encoding="utf-8")

    # 5. selftest 复绿
    after = selftest()
    after_files = count()

    result = {
        "schema": "ai-replace-drill/v1",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "steps": {
            "baselineBuildExit": build.returncode,
            "baselineSelftest": base,
            "baselineFiles": base_files,
            "damage": "removed pyvenv.cfg" if removed else "pyvenv.cfg absent already",
            "damagedSelftest": damaged,
            "quarantined": moved,
            "rebuildExit": rebuild.returncode,
            "afterSelftest": after,
            "afterFiles": after_files,
        },
        "checks": {
            "baselineGreen": base["exit"] == 0,
            "damageDetected": damaged["exit"] != 0,
            "quarantineKept": moved and (QUARANTINE / "venv-damaged").is_dir(),
            "rebuiltGreen": after["exit"] == 0,
            "fileCountRestored": after_files == base_files,
        },
    }
    result["passed"] = all(result["checks"].values())
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
