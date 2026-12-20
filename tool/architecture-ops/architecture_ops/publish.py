"""Map 2 P5/P6 (Map 3 / 1A flat model): impact scan, check attestation, publish orchestration.

  impact       forward/reverse closure of one candidate over the active shared surface (read-only)
  attestation  four-key check attestation (object / semantics / boundary / evidence) (read-only)
  plan         per-candidate dispatch, check, content hash + commit ledger rows, publish.json
  apply        re-read the published content hashes and mark the publish document published
  verify       read back the content hashes and the evidence digests
  revert       reset publish.json status; in the flat model a publish writes no shared pointer,
               so there is nothing to restore byte-exactly (receipt records that fact on disk)

Map 3 / 1A: the shared resource model is flat. A resource root is `tool/<id>`, `tool/skills/<id>`,
`tool/packs/<id>` or `agent/<id>`; its `manifest.json` version is a label only. A ledger row
records the resource content hash (`sha256` of the root `SHA256SUMS`, the same definition the
registry and run-lock use) plus the git commit it was published from; it no longer records a
version. Rows written before this change are left untouched in `share/publish/index.jsonl`.
No current.json is read, no versions/<semver> directory is required, no pointer is switched.

  python -B -m architecture_ops.publish impact --config CFG --kind workflow --id ID --out OUT
  python -B -m architecture_ops.publish attestation --config CFG --candidate kind:id@ver \
      --report REPORT.json --checker CHECKER.py [--compare ATTESTATION.json] --out OUT
  python -B -m architecture_ops.publish plan --config CFG --checkpoint DIR --checker CHECKER.py \
      --candidate kind:id@from->to [--candidate ...]
  python -B -m architecture_ops.publish apply|verify|revert --publish DIR/publish.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import version_impact as vi


class Refusal(Exception):
    pass


IMPACT_SCHEMA = "ai-publish-impact/v2"
ATTESTATION_SCHEMA = "ai-check-attestation/v2"
POLICY_VERSION = "ai-check-attestation-policy/v1"
REVERT_RECEIPT_SCHEMA = "ai-publish-revert-receipt/v2"
TEAM_MARKER = "impact-unknown-expanded"
ATTESTATION_GROUPS = ("checkObject", "checkSemantics", "executionBoundary", "evidenceIntegrity")
IMPACT_NOTES = ("只读活动面资源根与其声明钉版标签，不读 current.json、不要求 versions/<v> 目录；"
                "项目传播面（share/projects 与平台 run）未并入共享放行判据。")

# Fixed key sets of the four attestation groups; only these keys are ever compared,
# so no timestamp can enter a reuse decision.
GROUP_KEYS = {
    "checkObject": ("candidate", "closure", "resourceDigests", "resolutionSnapshot"),
    "checkSemantics": ("checkType", "tier", "parameters", "checkerId", "checkerVersion",
                       "checkerBytesSha256", "reportSchemaVersion"),
    "executionBoundary": ("platformIndependent", "platform", "configPath", "configSha256",
                          "runner", "contracts", "scanner"),
    "evidenceIntegrity": ("resultStatus", "evidencePath", "evidenceSha256",
                          "attestationSchema", "policyVersion"),
}


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _content_sha(base):
    """Content hash of one flat resource root: sha256 of the root SHA256SUMS bytes.

    Same definition as the registry / run-lock (`sha256 = sha256((root/'SHA256SUMS').read_bytes())`).
    None when the root or its checksum file is missing, so the caller can fail closed.
    """
    if base is None:
        return None
    sums = Path(base) / "SHA256SUMS"
    if not sums.is_file():
        return None
    return _sha256(sums)


def _resource_label(base):
    """Resource-root manifest version label (identity label only; never a directory path)."""
    if base is None:
        return None
    return vi.read_resource_version(base)


def _git_commit(path):
    """HEAD commit of the repository enclosing `path`; None when git is unavailable or the
    path is not in a repository. Never fabricated: an unavailable commit is recorded as null."""
    if path is None:
        return None
    try:
        result = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"],
                                capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    value = (result.stdout or "").strip()
    if result.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", value):
        return None
    return value


def _reject_reparse(path):
    path = Path(path).absolute()
    for item in [path, *path.parents]:
        if item.exists() or item.is_symlink():
            stat = item.lstat()
            if item.is_symlink() or getattr(stat, "st_file_attributes", 0) & 0x400:
                raise Refusal("reparse points are not allowed in publish paths: " + str(item))


def _checkpoint_path(config, requested):
    """A checkpoint must stay under the calling platform's runtime/maintenance tree."""
    platform_root = config.get("platformRoot")
    if not isinstance(platform_root, str) or not platform_root:
        raise Refusal("platform config must declare platformRoot")
    allowed = (Path(platform_root).resolve(strict=False) / "runtime" / "maintenance")
    checkpoint = Path(requested).resolve(strict=False)
    try:
        checkpoint.relative_to(allowed)
    except ValueError as exc:
        raise Refusal("checkpoint must remain under this platform's runtime/maintenance") from exc
    _reject_reparse(checkpoint)
    return checkpoint


def _node_text(key):
    return "%s:%s@%s" % key


def _anchor_roots(config):
    """Resolve every relative path key against the config file's directory (cwd-independent).

    Absolute values are left untouched, so existing platform configs keep byte-identical
    behaviour. The keys listed here are the ones this module reads as filesystem roots;
    anything already absolute passes straight through.
    """
    base = Path(config.get("_configDir") or ".")
    for key in ("toolRoot", "agentRoot", "softwareRoot", "platformRoot", "runsRoot",
                "contracts", "scannerRelease", "runner", "capabilities", "environmentManifest",
                "bridge"):
        value = config.get(key)
        if isinstance(value, str) and value and not Path(value).is_absolute():
            config[key] = str((base / value).resolve(strict=False))
    return config


def _load_config(path):
    config_path = Path(path)
    if not config_path.is_file():
        raise Refusal("platform config is missing: " + str(config_path))
    try:
        config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Refusal("platform config cannot be read as JSON: " + str(exc))
    if not isinstance(config, dict):
        raise Refusal("platform config must be a JSON object")
    for key in ("toolRoot", "agentRoot"):
        if not isinstance(config.get(key), str):
            raise Refusal("platform config has no " + key)
    config_path = config_path.absolute()
    # 1.6.1 portability: a relative root in the config is anchored at the config file's own
    # directory, never at the caller's cwd. Moving the whole tree keeps every path resolvable.
    config["_configDir"] = str(config_path.parent)
    return config_path, _anchor_roots(config)


def _parse_node(text):
    if not isinstance(text, str) or ":" not in text or "@" not in text:
        raise Refusal("candidate must be kind:id@version")
    kind, _, rest = text.partition(":")
    ident, _, version = rest.rpartition("@")
    if kind not in vi.SURFACE_KINDS or not vi.is_safe_ident(ident) or not version:
        raise Refusal("candidate must be kind:id@version")
    if not vi.VERSION_RE.fullmatch(version):
        raise Refusal("candidate version is not an exact semantic version")
    return kind, ident, version


def _write(out_path, document):
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _read_node(key, tool_root, agent_root, cache):
    if key not in cache:
        cache[key] = vi.node_edges(key[0], key[1], key[2], tool_root, agent_root)
    return cache[key]


def _walk(start, tool_root, agent_root, cache, resolve_floating):
    """Breadth-first closure along declared exact pins; errors are collected, never hidden."""
    order, floating, errors = [], [], []
    seen = {start}
    queue = [start]
    while queue:
        key = queue.pop(0)
        try:
            result = _read_node(key, tool_root, agent_root, cache)
        except vi.ScanError as exc:
            errors.append("%s: %s" % (_node_text(key), exc))
            continue
        for item in result["floating"]:
            target = "%s:%s" % (item["toKind"], item["toId"])
            if not resolve_floating:
                errors.append("%s: floating dependency %s is not an exact pin" % (_node_text(key), target))
                continue
            try:
                base = vi.resource_base(item["toKind"], item["toId"], tool_root, agent_root)
            except vi.ScanError as exc:
                errors.append("%s: %s" % (_node_text(key), exc))
                continue
            resolved = vi.read_resource_version(base)
            if resolved is None:
                errors.append("%s: floating dependency %s cannot be resolved" % (_node_text(key), target))
                continue
            floating.append({"from": _node_text(key), "to": target, "declared": item["declared"],
                             "resolvedVersion": resolved, "resolvedFrom": str(base / "manifest.json")})
            child = (item["toKind"], item["toId"], resolved)
            if child not in seen:
                seen.add(child)
                order.append({"kind": child[0], "id": child[1], "version": child[2], "edge": item["edge"]})
                queue.append(child)
        for edge in result["edges"]:
            child = (edge["toKind"], edge["toId"], edge["toVersion"])
            if child in seen:
                continue
            seen.add(child)
            order.append({"kind": child[0], "id": child[1], "version": child[2], "edge": edge["edge"]})
            queue.append(child)
    return order, floating, errors


def _declared_workers(document):
    """Names a JSON definition declares: roles, stages[].worker, scenarios.*.add[].worker, outputWorker."""
    names = set()
    roles = document.get("roles")
    if isinstance(roles, list):
        names.update(item for item in roles if isinstance(item, str))
    stages = document.get("stages")
    if isinstance(stages, list):
        for stage in stages:
            if isinstance(stage, dict) and isinstance(stage.get("worker"), str):
                names.add(stage["worker"])
    scenarios = document.get("scenarios")
    if isinstance(scenarios, dict):
        for scenario in scenarios.values():
            if not isinstance(scenario, dict) or not isinstance(scenario.get("add"), list):
                continue
            for stage in scenario["add"]:
                if isinstance(stage, dict) and isinstance(stage.get("worker"), str):
                    names.add(stage["worker"])
    if isinstance(document.get("outputWorker"), str):
        names.add(document["outputWorker"])
    return names


def _team_state(key, tool_root, agent_root, cache, agent_ids):
    """Team type without member edges and without importing yaml.

    team ⟺ the release has a `teams/` directory, or a JSON definition declares a
    roles/stage/scenario/outputWorker name that is an enabled agent id, or a non-JSON
    definition mentions an enabled agent id as a whole token. Unreadable stays `unknown`,
    which the caller treats as "impact unproven".
    """
    kind, ident, version = key
    if kind != "workflow":
        return "not-applicable"
    try:
        result = _read_node(key, tool_root, agent_root, cache)
    except vi.ScanError:
        return "unknown"
    release = result["release"]
    entry = result["manifest"].get("entry")
    if not isinstance(entry, str) or not entry:
        return "unknown"
    try:
        path = vi.safe_child(release, entry)
    except vi.ScanError:
        return "unknown"
    if not path.is_file():
        return "unknown"
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return "unknown"
    try:
        if (release / "teams").is_dir():
            return "team"
    except OSError:
        return "unknown"
    try:
        document = json.loads(text)
    except (ValueError, RecursionError):
        document = None
    if isinstance(document, dict):
        return "team" if _declared_workers(document) & agent_ids else "not-team"
    for agent_id in agent_ids:
        if re.search(r"(?<![A-Za-z0-9._-])%s(?![A-Za-z0-9._-])" % re.escape(agent_id), text):
            return "team"
    return "not-team"


def scan_impact(config, kind, ident, version=None):
    started = time.perf_counter()
    tool_root, agent_root = config["toolRoot"], config["agentRoot"]
    if kind not in vi.SURFACE_KINDS:
        raise Refusal("kind must be one of " + ", ".join(vi.SURFACE_KINDS))
    if not vi.is_safe_ident(ident):
        raise Refusal("resource id is invalid")
    if version is None:
        version = vi.read_resource_version(vi.resource_base(kind, ident, tool_root, agent_root))
    if version is None:
        raise Refusal("candidate version cannot be resolved from the resource root manifest")
    if not vi.VERSION_RE.fullmatch(version):
        raise Refusal("candidate version is not an exact semantic version")
    candidate_key = (kind, ident, version)

    try:
        surface = vi.collect_edges(tool_root, agent_root)
    except vi.ScanError as exc:
        raise Refusal("active surface cannot be built: " + str(exc))

    problems = ["active surface: " + item for item in surface["unreadable"]]
    problems += ["active surface: floating dependency %s:%s" % (item["toKind"], item["toId"])
                 for item in surface["floating"]]

    cache = {}
    order, _floating, errors = _walk(candidate_key, tool_root, agent_root, cache, resolve_floating=False)
    problems += errors

    forward = []
    for item in order:
        child = (item["kind"], item["id"], item["version"])
        label = vi.read_resource_version(vi.resource_base(item["kind"], item["id"], tool_root, agent_root))
        forward.append({"node": _node_text(child), "edge": item["edge"], "exact": True,
                        "pinnedNotCurrent": label != item["version"]})
    forward.sort(key=lambda item: item["node"])

    # recursive reverse closure (shared downstream): every active resource whose edge points at
    # any id already in the downstream set, repeated to a fixed point.
    downstream = {ident: (candidate_key, 0)}
    reverse = []
    reverse_from = []
    emitted = set()
    changed = True
    while changed:
        changed = False
        for edge in surface["edges"]:
            target_id = edge["toId"]
            if target_id not in downstream:
                continue
            target_key, target_depth = downstream[target_id]
            source = (edge["fromKind"], edge["fromId"], edge["fromVersion"])
            signature = (source, target_id, edge["toVersion"], edge["edge"])
            if signature in emitted:
                continue
            emitted.add(signature)
            reverse_from.append(source)
            reverse.append({"from": _node_text(source), "edge": edge["edge"], "pinned": edge["toVersion"],
                            "exact": True, "drift": edge["toVersion"] != target_key[2],
                            "depth": target_depth + 1, "via": _node_text(target_key)})
            if edge["fromId"] not in downstream:
                downstream[edge["fromId"]] = (source, target_depth + 1)
                changed = True
    reverse.sort(key=lambda item: (item["depth"], item["from"], item["edge"], item["pinned"]))

    agent_ids = {node["id"] for node in surface["nodes"] if node["kind"] == "agent"}
    team_keys = set()
    if kind == "workflow":
        team_keys.add(candidate_key)
    team_keys.update((item["kind"], item["id"], item["version"]) for item in order)
    team_keys.update(reverse_from)
    team_hits = []
    for key in sorted(team_keys):
        state = _team_state(key, tool_root, agent_root, cache, agent_ids)
        if state in ("team", "unknown"):
            team_hits.append("%s=%s" % (_node_text(key), state))

    markers = [TEAM_MARKER] if (team_hits or problems) else []
    expanded = None
    if markers:
        expanded = sorted(_node_text((node["kind"], node["id"], node["version"]))
                          for node in surface["nodes"] if node["version"])

    read_dirs = set(surface["read"]) | {str(result["release"]) for result in cache.values()}
    return {
        "schema": IMPACT_SCHEMA,
        "candidate": _node_text(candidate_key),
        "forward": forward,
        "reverse": reverse,
        "markers": markers,
        "expandedCheckSet": expanded,
        "stats": {
            "resourceRootsJudged": vi.count_resource_roots(tool_root, agent_root),
            "resourceRootsRead": len(read_dirs),
            "elapsedSeconds": round(time.perf_counter() - started, 3),
            "activeResources": len(surface["nodes"]),
        },
        "notes": IMPACT_NOTES,
    }


def impact(args):
    _config_path, config = _load_config(args.config)
    document = scan_impact(config, args.kind, args.id, args.version)
    _write(args.out, document)
    print(json.dumps({"schema": IMPACT_SCHEMA, "candidate": document["candidate"], "out": str(Path(args.out)),
                      "forward": len(document["forward"]), "reverse": len(document["reverse"]),
                      "reverseMaxDepth": max((item["depth"] for item in document["reverse"]), default=0),
                      "markers": document["markers"],
                      "expandedCheckSet": (None if document["expandedCheckSet"] is None
                                           else len(document["expandedCheckSet"])),
                      "stats": document["stats"]}, ensure_ascii=False))
    return document


def _checker_root(checker_path):
    """The release root a checker belongs to.

    Legacy layout: `<tool>/versions/<v>/...`. Flat layout (Map 3 / 1A): `<tool>/...` where the
    nearest ancestor carrying both manifest.json and SHA256SUMS is the resource root.
    """
    path = Path(checker_path).absolute()
    for parent in path.parents:
        if parent.parent.name == "versions" and parent.name:
            return parent
        if (parent / "manifest.json").is_file() and (parent / "SHA256SUMS").is_file():
            return parent
    return None


def _checker_id(checker_path):
    root = _checker_root(checker_path)
    if root is not None:
        return root.parent.parent.name if root.parent.name == "versions" else root.name
    return Path(checker_path).stem


def _check_semantics(report, checker_path):
    version = report.get("version")
    schema = report.get("schema")
    decision = report.get("decision")
    if not isinstance(version, str) or not version:
        raise Refusal("report has no checker version")
    if not isinstance(schema, str) or not schema:
        raise Refusal("report has no schema")
    if not isinstance(decision, dict) or not isinstance(decision.get("status"), str):
        raise Refusal("report has no decision.status")
    check_type = schema
    if schema.startswith("ai-") and "-report/" in schema:
        check_type = schema[len("ai-"):schema.index("-report/")]
    probe = report.get("sharedWriteProbe")
    parameters = {
        "decisionScope": decision.get("scope"),
        "processExitPolicy": report.get("processExitPolicy"),
        "scope": report.get("scope"),
        "selection": report.get("selection"),
        "sharedWriteProbeApplied": probe.get("applied") if isinstance(probe, dict) else None,
    }
    return {
        "checkType": check_type,
        "tier": report.get("scope"),
        "parameters": parameters,
        "checkerId": _checker_id(checker_path),
        "checkerVersion": version,
        "checkerBytesSha256": _sha256(checker_path),
        "reportSchemaVersion": schema,
    }


def _execution_boundary(report, config_path, config):
    decision = report.get("decision") or {}
    coverage = report.get("coverage")
    execution = coverage.get("execution") if isinstance(coverage, dict) else None
    independent = execution == "none" and decision.get("runtimeStatus") == "not-validated"
    if independent:
        # a candidate-level platform-independent check carries no endpoint identity at all,
        # otherwise the group could never match on another platform
        return {"platformIndependent": True, "platform": None, "configPath": None, "configSha256": None,
                "runner": None, "contracts": None, "scanner": None}
    return {"platformIndependent": False, "platform": config.get("platform"), "configPath": str(config_path),
            "configSha256": _sha256(config_path), "runner": config.get("runner"),
            "contracts": config.get("contracts"), "scanner": config.get("scannerRelease")}


def _compare(fresh, prior_path, direction):
    path = Path(prior_path)
    if not path.is_file():
        raise Refusal("compared attestation is missing: " + str(path))
    try:
        prior = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Refusal("compared attestation cannot be read as JSON: " + str(exc))
    if not isinstance(prior, dict) or prior.get("schema") != ATTESTATION_SCHEMA:
        raise Refusal("compared attestation is not " + ATTESTATION_SCHEMA)
    for group in ATTESTATION_GROUPS:
        if not isinstance(prior.get(group), dict):
            raise Refusal("compared attestation lacks group " + group)
    # fail-closed: the evidence the prior attestation vouches for must still be the bytes on disk
    prior_evidence = prior["evidenceIntegrity"]
    evidence_path = prior_evidence.get("evidencePath")
    if not isinstance(evidence_path, str) or not Path(evidence_path).is_file():
        raise Refusal("compared attestation evidence file is missing: " + str(evidence_path))
    if _sha256(evidence_path) != prior_evidence.get("evidenceSha256"):
        raise Refusal("compared attestation evidence digest does not match the bytes on disk")
    groups = {}
    for group in ATTESTATION_GROUPS:
        keys = GROUP_KEYS[group]
        mismatched = sorted(key for key in keys if prior[group].get(key) != fresh[group][key])
        groups[group] = {"match": not mismatched, "mismatchedKeys": mismatched}
    all_match = all(item["match"] for item in groups.values())
    if direction == "revert":
        decision, note = {"origin": "none", "action": "rerun"}, "direction-revert-never-consumes-pass"
    elif not all_match:
        decision, note = {"origin": "none", "action": "rerun"}, "group-mismatch-is-an-ordinary-miss"
    else:
        decision, note = {"origin": "attestation", "action": "reuse"}, "all-four-groups-match"
    return {"compared": True, "direction": direction, "groups": groups, "allGroupsMatch": all_match,
            "decision": decision, "note": note}


def build_attestation(config_path, config, candidate_text, report_path, checker_path):
    tool_root, agent_root = config["toolRoot"], config["agentRoot"]
    kind, ident, version = _parse_node(candidate_text)
    report_path = Path(report_path)
    if not report_path.is_file():
        raise Refusal("report is missing: " + str(report_path))
    try:
        report = json.loads(report_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Refusal("report cannot be read as JSON: " + str(exc))
    if not isinstance(report, dict):
        raise Refusal("report must be a JSON object")
    selection = report.get("selection")
    if isinstance(selection, str) and selection and selection != candidate_text:
        raise Refusal("report selection does not cover the candidate: " + selection)
    checker_path = Path(checker_path)
    if not checker_path.is_file():
        raise Refusal("checker is missing: " + str(checker_path))

    start = (kind, ident, version)
    cache = {}
    order, floating, errors = _walk(start, tool_root, agent_root, cache, resolve_floating=True)
    if errors:
        raise Refusal("closure cannot be established: " + errors[0])
    closure_keys = [start] + [(item["kind"], item["id"], item["version"]) for item in order]
    digests = {}
    for key in closure_keys:
        root = vi.resource_base(key[0], key[1], tool_root, agent_root)
        manifest_path = root / "manifest.json"
        sums_path = root / "SHA256SUMS"
        for path in (manifest_path, sums_path):
            if not path.is_file():
                raise Refusal("resource root byte is missing: " + str(path))
        digests[_node_text(key)] = {"manifestSha256": _sha256(manifest_path),
                                    "contentSha256": _sha256(sums_path)}

    document = {
        "schema": ATTESTATION_SCHEMA,
        "checkObject": {
            "candidate": _node_text(start),
            "closure": sorted(_node_text(key) for key in closure_keys),
            "resourceDigests": {name: digests[name] for name in sorted(digests)},
            "resolutionSnapshot": None if not floating else {
                "floating": sorted(floating, key=lambda item: (item["from"], item["to"]))},
        },
        "checkSemantics": _check_semantics(report, checker_path),
        "executionBoundary": _execution_boundary(report, config_path, config),
        "evidenceIntegrity": {
            "resultStatus": report["decision"]["status"],
            "evidencePath": str(report_path.absolute()),
            "evidenceSha256": _sha256(report_path),
            "attestationSchema": ATTESTATION_SCHEMA,
            "policyVersion": POLICY_VERSION,
        },
    }
    return document


def attestation(args):
    config_path, config = _load_config(args.config)
    document = build_attestation(config_path, config, args.candidate, args.report, args.checker)
    if args.compare:
        document["reuse"] = _compare(document, args.compare, args.direction)
    _write(args.out, document)
    summary = {"schema": ATTESTATION_SCHEMA, "candidate": document["checkObject"]["candidate"],
               "out": str(Path(args.out)), "closure": len(document["checkObject"]["closure"]),
               "resultStatus": document["evidenceIntegrity"]["resultStatus"]}
    if "reuse" in document:
        summary["reuse"] = document["reuse"]
    print(json.dumps(summary, ensure_ascii=False))
    return document


# ---------------------------------------------------------------------------
# Map 2 P6: publish orchestration (plan/apply/verify/revert) and publish.json
# ---------------------------------------------------------------------------
STATUS_WORDS = ("staged", "admitted", "published", "project-upgraded")
VERDICTS = ("PASS", "FAIL", "UNVERIFIED", "BLOCKED")
REASON_WORDS = ("EMPTY_SELECTION", "UNKNOWN_ID", "MISSING_CANDIDATE_DIGEST", "UNVERIFIED_NO_ATTESTATION")
ORIGINS = ("actual", "reused-valid", "none")
SOURCES = ("publisher", "manual")
CANDIDATE_KINDS = ("workflow", "agent", "skill", "pack", "tool", "software", "contracts")
# registry section -> repo-lint selector kind; None = no selector this round
DISPATCH_TABLE = {
    "workflows": "workflow",
    "agents": "agent",
    "skills": "skill",
    "packs": "pack",
    "tools": "tool",
    "governance": "tool",
    "contracts": None,
    "software": None,
}
KIND_SECTIONS = {
    "workflow": ("workflows",), "agent": ("agents",), "skill": ("skills",), "pack": ("packs",),
    "tool": ("tools", "governance"), "contracts": ("contracts",), "software": ("software",),
}
SHA256SUMS_CODES = {"checksum-format", "duplicate-checksum", "checksum-self-reference", "hash-mismatch",
                    "unlisted-file", "unreadable-checksums", "new-release-manifest-missing"}
SOURCE_CODES = {"new-release-source-missing"}
REGISTRY_CODES = {"registry-shape", "registry-schema", "registry-section", "registry-entry", "catalog-schema",
                  "invalid-id", "duplicate-id", "pointer-location", "deprecated-as-hide", "deprecated-shape",
                  "supersededBy-shape"}


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def _relative(path, base):
    return os.path.relpath(str(path), str(base)).replace("\\", "/")


def _parse_candidate(text):
    if not isinstance(text, str) or ":" not in text or "@" not in text or "->" not in text:
        raise Refusal("candidate must be kind:id@from->to")
    head, _, to = text.partition("->")
    kind, _, rest = head.partition(":")
    ident, _, from_version = rest.rpartition("@")
    if kind not in CANDIDATE_KINDS or not vi.is_safe_ident(ident):
        raise Refusal("candidate must be kind:id@from->to")
    for value in (from_version, to):
        if not vi.VERSION_RE.fullmatch(value):
            raise Refusal("candidate versions must be exact semantic versions")
    return {"kind": kind, "id": ident, "from": from_version, "to": to}


def _enabled_entries(registry, section, source):
    entries = registry.get(section, [])
    if not isinstance(entries, list):
        raise Refusal("registry section is not an array: %s (%s)" % (section, source))
    return [entry for entry in entries
            if isinstance(entry, dict) and entry.get("enabled") is not False
            and vi.is_safe_ident(entry.get("id"))]


def _registry_sections(config):
    """id -> set of enabled registry sections it lives in (skills expanded from catalogs)."""
    sections = {}

    def add(section, ident):
        sections.setdefault(ident, set()).add(section)

    tool_root, agent_root = Path(config["toolRoot"]), Path(config["agentRoot"])
    tool_registry = vi.load_json(tool_root / "registry.json")
    for section in ("workflows", "packs", "tools", "governance", "contracts"):
        for entry in _enabled_entries(tool_registry, section, "tool/registry.json"):
            add(section, entry["id"])
    for entry in _enabled_entries(tool_registry, "skills", "tool/registry.json"):
        if entry.get("kind") != "skill-catalog":
            add("skills", entry["id"])
            continue
        catalog = vi.load_json(vi.safe_child(tool_root, entry.get("path")))
        if not isinstance(catalog, dict) or not isinstance(catalog.get("skills"), list):
            raise Refusal("skill catalog schema is invalid: " + str(entry.get("path")))
        for skill in catalog["skills"]:
            if (isinstance(skill, dict) and skill.get("enabled") is not False
                    and vi.is_safe_ident(skill.get("id"))):
                add("skills", skill["id"])
    agent_registry = vi.load_json(agent_root / "registry.json")
    for entry in _enabled_entries(agent_registry, "agents", "agent/registry.json"):
        add("agents", entry["id"])
    software_root = config.get("softwareRoot")
    if isinstance(software_root, str) and (Path(software_root) / "registry.json").is_file():
        software_registry = vi.load_json(Path(software_root) / "registry.json")
        for entry in _enabled_entries(software_registry, "software", "software/registry.json"):
            add("software", entry["id"])
    return sections


def _dispatch(kind, ident, sections):
    """One selector per candidate: the registry section decides the repo-lint selector kind."""
    hits = [section for section in KIND_SECTIONS[kind] if section in sections.get(ident, set())]
    if not hits:
        return None
    if len(hits) > 1:
        raise Refusal("candidate id is registered in more than one section: " + ident)
    return hits[0]


def _candidate_base(kind, ident, config):
    if kind == "software":
        root = config.get("softwareRoot")
        if not isinstance(root, str):
            raise Refusal("platform config has no softwareRoot")
        return Path(root) / ident
    if kind == "contracts":
        return Path(config["toolRoot"]) / ident
    return vi.resource_base(kind, ident, config["toolRoot"], config["agentRoot"])


def _checker_argv(checker_path, config, section, selector, new_release, report_path):
    argv = [sys.executable, "-B", str(checker_path), "--tool-root", str(config["toolRoot"]),
            "--agent-root", str(config["agentRoot"]), "--report", str(report_path), "--scope", "snapshot"]
    if section == "software":
        argv += ["--software-root", str(config["softwareRoot"])]
        if new_release:
            argv.append("--software-new-release")
    elif selector:
        argv += ["--select", selector]
        if new_release:
            argv += ["--new-release", new_release]
    return argv


def _run_checker(argv):
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(argv, capture_output=True, text=True, env=env).returncode


def _checker_identity(report, checker_path):
    """Dual identity: report version + the called checker's resource-root manifest label + its bytes."""
    release_dir = _checker_root(checker_path)
    release_version = None
    if release_dir is not None and (release_dir / "manifest.json").is_file():
        manifest = _read_json(release_dir / "manifest.json")
        if isinstance(manifest, dict):
            release_version = manifest.get("version")
    return {"report": report.get("version") if isinstance(report, dict) else None,
            "releaseManifest": release_version,
            "checkerBytesSha256": _sha256(checker_path)}


def _repair_classes(blockers):
    classes = set()
    for finding in blockers:
        if not isinstance(finding, dict):
            continue
        code = str(finding.get("code") or "")
        if code in SHA256SUMS_CODES:
            classes.add("sha256sums")
        elif code in SOURCE_CODES:
            classes.add("source-json")
        elif code in REGISTRY_CODES:
            classes.add("registry-index")
    return sorted(classes)


def _hits_candidate_or_closure(blockers, report, candidate):
    kind, ident, to = candidate["kind"], candidate["id"], candidate["to"]
    keys = {(item.get("kind"), item.get("id"), item.get("version"))
            for item in (report.get("resources") or []) if isinstance(item, dict)}
    for finding in blockers:
        if not isinstance(finding, dict) or finding.get("kind") == "repository":
            continue
        fkind, fid, fversion = finding.get("kind"), finding.get("id"), finding.get("version")
        if fkind == kind and fid == ident and (not fversion or fversion == to):
            return True
        if (fkind, fid, fversion) in keys:
            return True
        if not fversion and any(key[0] == fkind and key[1] == fid for key in keys):
            return True
    return False


def _verdict(candidate, section, registered, report, origin, digests_ok):
    """Only the report is read; the checker's process exit code never decides a verdict."""
    if not registered:
        return "BLOCKED", "UNKNOWN_ID"
    if section == "contracts":
        return "UNVERIFIED", "UNVERIFIED_NO_ATTESTATION"      # D2: no versioned validator report this round
    if not isinstance(report, dict):
        return "UNVERIFIED", "UNVERIFIED_NO_ATTESTATION"      # no report, therefore no attestation
    decision = report.get("decision") if isinstance(report.get("decision"), dict) else {}
    blockers = decision.get("blockingFindings") if isinstance(decision.get("blockingFindings"), list) else []
    if decision.get("status") == "static-pass":
        if origin == "none":
            return "UNVERIFIED", "UNVERIFIED_NO_ATTESTATION"
        if not digests_ok:
            return "BLOCKED", "MISSING_CANDIDATE_DIGEST"
        return "PASS", None
    codes = {str(finding.get("code")) for finding in blockers if isinstance(finding, dict)}
    if "invalid-selection" in codes:
        return "BLOCKED", "UNKNOWN_ID"
    if not (report.get("resources") or []):
        return "BLOCKED", "EMPTY_SELECTION"
    if _hits_candidate_or_closure(blockers, report, candidate):
        return "FAIL", None
    if origin == "none":
        return "UNVERIFIED", "UNVERIFIED_NO_ATTESTATION"
    return "BLOCKED", "MISSING_CANDIDATE_DIGEST"


def _repair_entries(candidate, report, staged, sealed):
    """Whitelist decisions only; nothing is rewritten here."""
    if not isinstance(report, dict) or not isinstance(report.get("decision"), dict):
        return []
    blockers = report["decision"].get("blockingFindings") or []
    entries = []
    for repair_class in _repair_classes(blockers):
        allowed = staged and (repair_class == "registry-index" or not sealed)
        entries.append({
            "kind": candidate["kind"], "id": candidate["id"],
            "action": "allowed" if allowed else "stop",
            "class": repair_class,
            "detail": ("whitelisted repair for an un-switched candidate; it must be applied in the staging "
                       "directory and the whole affected closure re-run"
                       if allowed else
                       "published or sealed bytes are never rewritten; stop here and ship a new version instead"),
        })
    return entries


def _evaluate(candidate, ctx):
    kind, ident, _from_version, to = candidate["kind"], candidate["id"], candidate["from"], candidate["to"]
    config, checkpoint = ctx["config"], ctx["checkpoint"]
    section = _dispatch(kind, ident, ctx["sections"])
    registered = section is not None
    selector_kind = DISPATCH_TABLE[section] if registered else (kind if kind in vi.SURFACE_KINDS else None)
    base = _candidate_base(kind, ident, config) if registered else None
    label = _resource_label(base)
    content_sha = _content_sha(base)
    # In the flat model the resource root is the resource: its manifest label names the bytes below
    # it. `staged` means the target label is not on disk yet; `sealed` means the root already
    # presents it (published/sealed bytes are never rewritten, only a new label ships).
    staged = label is not None and to != label
    sealed = label is not None and to == label
    selector = "%s:%s@%s" % (selector_kind, ident, to) if selector_kind else None
    new_release = selector if (selector and staged) else None

    report = None
    report_path = None
    origin = "none"
    checker_exit = None
    attestation_path = ctx["attestation_dir"] / ("%s-%s@%s.json" % (kind, ident, to))
    if selector_kind is not None or section == "software":
        reused = None
        if ctx["direction"] != "revert" and selector and attestation_path.is_file():
            try:
                prior = _read_json(attestation_path)
                evidence = prior["evidenceIntegrity"]["evidencePath"]
                fresh = build_attestation(ctx["config_path"], config, selector, evidence, ctx["checker_path"])
                reuse = _compare(fresh, attestation_path, "forward")
                if reuse["allGroupsMatch"] and prior["evidenceIntegrity"].get("resultStatus") == "static-pass":
                    reused = (prior, Path(evidence))
            except (Refusal, vi.ScanError, KeyError, ValueError, OSError, TypeError):
                reused = None
        if reused is not None:
            prior, report_path = reused
            report = _read_json(report_path)
            origin = "reused-valid"
        else:
            report_path = checkpoint / "reports" / ("%s-%s-%s-%s.json" % (kind, ident, to, ctx["stamp"]))
            report_path.parent.mkdir(parents=True, exist_ok=True)
            argv = _checker_argv(ctx["checker_path"], config, section, selector, new_release, report_path)
            checker_exit = ctx["checker"](argv)
            if report_path.is_file():
                report = _read_json(report_path)
            if isinstance(report, dict) and selector:
                try:
                    document = build_attestation(ctx["config_path"], config, selector, report_path,
                                                 ctx["checker_path"])
                    _write(attestation_path, document)
                    origin = "actual"
                except (Refusal, vi.ScanError):
                    origin = "none"

    # Ledger row identity: a target is publishable only when its label is present at the root and
    # the root carries a content hash; the commit is informational (null when git cannot answer).
    target_sha = content_sha if (content_sha and sealed) else None
    commit = _git_commit(base) if target_sha else None
    plan_error = None
    checkpoint_entry = {"kind": kind, "id": ident,
                        "checkpointId": ctx["stamp"] + "-" + uuid.uuid4().hex[:4],
                        "sha256": target_sha, "commit": commit, "error": None}
    if not registered:
        plan_error = "candidate id is not registered in an enabled registry section"
    elif base is None or not (Path(base) / "manifest.json").is_file():
        plan_error = "resource root manifest is missing: " + str(base)
    elif label is None:
        plan_error = "resource root manifest has no exact semantic version label: " + str(base)
    elif to != label:
        plan_error = "target version label is not present at the resource root: %s (root label %s)" % (ident, label)
    if plan_error:
        checkpoint_entry["error"] = plan_error
    digests_ok = target_sha is not None

    verdict, reason = _verdict(candidate, section, registered, report, origin, digests_ok)
    impact_doc = None
    if registered and kind in vi.SURFACE_KINDS:
        try:
            impact_doc = scan_impact(config, kind, ident, to)
        except (Refusal, vi.ScanError):
            impact_doc = None
    item = {
        "kind": kind,
        "id": ident,
        "sha256": target_sha,
        "commit": commit,
        "report": ({"path": _relative(report_path, checkpoint), "sha256": _sha256(report_path)}
                   if report_path is not None and report_path.is_file() else None),
        "checkerVersion": _checker_identity(report, ctx["checker_path"]) if isinstance(report, dict) else None,
        "verdict": verdict,
        "origin": origin,
        "reason": reason,
        "impact": impact_doc,
    }
    return item, checkpoint_entry, _repair_entries(candidate, report, staged, sealed), checker_exit


def run_plan(candidates, config_path, config, checkpoint, *, checker_path, trigger="cli", tier="draft",
             source="publisher", attestation_dir=None, checker=None, direction="forward"):
    """Evaluate candidates and return (publish document, exit code). Nothing is switched here."""
    started = time.perf_counter()
    checkpoint = Path(checkpoint)
    checkpoint.mkdir(parents=True, exist_ok=True)
    attestation_root = Path(attestation_dir) if attestation_dir else checkpoint / "attestations"
    attestation_root.mkdir(parents=True, exist_ok=True)
    ctx = {"config": config, "config_path": config_path, "checkpoint": checkpoint,
           "checker_path": Path(checker_path), "attestation_dir": attestation_root,
           "checker": checker or _run_checker, "direction": direction,
           "stamp": time.strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:4],
           "sections": _registry_sections(config)}
    items, checkpoints, repairs, exits = [], [], [], []
    if not candidates:
        items.append({"kind": None, "id": None, "sha256": None, "commit": None, "report": None,
                      "checkerVersion": None, "verdict": "BLOCKED", "origin": "none",
                      "reason": "EMPTY_SELECTION", "impact": None})
    for text in candidates:
        item, checkpoint_entry, repair_entries, checker_exit = _evaluate(_parse_candidate(text), ctx)
        items.append(item)
        checkpoints.append(checkpoint_entry)
        repairs.extend(repair_entries)
        exits.append(checker_exit)
    pairs = sorted(zip(items, checkpoints), key=lambda pair: (pair[0]["kind"] or "", pair[0]["id"] or ""))
    items = [pair[0] for pair in pairs]
    checkpoints = [pair[1] for pair in pairs]
    publish_id = "%s-%s-%s" % (config.get("platform", "unknown"), time.strftime("%Y%m%dT%H%M%S"),
                               uuid.uuid4().hex[:4])
    # New ledger rows replace the Map 2 version row: content hash + commit (commit is null when git
    # cannot answer; it is never fabricated). Only PASS rows are publishable ledger entries; rows
    # already in share/publish/index.jsonl stay as-is.
    ledger = [{"kind": item["kind"], "id": item["id"], "sha256": item["sha256"],
               "commit": item["commit"], "publishId": publish_id,
               "checkpointId": entry["checkpointId"], "source": source,
               "time": datetime.now(timezone.utc).isoformat()}
              for item, entry in zip(items, checkpoints)
              if item["kind"] and item["verdict"] == "PASS"]
    document = {
        "publishId": publish_id,
        "time": datetime.now(timezone.utc).isoformat(),
        "platform": config.get("platform"),
        "config": str(config_path),
        "trigger": trigger,
        "tier": tier,
        "source": source,
        "status": "staged",
        "checkpoints": checkpoints,
        "repairs": repairs,
        "project": None,
        "cost": {"incrementalSeconds": round(time.perf_counter() - started, 3),
                 "note": "the full-run denominator is P11-a's recorded baseline (84.7 s, #15); not re-measured here"},
        "items": items,
        "ledger": ledger,
    }
    exit_code = 0 if all(item["verdict"] == "PASS" for item in items) else 1
    return document, exit_code, exits


def plan(args):
    config_path, config = _load_config(args.config)
    checkpoint = _checkpoint_path(config, args.checkpoint)
    candidates = list(args.candidate or [])
    if args.candidates_file:
        loaded = _read_json(args.candidates_file)
        if not isinstance(loaded, list) or not all(isinstance(item, str) for item in loaded):
            raise Refusal("candidates file must be a JSON array of kind:id@from->to strings")
        candidates.extend(loaded)
    checker_path = Path(args.checker)
    if not checker_path.is_file():
        raise Refusal("checker is missing: " + str(checker_path))
    document, exit_code, _exits = run_plan(candidates, config_path, config, checkpoint,
                                           checker_path=checker_path, trigger=args.trigger, tier=args.tier,
                                           source=args.source, attestation_dir=args.attestation_dir,
                                           direction=args.direction)
    publish_path = checkpoint / "publish.json"
    _write(publish_path, document)
    print(json.dumps({"publishId": document["publishId"], "publish": str(publish_path),
                      "status": document["status"],
                      "items": [{"kind": item["kind"], "id": item["id"], "sha256": item["sha256"],
                                 "commit": item["commit"], "verdict": item["verdict"],
                                 "origin": item["origin"], "reason": item["reason"]}
                                for item in document["items"]],
                      "ledger": document["ledger"]}, ensure_ascii=False))
    return exit_code


def _publish_document(path):
    publish_path = Path(path)
    if not publish_path.is_file():
        raise Refusal("publish.json is missing: " + str(publish_path))
    document = _read_json(publish_path)
    if (not isinstance(document, dict) or not isinstance(document.get("items"), list)
            or not isinstance(document.get("checkpoints"), list)):
        raise Refusal("publish.json is malformed")
    return document, publish_path.parent


def _publish_config(document):
    """Resolve the platform config recorded by plan time (flat publish.json carries it)."""
    config_path = document.get("config")
    if not isinstance(config_path, str) or not config_path:
        raise Refusal("publish.json predates the flat publish schema; re-plan under this release")
    _path, config = _load_config(config_path)
    return config


def _item_base(item, config):
    """Resource root of one ledger row (flat model: the root itself, never versions/<v>)."""
    return _candidate_base(item.get("kind"), item.get("id"), config)


def _readback(document):
    """Re-read every PASS row's content hash and compare it with the recorded value (CAS-like)."""
    config = _publish_config(document)
    verified = []
    for item in document["items"]:
        if not isinstance(item, dict) or not item.get("kind"):
            raise Refusal("publish.json contains an empty selection; nothing is published")
        base = _item_base(item, config)
        got = _content_sha(base)
        if not got or got != item.get("sha256"):
            raise Refusal("resource content changed since plan (expected %s, read %s): %s:%s"
                          % (item.get("sha256"), got, item.get("kind"), item.get("id")))
        verified.append({"kind": item.get("kind"), "id": item.get("id"),
                         "checkpointId": _checkpoint_id(document, item),
                         "sha256": got, "commit": item.get("commit")})
    return verified


def _checkpoint_id(document, item):
    for entry in document["checkpoints"]:
        if (isinstance(entry, dict) and entry.get("kind") == item.get("kind")
                and entry.get("id") == item.get("id")):
            return entry.get("checkpointId")
    return None


def apply(args):
    document, _checkpoint = _publish_document(args.publish)
    if any(item.get("verdict") != "PASS" for item in document["items"]):
        raise Refusal("publish.json contains non-PASS items; nothing is applied")
    applied = _readback(document)
    document["status"] = "published"
    _write(args.publish, document)
    print(json.dumps({"applied": applied, "status": document["status"],
                      "ledger": document.get("ledger")}, ensure_ascii=False))
    return 0


def verify(args):
    document, checkpoint = _publish_document(args.publish)
    verified = _readback(document)
    for item in document["items"]:
        report = item.get("report") if isinstance(item, dict) else None
        if isinstance(report, dict):
            path = checkpoint / str(report.get("path"))
            if not path.is_file() or _sha256(path) != report.get("sha256"):
                raise Refusal("report evidence does not match publish.json: " + str(path))
    print(json.dumps({"verified": verified, "status": document.get("status")}, ensure_ascii=False))
    return 0


def revert(args):
    document, checkpoint = _publish_document(args.publish)
    # Flat model: a publish writes no shared pointer, so there is no shared byte to restore.
    # The only state this command owns is publish.json's status; the receipt records that fact
    # instead of claiming a pointer was reverted.
    document["status"] = "staged"
    _write(args.publish, document)
    receipt = {
        "schema": REVERT_RECEIPT_SCHEMA,
        "publishId": document.get("publishId"),
        "platform": document.get("platform"),
        "status": document["status"],
        "reverted": [],
        "allByteExact": True,
        "note": "flat resource model: publish writes no shared current.json pointer; "
                "publish.json status reset only, shared resource bytes untouched",
    }
    receipt_path = checkpoint / "revert-receipt.json"
    _write(receipt_path, receipt)
    print(json.dumps({"reverted": [], "status": document["status"],
                      "receipt": str(receipt_path)}, ensure_ascii=False))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    impact_parser = sub.add_parser("impact")
    impact_parser.add_argument("--config", required=True)
    impact_parser.add_argument("--kind", required=True)
    impact_parser.add_argument("--id", required=True)
    impact_parser.add_argument("--version")
    impact_parser.add_argument("--out", required=True)
    impact_parser.set_defaults(fn=impact)
    attestation_parser = sub.add_parser("attestation")
    attestation_parser.add_argument("--config", required=True)
    attestation_parser.add_argument("--candidate", required=True)
    attestation_parser.add_argument("--report", required=True)
    attestation_parser.add_argument("--checker", required=True)
    attestation_parser.add_argument("--compare")
    attestation_parser.add_argument("--direction", choices=("forward", "revert"), default="forward")
    attestation_parser.add_argument("--out", required=True)
    attestation_parser.set_defaults(fn=attestation)
    plan_parser = sub.add_parser("plan")
    plan_parser.add_argument("--config", required=True)
    plan_parser.add_argument("--checkpoint", required=True)
    plan_parser.add_argument("--checker", required=True)
    plan_parser.add_argument("--candidate", action="append")
    plan_parser.add_argument("--candidates-file")
    plan_parser.add_argument("--attestation-dir")
    plan_parser.add_argument("--trigger", default="cli")
    plan_parser.add_argument("--tier", default="draft")
    plan_parser.add_argument("--source", choices=SOURCES, default="publisher")
    plan_parser.add_argument("--direction", choices=("forward", "revert"), default="forward")
    plan_parser.set_defaults(fn=plan)
    for name, fn in (("apply", apply), ("verify", verify), ("revert", revert)):
        verb_parser = sub.add_parser(name)
        verb_parser.add_argument("--publish", required=True)
        verb_parser.set_defaults(fn=fn)
    args = parser.parse_args()
    try:
        result = args.fn(args)
    except (Refusal, vi.ScanError, OSError, ValueError, KeyError) as exc:
        print("BLOCK: " + str(exc), file=sys.stderr)
        return 2
    return result if isinstance(result, int) else 0


if __name__ == "__main__":
    sys.exit(main())
