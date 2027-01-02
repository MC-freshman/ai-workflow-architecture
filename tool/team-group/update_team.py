#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single entrypoint for self-contained team lifecycle & third-party ingest (Map 78 #83/#100/#101/#102).

Uses tool/item-update-common/ for mutex, inflight, seal, summary, third_party, and registry_io.
Updates ONLY the target team root and tool/team-group/registry.json (never touches
tool/team-group/SHA256SUMS, tool/registry.json, git, or platform runtime/).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import yaml
from jsonschema import Draft202012Validator

SCRIPT_DIR = Path(__file__).resolve().parent
TOOL_ROOT_DEFAULT = SCRIPT_DIR.parent
sys.path.insert(0, str(TOOL_ROOT_DEFAULT / "item-update-common"))
import inflight as inflight_mod  # noqa: E402
import mutex as mutex_mod  # noqa: E402
import registry_io as reg_mod  # noqa: E402
import seal as seal_mod  # noqa: E402
import summary as sum_mod  # noqa: E402
import third_party as tp_mod  # noqa: E402

SHORT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{1,32}$")
ROLE_RE = re.compile(r"^[a-z][a-z0-9-]{0,31}$")
AGENT_RE = re.compile(r"^[a-z][a-z0-9-]{1,40}$")
STAGE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
UTC_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z$")
MANAGED_FILES = frozenset({"workflow.json", "stage-map.json", "peer-lock.json", "manifest.json", "SOURCE.json"})
DEFAULT_SCHEMAS = (
    "input.schema.json",
    "intake.schema.json",
    "peer-result.schema.json",
    "closure.schema.json",
    "fanout.schema.json",
    "arch.schema.json",
    "critique.schema.json",
    "synthesis.schema.json",
    "approval.schema.json",
)
ORCH = "orchestrator"
ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6


class RootResolveError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _find_workspace_root(start: Path) -> Optional[Path]:
    here = start.resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / m).is_dir() for m in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _repo_root() -> Path:
    script_root = _find_workspace_root(SCRIPT_DIR)
    env = os.environ.get("AI_ROOT")
    if env:
        candidate = Path(env).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / m).is_dir() for m in ROOT_MARKERS):
            raise RootResolveError("ROOT_NOT_FOUND", "AI_ROOT does not contain tool/, agent/ and software/")
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise RootResolveError(
                "ROOT_CONFLICT",
                "AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. "
                "Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT."
                % (resolved, script_root),
            )
        return resolved
    if script_root is not None:
        return script_root
    raise RootResolveError("ROOT_NOT_FOUND", "cannot locate repo root containing tool/, agent/ and software/")


def _canonical(val: Any) -> bytes:
    return json.dumps(val, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _json_bytes(val: Any) -> bytes:
    return (json.dumps(val, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _load_gate_declaration_validator() -> Draft202012Validator:
    gate_schema_path = TOOL_ROOT_DEFAULT / "wf-runner" / "schemas" / "gate.schema.json"
    if not gate_schema_path.is_file():
        raise ValueError(f"gate.schema.json missing: {gate_schema_path}")
    gate_schema = json.loads(gate_schema_path.read_text(encoding="utf-8"))
    if not isinstance(gate_schema, dict) or not isinstance(gate_schema.get("$defs"), dict) or "declaration" not in gate_schema["$defs"]:
        raise ValueError(f"gate.schema.json missing $defs.declaration: {gate_schema_path}")
    wrapped = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$defs": gate_schema["$defs"],
        "$ref": "#/$defs/declaration",
    }
    return Draft202012Validator(wrapped)


def _compile_team_def(team: dict) -> tuple[dict, dict, str]:
    roles = [ORCH] + [r["name"] for r in team["roles"]]
    declared = team.get("stages") or {}
    stages, fanout, order = [], {}, []
    previous: list[str] = []
    group_index = 0
    for node in team["graph"]:
        if "stage" in node:
            sid = node["stage"]
            spec = declared.get(sid, {})
            worker = spec.get("worker") or team["roles"][0]["name"]
            st: dict[str, Any] = {
                "id": sid,
                "action": "prompt",
                "worker": worker,
                "dependsOn": list(previous or spec.get("dependsOn", [])),
                "promptRef": "workflow.md#stage:" + sid,
                "outputs": spec.get("outputs") or "schemas/peer-result.schema.json",
            }
            if "onFail" in spec:
                st["onFail"] = spec["onFail"]
                if spec["onFail"] == "repair":
                    st["maxIterations"] = spec.get("maxIterations", 10)
                    st["repairPromptRef"] = "workflow.md#stage:REPAIR_HINT"
            stages.append(st)
            previous = [sid]
            order.append(sid)
        else:
            group_index += 1
            fid = f"FANOUT_{group_index}"
            branches = []
            for sid in node["group"]:
                spec = declared.get(sid, {})
                branches.append({
                    "stage": sid,
                    "worker": spec.get("worker") or ORCH,
                    "outputs": spec.get("outputs") or "schemas/peer-result.schema.json",
                })
            stages.append({
                "id": fid,
                "action": "prompt",
                "worker": ORCH,
                "dependsOn": list(previous),
                "promptRef": "workflow.md#stage:" + fid,
                "outputs": "schemas/fanout.schema.json",
            })
            fanout[fid] = branches
            previous = [fid]
            order.append(fid)
    gates: dict[str, Any] = {}
    stage_gate_counts: dict[str, int] = {}
    for g in team.get("gates") or []:
        sid = g["stage"]
        stage_gate_counts[sid] = stage_gate_counts.get(sid, 0) + 1
    gate_decl_validator: Optional[Draft202012Validator] = None
    for g in team.get("gates") or []:
        sid = g["stage"]
        gtype = g["type"]
        if stage_gate_counts[sid] == 1:
            gid = "gate-" + sid.lower()
        else:
            gid = "gate-" + sid.lower() + "-" + gtype
        if gid in gates:
            raise ValueError(f"Duplicate gate id '{gid}' for stage '{sid}'")
        for st in stages:
            if st["id"] == sid:
                st.setdefault("gates", []).append(gid)
        defn: dict[str, Any] = {"type": gtype}
        if gtype == "output-schema":
            if g.get("schema"):
                defn["schema"] = g["schema"]
        else:
            if "schema" in g:
                raise ValueError(f"Gate '{gid}' of type '{gtype}' must not declare 'schema'")
            for k, v in g.items():
                if k in ("stage", "type"):
                    continue
                defn[k] = v
            if gate_decl_validator is None:
                gate_decl_validator = _load_gate_declaration_validator()
            derrs = [e.message for e in gate_decl_validator.iter_errors(defn)]
            if derrs:
                raise ValueError(f"Gate '{gid}' failed declaration validation: {'; '.join(derrs)}")
        gates[gid] = defn
    wf_id = "team-" + team["id"]
    wf: dict[str, Any] = {
        "schema": "ai-workflow-definition/v3",
        "id": wf_id,
        "mode": "pipeline",
        "maxParallel": 1,
        "roles": roles,
        "outputWorker": stages[-1]["worker"],
        "gateDefinitions": gates,
        "stages": stages,
        "defaultScenario": "default",
        "requiredStages": [stages[0]["id"], stages[-1]["id"]] if len(stages) >= 2 else [stages[0]["id"]],
        "scenarios": {"default": {"summary": "compiled from team " + team["id"]}},
    }
    if team.get("version"):
        wf["version"] = str(team["version"])
    stage_map: dict[str, Any] = {
        "schema": "wfat-stage-map/v1",
        "teamId": team["id"],
        "workflowId": wf_id,
        "order": order,
        "fanout": fanout,
        "agents": {r["name"]: r["agent"] for r in team["roles"]},
        "canWrite": {r["name"]: bool(r.get("canWrite", False)) for r in team["roles"]},
        "roleDetails": {r["name"]: {k: r[k] for k in ("agent", "tools", "description", "displayName") if k in r} for r in team["roles"]},
        "budget": team["budget"],
    }
    if team.get("displayName"):
        stage_map["teamDisplayName"] = team["displayName"]
    if team.get("version"):
        stage_map["teamVersion"] = str(team["version"])
    compiled_sha = hashlib.sha256(_canonical({"workflow": wf, "map": stage_map})).hexdigest()
    return wf, stage_map, compiled_sha


def _minimal_workflow_md(stage_ids: list[str]) -> bytes:
    parts = ["# Team Workflow Stages (minimal adapter template)\n"]
    for sid in stage_ids:
        parts.append(f"<!-- stage:{sid} -->\nExecute stage {sid} using the assigned embedded member package.\n<!-- /stage:{sid} -->\n")
    parts.append("<!-- stage:REPAIR_HINT -->\nReview gate failure evidence and repair the output strictly within constraints.\n<!-- /stage:REPAIR_HINT -->\n")
    return "\n".join(parts).encode("utf-8")


def _minimal_agent_wrapper(agent_id: str, prompt_rel: str, skill_dirs: list[str]) -> dict[str, bytes]:
    """Generate minimal sidecar files inside agents/<id>/ without touching original files."""
    files: dict[str, bytes] = {}
    wf_manifest = {
        "schema": "ai-workflow/v2.1",
        "id": agent_id + "-main",
        "mode": "pipeline",
        "entry": "workflow.json",
        "inputSchema": "schemas/input.schema.json",
        "outputSchema": "schemas/output.schema.json",
        "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
        "dependencies": {"workflows": {}, "skills": {}, "packs": {}},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    wf_def = {
        "schema": "ai-workflow-definition/v3",
        "id": agent_id + "-main",
        "mode": "pipeline",
        "roles": ["worker"],
        "outputWorker": "worker",
        "gateDefinitions": {},
        "stages": [{
            "id": "EXECUTE",
            "action": "prompt",
            "worker": "worker",
            "dependsOn": [],
            "promptRef": "workflow.md#stage:EXECUTE",
            "outputs": "schemas/output.schema.json",
        }],
        "defaultScenario": "default",
        "requiredStages": ["EXECUTE"],
        "scenarios": {"default": {"stages": ["EXECUTE"], "skills": []}},
    }
    min_schema = _json_bytes({"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "properties": {"result": {"type": "string"}}, "additionalProperties": True})
    files["workflow/manifest.json"] = _json_bytes(wf_manifest)
    files["workflow/workflow.json"] = _json_bytes(wf_def)
    files["workflow/workflow.md"] = b"<!-- stage:EXECUTE -->\nApply the member prompt above to produce the requested JSON output.\n<!-- /stage:EXECUTE -->\n"
    files["workflow/schemas/input.schema.json"] = min_schema
    files["workflow/schemas/output.schema.json"] = min_schema
    amf = {
        "schema": "ai-agent/v2",
        "id": agent_id,
        "prompt": prompt_rel,
        "runnerWorkflow": agent_id + "-main",
        "workflows": [agent_id + "-main"],
        "skills": sorted(skill_dirs),
        "policies": [],
        "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    files["manifest.json"] = _json_bytes(amf)
    return files


def _detect_third_party_roles(src: Path) -> tuple[Optional[str], list[dict[str, Any]], list[str], list[str]]:
    """Return (layout_label, role_specs, errors, warnings).

    Generic candidate priority (#100二轮勘误):
      1. <root>/agents/<id>/ (embedded packages / dirs)
      2. <root>/agents/*.{md,txt,toml}
      3. <root>/roles/*.{md,txt,toml}
      4. Single-level hidden config dirs: <root>/.* /agents/*.{md,txt,toml}
    """
    errors: list[str] = []
    warnings: list[str] = []
    # Multi-team guard
    multi_hits = []
    for child in sorted(p for p in src.iterdir() if p.is_dir()):
        if child.name.startswith("."):
            continue
        if (child / "team.yaml").is_file() or ((child / "agents").is_dir() and any((child / "agents").iterdir())):
            multi_hits.append(child.name)
    if len(multi_hits) >= 2:
        return None, [], [f"Multi-team package detected ({', '.join(multi_hits)}); specify one team dir at a time"], warnings

    roles: list[dict[str, Any]] = []
    role_exts = {".md", ".txt", ".toml"}

    agents_dir = src / "agents"
    if agents_dir.is_dir():
        subdirs = sorted(p for p in agents_dir.iterdir() if p.is_dir())
        flat_files = sorted(p for p in agents_dir.iterdir() if p.is_file() and p.suffix.lower() in role_exts)
        if subdirs:
            for sd in subdirs:
                rid = sd.name
                if not ROLE_RE.fullmatch(rid) or not AGENT_RE.fullmatch(rid):
                    errors.append(f"Invalid role/agent id from directory name: {rid}")
                    continue
                roles.append({"id": rid, "mode": "dir", "path": sd})
            return "agents-subdirs", roles, errors, warnings
        if flat_files:
            for fp in flat_files:
                raw_txt = fp.read_text(encoding="utf-8-sig", errors="replace")
                fm = tp_mod.parse_frontmatter(raw_txt) if fp.suffix.lower() == ".md" else {}
                rid = fm.get("name") or tp_mod.strip_role_stem(fp.name)
                if not ROLE_RE.fullmatch(rid) or not AGENT_RE.fullmatch(rid):
                    errors.append(f"Invalid role/agent id '{rid}' derived from {fp.name}")
                    continue
                if fp.suffix.lower() == ".toml":
                    warnings.append(f"raw-toml-prompt: {fp.name} 含结构化字段未解析，可能影响质量")
                roles.append({"id": rid, "mode": "file", "path": fp})
            return "agents-flat-files", roles, errors, warnings

    roles_dir = src / "roles"
    if roles_dir.is_dir():
        flat_files = sorted(p for p in roles_dir.iterdir() if p.is_file() and p.suffix.lower() in role_exts)
        if flat_files:
            for fp in flat_files:
                raw_txt = fp.read_text(encoding="utf-8-sig", errors="replace")
                fm = tp_mod.parse_frontmatter(raw_txt) if fp.suffix.lower() == ".md" else {}
                rid = fm.get("name") or tp_mod.strip_role_stem(fp.name)
                if not ROLE_RE.fullmatch(rid) or not AGENT_RE.fullmatch(rid):
                    errors.append(f"Invalid role/agent id '{rid}' derived from {fp.name}")
                    continue
                if fp.suffix.lower() == ".toml":
                    warnings.append(f"raw-toml-prompt: {fp.name} 含结构化字段未解析，可能影响质量")
                roles.append({"id": rid, "mode": "file", "path": fp})
            return "roles-flat-files", roles, errors, warnings

    # Single-level hidden config dirs: .*/agents/*.{md,txt,toml} (no vendor names hardcoded)
    hidden_hits = []
    for child in sorted(p for p in src.iterdir() if p.is_dir() and p.name.startswith(".")):
        cand = child / "agents"
        if cand.is_dir():
            cfiles = sorted(p for p in cand.iterdir() if p.is_file() and p.suffix.lower() in role_exts)
            if cfiles:
                hidden_hits.append((child.name + "/agents", cfiles))
    if len(hidden_hits) > 1:
        return None, [], [f"Ambiguous hidden role directories: {[h[0] for h in hidden_hits]}"], warnings
    if len(hidden_hits) == 1:
        label, cfiles = hidden_hits[0]
        for fp in cfiles:
            raw_txt = fp.read_text(encoding="utf-8-sig", errors="replace")
            fm = tp_mod.parse_frontmatter(raw_txt) if fp.suffix.lower() == ".md" else {}
            rid = fm.get("name") or tp_mod.strip_role_stem(fp.name)
            if not ROLE_RE.fullmatch(rid) or not AGENT_RE.fullmatch(rid):
                errors.append(f"Invalid role/agent id '{rid}' derived from {fp.name}")
                continue
            if fp.suffix.lower() == ".toml":
                warnings.append(f"raw-toml-prompt: {fp.name} 含结构化字段未解析，可能影响质量")
            roles.append({"id": rid, "mode": "file", "path": fp})
        return f"hidden:{label}", roles, errors, warnings

    # Root-level shared skills without role ownership cannot be guessed
    if (src / "skills").is_dir():
        return None, [], ["Root-level skills/ cannot be assigned without explicit team.yaml"], warnings
    return None, [], ["No extractable roles found (code/natural-language team requires explicit team.yaml + workflow.md)"], warnings


def _build_minimal_team_yaml(short_id: str, role_ids: list[str]) -> tuple[Optional[dict], list[str]]:
    seen = set()
    errs = []
    stages_graph = [{"stage": "INTAKE"}]
    stages_map: dict[str, Any] = {
        "INTAKE": {"worker": role_ids[0], "dependsOn": [], "outputs": "schemas/intake.schema.json", "onFail": "stop"}
    }
    prev = "INTAKE"
    for rid in role_ids:
        if rid in seen:
            errs.append(f"Duplicate role id: {rid}")
            continue
        seen.add(rid)
        sid = rid.upper().replace("-", "_")
        if sid in ("INTAKE", "CLOSURE", "REPAIR_HINT") or not STAGE_RE.fullmatch(sid):
            errs.append(f"Stage id derived from role '{rid}' conflicts or is invalid: {sid}")
            continue
        stages_graph.append({"stage": sid})
        stages_map[sid] = {"worker": rid, "dependsOn": [prev], "outputs": "schemas/peer-result.schema.json", "onFail": "stop"}
        prev = sid
    stages_graph.append({"stage": "CLOSURE"})
    stages_map["CLOSURE"] = {"worker": role_ids[0], "dependsOn": [prev], "outputs": "schemas/closure.schema.json", "onFail": "stop"}
    if errs:
        return None, errs
    return {
        "schema": "ai-team/v1",
        "id": short_id,
        "roles": [{"name": rid, "agent": rid, "tools": [], "canWrite": False} for rid in role_ids],
        "graph": stages_graph,
        "stages": stages_map,
        "budget": {"perStage": 1000, "total": 5000, "maxRepair": 0, "warnAtPercent": 80},
    }, []


def _required_anchors(team_def: dict) -> list[str]:
    needed: list[str] = []
    for node in team_def.get("graph") or []:
        if "stage" in node:
            needed.append(node["stage"])
        elif "group" in node:
            needed.extend(node["group"])
    needed.append("REPAIR_HINT")
    return list(dict.fromkeys(needed))


def _check_anchors(wmd_text: str, anchors: list[str]) -> list[str]:
    missing = []
    for sid in anchors:
        if not re.search(r"<!--\s*stage:" + re.escape(sid) + r"\s*-->", wmd_text):
            missing.append(sid)
    return missing


def _schema_names_for_team(wf: dict) -> list[str]:
    names = {"input.schema.json", "closure.schema.json"}
    for st in wf.get("stages") or []:
        out = st.get("outputs") or ""
        if out.startswith("schemas/"):
            names.add(out.split("/", 1)[1])
    for g in (wf.get("gateDefinitions") or {}).values():
        sc = g.get("schema") or ""
        if sc.startswith("schemas/"):
            names.add(sc.split("/", 1)[1])
    return sorted(names)


def _compute_destructive_diff(old_team: Optional[dict], new_team: dict, old_bytes: dict[str, bytes], new_source_bytes: dict[str, bytes], existing_readme: bool, overwrite_readme: bool) -> list[dict]:
    items: list[dict] = []
    if old_team is not None:
        old_roles = {r["name"]: r for r in old_team.get("roles") or []}
        new_roles = {r["name"]: r for r in new_team.get("roles") or []}
        for rn, rr in sorted(old_roles.items()):
            if rn not in new_roles:
                items.append({"action": "remove-role", "object": rn, "detail": "role disappeared or renamed"})
            elif not rr.get("canWrite", False) and new_roles[rn].get("canWrite", False):
                items.append({"action": "widen-permission", "object": f"role:{rn}", "detail": "canWrite false -> true"})
        old_stages = set()
        for n in old_team.get("graph") or []:
            old_stages.update([n["stage"]] if "stage" in n else n.get("group") or [])
        new_stages = set()
        for n in new_team.get("graph") or []:
            new_stages.update([n["stage"]] if "stage" in n else n.get("group") or [])
        for sid in sorted(old_stages - new_stages):
            items.append({"action": "remove-stage", "object": sid, "detail": "stage disappeared"})
        old_gates = {g["stage"]: g for g in old_team.get("gates") or []}
        new_gates = {g["stage"]: g for g in new_team.get("gates") or []}
        for gs, gd in sorted(old_gates.items()):
            if gs not in new_gates:
                items.append({"action": "remove-gate", "object": gs, "detail": "gate removed"})
            elif gd.get("expectExit") and set(new_gates[gs].get("expectExit") or []) - set(gd.get("expectExit") or []):
                items.append({"action": "relax-gate", "object": gs, "detail": "expectExit widened"})
    # Symmetric source/original-file overwrite/delete protection (Map 78 #102二轮勘误 §2)
    skip_managed = MANAGED_FILES | {"README.md"}
    for rel, old_data in sorted(old_bytes.items()):
        if rel in skip_managed or rel.startswith("schemas/") or rel.endswith("/SHA256SUMS"):
            continue
        if rel not in new_source_bytes:
            items.append({"action": "delete-source", "object": rel, "detail": "existing source/original file would be removed (quality impact review required)"})
        elif new_source_bytes[rel] != old_data:
            items.append({"action": "overwrite-source", "object": rel, "detail": "existing source/original file bytes would change (quality impact review required)"})
    if existing_readme and overwrite_readme:
        items.append({"action": "overwrite-readme", "object": "README.md", "detail": "existing README.md would be overwritten"})
    return items


def _collect_subroots(root: Path) -> list[Path]:
    subs: list[Path] = []
    agents_dir = root / "agents"
    if not agents_dir.is_dir():
        return subs
    for ag in sorted(p for p in agents_dir.iterdir() if p.is_dir()):
        subs.append(ag)
        if (ag / "workflow").is_dir():
            subs.append(ag / "workflow")
        if (ag / "skills").is_dir():
            for sk in sorted(p for p in (ag / "skills").iterdir() if p.is_dir()):
                subs.append(sk)
    return subs


def _validate_team_root_d1_d7(troot: Path, team_group_dir: Path, check_existing_subseals: bool = True) -> tuple[bool, list[dict], Optional[str]]:
    checks: list[dict] = []
    schema_dir = team_group_dir / "schemas"
    team_schema = json.loads((schema_dir / "team.schema.json").read_text(encoding="utf-8"))
    src_schema = json.loads((schema_dir / "workflow-source.schema.json").read_text(encoding="utf-8"))

    # D1
    ty_path = troot / "team.yaml"
    if not ty_path.is_file():
        checks.append({"id": "D1", "result": "fail", "detail": "team.yaml missing"})
        return False, checks, "D1"
    try:
        team_def = yaml.safe_load(ty_path.read_text(encoding="utf-8-sig"))
        errs = [e.message for e in Draft202012Validator(team_schema).iter_errors(team_def)]
    except Exception as exc:
        errs = [str(exc)]
        team_def = None
    if errs or not isinstance(team_def, dict):
        checks.append({"id": "D1", "result": "fail", "detail": "; ".join(errs)})
        return False, checks, "D1"
    checks.append({"id": "D1", "result": "pass", "detail": "team.yaml valid"})

    # D2
    wm_path = troot / "workflow.md"
    if not wm_path.is_file():
        checks.append({"id": "D2", "result": "fail", "detail": "workflow.md missing"})
        return False, checks, "D2"
    missing_anc = _check_anchors(wm_path.read_text(encoding="utf-8-sig"), _required_anchors(team_def))
    if missing_anc:
        checks.append({"id": "D2", "result": "fail", "detail": f"missing anchors: {missing_anc}"})
        return False, checks, "D2"
    checks.append({"id": "D2", "result": "pass", "detail": "anchors complete"})

    # D3 (README.md excluded per Map 78 #100/#83/#84二轮勘误)
    try:
        wf, smap, compiled_sha = _compile_team_def(team_def)
    except ValueError as exc:
        checks.append({"id": "D3", "result": "fail", "detail": str(exc)})
        return False, checks, "D3"
    expected_peers = sorted({r["agent"] for r in team_def["roles"]})
    if (troot / "workflow.json").read_bytes() != _json_bytes(wf) or (troot / "stage-map.json").read_bytes() != _json_bytes(smap):
        checks.append({"id": "D3", "result": "fail", "detail": "workflow.json or stage-map.json byte mismatch"})
        return False, checks, "D3"
    checks.append({"id": "D3", "result": "pass", "detail": "deterministic compile matches (README excluded)"})

    # D4
    pl = json.loads((troot / "peer-lock.json").read_text(encoding="utf-8"))
    ag_dir = troot / "agents"
    actual_ag = sorted(p.name for p in ag_dir.iterdir() if p.is_dir()) if ag_dir.is_dir() else []
    if pl != {"schema": "ai-peer-lock/v2", "peers": expected_peers} or actual_ag != expected_peers:
        checks.append({"id": "D4", "result": "fail", "detail": f"peer-lock/agents mismatch expected={expected_peers} actual={actual_ag}"})
        return False, checks, "D4"
    for aid in expected_peers:
        ar = ag_dir / aid
        if not (ar / "manifest.json").is_file() or not (ar / "workflow" / "manifest.json").is_file():
            checks.append({"id": "D4", "result": "fail", "detail": f"embedded agent incomplete: {aid}"})
            return False, checks, "D4"
        if check_existing_subseals:
            ok_a, a_errs = seal_mod.verify_seal(ar)
            if not ok_a:
                checks.append({"id": "D4", "result": "fail", "detail": f"embedded agent unsealed {aid}: {a_errs[:2]}"})
                return False, checks, "D4"
    checks.append({"id": "D4", "result": "pass", "detail": f"{len(expected_peers)} embedded member packages intact"})

    # D5 (slim SOURCE.json: schema, derivedFrom, compiledSha256)
    src_doc = json.loads((troot / "SOURCE.json").read_text(encoding="utf-8"))
    serrs = [e.message for e in Draft202012Validator(src_schema).iter_errors(src_doc)]
    if serrs or src_doc.get("derivedFrom") != "team.yaml" or src_doc.get("compiledSha256") != compiled_sha:
        checks.append({"id": "D5", "result": "fail", "detail": f"SOURCE.json mismatch: {serrs}"})
        return False, checks, "D5"
    checks.append({"id": "D5", "result": "pass", "detail": "slim SOURCE.json self-proof valid"})

    # D6
    mf = json.loads((troot / "manifest.json").read_text(encoding="utf-8"))
    for k in ("entry", "stageMap", "peerLock", "inputSchema", "outputSchema"):
        if not mf.get(k) or not (troot / mf[k]).is_file():
            checks.append({"id": "D6", "result": "fail", "detail": f"manifest.{k} missing"})
            return False, checks, "D6"
    ok_s, s_errs = seal_mod.verify_seal(troot)
    if not ok_s:
        checks.append({"id": "D6", "result": "fail", "detail": "; ".join(s_errs[:3])})
        return False, checks, "D6"
    checks.append({"id": "D6", "result": "pass", "detail": "declarations reachable & full SHA256SUMS valid"})

    # D7
    for sname in _schema_names_for_team(wf):
        dst = troot / "schemas" / sname
        tpl = schema_dir / sname
        if not dst.is_file() or (tpl.is_file() and dst.read_bytes() != tpl.read_bytes()):
            checks.append({"id": "D7", "result": "fail", "detail": f"schema mismatch: {sname}"})
            return False, checks, "D7"
    checks.append({"id": "D7", "result": "pass", "detail": "schemas match team-group templates"})
    return True, checks, None


def _build_team_manifest(team_def: dict) -> dict:
    wf_id = "team-" + team_def["id"]
    mf: dict[str, Any] = {
        "schema": "ai-workflow/v2.1",
        "id": wf_id,
        "displayName": team_def.get("displayName") or wf_id,
        "mode": "pipeline",
        "entry": "workflow.json",
        "stageMap": "stage-map.json",
        "peerLock": "peer-lock.json",
        "inputSchema": "schemas/input.schema.json",
        "outputSchema": "schemas/closure.schema.json",
        "permissions": {"network": "deny", "process": "allowlisted-only", "filesystem": "project-scoped"},
        "dependencies": {"workflows": {}, "skills": {}, "packs": {}},
        "integrity": {"sha256Manifest": "SHA256SUMS"},
    }
    if team_def.get("version"):
        mf["version"] = str(team_def["version"])
    return mf


def _copy_agent_from(src_dir: Path, agent_id: str, dst_dir: Path, checks: list[dict]) -> list[str]:
    """Adapt an external agent dir into dst_dir keeping original bytes untouched."""
    errs = []
    dst_dir.mkdir(parents=True, exist_ok=True)
    raw = tp_mod.read_dir_bytes(src_dir)
    # Detect collision on manifest.json
    c = tp_mod.classify_manifest_collision(src_dir / "manifest.json", "ai-agent/v2")
    if c == "conflict":
        return [f"agents/{agent_id}/manifest.json"]
    for rel, data in sorted(raw.items()):
        tp_mod.write_bytes_atomic(dst_dir / rel, data)
    # Add minimal wrapper if absent
    if c == "absent":
        prompt_rel = "prompt.md"
        if not (src_dir / "prompt.md").is_file():
            mds = sorted(p.name for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() in {".md", ".txt", ".toml"})
            if not mds:
                return [f"agents/{agent_id}: no prompt file found"]
            prompt_rel = mds[0]
        sk_dirs = sorted(p.name for p in (src_dir / "skills").iterdir() if p.is_dir()) if (src_dir / "skills").is_dir() else []
        for rel, data in _minimal_agent_wrapper(agent_id, prompt_rel, sk_dirs).items():
            if not (dst_dir / rel).exists():
                tp_mod.write_bytes_atomic(dst_dir / rel, data)
    # Ensure skills/<sid>/ has manifest.json (ai-skill/v1)
    if (dst_dir / "skills").is_dir():
        for sd in sorted(p for p in (dst_dir / "skills").iterdir() if p.is_dir()):
            if not (sd / "manifest.json").is_file() and (sd / "SKILL.md").is_file():
                smf = {"schema": "ai-skill/v1", "id": sd.name, "entry": "SKILL.md"}
                tp_mod.write_bytes_atomic(sd / "manifest.json", _json_bytes(smf))
    return errs


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Update/ingest/promote/delete a self-contained team.")
    grp = parser.add_mutually_exclusive_group(required=True)
    grp.add_argument("--team")
    grp.add_argument("--delete-team")
    grp.add_argument("--promote-team")
    parser.add_argument("--from", dest="src_from", default=None)
    parser.add_argument("--agent-from", action="append", default=[])
    parser.add_argument("--temporary", action="store_true")
    parser.add_argument("--source-id", default=None)
    parser.add_argument("--expires-at", default=None)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--confirm-destructive", action="store_true")
    parser.add_argument("--end", action="append", default=None)
    args = parser.parse_args(argv)

    tool_root = None
    tg_dir = None
    treg_path = None
    mode = "dry-run" if args.dry_run else "apply"

    def fail_out(status: str, op: str, tid: str, root_rel: str, code: str, detail: str, exit_code: int, **kw: Any) -> int:
        doc = sum_mod.build_summary(
            schema="ai-team-update-summary/v1",
            id_field="teamId",
            item_id=tid,
            root=root_rel,
            mode=mode,
            status=status,
            ok=False,
            operation=op,
            checks=kw.get("checks"),
            destructive=kw.get("destructive"),
            error=sum_mod.make_error(
                code,
                detail,
                check=kw.get("check"),
                obj=kw.get("obj"),
                missing=kw.get("missing"),
                conflicts=kw.get("conflicts"),
                run_ids=kw.get("run_ids"),
            ),
        )
        print(sum_mod.emit_json(doc))
        return exit_code

    short_id = args.team or args.delete_team or args.promote_team
    if not SHORT_ID_RE.fullmatch(short_id) or short_id.startswith("team-"):
        return fail_out("failed", "invalid", str(short_id), "", "INVALID_REQUEST", f"Team id must be short id without 'team-' prefix: {short_id}", 2)
    team_id = "team-" + short_id

    # Validate CLI flag combinations (exit 2)
    if args.temporary:
        if not args.team or not args.source_id or not (1 <= len(args.source_id) <= 128) or args.agent_from:
            return fail_out("failed", "invalid", team_id, "", "INVALID_REQUEST", "--temporary requires --team and --source-id (1..128) and forbids --agent-from", 2)
    if args.source_id and not args.temporary:
        return fail_out("failed", "invalid", team_id, "", "INVALID_REQUEST", "--source-id requires --temporary", 2)
    if args.expires_at:
        if not args.temporary or not UTC_ISO_RE.fullmatch(args.expires_at):
            return fail_out("failed", "invalid", team_id, "", "INVALID_REQUEST", "--expires-at requires --temporary and UTC ISO-8601 (YYYY-MM-DDTHH:MM:SSZ)", 2)
        try:
            datetime.fromisoformat(args.expires_at.replace("Z", "+00:00"))
        except ValueError:
            return fail_out("failed", "invalid", team_id, "", "INVALID_REQUEST", f"Invalid --expires-at: {args.expires_at}", 2)
    if args.agent_from and (not args.team or args.src_from):
        return fail_out("failed", "invalid", team_id, "", "INVALID_REQUEST", "--agent-from requires --team without --from", 2)

    try:
        repo_root = _repo_root()
    except RootResolveError as exc:
        return fail_out("failed", "root", team_id, "", exc.code, str(exc), 2)
    tool_root = repo_root / "tool"
    tg_dir = tool_root / "team-group"
    treg_path = tg_dir / "registry.json"

    # Acquire repo mutex
    try:
        lock_ctx = mutex_mod.UpdateMutex(repo_root).acquire()
    except mutex_mod.MutexError as exc:
        return fail_out("refused", "mutex", team_id, "", exc.code, exc.message, 1)

    try:
        treg = reg_mod.read_json(treg_path) if treg_path.is_file() else {"schema": "ai-team-registry/v1", "version": 1, "teams": []}
        _, existing = reg_mod.find_entry(treg.get("teams") or [], team_id)
        if existing is not None:
            try:
                rel_root = seal_mod.validate_rel_posix(existing["path"])
                troot = seal_mod.assert_unlinked_under(tool_root, rel_root)
            except seal_mod.SealError as exc:
                return fail_out("failed", "registry", team_id, "", "REGISTRY_INCONSISTENT", exc.message, 1)
        else:
            rel_root = team_id
            troot = tool_root / rel_root
        root_rel_disp = "tool/" + rel_root
        checks: list[dict] = [{"id": "mutex", "result": "pass", "detail": "acquired"}]

        # ---- PROMOTE ----
        if args.promote_team:
            if existing is None or existing.get("state") != "temporary":
                return fail_out("refused", "promote", team_id, root_rel_disp, "REGISTRY_INCONSISTENT", "promote requires an existing temporary team entry", 1, checks=checks)
            checks.append({"id": "inflight", "result": "skip", "detail": "promote does not modify root bytes"})
            new_row = {"id": team_id, "path": existing["path"], "sha256": existing["sha256"], "state": "active", "enabled": True}
            if not args.dry_run:
                treg["teams"], _ = reg_mod.upsert_entry(treg["teams"], new_row)
                reg_mod.write_json_atomic(treg_path, treg)
            fp = seal_mod.read_fingerprint(troot)
            doc = sum_mod.build_summary(
                schema="ai-team-update-summary/v1", id_field="teamId", item_id=team_id, root=root_rel_disp,
                mode=mode, status="planned" if args.dry_run else "updated", ok=True, operation="promote",
                fp_before=fp, fp_after=fp, checks=checks,
                registry={"id": team_id, "path": existing["path"], "sha256": {"before": existing["sha256"], "after": existing["sha256"]}, "state": {"before": "temporary", "after": "active"}, "enabled": {"before": True, "after": True}},
                suggested_commit=f"{team_id}@{(fp or '')[:12]}: promote temporary -> active",
            )
            print(sum_mod.emit_json(doc))
            return 0

        # ---- DELETE / REVOKE ----
        if args.delete_team:
            if existing is None:
                return fail_out("refused", "delete", team_id, root_rel_disp, "REGISTRY_INCONSISTENT", "cannot delete unregistered team", 1, checks=checks)
            dest = [{"action": "delete-team", "object": root_rel_disp, "detail": f"removes registry row (state={existing.get('state')}) and entire directory tree incl. any third-party originals"}]
            if not args.dry_run and not args.confirm_destructive:
                return fail_out("refused", "delete", team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "apply delete requires --confirm-destructive", 1, checks=checks, destructive=dest)
            try:
                checks.append(inflight_mod.check_inflight(repo_root, "workflow", team_id, platforms=args.end, force=args.force))
            except inflight_mod.InFlightError as exc:
                return fail_out("refused", "delete", team_id, root_rel_disp, exc.code, exc.message, 1, checks=checks, destructive=dest, run_ids=exc.run_ids)
            fp_before = seal_mod.read_fingerprint(troot)
            changed = []
            if not args.dry_run:
                if troot.exists():
                    for p in sorted(troot.rglob("*"), key=lambda x: x.relative_to(troot).as_posix()):
                        if p.is_file():
                            changed.append({"action": "remove", "path": p.relative_to(troot).as_posix(), "sha256": seal_mod.sha256_file(p)})
                    shutil.rmtree(str(troot))
                treg["teams"], _ = reg_mod.remove_entry(treg["teams"], team_id)
                reg_mod.write_json_atomic(treg_path, treg)
            doc = sum_mod.build_summary(
                schema="ai-team-update-summary/v1", id_field="teamId", item_id=team_id, root=root_rel_disp,
                mode=mode, status="planned" if args.dry_run else "updated", ok=True, operation="delete",
                fp_before=fp_before, fp_after=None, changed_files=changed, checks=checks, destructive=dest,
                registry={"id": team_id, "path": existing["path"], "sha256": {"before": existing["sha256"], "after": None}, "state": {"before": existing.get("state"), "after": None}},
                suggested_commit=f"{team_id}@{(fp_before or '')[:12]}: delete team",
            )
            print(sum_mod.emit_json(doc))
            return 0

        # ---- TEAM: ingest / ingest-in-place / update / recompile ----
        if args.agent_from and existing is None:
            return fail_out("failed", "invalid", team_id, root_rel_disp, "INVALID_REQUEST", "--agent-from requires an existing registered team", 2, checks=checks)
        if args.temporary and existing is not None and not args.confirm_destructive:
            return fail_out("refused", "ingest", team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", f"temporary name collision with existing {existing.get('state')} entry: {team_id}", 1, checks=checks, destructive=[{"action": "overwrite-team-entry", "object": team_id, "detail": f"overwrite existing state={existing.get('state')} with state=temporary"}])

        # Source path validation (bidirectional overlap -> exit 2)
        src_dir: Optional[Path] = None
        if args.src_from:
            src_dir = Path(args.src_from)
            if not src_dir.is_dir():
                return fail_out("failed", "update" if existing else "ingest", team_id, root_rel_disp, "SOURCE_MISSING", f"--from directory missing: {args.src_from}", 1, checks=checks)
            try:
                tp_mod.check_no_overlap(src_dir, troot, "--from")
            except tp_mod.UsageOverlapError as exc:
                return fail_out("failed", "invalid", team_id, root_rel_disp, "INVALID_REQUEST", str(exc), 2, checks=checks)

        agent_from_pairs: list[tuple[str, Path]] = []
        for spec in args.agent_from:
            if "=" not in spec:
                return fail_out("failed", "invalid", team_id, root_rel_disp, "INVALID_REQUEST", f"Invalid --agent-from format (expected id=dir): {spec}", 2, checks=checks)
            aid, adir_s = spec.split("=", 1)
            adir = Path(adir_s)
            if not AGENT_RE.fullmatch(aid) or not adir.is_dir():
                return fail_out("failed", "invalid", team_id, root_rel_disp, "INVALID_REQUEST", f"Invalid --agent-from id or missing dir: {spec}", 2, checks=checks)
            try:
                tp_mod.check_no_overlap(adir, troot, f"--agent-from({aid})")
            except tp_mod.UsageOverlapError as exc:
                return fail_out("failed", "invalid", team_id, root_rel_disp, "INVALID_REQUEST", str(exc), 2, checks=checks)
            agent_from_pairs.append((aid, adir))

        # Determine operation
        if existing is None:
            if src_dir is not None:
                op = "ingest"
                eff_src = src_dir
            else:
                op = "ingest-in-place"
                if not troot.is_dir():
                    return fail_out("failed", op, team_id, root_rel_disp, "SOURCE_MISSING", f"Target root does not exist and no --from given: {root_rel_disp}", 1, checks=checks)
                eff_src = troot
            checks.append(inflight_mod.skip_for_new_ingest())
        else:
            op = "update" if src_dir is not None else "recompile"
            eff_src = src_dir if src_dir is not None else troot
            try:
                checks.append(inflight_mod.check_inflight(repo_root, "workflow", team_id, platforms=args.end, force=args.force))
            except inflight_mod.InFlightError as exc:
                return fail_out("refused", op, team_id, root_rel_disp, exc.code, exc.message, 1, checks=checks, run_ids=exc.run_ids)

        # Conflict checks & layout recognition on eff_src
        conflicts: list[str] = []
        layout_label = "team-yaml"
        layout_warnings: list[str] = []
        team_schema = json.loads((tg_dir / "schemas" / "team.schema.json").read_text(encoding="utf-8"))

        ty_path_src = eff_src / "team.yaml"
        if not ty_path_src.exists():
            ty_col = "absent"
        elif not ty_path_src.is_file() or ty_path_src.is_symlink():
            ty_col = "conflict"
        else:
            try:
                _ty_obj = yaml.safe_load(ty_path_src.read_text(encoding="utf-8-sig"))
                ty_col = "compatible" if isinstance(_ty_obj, dict) and _ty_obj.get("schema") == "ai-team/v1" else "conflict"
            except (OSError, ValueError, yaml.YAMLError):
                ty_col = "conflict"
        mf_col = tp_mod.classify_manifest_collision(eff_src / "manifest.json", "ai-workflow/v2.1")
        if ty_col == "conflict":
            conflicts.append("team.yaml")
        if mf_col == "conflict":
            conflicts.append("manifest.json")
        if conflicts and not args.confirm_destructive:
            return fail_out("refused", op, team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", f"Incompatible file conflict(s): {conflicts}", 1, checks=checks, conflicts=conflicts)

        generated_team_yaml = False
        team_def: Optional[dict] = None
        role_specs: list[dict[str, Any]] = []
        if ty_col == "compatible":
            try:
                team_def = yaml.safe_load((eff_src / "team.yaml").read_text(encoding="utf-8-sig"))
                if not isinstance(team_def, dict) or team_def.get("schema") != "ai-team/v1":
                    conflicts.append("team.yaml")
                else:
                    verrs = [e.message for e in Draft202012Validator(team_schema).iter_errors(team_def)]
                    if verrs:
                        return fail_out("failed", op, team_id, root_rel_disp, "D1", "; ".join(verrs), 1, checks=checks, check="D1")
                    if team_def.get("id") != short_id:
                        return fail_out("failed", op, team_id, root_rel_disp, "D1", f"team.yaml id '{team_def.get('id')}' != --team '{short_id}'", 1, checks=checks, check="D1")
            except Exception as exc:
                return fail_out("failed", op, team_id, root_rel_disp, "D1", str(exc), 1, checks=checks, check="D1")
        elif (eff_src / "team.yaml").is_file() and ty_col != "conflict":
            return fail_out("failed", op, team_id, root_rel_disp, "D1", "Invalid team.yaml", 1, checks=checks, check="D1")
        else:
            if op == "recompile":
                return fail_out("failed", op, team_id, root_rel_disp, "SOURCE_MISSING", "team.yaml missing for recompile", 1, checks=checks)
            if mf_col == "compatible" and (eff_src / "workflow.json").is_file():
                return fail_out("failed", op, team_id, root_rel_disp, "SOURCE_MISSING", "ai-workflow/v2.1 manifest without team.yaml cannot be auto-reversed; provide team.yaml + workflow.md", 1, checks=checks)
            layout_label, role_specs, r_errs, layout_warnings = _detect_third_party_roles(eff_src)
            if r_errs or not role_specs:
                return fail_out("failed", op, team_id, root_rel_disp, "SOURCE_MISSING", "; ".join(r_errs or ["no roles"]), 1, checks=checks)
            team_def, b_errs = _build_minimal_team_yaml(short_id, [r["id"] for r in role_specs])
            if b_errs or team_def is None:
                return fail_out("failed", op, team_id, root_rel_disp, "D1", "; ".join(b_errs), 1, checks=checks, check="D1")
            generated_team_yaml = True

        checks.append({"id": "layout", "result": "pass", "detail": f"layout={layout_label}" + ("; " + "; ".join(layout_warnings) if layout_warnings else "")})

        # Compute compiled artifacts in memory
        try:
            wf, smap, compiled_sha = _compile_team_def(team_def)
        except ValueError as exc:
            return fail_out("failed", op, team_id, root_rel_disp, "D1", str(exc), 1, checks=checks, check="D1")
        expected_peers = sorted({r["agent"] for r in team_def["roles"]})
        needed_anchors = _required_anchors(team_def)
        src_wmd = eff_src / "workflow.md"
        if src_wmd.is_file():
            missing_anc = _check_anchors(src_wmd.read_text(encoding="utf-8-sig"), needed_anchors)
            if missing_anc and not args.confirm_destructive:
                return fail_out("refused", op, team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", f"Existing workflow.md missing anchors: {missing_anc}", 1, checks=checks, conflicts=["workflow.md"])
            wmd_bytes = src_wmd.read_bytes() if not missing_anc else _minimal_workflow_md(needed_anchors)
        else:
            wmd_bytes = _minimal_workflow_md(needed_anchors)

        # Compute destructive diff before writing anything
        old_bytes = tp_mod.read_dir_bytes(troot) if troot.is_dir() else {}
        old_team = None
        if (troot / "team.yaml").is_file():
            try:
                old_team = yaml.safe_load((troot / "team.yaml").read_text(encoding="utf-8-sig"))
            except Exception:
                old_team = None
        new_src_bytes = tp_mod.read_dir_bytes(eff_src) if op in ("ingest", "ingest-in-place", "update") else dict(old_bytes)
        # Apply --agent-from planned overlay onto new_src_bytes for diffing
        for aid, adir in agent_from_pairs:
            raw_a = tp_mod.read_dir_bytes(adir)
            for rel, data in raw_a.items():
                new_src_bytes[f"agents/{aid}/{rel}"] = data

        # For temporary overwrite, preserve extra third-party originals (Map 78 #102二轮勘误 §4)
        dest_list: list[dict] = []
        if existing is not None and op == "update":
            dest_list = _compute_destructive_diff(old_team, team_def, old_bytes, new_src_bytes, (troot / "README.md").is_file(), False)
            if args.temporary:
                dest_list.insert(0, {"action": "overwrite-team-entry", "object": team_id, "detail": f"overwrite state={existing.get('state')} with state=temporary"})
        elif existing is not None and op == "recompile" and agent_from_pairs:
            # Check symmetric destructive diff for --agent-from overwriting existing embedded source bytes
            for aid, adir in agent_from_pairs:
                prefix = f"agents/{aid}/"
                old_sub = {k[len(prefix):]: v for k, v in old_bytes.items() if k.startswith(prefix)}
                new_sub = tp_mod.read_dir_bytes(adir)
                for rel, old_data in sorted(old_sub.items()):
                    if rel.endswith("/SHA256SUMS"):
                        continue
                    if rel not in new_sub:
                        dest_list.append({"action": "delete-source", "object": prefix + rel, "detail": "existing embedded agent source file removed"})
                    elif new_sub[rel] != old_data:
                        dest_list.append({"action": "overwrite-source", "object": prefix + rel, "detail": "existing embedded agent source file modified"})

        if not args.dry_run and dest_list and not args.confirm_destructive:
            return fail_out("refused", op, team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", "destructive changes require --confirm-destructive", 1, checks=checks, destructive=dest_list)

        # In recompile mode, check for direct edits inside agents/<id>/ (Map 78 #83二轮勘误 §3)
        if op == "recompile" and not agent_from_pairs:
            for aid in expected_peers:
                ar = troot / "agents" / aid
                if not ar.is_dir():
                    return fail_out("failed", op, team_id, root_rel_disp, "D4", f"embedded member missing: {aid}", 1, checks=checks, check="D4")
                ok_a, _ = seal_mod.verify_seal(ar)
                if not ok_a:
                    checks.append({"id": "source-edited", "result": "pass", "detail": f"direct edits detected in agents/{aid}; will re-seal bottom-up"})

        if args.dry_run:
            fp_b = seal_mod.read_fingerprint(troot) if troot.is_dir() else None
            doc = sum_mod.build_summary(
                schema="ai-team-update-summary/v1", id_field="teamId", item_id=team_id, root=root_rel_disp,
                mode="dry-run", status="planned", ok=True, operation=op,
                fp_before=fp_b, fp_after=None, checks=checks, destructive=dest_list,
                registry={"id": team_id, "path": rel_root, "sha256": {"before": existing["sha256"] if existing else None, "after": None}},
            )
            print(sum_mod.emit_json(doc))
            return 0

        # ---- APPLY ----
        fp_before = seal_mod.read_fingerprint(troot) if troot.is_dir() else None
        before_snapshot = tp_mod.dir_digest_map(troot) if troot.is_dir() else {}
        src_digest_before = tp_mod.dir_digest_map(src_dir) if src_dir is not None else None

        troot.mkdir(parents=True, exist_ok=True)
        changed_files: list[dict] = []

        # Copy source files if external --from (read-only guarantee on src_dir)
        if src_dir is not None:
            for rel, data in sorted(tp_mod.read_dir_bytes(src_dir).items()):
                if rel in MANAGED_FILES or rel.startswith("schemas/"):
                    continue
                if rel == "README.md" and (troot / "README.md").is_file() and not args.confirm_destructive:
                    continue
                if rel == "workflow.md" and src_wmd.is_file() and missing_anc and args.confirm_destructive:
                    continue
                dst = troot / rel
                if not dst.is_file() or dst.read_bytes() != data:
                    tp_mod.write_bytes_atomic(dst, data)
                    changed_files.append({"action": "write", "path": rel, "sha256": seal_mod.sha256_bytes(data)})

        # Adapt third-party roles into agents/<id>/ when minimal shell generated
        for rs in role_specs:
            rid = rs["id"]
            dst_ag = troot / "agents" / rid
            if rs["mode"] == "file":
                fp_role: Path = rs["path"]
                dst_ag.mkdir(parents=True, exist_ok=True)
                target_role_file = dst_ag / fp_role.name
                role_bytes = fp_role.read_bytes()
                if not target_role_file.is_file() or target_role_file.read_bytes() != role_bytes:
                    tp_mod.write_bytes_atomic(target_role_file, role_bytes)
                    changed_files.append({"action": "write", "path": f"agents/{rid}/{fp_role.name}", "sha256": seal_mod.sha256_bytes(role_bytes)})
                # Look for adjacent skills/ dir next to role file
                sk_list: list[str] = []
                for rel, data in _minimal_agent_wrapper(rid, fp_role.name, sk_list).items():
                    if not (dst_ag / rel).exists():
                        tp_mod.write_bytes_atomic(dst_ag / rel, data)
                        changed_files.append({"action": "write", "path": f"agents/{rid}/{rel}", "sha256": seal_mod.sha256_bytes(data)})
            elif rs["mode"] == "dir":
                cerrs = _copy_agent_from(rs["path"], rid, dst_ag, checks)
                if cerrs:
                    return fail_out("refused", op, team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", f"embedded role conflict: {cerrs}", 1, checks=checks, conflicts=cerrs)

        # Apply --agent-from overlays
        for aid, adir in agent_from_pairs:
            cerrs = _copy_agent_from(adir, aid, troot / "agents" / aid, checks)
            if cerrs:
                return fail_out("refused", op, team_id, root_rel_disp, "DESTRUCTIVE_UNCONFIRMED", f"--agent-from conflict: {cerrs}", 1, checks=checks, conflicts=cerrs)

        # Write team.yaml / workflow.md only when generated or missing (never overwrite existing in recompile)
        if generated_team_yaml or (op in ("ingest", "update") and not (troot / "team.yaml").is_file()):
            ty_bytes = yaml.safe_dump(team_def, sort_keys=False, allow_unicode=True).encode("utf-8")
            tp_mod.write_bytes_atomic(troot / "team.yaml", ty_bytes)
            changed_files.append({"action": "write", "path": "team.yaml", "sha256": seal_mod.sha256_bytes(ty_bytes)})
        if not (troot / "workflow.md").is_file() or (src_wmd.is_file() and missing_anc and args.confirm_destructive):
            tp_mod.write_bytes_atomic(troot / "workflow.md", wmd_bytes)
            changed_files.append({"action": "write", "path": "workflow.md", "sha256": seal_mod.sha256_bytes(wmd_bytes)})

        # Write managed generated artifacts (README.md is NOT generated or touched!)
        managed_writes = {
            "workflow.json": _json_bytes(wf),
            "stage-map.json": _json_bytes(smap),
            "peer-lock.json": _json_bytes({"schema": "ai-peer-lock/v2", "peers": expected_peers}),
            "manifest.json": _json_bytes(_build_team_manifest(team_def)),
            "SOURCE.json": _json_bytes({"schema": "ai-workflow-source/v2", "derivedFrom": "team.yaml", "compiledSha256": compiled_sha}),
        }
        for sname in _schema_names_for_team(wf):
            tpl = tg_dir / "schemas" / sname
            if tpl.is_file():
                managed_writes[f"schemas/{sname}"] = tpl.read_bytes()
        for rel, data in sorted(managed_writes.items()):
            dst = troot / rel
            if not dst.is_file() or dst.read_bytes() != data:
                tp_mod.write_bytes_atomic(dst, data)
                changed_files.append({"action": "write", "path": rel, "sha256": seal_mod.sha256_bytes(data)})

        # Clean stale managed schemas/*
        if (troot / "schemas").is_dir():
            wanted_schemas = {k for k in managed_writes if k.startswith("schemas/")}
            for sf in sorted((troot / "schemas").glob("*.json")):
                rel = "schemas/" + sf.name
                if rel not in wanted_schemas:
                    changed_files.append({"action": "remove", "path": rel, "sha256": seal_mod.sha256_file(sf)})
                    sf.unlink()

        # Bottom-up reseal: subroots first, root SHA256SUMS last as single commit point
        fp_after, seal_changes = seal_mod.seal_tree_bottom_up(troot, _collect_subroots(troot))
        changed_files.extend(seal_changes)

        # Post-write D1-D7 self-check
        ok_post, post_checks, bad_d = _validate_team_root_d1_d7(troot, tg_dir, check_existing_subseals=True)
        checks.extend(post_checks)
        if not ok_post:
            return fail_out("failed", op, team_id, root_rel_disp, "POSTCHECK_FAILED", f"Post-check failed at {bad_d}", 1, checks=checks, check=bad_d)

        # Verify --from source remained strictly read-only
        if src_dir is not None and src_digest_before is not None:
            if tp_mod.dir_digest_map(src_dir) != src_digest_before:
                return fail_out("failed", op, team_id, root_rel_disp, "POSTCHECK_FAILED", "--from source bytes changed unexpectedly", 1, checks=checks)
            checks.append({"id": "source-readonly", "result": "pass", "detail": "--from untouched"})

        # Refresh ONLY target row in tool/team-group/registry.json (never team-group/SHA256SUMS!)
        sha12_after = seal_mod.audit_sha12(fp_after)
        if existing is not None and not args.temporary:
            new_row = dict(existing)
            new_row["sha256"] = sha12_after
        elif args.temporary:
            new_row = {"id": team_id, "path": rel_root, "sha256": sha12_after, "state": "temporary", "enabled": True, "sourceId": args.source_id}
            if args.expires_at:
                new_row["expiresAt"] = args.expires_at
        else:
            new_row = {"id": team_id, "path": rel_root, "sha256": sha12_after, "state": "active", "enabled": True}

        reg_changed = existing != new_row
        if reg_changed:
            treg["teams"], _ = reg_mod.upsert_entry(treg.get("teams") or [], new_row)
            reg_mod.write_json_atomic(treg_path, treg)

        status = "updated" if (changed_files or reg_changed or tp_mod.dir_digest_map(troot) != before_snapshot) else "unchanged"
        doc = sum_mod.build_summary(
            schema="ai-team-update-summary/v1",
            id_field="teamId",
            item_id=team_id,
            root=root_rel_disp,
            mode="apply",
            status=status,
            ok=True,
            operation=op,
            fp_before=fp_before,
            fp_after=fp_after,
            changed_files=changed_files,
            registry={
                "id": team_id,
                "path": rel_root,
                "sha256": {"before": existing["sha256"] if existing else None, "after": sha12_after},
                "state": {"before": existing.get("state") if existing else None, "after": new_row["state"]},
                "enabled": {"before": existing.get("enabled") if existing else None, "after": new_row["enabled"]},
            },
            checks=checks,
            destructive=dest_list,
            suggested_commit=f"{team_id}@{sha12_after}: {op}",
        )
        print(sum_mod.emit_json(doc))
        return 0
    finally:
        lock_ctx.release()


if __name__ == "__main__":
    sys.exit(main())
