"""重建后先本地校验 7 团队全部关键阶段产物 VALID，再决定是否批量跑。"""
import json
import subprocess
import sys
from pathlib import Path

import jsonschema

enc = "utf-8-sig"
r = subprocess.run([sys.executable, "-B", r"<workspace-root>\测试集\4.0.0\p10\build_e2e_teams.py"],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
OUT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\e2e-teams")
TEAMS = ["team-research", "team-wfat-architecture-review", "team-wfat-data-science",
         "team-wfat-game-production", "team-wfat-llm-app", "team-wfat-security-audit",
         "team-wfat-tech-research"]
KERNEL = r"<workspace-root>\tool\wf-kernel\versions\1.0.1\kernel.py"
PY = sys.executable
SENT_RUN = "SENTINEL-OLD-RUN-0000000000000000000000"
SENT_GRAPH = "0" * 64
bad = []
for team in TEAMS:
    vdir = Path(r"<workspace-root>\tool") / team / "versions" / \
        json.loads((Path(r"<workspace-root>\tool") / team / "current.json").read_text(encoding=enc))["version"]
    wf = json.loads((vdir / "workflow.json").read_text(encoding=enc))
    for st in wf["stages"]:
        rel = st.get("outputs") or ""
        if rel.endswith(("fanout.schema.json", "peer-result.schema.json")):
            continue
        sp = vdir / rel
        f = OUT / team / "parent" / (st["id"] + ".json")
        if not sp.is_file() or not f.is_file():
            continue
        schema = json.loads(sp.read_text(encoding=enc))
        body = json.loads(f.read_text(encoding="utf-8"))
        try:
            jsonschema.validate(body, schema)
        except jsonschema.ValidationError as exc:
            bad.append({"team": team, "stage": st["id"], "path": list(exc.absolute_path),
                        "msg": exc.message[:140]})
print("invalid:", len(bad))
for b in bad[:6]:
    print(json.dumps(b, ensure_ascii=False))
if not bad:
    print("ALL LOCAL-VALID — launching batch run")
    res = []
    for team in TEAMS:
        pid = "p-e2e3-" + team.replace("team-", "")
        args = [PY, "-B", KERNEL, "team", "--project", pid, "--team", team.replace("team-", ""),
                "--objective", "kernel team e2e scaffold verification run", "--end", "workbuddy",
                "--outputs-dir", str(OUT / team / "parent"),
                "--child-outputs-dir", str(OUT / team / "child"),
                "--old-run-id", SENT_RUN, "--old-graph-sha", SENT_GRAPH, "--max-stages", "14"]
        try:
            rr = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=240)
            j = json.loads(rr.stdout) if (rr.stdout or "").strip().startswith("{") else {}
            res.append({"team": team, "status": j.get("status"),
                        "completed": len(j.get("completed") or []),
                        "ok": j.get("status") == "succeeded"})
        except Exception as exc:  # noqa: BLE001
            res.append({"team": team, "ok": False, "error": str(exc)[:100]})
    print(json.dumps(res, ensure_ascii=False, indent=1))
