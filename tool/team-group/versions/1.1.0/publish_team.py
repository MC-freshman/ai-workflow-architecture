#!/usr/bin/env python3
"""把编译产物发布为一个可解析的 workflow 资源（方案 A）。

产物结构：
  tool/<team-workflow-id>/versions/<v>/{manifest.json,workflow.json,workflow.md,schemas/*,SOURCE.json,SHA256SUMS}
  tool/<team-workflow-id>/current.json

只写目标资源目录，不改 registry（注册由调用方显式完成，便于回滚）。
"""
import argparse
import hashlib
import json
import pathlib
import shutil

RELEASE = pathlib.Path(__file__).resolve().parent


def sha256_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--team", required=True, help="team id, e.g. sw-dev")
    parser.add_argument("--out-root", required=True, help="tool root, e.g. E:\\ai\\tool")
    args = parser.parse_args()

    workflow = json.loads((RELEASE / "workflows" / (args.team + ".json")).read_text(encoding="utf-8"))
    stage_map = json.loads((RELEASE / "workflows" / (args.team + ".map.json")).read_text(encoding="utf-8"))

    wid = workflow["id"]
    version = workflow["version"]
    root = pathlib.Path(args.out_root) / wid
    target = root / "versions" / version
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)

    (target / "workflow.json").write_text(json.dumps(workflow, ensure_ascii=False, indent=1), encoding="utf-8")
    shutil.copy2(RELEASE / "workflow.md", target / "workflow.md")

    schemas = target / "schemas"
    schemas.mkdir()
    wanted = {"schemas/input.schema.json", "schemas/closure.schema.json"}
    for stage in workflow["stages"]:
        if stage.get("outputs"):
            wanted.add(stage["outputs"])
    for branches in stage_map.get("fanout", {}).values():
        for branch in branches:
            if branch.get("outputs"):
                wanted.add(branch["outputs"])
    for gate in (workflow.get("gateDefinitions") or {}).values():
        if gate.get("schema"):
            wanted.add(gate["schema"])
    for rel in sorted(wanted):
        name = pathlib.PurePosixPath(rel).name
        shutil.copy2(RELEASE / "schemas" / name, schemas / name)

    manifest = {
        "schema": "ai-workflow/v2.1",
        "id": wid,
        "displayName": stage_map.get("teamDisplayName") or (stage_map.get("team", args.team) + " (compiled team)"),
        "version": version,
        "mode": "pipeline",
        "entry": "workflow.json",
        "inputSchema": "schemas/input.schema.json",
        "outputSchema": "schemas/closure.schema.json",
        "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
        "dependencies": {"workflows": {}, "skills": {}, "packs": {}},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    role_rows = []
    for role in stage_map.get("roleDetails") or []:
        role_rows.append("| %s | `%s` | %s | %s |" % (
            role.get("displayName") or role.get("name"),
            role.get("agent"),
            "是" if role.get("canWrite") else "否",
            role.get("description") or "",
        ))
    readme = "\n".join([
        "# " + manifest["displayName"],
        "",
        "本目录是编译后的专家团工作流；中文角色名用于展示，agent ID保持稳定。",
        "",
        "| 角色 | agent ID | 可写 | 职责 |",
        "|---|---|---|---|",
        *role_rows,
        "",
    ])
    (target / "README.md").write_text(readme, encoding="utf-8")

    (target / "SOURCE.json").write_text(json.dumps({
        "schema": "ai-workflow-source/v1",
        "derivedFrom": "teams/%s.yaml" % args.team,
        "workflowSha256": sha256_file(target / "workflow.json"),
        "note": "编译产物；源在 tool/team-group 的 teams/ 下，改团队需重新编译并升版本",
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    files = sorted(p for p in target.rglob("*") if p.is_file() and p.name != "SHA256SUMS")
    lines = [sha256_file(p) + "  " + p.relative_to(target).as_posix() for p in files]
    (target / "SHA256SUMS").write_text("\n".join(lines) + "\n", encoding="utf-8")

    (root / "current.json").write_text(json.dumps({
        "schema": "ai-workflow-pointer/v1", "id": wid, "version": version, "hashManifest": "SHA256SUMS",
    }, ensure_ascii=False, indent=1), encoding="utf-8")

    print(json.dumps({"resource": str(target), "files": len(files) + 1,
                      "stages": len(workflow["stages"]), "schemaFiles": len(wanted)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
