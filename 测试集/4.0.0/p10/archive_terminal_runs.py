"""终态 run 归档：移动（同盘 rename，廉价）到 inbox/archive/workbuddy-runs-20261130/，带 MANIFEST 与移动后复验。"""
import json
import shutil
from pathlib import Path

enc = "utf-8"
RUNS = Path(r"<workspace-root>\workbuddy\runtime\runs")
DST = Path(r"<workspace-root>\inbox\archive\workbuddy-runs-20261130")
TERMINAL = ("succeeded", "failed", "stopped")

DST.mkdir(parents=True, exist_ok=True)
rows, moved_files, moved_bytes = [], 0, 0
for d in sorted(RUNS.iterdir()):
    if not d.is_dir():
        continue
    sp = d / "state.json"
    if not sp.is_file():
        continue
    status = json.loads(sp.read_text(encoding="utf-8")).get("status")
    if status not in TERMINAL:
        continue
    files = [p for p in d.rglob("*") if p.is_file()]
    size = sum(p.stat().st_size for p in files)
    rows.append({"runId": d.name, "status": status, "files": len(files), "bytes": size})
    moved_files += len(files)
    moved_bytes += size
    shutil.move(str(d), str(DST / d.name))

# 复验：归档树逐 run 目录文件数与清单一致
after = {}
for row in rows:
    ad = DST / row["runId"]
    after[row["runId"]] = sum(1 for p in ad.rglob("*") if p.is_file())
mismatch = [r["runId"] for r in rows if after.get(r["runId"]) != r["files"]]
(DST / "MANIFEST.json").write_text(json.dumps({
    "schema": "ai-archive-manifest/v1",
    "date": "2026-11-30",
    "source": "workbuddy/runtime/runs",
    "runCount": len(rows), "fileCount": moved_files, "bytes": moved_bytes,
    "runs": rows,
    "verify": {"afterMove": "checked per-run file counts", "mismatch": mismatch},
    "note": "终态 run 归档；非终态与无 state 目录留在原位。归档不删除。"
}, ensure_ascii=False, indent=1) + "\n", encoding=enc, newline="\n")
left = [d.name for d in RUNS.iterdir() if d.is_dir()]
print(json.dumps({"archivedRuns": len(rows), "files": moved_files, "bytesMB": round(moved_bytes / 1048576, 1),
                  "mismatch": mismatch, "leftInRuns": len(left)}, ensure_ascii=False, indent=1))
