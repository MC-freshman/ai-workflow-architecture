"""通用备份清单工具：为任意备份目录生成 MANIFEST.json 并按其复验。

用法：
  python -B manifest_tool.py build  <备份目录> <对象名> [恢复用途说明]
  python -B manifest_tool.py verify <备份目录>

只读备份本体，只新增/覆盖该目录下的 MANIFEST.json；清单自身不计入 files[]。
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as stream:
        while True:
            block = stream.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def build(root, name, purpose="integrity-verification-only"):
    root = Path(root)
    files = []
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.name != "MANIFEST.json":
            rel = path.relative_to(root).as_posix()
            files.append({"path": rel, "sha256": sha256(path), "size": path.stat().st_size})
    manifest = {
        "schema": "ai-backup-manifest/v1",
        "object": name,
        "createdAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fileCount": len(files),
        "totalBytes": sum(f["size"] for f in files),
        "files": files,
        "restore": {
            "purpose": purpose,
            "verifiedAgainst": "backup-body-only",
            "note": "清单由备份本体自身算出，不含现役文件比对结果。"
                    "本清单只证明备份自洽，不证明它仍是当初那份，也不证明恢复安全。",
        },
    }
    out = root / "MANIFEST.json"
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8", newline="\n")
    return out, manifest


def verify(root):
    root = Path(root)
    manifest = json.loads((root / "MANIFEST.json").read_text(encoding="utf-8"))
    results = []
    for row in manifest["files"]:
        path = root / row["path"]
        if not path.is_file():
            results.append({"path": row["path"], "state": "missing"})
            continue
        results.append({"path": row["path"],
                        "state": "match" if sha256(path) == row["sha256"] else "mismatch"})
    bad = [r["path"] for r in results if r["state"] != "match"]
    return {"total": len(results),
            "match": sum(1 for r in results if r["state"] == "match"),
            "bad": bad[:5], "badCount": len(bad),
            "verified": not bad}


def main():
    mode = sys.argv[1]
    root = sys.argv[2]
    if mode == "build":
        name = sys.argv[3]
        purpose = sys.argv[4] if len(sys.argv) > 4 else "integrity-verification-only"
        out, manifest = build(root, name, purpose)
        print(json.dumps({"written": str(out), "fileCount": manifest["fileCount"],
                          "totalMB": round(manifest["totalBytes"] / 1048576, 1),
                          "manifestBytes": out.stat().st_size}, ensure_ascii=False))
    else:
        print(json.dumps(verify(root), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
