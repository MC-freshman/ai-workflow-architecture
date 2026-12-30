"""P12 可重建件闭环：写配方 → 按配方重建 → selftest → 出清单。

样本：一个最小 venv（--without-pip，离线可重建）。目的是证明"配方能重放"这条判据，
不是证明某个具体业务环境可用。
"""
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p12")
TARGET = BASE / "rebuild-target"
VENV = TARGET / "venv"
RECIPE = BASE / "recipe-minimal-venv.json"
MANIFEST = BASE / "rebuild-manifest.json"


def run(argv, **kw):
    return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", **kw)


def main():
    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True)

    interpreter = str(Path(sys.executable).resolve())
    build = run([interpreter, "-m", "venv", "--without-pip", str(VENV)])

    recipe = {
        "schema": "ai-rebuild-recipe/v1",
        "object": "minimal-venv",
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kind": "rebuildable",
        "interpreter": {"path": interpreter, "version": sys.version.split()[0]},
        "create": {"command": [interpreter, "-m", "venv", "--without-pip", "<target>"],
                   "network": "none", "packages": []},
        "selftest": {"command": ["<target>/Scripts/python.exe", "-c",
                                 "import sys; assert sys.prefix != sys.base_prefix; print(sys.version.split()[0])"],
                     "expect": "same python version, isolated prefix"},
        "rebuildResult": {"exit": build.returncode,
                          "stderrTail": (build.stderr or "")[-200:]},
    }

    py = VENV / "Scripts" / "python.exe"
    test = run([str(py), "-c",
                "import sys; assert sys.prefix != sys.base_prefix; print(sys.version.split()[0])"]) if py.is_file() else None

    files = []
    if VENV.is_dir():
        for path in sorted(VENV.rglob("*")):
            if path.is_file():
                data = path.read_bytes()
                files.append({"path": path.relative_to(VENV).as_posix(),
                              "sha256": hashlib.sha256(data).hexdigest(),
                              "size": len(data)})

    manifest = {
        "schema": "ai-backup-manifest/v1",
        "object": "minimal-venv",
        "createdAt": recipe["createdAt"],
        "fileCount": len(files),
        "totalBytes": sum(f["size"] for f in files),
        "files": files,
        "recipeRef": str(RECIPE),
    }

    result = {
        "buildExit": build.returncode,
        "venvExists": (VENV / "pyvenv.cfg").is_file(),
        "pythonExists": py.is_file(),
        "selftestExit": None if test is None else test.returncode,
        "selftestOut": None if test is None else (test.stdout or "").strip(),
        "fileCount": len(files),
        "totalBytes": manifest["totalBytes"],
        "recipeWritten": str(RECIPE),
        "manifestWritten": str(MANIFEST),
        "passed": bool(build.returncode == 0 and py.is_file() and test and test.returncode == 0),
    }

    RECIPE.write_text(json.dumps(recipe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
