"""清理指定目录：先清只读位，再删除。用于恢复演练的残留清理。

用法：python -B cleanup_dir.py <目录> [--dry]
"""
import json
import os
import shutil
import stat
import sys
from pathlib import Path


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"error": "需要目录参数"}, ensure_ascii=False))
        return 2
    root = Path(sys.argv[1])
    dry = "--dry" in sys.argv
    if not root.exists():
        print(json.dumps({"path": str(root), "existed": False}, ensure_ascii=False))
        return 0

    files = sum(1 for p in root.rglob("*") if p.is_file())
    if dry:
        print(json.dumps({"path": str(root), "files": files, "dry": True}, ensure_ascii=False))
        return 0

    cleared = 0
    for dirpath, _dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            path = os.path.join(dirpath, name)
            try:
                if os.stat(path).st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
                    os.chmod(path, stat.S_IWRITE)
                    cleared += 1
            except OSError:
                pass

    errors = []

    def onerr(func, path, exc):
        try:
            os.chmod(path, stat.S_IWRITE)
            func(path)
        except OSError as exc2:
            errors.append(str(exc2)[:120])

    shutil.rmtree(root, onerror=onerr)
    print(json.dumps({"path": str(root), "filesBefore": files, "readOnlyCleared": cleared,
                      "existsAfter": root.exists(), "errors": errors[:3]},
                     ensure_ascii=False))
    return 0 if not root.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
