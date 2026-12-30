"""从历史成功 run 收割各团队父/子模板；只收割，不跑。"""
import json
from pathlib import Path

enc = "utf-8-sig"
ARCHIVES = [
    Path(r"<workspace-root>\inbox\archive\workbuddy-runs-20261130"),
    Path(r"<workspace-root>\inbox\archive\workbuddy-runs-20261129"),
]
OUT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\team-harvest")

def run_team(run_dir):
    lock_p = run_dir / "run-lock.json"
    if not lock_p.is_file():
        return None
    try:
        lock = json.loads(lock_p.read_text(encoding=enc))
        sel = (lock.get("selection") or {}).get("workflow") or ""
        if not sel.startswith("workflow:team-"):
            return None
        st = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
        if st.get("status") != "succeeded":
            return None
        return sel.split(":", 1)[1], lock
    except Exception:  # noqa: BLE001
        return None

covered = {}
for arc in ARCHIVES:
    if not arc.is_dir():
        continue
    for d in sorted(arc.iterdir()):
        info = run_team(d)
        if not info:
            continue
        team, lock = info
        if team in covered:
            continue
        graph = (lock.get("execution") or {}).get("expandedGraphSha256") or ""
        plan = json.loads((d / "plan.json").read_text(encoding="utf-8"))
        parent = OUT / team / "parent"
        child = OUT / team / "child"
        parent.mkdir(parents=True, exist_ok=True)
        child.mkdir(parents=True, exist_ok=True)
        n_parent = n_child = 0
        for sid_dir in (d / "evidence").iterdir() if (d / "evidence").is_dir() else []:
            if not sid_dir.is_dir() or sid_dir.name.startswith("work-order"):
                continue
            o = sid_dir / "1" / "output.json"
            if o.is_file() and sid_dir.name in {s["id"] for s in plan["stages"]}:
                shutil_ok = True
                import shutil as _sh
                _sh.copy(o, parent / (sid_dir.name + ".json"))
                n_parent += 1
        for cd in arc.iterdir():
            if cd.name.startswith(d.name + "-") and cd.name.count("-") >= len(d.name.split("-")):
                pass
        # 子 run：父名-<stage>-<n>
        for cd in sorted(arc.glob(d.name + "-*")):
            cp = cd / "plan.json"
            if not cp.is_file():
                continue
            try:
                cplan = json.loads(cp.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            for sid_dir in (cd / "evidence").iterdir() if (cd / "evidence").is_dir() else []:
                if not sid_dir.is_dir():
                    continue
                o = sid_dir / "1" / "output.json"
                if o.is_file() and sid_dir.name in {s["id"] for s in cplan["stages"]}:
                    import shutil as _sh2
                    _sh2.copy(o, child / (sid_dir.name + ".json"))
                    n_child += 1
        covered[team] = {"runId": d.name, "graphSha": graph[:16],
                         "parentStages": n_parent, "childOutputs": n_child}

print(json.dumps({k: v for k, v in sorted(covered.items())}, ensure_ascii=False, indent=1))
print(json.dumps({"teams_with_templates": sorted(covered)}, ensure_ascii=False))
