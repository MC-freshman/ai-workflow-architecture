"""为 8 个团队构建父/子阶段产物（sw-dev 用收割模板，其余按 schema 合成最小合规脚手架）。"""
import json
import shutil as _shutil
from pathlib import Path

enc = "utf-8-sig"
TG = Path(r"<workspace-root>\tool\team-group\versions\1.0.4\workflows")
HARVEST = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\team-harvest")
OUT = Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\e2e-teams")
OLD_RUN = "SENTINEL-OLD-RUN-0000000000000000000000"
OLD_GRAPH = "0" * 64

TEAMS = ["team-sw-dev", "team-research", "team-wfat-architecture-review",
         "team-wfat-data-science", "team-wfat-game-production", "team-wfat-llm-app",
         "team-wfat-security-audit", "team-wfat-tech-research"]


KEY_SAMPLES = {"stage": "SYNTHESIS", "stageId": "SYNTHESIS", "parentStageId": "SYNTHESIS",
               "defectId": "d-0001", "acceptanceId": "a-0001", "worker": "orchestrator",
               "resultSha256": "a" * 64, "sha256": "b" * 64, "graphSha256": "c" * 64,
               "expandedGraphSha256": "d" * 64,
               "childRunLockSha256": "e" * 64, "lockSha256": "f" * 64,
               "childRunId": "scaffold-child-run-0001", "runId": "scaffold-run-0001",
               "peerId": "novel-writer", "peerVersion": "1.7.0",
               "requestSha256": "1" * 64, "idempotencyKey": "scaffold-idem-0001"}


def gen(schema, depth=0, key=None):
    if depth > 6 or not isinstance(schema, dict):
        return None
    if key in KEY_SAMPLES and schema.get("type") == "string":
        return KEY_SAMPLES[key]
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    t = schema.get("type")
    if isinstance(t, list):
        t = t[0]
    if t == "string":
        return "s" * max(int(schema.get("minLength") or 1), 8)
    if t == "integer":
        return int(schema.get("minimum") or 0)
    if t == "number":
        return schema.get("minimum") or 0
    if t == "boolean":
        return False
    if t == "array":
        item = schema.get("items") or {}
        n = int(schema.get("minItems") or 1)
        return [gen(item, depth + 1) for _ in range(n)]
    if t == "object" or "properties" in schema:
        obj = {}
        for k, sub in (schema.get("properties") or {}).items():
            if k in (schema.get("required") or []) or k in ("status", "summary", "schema", "stageId"):
                v = gen(sub, depth + 1, key=k)
                if v is not None:
                    obj[k] = v
        return obj
    for branch in ("anyOf", "oneOf"):
        if branch in schema and schema[branch]:
            return gen(schema[branch][0], depth + 1)
    return None


def build(team):
    slug = team[5:] if team.startswith("team-") else team
    vdir = Path(r"<workspace-root>\tool") / team / "versions" / \
        json.loads((Path(r"<workspace-root>\tool") / team / "current.json").read_text(encoding=enc))["version"]
    wf = json.loads((vdir / "workflow.json").read_text(encoding=enc))
    parent = OUT / team / "parent"
    child = OUT / team / "child"
    if team == "team-sw-dev":
        h = HARVEST / team
        import shutil as sh
        if parent.exists():
            sh.rmtree(parent)
        if child.exists():
            sh.rmtree(child)
        sh.copytree(h / "parent", parent)
        sh.copytree(h / "child", child)
        return {"team": team, "mode": "harvested"}
    import shutil as sh
    if parent.exists():
        sh.rmtree(parent)
    if child.exists():
        sh.rmtree(child)
    parent.mkdir(parents=True)
    child.mkdir(parents=True)
    built = []
    for st in wf["stages"]:
        rel = st.get("outputs") or ""
        sid = st["id"]
        if rel.endswith("fanout.schema.json") or rel.endswith("peer-result.schema.json"):
            continue  # 内核自产
        sp = vdir / rel
        if not sp.is_file():
            continue
        schema = json.loads(sp.read_text(encoding=enc))
        body = gen(schema)
        if body is None:
            continue
        if "expandedGraphSha256" in (schema.get("properties") or {}):
            body["expandedGraphSha256"] = OLD_GRAPH
        (parent / (sid + ".json")).write_text(
            json.dumps(body, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        built.append(sid)
    # 子阶段：与既往子 run 相同的三件套（INTAKE/WORK/REPORT）
    ch = json.loads(Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s4\team-templates\child\INTAKE.json").read_text(encoding=enc))
    for name in ("INTAKE", "WORK", "REPORT"):
        _shutil.copy(Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s4\team-templates\child") / (name + ".json"),
                     child / (name + ".json"))
    return {"team": team, "mode": "synthesized", "parentStages": built}


rows = [build(t) for t in TEAMS]
print(json.dumps(rows, ensure_ascii=False, indent=1))
