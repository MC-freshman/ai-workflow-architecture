"""qoder 备份的恢复演练（全量或抽样）。

修正自首版的两处缺陷：
  1. 结果先落盘、再清理——首版在 rmtree 抛错时结果 JSON 根本没写；
  2. 删除时先清只读位——Windows 上备份文件常带只读属性，rmtree 会 WinError 5。

用法：
  python -B restore_drill_qoder.py            # 全量（63,885 文件，约 25 分钟）
  python -B restore_drill_qoder.py --subset   # 抽样：bridge + runtime-components（42 文件）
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

SRC = Path(r"<workspace-root>\inbox\backup\qoder")
DEST_ROOT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-p12")
SUBSET = ["bridge", "runtime-components"]


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def force_rmtree(root):
    root = Path(root)
    if not root.exists():
        return True, None
    for dirpath, _dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            try:
                os.chmod(os.path.join(dirpath, name), stat.S_IWRITE)
            except OSError:
                pass
    errors = []

    def onerr(func, path, exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError as exc2:
            errors.append(str(exc2))

    shutil.rmtree(root, onerror=onerr)
    return (not root.exists()), (errors[:3] or None)


def main():
    subset = "--subset" in sys.argv
    tag = "subset" if subset else "full"
    dst = DEST_ROOT / ("qoder-restore-" + tag)
    out = DEST_ROOT / ("qoder-restore-drill-" + tag + ".json")

    ok, err = force_rmtree(dst)
    if not ok:
        print(json.dumps({"stage": "pre-clean", "ok": False, "error": err}, ensure_ascii=False))
        return 1

    started = time.perf_counter()
    t0 = time.perf_counter()
    if subset:
        dst.mkdir(parents=True)
        for name in SUBSET:
            shutil.copytree(SRC / name, dst / name)
    else:
        shutil.copytree(SRC, dst)
    copy_seconds = round(time.perf_counter() - t0, 1)

    manifest = json.loads((SRC / "MANIFEST.json").read_text(encoding="utf-8"))
    rows = manifest["files"]
    if subset:
        rows = [r for r in rows if r["path"].split("/")[0] in SUBSET]

    t0 = time.perf_counter()
    missing, mismatch = [], []
    for row in rows:
        target = dst / row["path"]
        if not target.is_file():
            missing.append(row["path"])
            continue
        if sha256(target) != row["sha256"]:
            mismatch.append(row["path"])
    verify_seconds = round(time.perf_counter() - t0, 1)

    restored_bytes = sum(p.stat().st_size for p in dst.rglob("*") if p.is_file())

    result = {
        "schema": "ai-restore-drill/v1",
        "object": "qoder-backup-2026",
        "mode": tag,
        "scope": SUBSET if subset else "all",
        "ranAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": str(SRC),
        "target": str(dst),
        "manifestFileCount": manifest["fileCount"],
        "checked": len(rows),
        "missingCount": len(missing),
        "missing": missing[:5],
        "mismatchCount": len(mismatch),
        "mismatch": mismatch[:5],
        "restoredBytes": restored_bytes,
        "copySeconds": copy_seconds,
        "verifySeconds": verify_seconds,
        "verifiedBeforeCleanup": not missing and not mismatch,
    }
    # 先落盘，再清理
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")

    cleaned, clean_err = force_rmtree(dst)
    result["cleanedUp"] = cleaned
    result["cleanupErrors"] = clean_err
    result["totalSeconds"] = round(time.perf_counter() - started, 1)
    result["passed"] = bool(result["verifiedBeforeCleanup"] and cleaned)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
