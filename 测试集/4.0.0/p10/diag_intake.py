"""定位合成 INTAKE 的 schema 违规点（以 team-research 为样本）。"""
import json
from pathlib import Path

import jsonschema

enc = "utf-8-sig"
vdir = Path(r"<workspace-root>\tool") / "team-research" / "versions" / \
    json.loads((Path(r"<workspace-root>\tool") / "team-research" / "current.json").read_text(encoding=enc))["version"]
wf = json.loads((vdir / "workflow.json").read_text(encoding=enc))
stage = next(s for s in wf["stages"] if s["id"] == "INTAKE")
schema = json.loads((vdir / stage["outputs"]).read_text(encoding=enc))
body = json.loads(Path(r"<workspace-root>\workbuddy\runtime\tmp\4.0.0-s6\e2e-teams\team-research\parent\INTAKE.json")
                  .read_text(encoding="utf-8"))
print("body keys:", sorted(body.keys()))
print("required:", schema.get("required"), "| addProps:", schema.get("additionalProperties"))
try:
    jsonschema.validate(body, schema)
    print("VALID")
except jsonschema.ValidationError as exc:
    print("VIOLATION path:", list(exc.absolute_path))
    print("message:", exc.message[:200])
    print("validator:", exc.validator)
