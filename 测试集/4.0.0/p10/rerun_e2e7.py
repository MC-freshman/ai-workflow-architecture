"""重建 7 个合成团队产物并批量重跑（sw-dev 已过，跳过）。"""
import json
import subprocess
import sys
from pathlib import Path

enc = "utf-8-sig"
subprocess.run([sys.executable, "-B", r"<workspace-root>\测试集\4.0.0\p10\build_e2e_teams.py"],
               capture_output=True, timeout=120)
OUT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\e2e-teams")
KERNEL = r"<workspace-root>\tool\wf-kernel\versions\1.0.1\kernel.py"
PY = sys.executable
TEAMS = ["team-research", "team-wfat-architecture-review", "team-wfat-data-science",
         "team-wfat-game-production", "team-wfat-llm-app", "team-wfat-security-audit",
         "team-wfat-tech-research"]
SENT_RUN = "SENTINEL-OLD-RUN-0000000000000000000000"
SENT_GRAPH = "0" * 64
results = []
for team in TEAMS:
    pid = "p-e2e2-" + team.replace("team-", "")
    args = [PY, "-B", KERNEL, "team", "--project", pid, "--team", team.replace("team-", ""),
            "--objective", "kernel team e2e scaffold verification run", "--end", "workbuddy",
            "--outputs-dir", str(OUT / team / "parent"),
            "--child-outputs-dir", str(OUT / team / "child"),
            "--old-run-id", SENT_RUN, "--old-graph-sha", SENT_GRAPH, "--max-stages", "14"]
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=240)
        j = json.loads(r.stdout) if (r.stdout or "").strip().startswith("{") else {}
        results.append({"team": team, "status": j.get("status"),
                        "completed": len(j.get("completed") or []),
                        "ok": j.get("status") == "succeeded",
                        "tail": (j.get("log") or [])[-1:] if not j.get("ok") else None})
    except Exception as exc:  # noqa: BLE001
        results.append({"team": team, "ok": False, "error": str(exc)[:120]})
print(json.dumps(results, ensure_ascii=False, indent=1))
