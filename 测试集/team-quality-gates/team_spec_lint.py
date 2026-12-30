#!/usr/bin/env python3
"""External read-only validator for team stage-skill declarations and 6-section skill cards."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    import yaml
except ImportError as exc:
    sys.stderr.write(f"MISSING_DEPENDENCY: PyYAML required ({exc})\n")
    sys.exit(2)

EXPECTED_H2 = [
    "## 1. 触发与边界",
    "## 2. 目标与输入",
    "## 3. 步骤与检查",
    "## 4. 交付物与验收",
    "## 5. 权限与升级",
    "## 6. 引用与脚本",
]
FRONTMATTER_KEYS = {"name", "description", "whenToUse", "notFor"}
STAGE_SKILLS_TOP_KEYS = {"schema", "team", "stages"}
STAGE_ENTRY_KEYS_V1 = {"requiredSkills", "optionalSkills"}
STAGE_ENTRY_REQUIRED_V2 = {"scenarios"}
STAGE_ENTRY_ALLOWED_V2 = {"defaultScenario", "scenarios"}
SCENARIO_ENTRY_KEYS_V2 = {"expectedRequired", "expectedAllowed"}
STAGE_SKILLS_SCHEMA_V1 = "ai-team-stage-skills/v1"
STAGE_SKILLS_SCHEMA_V2 = "ai-team-stage-skills/v2"
FENCE_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
H2_RE = re.compile(r"^##\s+\S")
REF_MARK_RE = re.compile(r"`references/([^`]+)`")
SCRIPT_MARK_RE = re.compile(r"`scripts/([^`]+)`")
EXIT_RE = re.compile(r"(退出码|\bexit\b[^\n]{0,20}\d)", re.IGNORECASE)
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_yaml(path: Path):
    return yaml.safe_load(path.read_text(encoding="utf-8-sig"))


def normalize_baseline(raw: dict) -> dict:
    norm = {}
    for k, v in raw.items():
        if not isinstance(k, str):
            continue
        key = k.replace("\\", "/")
        if isinstance(v, str):
            norm[key] = v.lower()
        elif isinstance(v, dict) and isinstance(v.get("sha256"), str):
            norm[key] = v["sha256"].lower()
    return norm


def strip_version(skill_ref: str) -> str:
    return skill_ref.split("@", 1)[0]


def _validate_stage_role_and_skills(team_root: Path, stages_def: dict, roles_def: list, stage_map_agents, stage_id: str, skill_ids: list, details: dict) -> str:
    worker = stages_def[stage_id].get("worker")
    role_matches = [r for r in roles_def if isinstance(r, dict) and r.get("name") == worker]
    if len(role_matches) != 1 or not isinstance(role_matches[0].get("agent"), str):
        details.setdefault("badRoleMapping", []).append(stage_id)
        return ""
    agent_id = role_matches[0]["agent"]
    if stage_map_agents is not None and stage_map_agents.get(worker) != agent_id:
        details.setdefault("stageMapMismatch", []).append(stage_id)
        return ""
    for sid in skill_ids:
        sk_dir = team_root / "agents" / agent_id / "skills" / sid
        if not (sk_dir.is_dir() and (sk_dir / "manifest.json").is_file() and (sk_dir / "SKILL.md").is_file() and (sk_dir / "SHA256SUMS").is_file()):
            details.setdefault("missingSkillFiles", []).append(f"{agent_id}/{sid}")
            return ""
    return agent_id


def validate_stage_skills(team_root: Path, team_yaml: dict, failures: list, warnings: list, checks: dict, details: dict) -> None:
    ss_path = team_root / "stage-skills.json"
    if not ss_path.is_file():
        # External script upgrade must NOT break teams that do not declare stage-skills.json.
        checks["stage_skills_present"] = False
        checks["stage_skills_skipped"] = True
        details["stageSkillsStatus"] = "skipped-absent"
        return
    checks["stage_skills_present"] = True
    try:
        ss = load_json(ss_path)
    except Exception as exc:
        checks["stage_skills_schema"] = False
        failures.append("STAGE_SKILLS_INVALID")
        details["stageSkillsError"] = str(exc)
        return

    schema_ver = ss.get("schema") if isinstance(ss, dict) else None
    details["stageSkillsSchema"] = schema_ver
    ok_schema = True
    if not isinstance(ss, dict) or set(ss.keys()) != STAGE_SKILLS_TOP_KEYS:
        ok_schema = False
    elif schema_ver not in (STAGE_SKILLS_SCHEMA_V1, STAGE_SKILLS_SCHEMA_V2):
        ok_schema = False
    elif not isinstance(team_yaml, dict) or ss.get("team") != team_yaml.get("id"):
        ok_schema = False
    elif not isinstance(ss.get("stages"), dict) or not ss["stages"]:
        ok_schema = False

    if not ok_schema:
        checks["stage_skills_schema"] = False
        failures.append("STAGE_SKILLS_INVALID")
        return

    stages_def = team_yaml.get("stages") or {}
    roles_def = team_yaml.get("roles") or []
    stage_map_agents = None
    smap_path = team_root / "stage-map.json"
    if smap_path.is_file():
        try:
            smap = load_json(smap_path)
            if isinstance(smap, dict) and isinstance(smap.get("agents"), dict):
                stage_map_agents = smap["agents"]
        except Exception:
            ok_schema = False

    for stage_id, entry in ss["stages"].items():
        if not isinstance(stage_id, str) or "@" in stage_id or stage_id.startswith("FANOUT_") or stage_id not in stages_def:
            ok_schema = False
            details.setdefault("badStages", []).append(stage_id)
            continue

        if schema_ver == STAGE_SKILLS_SCHEMA_V1:
            if not isinstance(entry, dict) or set(entry.keys()) != STAGE_ENTRY_KEYS_V1:
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue
            req = entry.get("requiredSkills")
            opt = entry.get("optionalSkills")
            if not isinstance(req, list) or not isinstance(opt, list):
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue
            if len(req) > 2 or len(opt) > 2 or (len(req) == 0 and len(opt) == 0):
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue
            all_items = req + opt
            if any((not isinstance(x, str) or not x.strip() or "@" in x) for x in all_items):
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue
            if len(set(req)) != len(req) or len(set(opt)) != len(opt) or (set(req) & set(opt)):
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue

            agent_id = _validate_stage_role_and_skills(team_root, stages_def, roles_def, stage_map_agents, stage_id, all_items, details)
            if not agent_id:
                ok_schema = False
                continue

            agent_wf_path = team_root / "agents" / agent_id / "workflow" / "workflow.yaml"
            if agent_wf_path.is_file():
                try:
                    awf = load_yaml(agent_wf_path)
                    std_skills = (((awf or {}).get("scenarios") or {}).get("standard") or {}).get("skills") or []
                    std_bare = {strip_version(s) for s in std_skills if isinstance(s, str)}
                    for sid in req:
                        if sid not in std_bare:
                            warnings.append(f"REQUIRED_NOT_IN_STANDARD_SCENARIO:{stage_id}:{sid}")
                except Exception:
                    pass
        else:
            # v2: per-(stage, scenario) expectedRequired / expectedAllowed (no v1 len<=2 cap)
            if not isinstance(entry, dict) or not (STAGE_ENTRY_REQUIRED_V2 <= set(entry.keys()) <= STAGE_ENTRY_ALLOWED_V2):
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue
            scenarios = entry.get("scenarios")
            if not isinstance(scenarios, dict) or not scenarios:
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue
            default_scn = entry.get("defaultScenario", "standard")
            if not isinstance(default_scn, str) or not default_scn.strip() or default_scn not in scenarios:
                ok_schema = False
                details.setdefault("badDefaultScenario", []).append(stage_id)
                continue

            all_stage_skills = []
            scn_ok = True
            for scn_name, scn_entry in scenarios.items():
                if not isinstance(scn_name, str) or not scn_name.strip():
                    scn_ok = False
                    break
                if not isinstance(scn_entry, dict) or set(scn_entry.keys()) != SCENARIO_ENTRY_KEYS_V2:
                    scn_ok = False
                    break
                req = scn_entry.get("expectedRequired")
                allow = scn_entry.get("expectedAllowed")
                if not isinstance(req, list) or not isinstance(allow, list):
                    scn_ok = False
                    break
                combo = req + allow
                if any((not isinstance(x, str) or not x.strip() or "@" in x) for x in combo):
                    scn_ok = False
                    break
                if len(set(req)) != len(req) or len(set(allow)) != len(allow) or (set(req) & set(allow)):
                    scn_ok = False
                    break
                all_stage_skills.extend(combo)
            if not scn_ok:
                ok_schema = False
                details.setdefault("badStages", []).append(stage_id)
                continue

            agent_id = _validate_stage_role_and_skills(team_root, stages_def, roles_def, stage_map_agents, stage_id, sorted(set(all_stage_skills)), details)
            if not agent_id:
                ok_schema = False
                continue

            agent_wf_path = team_root / "agents" / agent_id / "workflow" / "workflow.yaml"
            if agent_wf_path.is_file():
                try:
                    awf = load_yaml(agent_wf_path)
                    awf_scenarios = ((awf or {}).get("scenarios") or {})
                    for scn_name, scn_entry in scenarios.items():
                        if scn_name not in awf_scenarios:
                            ok_schema = False
                            details.setdefault("unknownScenarios", []).append(f"{stage_id}:{scn_name}")
                            continue
                        scn_bare = {strip_version(s) for s in (awf_scenarios[scn_name].get("skills") or []) if isinstance(s, str)}
                        for sid in scn_entry["expectedRequired"]:
                            if sid not in scn_bare:
                                warnings.append(f"REQUIRED_NOT_IN_SCENARIO:{stage_id}:{scn_name}:{sid}")
                except Exception:
                    pass

    checks["stage_skills_schema"] = ok_schema
    if not ok_schema:
        failures.append("STAGE_SKILLS_INVALID")


def parse_frontmatter(text: str):
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        return None, None, "MISSING_OPENING_DELIMITER"
    close_idx = None
    for i in range(1, len(lines)):
        if lines[i] == "---":
            close_idx = i
            break
    if close_idx is None:
        return None, None, "MISSING_CLOSING_DELIMITER"
    fm_raw = "\n".join(lines[1:close_idx])
    try:
        fm = yaml.safe_load(fm_raw)
    except Exception as exc:
        return None, None, f"YAML_ERROR:{exc}"
    if not isinstance(fm, dict):
        return None, None, "FRONTMATTER_NOT_DICT"
    body_lines = lines[close_idx + 1:]
    return fm, body_lines, None


def validate_frontmatter(fm: dict, skill_id: str) -> tuple:
    if set(fm.keys()) != FRONTMATTER_KEYS:
        return False, "FRONTMATTER_KEYS_MISMATCH"
    if fm.get("name") != skill_id:
        return False, "FRONTMATTER_NAME_MISMATCH"
    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip() or "\n" in desc or "\r" in desc:
        return False, "FRONTMATTER_DESCRIPTION_INVALID"
    for field in ("whenToUse", "notFor"):
        arr = fm.get(field)
        if not isinstance(arr, list) or not (1 <= len(arr) <= 5):
            return False, f"FRONTMATTER_{field.upper()}_INVALID"
        for item in arr:
            if not isinstance(item, str) or not item.strip() or "\n" in item or "\r" in item:
                return False, f"FRONTMATTER_{field.upper()}_ITEM_INVALID"
    return True, None


def extract_non_fenced_h2(body_lines: list) -> tuple:
    h2s = []
    sec6_idx = None
    in_fence = False
    fence_char = ""
    fence_len = 0
    for idx, line in enumerate(body_lines):
        m = FENCE_RE.match(line)
        if m:
            marker = m.group(1)
            if not in_fence:
                in_fence = True
                fence_char = marker[0]
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and line.strip() == marker:
                in_fence = False
                fence_char = ""
                fence_len = 0
            continue
        if in_fence:
            continue
        if H2_RE.match(line) and not line.startswith("###"):
            stripped = line.strip()
            h2s.append(stripped)
            if stripped == EXPECTED_H2[5]:
                sec6_idx = idx
    return h2s, sec6_idx


def validate_section6(sk_dir: Path, sec6_lines: list, failures: list, details: dict, skill_id: str) -> bool:
    sec6_text = "\n".join(sec6_lines)
    ok = True

    # references/
    ref_dir = sk_dir / "references"
    ref_marks = REF_MARK_RE.findall(sec6_text)
    if ref_dir.is_dir():
        children = sorted(ref_dir.iterdir())
        bad_children = [c.name for c in children if (not c.is_file()) or c.suffix.lower() != ".md" or c.is_symlink()]
        if bad_children:
            ok = False
            failures.append("REFERENCES_NOT_FLAT_MD")
            details.setdefault("badReferences", {})[skill_id] = bad_children
        actual_refs = [c.name for c in children if c.is_file() and c.suffix.lower() == ".md"]
        if actual_refs:
            if len(ref_marks) != len(set(ref_marks)) or set(ref_marks) != set(actual_refs):
                ok = False
                failures.append("REFERENCES_INDEX_MISMATCH")
                details.setdefault("referenceMismatch", {})[skill_id] = {"marks": ref_marks, "actual": actual_refs}
        else:
            if ref_marks or ("无" not in sec6_text):
                ok = False
                failures.append("REFERENCES_SECTION_EMPTY_INVALID")
    else:
        if ref_marks:
            ok = False
            failures.append("REFERENCES_INDEX_MISMATCH")
        elif "无" not in sec6_text:
            ok = False
            failures.append("REFERENCES_SECTION_EMPTY_INVALID")

    # scripts/
    sc_dir = sk_dir / "scripts"
    sc_marks = SCRIPT_MARK_RE.findall(sec6_text)
    actual_scripts = sorted(c.name for c in sc_dir.iterdir() if c.is_file()) if sc_dir.is_dir() else []
    if actual_scripts or sc_marks:
        if len(sc_marks) != len(set(sc_marks)) or set(sc_marks) != set(actual_scripts):
            ok = False
            failures.append("SCRIPTS_INDEX_MISMATCH")
            details.setdefault("scriptMismatch", {})[skill_id] = {"marks": sc_marks, "actual": actual_scripts}
        for line in sec6_lines:
            if "`scripts/" in line:
                has_cmd = ("python" in line.lower()) or (".py" in line.lower())
                has_exit = bool(EXIT_RE.search(line))
                has_out = "产物" in line
                if not (has_cmd and has_exit and has_out):
                    ok = False
                    failures.append("SCRIPTS_INDEX_INCOMPLETE")
                    details.setdefault("incompleteScriptLines", []).append(f"{skill_id}: {line.strip()}")
    else:
        if "无" not in sec6_text:
            ok = False
            failures.append("SCRIPTS_SECTION_EMPTY_INVALID")

    return ok


def check_baseline_entry(team_root: Path, file_path: Path, baseline: dict, mismatch_code: str, failures: list, details: dict) -> bool:
    rel = file_path.relative_to(team_root).as_posix()
    if rel not in baseline:
        failures.append("BASELINE_ENTRY_MISSING")
        details.setdefault("missingBaselineKeys", []).append(rel)
        return False
    expected = baseline[rel]
    if not HEX64_RE.match(expected) or sha256_file(file_path) != expected:
        failures.append(mismatch_code)
        details.setdefault("baselineMismatch", []).append(rel)
        return False
    return True


def validate_team_graph_consistency(team_root: Path, team_yaml: dict, team_graph_path: Path, failures: list, warnings: list, checks: dict, details: dict) -> None:
    """Optional --team-graph 3-way consistency check (#150 Q1/Q6): zero change when flag omitted."""
    try:
        graph = load_json(team_graph_path)
    except Exception as exc:
        checks["team_graph_consistent"] = False
        failures.append("STAGE_SKILLS_INVALID")
        details.setdefault("teamGraphErrors", []).append(f"GRAPH_UNREADABLE:{exc}")
        return
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        checks["team_graph_consistent"] = False
        failures.append("STAGE_SKILLS_INVALID")
        details.setdefault("teamGraphErrors", []).append("GRAPH_SHAPE_INVALID")
        return

    graph_errs = []
    nodes = graph["nodes"]
    managed_subgraphs = [n for n in nodes if isinstance(n, dict) and n.get("kind") == "subgraph"]
    any_sd = any("skillDelivery" in n for n in managed_subgraphs)
    ss_path = team_root / "stage-skills.json"
    if any_sd and not ss_path.is_file():
        graph_errs.append("STAGE_SKILLS_MISSING_FOR_GRAPH_DELIVERY")
        checks["team_graph_consistent"] = False
        failures.append("STAGE_SKILLS_INVALID")
        details.setdefault("teamGraphErrors", []).extend(graph_errs)
        return
    if not ss_path.is_file():
        checks["team_graph_consistent"] = True
        return
    ss = load_json(ss_path)
    ss_stages = ss.get("stages") or {}
    stages_def = (team_yaml or {}).get("stages") or {}
    roles_def = (team_yaml or {}).get("roles") or []

    for node in managed_subgraphs:
        nid = node.get("id")
        if nid not in ss_stages:
            continue
        sd = node.get("skillDelivery")
        if not isinstance(sd, dict):
            graph_errs.append(f"GRAPH_SKILL_DELIVERY_MISSING:{nid}")
            continue
        req = sd.get("required") or []
        opt = sd.get("optional") or []
        if set(req) & set(opt):
            graph_errs.append(f"SKILL_DELIVERY_OVERLAP:{nid}")
            continue
        scn_entry = (ss_stages[nid].get("scenarios") or {})
        target_scn = None
        tgt = node.get("target") or {}
        if isinstance(tgt, dict):
            scn_spec = tgt.get("scenario")
            if isinstance(scn_spec, dict) and isinstance(scn_spec.get("value"), str):
                target_scn = scn_spec["value"]
            elif isinstance(scn_spec, str):
                target_scn = scn_spec
        if not target_scn:
            target_scn = ss_stages[nid].get("defaultScenario", "standard")
        scn_obj = scn_entry.get(target_scn)
        if not isinstance(scn_obj, dict):
            graph_errs.append(f"SCENARIO_NOT_IN_STAGE_SKILLS:{nid}:{target_scn}")
            continue
        exp_req = scn_obj.get("expectedRequired") or []
        exp_opt = scn_obj.get("expectedAllowed") or []
        if set(req) != set(exp_req):
            graph_errs.append(f"SKILL_DELIVERY_REQUIRED_MISMATCH:{nid}")
        if set(opt) != set(exp_opt):
            graph_errs.append(f"SKILL_DELIVERY_OPTIONAL_MISMATCH:{nid}")
        core_skill = None
        if isinstance(tgt, dict) and isinstance(tgt.get("coreSkill"), str):
            core_skill = strip_version(tgt["coreSkill"])
        elif isinstance(node.get("coreSkill"), str):
            core_skill = strip_version(node["coreSkill"])
        if core_skill and core_skill not in set(req):
            graph_errs.append(f"CORE_SKILL_NOT_REQUIRED:{nid}:{core_skill}")

        worker = (stages_def.get(nid) or {}).get("worker")
        role_matches = [r for r in roles_def if isinstance(r, dict) and r.get("name") == worker]
        if len(role_matches) == 1 and isinstance(role_matches[0].get("agent"), str):
            agent_id = role_matches[0]["agent"]
            awf_path = team_root / "agents" / agent_id / "workflow" / "workflow.yaml"
            if awf_path.is_file():
                awf = load_yaml(awf_path)
                scn_skills = ((((awf or {}).get("scenarios") or {}).get(target_scn) or {}).get("skills")) or []
                wf_bare = {strip_version(s) for s in scn_skills if isinstance(s, str)}
                if (set(req) | set(opt)) != wf_bare:
                    graph_errs.append(f"SCENARIO_SKILLS_UNION_MISMATCH:{nid}:{target_scn}")
            for sid in sorted(set(req) | set(opt)):
                mf_p = team_root / "agents" / agent_id / "skills" / sid / "manifest.json"
                if mf_p.is_file():
                    try:
                        mf = load_json(mf_p)
                        if isinstance(mf, dict) and mf.get("disableModelInvocation") is True:
                            graph_errs.append(f"DMI_FORBIDDEN_IN_SKILL_DELIVERY:{nid}:{sid}")
                    except Exception:
                        pass

    for w in list(warnings):
        if w.startswith("REQUIRED_NOT_IN_SCENARIO:"):
            graph_errs.append(w)
    checks["team_graph_consistent"] = len(graph_errs) == 0
    if graph_errs:
        details.setdefault("teamGraphErrors", []).extend(graph_errs)
        failures.append("STAGE_SKILLS_INVALID")


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only validator for stage-skills.json and 6-section skill cards.")
    parser.add_argument("--team-root", required=True)
    parser.add_argument("--target-list", required=True, help="Path to JSON file containing list of skill ids.")
    parser.add_argument("--skip-stage-skills", action="store_true")
    parser.add_argument("--baseline-json", default=None)
    parser.add_argument("--team-graph", default=None)
    parser.add_argument("--report", default=None)
    args = parser.parse_args()

    team_root = Path(args.team_root)
    if not team_root.is_dir():
        sys.stderr.write(f"TEAM_ROOT_NOT_FOUND: {team_root}\n")
        return 2

    try:
        targets = load_json(Path(args.target_list))
        if not isinstance(targets, list) or not all(isinstance(x, str) and x for x in targets):
            raise ValueError("target-list must be a JSON array of non-empty strings")
    except Exception as exc:
        sys.stderr.write(f"INVALID_TARGET_LIST: {exc}\n")
        return 2

    baseline = None
    if args.baseline_json is not None:
        bp = Path(args.baseline_json)
        if not bp.is_file():
            sys.stderr.write(f"BASELINE_FILE_NOT_FOUND: {bp}\n")
            return 2
        try:
            raw_b = load_json(bp)
            if not isinstance(raw_b, dict):
                raise ValueError("baseline-json must be an object")
            baseline = normalize_baseline(raw_b)
        except Exception as exc:
            sys.stderr.write(f"INVALID_BASELINE_JSON: {exc}\n")
            return 2

    team_yaml = None
    if not args.skip_stage_skills:
        ty_path = team_root / "team.yaml"
        if not ty_path.is_file():
            sys.stderr.write(f"TEAM_YAML_NOT_FOUND: {ty_path}\n")
            return 2
        try:
            team_yaml = load_yaml(ty_path)
        except Exception as exc:
            sys.stderr.write(f"INVALID_TEAM_YAML: {exc}\n")
            return 2

    failures = []
    warnings = []
    checks = {}
    details = {"targets": {}, "hasClassC": False}

    if not args.skip_stage_skills:
        validate_stage_skills(team_root, team_yaml, failures, warnings, checks, details)
    if args.team_graph is not None:
        tg_path = Path(args.team_graph)
        if not tg_path.is_file():
            sys.stderr.write(f"TEAM_GRAPH_NOT_FOUND: {tg_path}\n")
            return 2
        validate_team_graph_consistency(team_root, team_yaml, tg_path, failures, warnings, checks, details)

    # First locate all targets and detect C-class presence
    located = []
    for skill_id in targets:
        matches = sorted(p for p in team_root.glob(f"agents/*/skills/{skill_id}") if p.is_dir())
        if len(matches) == 0:
            failures.append("TARGET_SKILL_NOT_FOUND")
            details["targets"][skill_id] = {"found": 0}
            checks[f"target:{skill_id}"] = False
            continue
        if len(matches) > 1:
            failures.append("TARGET_SKILL_AMBIGUOUS")
            details["targets"][skill_id] = {"found": len(matches)}
            checks[f"target:{skill_id}"] = False
            continue
        sk_dir = matches[0]
        is_c = (sk_dir / "SKILL-ROUTER.md").is_file()
        if is_c:
            details["hasClassC"] = True
        located.append((skill_id, sk_dir, is_c))

    if details["hasClassC"] and baseline is None:
        sys.stderr.write("BASELINE_REQUIRED_FOR_C: --baseline-json is required when checking C-class router cards\n")
        return 2

    for skill_id, sk_dir, is_c in located:
        card_ok = True
        card_path = sk_dir / ("SKILL-ROUTER.md" if is_c else "SKILL.md")
        info = {"class": "C" if is_c else "A", "card": card_path.relative_to(team_root).as_posix()}

        if not card_path.is_file():
            failures.append("TARGET_CARD_MISSING")
            checks[f"target:{skill_id}"] = False
            details["targets"][skill_id] = info
            continue

        if baseline is not None:
            if is_c:
                orig_sk = sk_dir / "SKILL.md"
                if orig_sk.is_file():
                    if not check_baseline_entry(team_root, orig_sk, baseline, "C_ORIGINAL_BYTES_CHANGED", failures, details):
                        card_ok = False
                else:
                    failures.append("C_ORIGINAL_BYTES_CHANGED")
                    card_ok = False
                mf = sk_dir / "manifest.json"
                if mf.is_file():
                    if not check_baseline_entry(team_root, mf, baseline, "C_ORIGINAL_BYTES_CHANGED", failures, details):
                        card_ok = False
            else:
                mf = sk_dir / "manifest.json"
                if mf.is_file():
                    if not check_baseline_entry(team_root, mf, baseline, "MANIFEST_CHANGED", failures, details):
                        card_ok = False

        text = card_path.read_text(encoding="utf-8-sig")
        line_count = len(text.splitlines())
        info["lines"] = line_count
        if line_count > 500:
            failures.append("CARD_OVER_500_LINES")
            card_ok = False
        elif line_count > 160:
            warnings.append(f"CARD_OVER_160_SOFT:{skill_id}:{line_count}")

        fm, body_lines, fm_err = parse_frontmatter(text)
        if fm_err is not None:
            failures.append(f"FRONTMATTER_INVALID:{fm_err}")
            card_ok = False
        else:
            fm_ok, fm_code = validate_frontmatter(fm, skill_id)
            if not fm_ok:
                failures.append(fm_code)
                card_ok = False
            h2s, sec6_idx = extract_non_fenced_h2(body_lines)
            if h2s != EXPECTED_H2 or sec6_idx is None:
                failures.append("SIX_H2_INVALID")
                info["h2s"] = h2s
                card_ok = False
            else:
                if not validate_section6(sk_dir, body_lines[sec6_idx + 1:], failures, details, skill_id):
                    card_ok = False

        checks[f"target:{skill_id}"] = card_ok
        details["targets"][skill_id] = info

    # Preserve order while deduplicating failure codes
    dedup_failures = list(dict.fromkeys(failures))
    out = {
        "script": "team_spec_lint",
        "ok": len(dedup_failures) == 0,
        "checks": checks,
        "failures": dedup_failures,
        "warnings": warnings,
        "details": details,
    }
    encoded = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
    if args.report:
        rp = Path(args.report)
        rp.parent.mkdir(parents=True, exist_ok=True)
        rp.write_text(encoded, encoding="utf-8")
    sys.stdout.write(encoded)
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
