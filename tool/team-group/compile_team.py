#!/usr/bin/env python3
"""把 team.yaml 编译成引擎可执行的 v3 workflow 定义 + 驱动用的 stage map。

编译是纯函数：同输入必同输出（含 compiledSha256），这是「结果可复现」的基础。
并行组在引擎里表达为一个 FANOUT 阶段（worker=orchestrator），分支信息只写进 map，
引擎完全不感知并行——这是不改共享契约的前提。
"""
import argparse
import hashlib
import json
import pathlib
import sys

import yaml

ORCH = "orchestrator"
RELEASE = pathlib.Path(__file__).resolve().parent
TEAM_SCHEMA = RELEASE / "schemas" / "team.schema.json"
PLACEHOLDER_OUTPUT = "schemas/peer-result.schema.json"


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def sha256_hex(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _stage_def(sid, worker, depends_on, outputs, extra=None):
    stage = {
        "id": sid,
        "action": "prompt",
        "worker": worker,
        "dependsOn": list(depends_on),
        "promptRef": "workflow.md#stage:" + sid,
        "outputs": outputs,
    }
    if extra:
        stage.update(extra)
    return stage


def compile_team(team):
    """team(dict) -> {"workflow":..., "map":...}"""
    roles = [ORCH] + [r["name"] for r in team["roles"]]
    declared = team.get("stages") or {}
    graph = team["graph"]

    stages, fanout, order = [], {}, []
    previous = []
    group_index = 0

    for node in graph:
        if "stage" in node:
            sid = node["stage"]
            spec = declared.get(sid, {})
            worker = spec.get("worker") or (team["roles"][0]["name"] if team["roles"] else ORCH)
            extra = None
            if "onFail" in spec:
                extra = {"onFail": spec["onFail"]}
                if spec["onFail"] == "repair":
                    extra["maxIterations"] = spec.get("maxIterations", 10)
                    # v3 契约要求 repair 必须给出 repairScript 或 repairPromptRef
                    extra["repairPromptRef"] = "workflow.md#stage:REPAIR_HINT"
            stages.append(_stage_def(sid, worker, previous or spec.get("dependsOn", []),
                                     spec.get("outputs") or PLACEHOLDER_OUTPUT, extra))
            previous = [sid]
            order.append(sid)
        else:
            group_index += 1
            fanout_id = "FANOUT_%d" % group_index
            branches = []
            for sid in node["group"]:
                spec = declared.get(sid, {})
                branches.append({
                    "stage": sid,
                    "worker": spec.get("worker") or ORCH,
                    "outputs": spec.get("outputs") or PLACEHOLDER_OUTPUT,
                })
            stages.append(_stage_def(fanout_id, ORCH, previous, "schemas/fanout.schema.json"))
            fanout[fanout_id] = branches
            previous = [fanout_id]
            order.append(fanout_id)

    gates = {}
    for gate in team.get("gates") or []:
        sid = gate["stage"]
        for stage in stages:
            if stage["id"] == sid:
                stage.setdefault("gates", []).append("gate-" + sid.lower())
        definition = {"type": gate["type"]}
        if gate["type"] == "process":
            definition.update({"argv": gate.get("argv") or [], "expectExit": gate.get("expectExit") or [0]})
        if gate.get("schema"):
            definition["schema"] = gate["schema"]
        gates["gate-" + sid.lower()] = definition

    workflow = {
        "schema": "ai-workflow-definition/v3",
        "id": "team-" + team["id"],
        "version": team["version"],
        "mode": "pipeline",
        "maxParallel": 1,
        "roles": roles,
        "outputWorker": ORCH,
        "gateDefinitions": gates,
        "stages": stages,
        "defaultScenario": "default",
        "requiredStages": [s["id"] for s in stages if s["id"] in ("INTAKE", "CLOSURE")],
        "scenarios": {"default": {"summary": "compiled from team " + team["id"]}},
    }

    stage_map = {
        "schema": "wfat-stage-map/v1",
        "team": team["id"],
        "teamVersion": team["version"],
        "workflowId": workflow["id"],
        "workflowVersion": workflow["version"],
        "order": order,
        "fanout": fanout,
        "teamBudget": team["budget"],
        "synthesis": team.get("synthesis") or {"enabled": False},
        "critique": team.get("critique") or {},
        "canWrite": {r["name"]: bool(r.get("canWrite")) for r in team["roles"]},
        "agents": {r["name"]: r["agent"] for r in team["roles"]},
        "teamDisplayName": team.get("displayName") or team["id"],
        "roleDisplayNames": {r["name"]: r.get("displayName") or r["name"] for r in team["roles"]},
        "roleDetails": [
            {
                "name": r["name"],
                "displayName": r.get("displayName") or r["name"],
                "agent": r["agent"],
                "description": r.get("description") or "",
                "canWrite": bool(r.get("canWrite")),
            }
            for r in team["roles"]
        ],
    }

    return {"workflow": workflow, "map": stage_map,
            "compiledSha256": sha256_hex({"workflow": workflow, "map": stage_map})}


def load_team(path):
    team = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8"))
    validate(team)
    return team


def validate(team):
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        return
    schema = json.loads(TEAM_SCHEMA.read_text(encoding="utf-8"))
    errors = sorted(Draft202012Validator(schema).iter_errors(team), key=lambda e: e.path)
    if errors:
        raise SystemExit("team schema violations: " + "; ".join(
            "/".join(str(p) for p in e.path) + ": " + e.message for e in errors[:5]))
    names = {r["name"] for r in team["roles"]}
    for node in team["graph"]:
        if "stage" in node:
            worker = (team.get("stages") or {}).get(node["stage"], {}).get("worker")
            if worker and worker not in names:
                raise SystemExit("stage %s uses undeclared role %s" % (node["stage"], worker))
        else:
            for sid in node["group"]:
                worker = (team.get("stages") or {}).get(sid, {}).get("worker")
                if worker and worker not in names:
                    raise SystemExit("stage %s uses undeclared role %s" % (sid, worker))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--team", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    team = load_team(args.team)
    result = compile_team(team)
    out = pathlib.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / (team["id"] + ".json")).write_text(
        json.dumps(result["workflow"], ensure_ascii=False, indent=1), encoding="utf-8")
    (out / (team["id"] + ".map.json")).write_text(
        json.dumps(result["map"], ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"team": team["id"], "stages": len(result["workflow"]["stages"]),
                      "fanoutGroups": len(result["map"]["fanout"]),
                      "compiledSha256": result["compiledSha256"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
