"""8 团队内核端到端批量跑；逐队出判定。"""
import json
import subprocess
import sys
from pathlib import Path

enc = "utf-8"
OUT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\e2e-teams")
KERNEL = r"<workspace-root>\tool\wf-kernel\versions\1.0.1\kernel.py"
PY = sys.executable
TEAMS = ["team-sw-dev", "team-research", "team-wfat-architecture-review",
         "team-wfat-data-science", "team-wfat-game-production", "team-wfat-llm-app",
         "team-wfat-security-audit", "team-wfat-tech-research"]
SW_OLD_RUN = "wfat-20261128-155330-dde197"
SW_OLD_GRAPH = "751b4f9e4553f150b07069bc693d9af1dea4e2bb83d06cb370fc065ab069c6b2"
SENT_OLD_RUN = "SENTINEL-OLD-RUN-0000000000000000000000"
SENT_OLD_GRAPH = "0" * 64

results = []
for team in TEAMS:
    pid = "p-e2e-" + team.replace("team-", "")
    args = [PY, "-B", KERNEL, "team", "--project", pid, "--team", team.replace("team-", ""),
            "--objective", "kernel team e2e scaffold verification run", "--end", "workbuddy",
            "--outputs-dir", str(OUT / team / "parent"),
            "--child-outputs-dir", str(OUT / team / "child"),
            "--old-run-id", SW_OLD_RUN if team == "team-sw-dev" else SENT_OLD_RUN,
            "--old-graph-sha", SW_OLD_GRAPH if team == "team-sw-dev" else SENT_OLD_GRAPH,
            "--max-stages", "14"]
    try:
        r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=240)
        out = (r.stdout or "")
        j = json.loads(out) if out.strip().startswith("{") else {}
        results.append({"team": team, "status": j.get("status"),
                        "completed": len(j.get("completed") or []),
                        "ok": j.get("status") == "succeeded",
                        "log_tail": (j.get("log") or [])[-2:] if not j.get("ok") else None})
    except Exception as exc:  # noqa: BLE001
        results.append({"team": team, "ok": False, "error": str(exc)[:120]})
print(json.dumps(results, ensure_ascii=False, indent=1))
