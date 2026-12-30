"""对 9 个小备份各做一次真实恢复演练：拷贝 → 按 MANIFEST 复验 → 清理。

与 qoder 那次同一套逻辑（结果先落盘、删前清只读位），只是体量小，可一次跑完。
"""
import hashlib
import json
import os
import shutil
import stat
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKUP = Path(r"<workspace-root>\inbox\backup")
WORK = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p12\small-drills")
OUT = WORK / "small-drills-result.json"
TARGETS = ["architecture-manager", "codex", "doubao", "dsh", "qoder-cn",
           "runtime-components", "shared-pointers-20261129", "workbuddy", "zcode"]


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def force_rmtree(root):
    root = Path(root)
    if not root.exists():
        return True
    for dirpath, _d, filenames in os.walk(root, topdown=False):
        for name in filenames:
            try:
                os.chmod(os.path.join(dirpath, name), stat.S_IWRITE)
            except OSError:
                pass
    now = []

    def onerr(func, path, exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError as exc2:
            now.append(str(exc2)[:100])

    shutil.rmtree(root, onerror=onerr)
    return not root.exists()


def drill(name):
    src = BACKUP / name
    dst = WORK / ("restore-" + name)
    started = time.perf_counter()
    force_rmtree(dst)

    manifest_path = src / "MANIFEST.json"
    if not manifest_path.is_file():
        return {"object": name, "ok": False, "reason": "no manifest"}

    shutil.copytree(src, dst)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    missing, mismatch = [], []
    for row in manifest["files"]:
        target = dst / row["path"]
        if not target.is_file():
            missing.append(row["path"])
        elif sha256(target) != row["sha256"]:
            mismatch.append(row["path"])

    cleaned = force_rmtree(dst)
    return {
        "object": name,
        "checked": len(manifest["files"]),
        "missingCount": len(missing),
        "mismatchCount": len(mismatch),
        "cleanedUp": cleaned,
        "seconds": round(time.perf_counter() - started, 2),
        "passed": (not missing and not mismatch and cleaned),
    }


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    rows = [drill(name) for name in TARGETS]
    result = {
        "schema": "ai-restore-drills-small/v1",
        "ranAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "objects": rows,
        "total": sum(r.get("checked", 0) for r in rows),
        "passedCount": sum(1 for r in rows if r.get("passed")),
        "allPassed": all(r.get("passed") for r in rows),
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["allPassed"] else 1


if __name__ == "__main__":
    sys.exit(main())
