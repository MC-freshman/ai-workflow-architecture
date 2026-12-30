"""验证 1.0.1 两处修正：records 溢出归档、REVIEW blocked 守卫。"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, r"<workspace-root>\tool\wf-kernel\versions\1.0.1")
import project_state as ps  # noqa: E402

enc = "utf-8-sig"
# --- 1: records 溢出归档 ---
pid = "p-arch-test"
try:
    ps.init(pid, "workbuddy")
except ps.Reject as exc:
    if exc.code != "PROJECT_EXISTS":
        raise
for i in range(25):
    ps.record(pid, "workbuddy", {"seq": i})
state = ps.load(pid)
print("records:", len(state["records"]), "archive:", state.get("recordsArchiveCount"),
      "oldest_seq:", state["records"][0]["payload"]["seq"],
      "newest_seq:", state["records"][-1]["payload"]["seq"])

# --- 2: REVIEW blocked E2E ---
SRC = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s4\team-templates\parent")
DST = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s4\team-templates\parent-blocked")
if DST.exists():
    shutil.rmtree(DST)
shutil.copytree(SRC, DST)
review = json.loads((DST / "REVIEW.json").read_text(encoding=enc))
review["status"] = "blocked"
review["defects"] = [{"defectId": "d-t001", "stage": "SYNTHESIS", "severity": "high"}]
(DST / "REVIEW.json").write_text(json.dumps(review, ensure_ascii=False, indent=1) + "\n",
                                 encoding=enc, newline="\n")
print("REVIEW template patched: blocked + 1 defect")
