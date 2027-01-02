#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""harness-adapters / projector.py — 单源无状态投射器、只读计划与唯一校验入口。

只用 Python 3.9 标准库；不导入桥、内核、引擎或契约代码。
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import subprocess
from pathlib import Path

sys.dont_write_bytecode = True
from install_transaction import Journal, check_plain, tree_files

ADAPTER_ID = "harness-adapters"
ADAPTER_DIR = Path(__file__).resolve().parent
MANIFEST_PATH = ADAPTER_DIR / "manifest.json"
SUMS_PATH = ADAPTER_DIR / "SHA256SUMS"
SOURCE_DIR = ADAPTER_DIR / "source"
HOSTS_DIR = ADAPTER_DIR / "hosts"
CLIENT_MAP_REL = "config/client-map.json"
_DISPATCH_VALUES = ("runnable", "delegated", "cli", "control-only")
_STATUS_VALUES = ("active", "unverified")
_CLIENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
RESERVED_REPO_DIRS = frozenset((
    "tool", "agent", "software", "config", "share", "architecture-manager",
    "inbox", "docs", "versions", "runtime", ".git", ".ssh", ".gnupg", ".aws",
    ".kube", ".docker", ".npm", ".cargo", ".rustup",
))
SENSITIVE_HOME_PREFIXES = (
    ".ssh", ".gnupg", ".aws", ".kube", ".docker", ".config/gcloud", ".npm",
    ".cargo", ".rustup", ".git",
)
_DOT_NAMESPACE_RE = re.compile(r"^\.[a-z0-9][a-z0-9_-]{0,31}/")
AM_CONTROL = {
    "shellId": "architecture-manager",
    "platform": "architecture-manager",
    "dispatch": "control-only",
    "root": "repo",
    "path": "architecture-manager/src/runtime/entry-skills",
    "artifacts": ["wf/SKILL.md", "wfa/SKILL.md", "wfat/SKILL.md"],
}
CORE_RENDERER_FILES = ("projector.py", "install_transaction.py", "manifest.json")
HARNESS_CONTROL_REL = "config/harness-control.json"
ENTRIES = {
    "wf": {
        "description": "调用共享工作流（/wf）。",
        "command": "dispatch --mode workflow --ident <workflow-id>",
        "display": "WF",
        "short": "调用共享工作流",
        "prompt": "Use $wf to run an approved shared workflow.",
    },
    "wfa": {
        "description": "以专家模式调用共享流程（/wfa）。",
        "command": "dispatch --mode agent --ident <expert-id>",
        "display": "WFA",
        "short": "以专家模式调用共享流程",
        "prompt": "Use $wfa to run an approved expert workflow.",
    },
    "wfat": {
        "description": "召唤专家团执行任务（/wfat）。",
        "command": "dispatch --mode team --ident <team-id>",
        "display": "WFAT",
        "short": "召唤专家团执行任务",
        "prompt": "Use $wfat to run an approved team workflow.",
    },
}
ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6
CJK_RE = re.compile(r"[\u3000-\u9fff\uff00-\uffef\u0400-\u04ff\u3040-\u30ff]")
WORKSPACE_MANIFEST = "sunmao.workspace.json"
ENGINE_MANIFEST = "sunmao.engine.json"
WORKSPACE_SCHEMA = "sunmao.workspace/v1"
ENGINE_SCHEMA = "sunmao.engine/v1"
OWNER_SCHEMA = "sunmao-host-owner/v1"


class ProjectorError(RuntimeError):
    def __init__(self, code, message):
        super().__init__(code + ": " + message)
        self.code = code
        self.message = message


def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / marker).is_dir() for marker in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _read_json_file(path, code, description):
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ProjectorError(code, description + ": unreadable: " + str(exc))
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise ProjectorError(code, description + ": invalid JSON: " + str(exc))
    if not isinstance(doc, dict):
        raise ProjectorError(code, description + ": must be a JSON object")
    return doc


def _contract_rel(value, field):
    if (not isinstance(value, str) or not value or value.startswith("/") or "\\" in value
            or ":" in value or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", field + " must be a safe relative POSIX path")
    return value


def _workspace_env_root():
    raw = os.environ.get("SUNMAO_WORKSPACE")
    if not raw or not raw.strip():
        return None
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    if not resolved.is_dir():
        raise ProjectorError("ROOT_NOT_FOUND", "SUNMAO_WORKSPACE is not a directory: " + raw)
    return resolved


def _load_workspace_contract(ws_root):
    manifest_path = ws_root / WORKSPACE_MANIFEST
    if not manifest_path.is_file():
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "SUNMAO_WORKSPACE has no " + WORKSPACE_MANIFEST)
    doc = _read_json_file(manifest_path, "WORKSPACE_CONTRACT_INVALID", WORKSPACE_MANIFEST)
    if doc.get("schema") != WORKSPACE_SCHEMA:
        raise ProjectorError("WORKSPACE_SCHEMA_INVALID", "workspace schema must be " + WORKSPACE_SCHEMA)
    engine = doc.get("engine")
    if not isinstance(engine, dict):
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace engine must be an object")
    version = engine.get("version")
    if not isinstance(version, str) or not version:
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace engine.version is missing")
    engine_rel = engine.get("root", ".")
    if not isinstance(engine_rel, str) or not engine_rel:
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace engine.root is invalid")
    try:
        engine_root = (Path(engine_rel).resolve() if Path(engine_rel).is_absolute()
                       else (ws_root / engine_rel).resolve())
    except OSError:
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace engine.root is invalid")
    manifest_name = engine.get("manifest", ENGINE_MANIFEST)
    if (not isinstance(manifest_name, str) or not manifest_name or "/" in manifest_name
            or "\\" in manifest_name or ":" in manifest_name or manifest_name in (".", "..")):
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace engine.manifest is invalid")
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        edoc = _read_json_file(engine_manifest, "WORKSPACE_CONTRACT_INVALID", manifest_name)
        if edoc.get("schema") != ENGINE_SCHEMA:
            raise ProjectorError("WORKSPACE_SCHEMA_INVALID", "engine schema must be " + ENGINE_SCHEMA)
        if edoc.get("version") != version:
            raise ProjectorError(
                "ENGINE_VERSION_MISMATCH",
                "workspace requires engine %s but engine manifest is %s" % (version, edoc.get("version")),
            )
    workspace = doc.get("workspace")
    if not isinstance(workspace, dict):
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace must be an object")
    hosts = workspace.get("hosts")
    if not isinstance(hosts, dict):
        raise ProjectorError("WORKSPACE_CONTRACT_INVALID", "workspace hosts must be an object")
    client_map_rel = _contract_rel(workspace.get("clientMap", "config/client-map.json"), "workspace.clientMap")
    descriptor_rel = _contract_rel(hosts.get("descriptorRoot", "hosts"), "workspace.hosts.descriptorRoot")
    fallback_rel = _contract_rel(hosts.get("fallbackRoot", "tool/harness-adapters/hosts"),
                                 "workspace.hosts.fallbackRoot")
    receipts_rel = _contract_rel(workspace.get("receipts", ".sunmao/receipts"), "workspace.receipts")
    return {
        "workspaceRoot": ws_root,
        "engineRoot": engine_root,
        "clientMapRel": client_map_rel,
        "clientMap": ws_root / client_map_rel,
        "descriptorRoot": ws_root / descriptor_rel,
        "fallbackRoot": engine_root / fallback_rel,
        "receiptsRel": receipts_rel,
        "receiptsDir": ws_root / receipts_rel,
        "manifest": doc,
    }


def _adapter_engine_root():
    adapter = Path(ADAPTER_DIR)
    if adapter.parent.name == "tool" and adapter.name == "harness-adapters":
        return adapter.parent.parent
    return Path(BASE)


def _workspace_contract():
    ws_root = _workspace_env_root()
    if ws_root is not None:
        return _load_workspace_contract(ws_root)
    base = Path(BASE)
    return {
        "workspaceRoot": base,
        "engineRoot": _adapter_engine_root(),
        "clientMapRel": CLIENT_MAP_REL,
        "clientMap": base / CLIENT_MAP_REL,
        "descriptorRoot": base / "hosts",
        "fallbackRoot": Path(HOSTS_DIR),
        "receiptsRel": ".sunmao/receipts",
        "receiptsDir": base / ".sunmao" / "receipts",
        "manifest": None,
    }


def _repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    ws_root = _workspace_env_root()
    if ws_root is not None:
        _load_workspace_contract(ws_root)
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            raise ProjectorError("ROOT_NOT_FOUND", "AI_ROOT does not contain tool/, agent/ and software/")
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if ws_root is None or os.path.normcase(str(resolved)) != os.path.normcase(str(ws_root)):
                raise ProjectorError(
                    "ROOT_CONFLICT",
                    "AI_ROOT (%s) does not match script workspace root (%s); "
                    "refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) "
                    "or run the script inside AI_ROOT." % (resolved, script_root),
                )
        return resolved
    if ws_root is not None:
        return ws_root
    if script_root is not None:
        return script_root
    raise ProjectorError("ROOT_NOT_FOUND", "cannot locate repo root containing tool/, agent/ and software/")


try:
    BASE = _repo_root()
except ProjectorError as _root_error:
    if __name__ == "__main__":
        print(json.dumps({"ok": False, "error": {"code": _root_error.code, "message": _root_error.message}}, ensure_ascii=False))
        raise SystemExit(2)
    raise


def _validate_client_map_doc(doc):
    if not isinstance(doc, dict):
        return "root must be a JSON object"
    if set(doc) != {"schema", "platforms", "clients"}:
        return "unknown or missing top-level field: " + ",".join(sorted(doc))
    if doc.get("schema") != "ai-client-map/v1":
        return "schema must be ai-client-map/v1"
    platforms = doc.get("platforms")
    if not isinstance(platforms, list) or not platforms:
        return "platforms must be a non-empty array"
    if any(not isinstance(item, str) or not _CLIENT_ID_RE.fullmatch(item) for item in platforms):
        return "platforms contains an invalid id"
    if len(set(platforms)) != len(platforms):
        return "platforms contains a duplicate"
    clients = doc.get("clients")
    if not isinstance(clients, list) or not clients:
        return "clients must be a non-empty array"
    allowed = {"client", "platform", "dispatch", "status", "displayName"}
    seen = set()
    for index, row in enumerate(clients):
        if not isinstance(row, dict):
            return "clients[%d] must be an object" % index
        if set(row) - allowed:
            return "clients[%d] has unknown field: %s" % (
                index, ",".join(sorted(set(row) - allowed)))
        for key in ("client", "platform", "dispatch", "status"):
            if not isinstance(row.get(key), str) or not row[key]:
                return "clients[%d].%s must be a non-empty string" % (index, key)
        if "displayName" in row and (not isinstance(row["displayName"], str) or not row["displayName"]):
            return "clients[%d].displayName must be a non-empty string" % index
        name = row["client"]
        if not _CLIENT_ID_RE.fullmatch(name):
            return "clients[%d].client has an invalid id" % index
        if name in seen:
            return "duplicate client " + name
        seen.add(name)
        if row["platform"] not in platforms:
            return "client %s references unknown platform %s" % (name, row["platform"])
        if row["dispatch"] not in _DISPATCH_VALUES:
            return "client %s has invalid dispatch %s" % (name, row["dispatch"])
        if row["status"] not in _STATUS_VALUES:
            return "client %s has invalid status %s" % (name, row["status"])
        if row["dispatch"] == "runnable" and row["platform"] != name:
            return "runnable client %s must use platform %s" % (name, name)
        if row["dispatch"] == "delegated" and row["platform"] == name:
            return "delegated client %s must use another platform" % name
    return None


def _client_map():
    contract = _workspace_contract()
    path = contract["clientMap"]
    label = contract["clientMapRel"]
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise ProjectorError("CLIENT_MAP_INVALID",
                             label + ": missing or unreadable: " + str(exc))
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        raise ProjectorError("CLIENT_MAP_INVALID", label + ": invalid JSON: " + str(exc))
    problem = _validate_client_map_doc(doc)
    if problem:
        raise ProjectorError("CLIENT_MAP_INVALID", label + ": " + problem)
    return doc


def _mapped_clients(doc=None):
    doc = doc or _client_map()
    return {row["client"]: row for row in doc["clients"]}


def _shell_order(doc=None):
    doc = doc or _client_map()
    return [row["client"] for row in doc["clients"]
            if row["status"] == "active" and row["dispatch"] in ("runnable", "delegated")]


def __getattr__(name):
    if name == "SHELL_ORDER":
        return _shell_order()
    if name == "RECEIPT_PATHS":
        rel = _workspace_contract()["receiptsRel"]
        return {shell: rel + "/" + shell + ".json" for shell in _shell_order()}
    raise AttributeError(name)


def _emit(obj):
    try:
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    except (AttributeError, ValueError):
        pass
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _write_text(path, text):
    with open(str(path), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path):
    return _sha256_bytes(Path(path).read_bytes())


def _parse_sums():
    if not SUMS_PATH.is_file():
        raise ProjectorError("VERSION_CONFLICT", "SHA256SUMS is missing")
    listed = {}
    for line in SUMS_PATH.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        match = re.fullmatch(r"([0-9a-f]{64})\s+\*?(.+)", line)
        if not match:
            raise ProjectorError("VERSION_CONFLICT", "malformed SHA256SUMS entry")
        digest, name = match.groups()
        alias = name.replace("\\", "/")
        if alias in listed:
            raise ProjectorError("VERSION_CONFLICT", "duplicate SHA256SUMS entry: " + alias)
        listed[alias] = digest
    actual = set()
    for path in ADAPTER_DIR.rglob("*"):
        if path.is_file() and path != SUMS_PATH and "__pycache__" not in path.parts:
            actual.add(path.relative_to(ADAPTER_DIR).as_posix())
    if set(listed) != actual:
        missing = sorted(set(listed) - actual)
        extra = sorted(actual - set(listed))
        raise ProjectorError("VERSION_CONFLICT",
                             "SHA256SUMS file set mismatch missing=%s extra=%s" % (missing, extra))
    for name, digest in listed.items():
        if _sha256_file(ADAPTER_DIR / name) != digest:
            raise ProjectorError("VERSION_CONFLICT", "package file digest mismatch: " + name)
    return listed


def _am_control():
    path = BASE / HARNESS_CONTROL_REL
    if not path.is_file():
        return AM_CONTROL
    doc = _read_obj(path.read_bytes(), "harness control config")
    artifacts = doc.get("artifacts")
    _require(set(doc) == set(AM_CONTROL)
             and isinstance(doc.get("shellId"), str) and bool(doc["shellId"])
             and isinstance(doc.get("platform"), str) and bool(doc["platform"])
             and doc.get("dispatch") == "control-only" and doc.get("root") == "repo"
             and isinstance(doc.get("path"), str) and bool(doc["path"])
             and isinstance(artifacts, list) and len(artifacts) == len(ENTRIES)
             and all(isinstance(name, str) and name.endswith("/SKILL.md") for name in artifacts)
             and sorted(_entry_of(name) or "" for name in artifacts) == sorted(ENTRIES),
             "invalid harness control config")
    return doc


def _identity():
    _parse_sums()
    manifest = _read_obj(MANIFEST_PATH.read_bytes(), "adapter manifest")
    _require(manifest.get("id") == ADAPTER_ID and manifest.get("schema") == "ai-tool/v1"
             and manifest.get("entry") == "projector.py" and not {"trial", "x-trial"} & set(manifest)
             and (manifest.get("integrity") or {}).get("sha256Manifest") == "SHA256SUMS",
             "invalid adapter manifest")
    source_map = {}
    for path in sorted(SOURCE_DIR.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            source_map[path.relative_to(SOURCE_DIR).as_posix()] = _sha256_file(path)
    if not source_map:
        raise ProjectorError("VERSION_CONFLICT", "source/ is empty")
    canonical = json.dumps(source_map, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    source_sha = _sha256_bytes(canonical)
    core_sha = _core_renderer_sha(source_map)
    package_sha = _sha256_file(SUMS_PATH)
    return {"sourceSha256": source_sha, "rendererSha256": core_sha,
            "coreRendererSha256": core_sha, "packageSha256": package_sha}


def _core_renderer_sha(source_map=None):
    """Canonical engine manifest: adapter engine files + source/** only.

    hosts/*.json descriptors and tests/** are deliberately excluded so a
    per-shell descriptor edit or a test edit never changes the global renderer
    identity shared by unrelated shells.
    """
    if source_map is None:
        source_map = {}
        for path in sorted(SOURCE_DIR.rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts:
                source_map[path.relative_to(SOURCE_DIR).as_posix()] = _sha256_file(path)
    manifest = {}
    for name in CORE_RENDERER_FILES:
        path = ADAPTER_DIR / name
        _require(path.is_file(), "missing core adapter file: " + name)
        manifest[name] = _sha256_file(path)
    for rel, digest in source_map.items():
        manifest["source/" + rel] = digest
    _require(bool(source_map), "source/ is empty")
    canonical = json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(canonical)


def _descriptor_sha(desc):
    canonical = json.dumps(desc, ensure_ascii=False, sort_keys=True,
                           separators=(",", ":")).encode("utf-8")
    return _sha256_bytes(canonical)


def _require(accepted, message):
    if not accepted:
        raise ProjectorError("VERSION_CONFLICT", message)


def _relative(path):
    _require(isinstance(path, str) and path and not re.search(r"[:\\\x00-\x1f$%~]", path)
             and all(part and part.rstrip(" .") == part for part in path.split("/")),
             "invalid relative adapter path")
    return path


def _loc(obj):
    _require(isinstance(obj, dict) and obj.get("root") in {"repo", "user-home"},
             "invalid adapter root")
    return obj["root"], _relative(obj.get("path"))


def _namespace_safe(root, path):
    lower = path.lower()
    parts = lower.split("/")
    if root == "repo" and parts and parts[0] in RESERVED_REPO_DIRS:
        return False
    if root == "user-home":
        for prefix in SENSITIVE_HOME_PREFIXES:
            if lower == prefix or lower.startswith(prefix + "/"):
                return False
    return True


def _safe_dot_namespace(path):
    if not isinstance(path, str) or not _DOT_NAMESPACE_RE.match(path):
        return False
    parts = path.lower().split("/")
    if "runtime" in parts or parts[0] in RESERVED_REPO_DIRS:
        return False
    return _namespace_safe("user-home", path)


def _safe_skill_primary(root, path, expected_id):
    if root not in ("repo", "user-home"):
        return False
    lower = path.lower()
    if "runtime" in lower.split("/") or "/runtime/" in "/" + lower + "/":
        return False
    if not _namespace_safe(root, path):
        return False
    if expected_id == "codex" and path.startswith("codex/"):
        return True
    if path.startswith(expected_id + "/") or path.startswith("." + expected_id + "/"):
        return True
    return _safe_dot_namespace(path)


def _shadow_location_safe(root, name, allowed_prefixes):
    if "runtime" in name.lower().split("/") or not _namespace_safe(root, name):
        return False
    return any(name.startswith(prefix) for prefix in allowed_prefixes) or _safe_dot_namespace(name)


def _validate_descriptor(desc, expected_id, doc=None):
    doc = doc or _client_map()
    order = _shell_order(doc)
    mapping = _mapped_clients(doc)
    _require(isinstance(desc, dict) and desc.get("shellId") == expected_id
             and expected_id in order, "descriptor identity mismatch")
    _require(desc.get("client") == expected_id and expected_id in mapping,
             "descriptor client mismatch: " + expected_id)
    row = mapping[expected_id]
    _require(desc.get("platform") == row["platform"]
             and desc.get("dispatch") == row["dispatch"]
             and row["status"] == "active"
             and row["dispatch"] in ("runnable", "delegated"),
             "descriptor conflicts with client-map: " + expected_id)
    targets = desc.get("targets")
    plugin = (isinstance(targets, list)
              and any(isinstance(t, dict) and t.get("role") == "registry" for t in targets))
    _require(isinstance(targets, list) and all(isinstance(t, dict) for t in targets)
             and sorted(str(t.get("role")) for t in targets) ==
             (["primary", "registry"] if plugin else ["primary"]), "invalid target roles")
    root, path = _loc(_primary_target(desc))
    namespace = "codex/" if expected_id == "codex" else "." + expected_id + "/"
    if plugin:
        _require(root == "user-home" and path.startswith(namespace)
                 and "/runtime/" not in "/" + path.lower() + "/"
                 and _namespace_safe(root, path), "primary outside shell namespace")
    else:
        _require(_safe_skill_primary(root, path, expected_id), "primary outside shell namespace")
    projection = desc.get("projection") or {}
    artifacts = projection.get("artifacts", [])
    expected = {("skills/" if plugin else "") + name + "/SKILL.md" for name in ENTRIES}
    if plugin:
        expected.add(".qoder-plugin/plugin.json")
    if expected_id == "codex":
        expected.update(name + "/agents/openai.yaml" for name in ENTRIES)
    _require(isinstance(artifacts, list) and sorted(artifacts) == sorted(expected)
             and sorted(projection.get("forms", [])) == (["plugin-bundle", "skill"] if plugin else ["skill"]),
             "incomplete projection: " + expected_id)
    writes = [(root, path + "/" + name) for name in artifacts]
    for target in _registry_targets(desc):
        key = _loc(target)
        _require(key == (root, namespace + "plugins/installed_plugins_v2.json")
                 and target.get("pluginKey") == "ai-workflow-hub@local", "invalid registry selector")
        writes.append(key)
    _require(sorted(_loc(t) for t in desc.get("writeSet", [])) == sorted(writes),
             "writeSet does not exactly match managed artifacts")
    rollback_ok = _loc(desc.get("rollbackSlot")) in {
        ("repo", "inbox/backup/harness-shell-vault/" + expected_id),
        ("repo", ".sunmao/backup/harness-shell-vault/" + expected_id),
    }
    _require(rollback_ok, "invalid rollback slot")
    allowed_shadow_prefixes = (namespace, expected_id + "/", ".trae-cn/") + tuple(
        "." + name + "/" for name in mapping)
    shadows = set()
    for item in desc.get("shadowPaths", []):
        _require(isinstance(item, dict) and item.get("root") in {"repo", "user-home"},
                 "invalid shadow location")
        location = _loc(item)
        shadows.add(location)
        root_name, name = location
        _require(_shadow_location_safe(root_name, name, allowed_shadow_prefixes),
                 "shadow outside allowed namespace")
    for check in desc.get("preflight", []):
        if isinstance(check, dict) and check.get("id") == "retire-shadows":
            paths = check.get("paths")
            _require(check.get("blocking") is True and isinstance(paths, list) and bool(paths),
                     "invalid shadow retirement scope")
            for item in paths:
                _require(isinstance(item, dict) and item.get("root") == "user-home",
                         "invalid shadow retirement scope")
                location = _loc(item)
                _require(location in shadows and location[0] == "user-home"
                         and _shadow_location_safe(location[0], location[1], allowed_shadow_prefixes),
                         "invalid shadow retirement scope")
    _require((desc.get("reload") or {}).get("hint") and (desc.get("activation") or {}).get("signal"),
             "missing reload or activation information")
    return desc


def _managed_locations(desc):
    locations = {_loc(_primary_target(desc))}
    locations.update(_loc(t) for t in desc.get("writeSet", []))
    return locations


def _overlaps(first, second):
    root_a, path_a = first
    root_b, path_b = second
    a = path_a.lower()
    b = path_b.lower()
    return root_a == root_b and (a == b or a.startswith(b + "/") or b.startswith(a + "/"))


def _check_cross_shell(found):
    shells = list(found.values())
    managed = [(desc["shellId"], location) for desc in shells
               for location in _managed_locations(desc)]
    for index, first in enumerate(shells):
        for second in shells[index + 1:]:
            if any(_overlaps(a, b) for a in _managed_locations(first)
                   for b in _managed_locations(second)):
                raise ProjectorError("VERSION_CONFLICT",
                                     "cross-shell write sets overlap: " + first["shellId"]
                                     + " / " + second["shellId"])
    for desc in shells:
        for item in desc.get("shadowPaths", []):
            shadow = _loc(item)
            for owner, location in managed:
                if owner != desc["shellId"] and _overlaps(shadow, location):
                    raise ProjectorError("VERSION_CONFLICT",
                                         "shadow overlaps managed target: " + desc["shellId"]
                                         + " -> " + owner)


def _descriptors():
    contract = _workspace_contract()
    doc = _client_map()
    order = _shell_order(doc)
    candidates = {}
    fallback = contract["fallbackRoot"]
    if fallback.is_dir():
        for path in sorted(fallback.glob("*.json")):
            candidates[path.stem] = path
    primary = contract["descriptorRoot"]
    if primary.is_dir():
        for path in sorted(primary.glob("*.json")):
            candidates[path.stem] = path
    found = {}
    for stem in sorted(candidates):
        path = candidates[stem]
        try:
            desc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectorError("VERSION_CONFLICT", "descriptor unreadable: " + path.name + ": " + str(exc))
        _validate_descriptor(desc, stem, doc)
        found[stem] = desc
    if set(found) != set(order):
        missing = sorted(set(order) - set(found))
        extra = sorted(set(found) - set(order))
        raise ProjectorError("VERSION_CONFLICT",
                             "descriptor set must exactly match mapped operable clients; missing=%s extra=%s"
                             % (missing, extra))
    _check_cross_shell(found)
    return [found[shell] for shell in order]


def _entry_of(path):
    parts = Path(path).as_posix().split("/")
    for name in ("wf", "wfa", "wfat"):
        if name in parts:
            return name
    return None


def _artifact_kind(path):
    name = Path(path).name
    if name == "SKILL.md":
        return "skill"
    if name == "plugin.json":
        return "plugin"
    if name == "openai.yaml":
        return "openai"
    raise ProjectorError("VERSION_CONFLICT", "unknown artifact kind: " + path)


def _render_skill(entry, platform, client, dispatch, source_text, source_sha,
                  renderer_sha, descriptor_sha):
    meta = ENTRIES[entry]
    lines = [
        "---",
        "name: " + entry,
        'description: "' + meta["description"] + '"',
        "---",
        "",
        "# " + entry + " 入口（生成物，勿手改）",
        "",
        "generated: true",
        "adapterSourceId: " + ADAPTER_ID,
        "platform: " + platform,
    ]
    if dispatch != "control-only" and client:
        lines.append("client: " + client)
    lines.extend([
        "dispatch: " + dispatch,
        "sourceSha256: " + source_sha,
        "coreRendererSha256: " + renderer_sha,
        "descriptorSha256: " + descriptor_sha,
        "rendererSha256: " + renderer_sha,
        "",
    ])
    if dispatch != "control-only" and client:
        lines.append("来源标记：`[client:" + client + "]`")
        lines.append("")
    if dispatch == "control-only":
        lines.extend(["本入口仅用于管理台只读核对，不提供任务派发。", "",
                      source_text.split("## 入口与派发", 1)[0].strip(), ""])
    else:
        hint = meta["command"] + " --end " + platform + " --project <id> --objective <任务>"
        if client:
            hint += " --client " + client
        lines.extend(["本入口参数：`" + hint + "`。", "", source_text.rstrip("\n"), ""])
    return "\n".join(lines)


def _render_plugin(desc):
    client = desc.get("client") or desc["shellId"]
    doc = {
        "name": "ai-workflow-hub",
        "displayName": "AI Workflow Hub (" + client + ")",
        "version": "1.3.0",
        "description": "统一的 /wf、/wfa、/wfat 入口；通过环境环桥执行。",
    }
    return json.dumps(doc, ensure_ascii=False, indent=2) + "\n"


def _render_openai(entry):
    meta = ENTRIES[entry]
    lines = [
        "interface:",
        '  display_name: "' + meta["display"] + '"',
        '  short_description: "' + meta["short"] + '"',
        '  default_prompt: "' + meta["prompt"] + '"',
    ]
    return "\n".join(lines) + "\n"


def _render_artifact(desc_like, artifact, source_text, source_sha, renderer_sha):
    kind = _artifact_kind(artifact)
    entry = _entry_of(artifact)
    if kind == "plugin":
        return _render_plugin(desc_like).encode("utf-8")
    if entry is None:
        raise ProjectorError("VERSION_CONFLICT", "artifact path lacks entry: " + artifact)
    if kind == "skill":
        text = _render_skill(entry, desc_like["platform"], desc_like.get("client"),
                             desc_like["dispatch"], source_text, source_sha, renderer_sha,
                             _descriptor_sha(desc_like))
        return text.encode("utf-8")
    return _render_openai(entry).encode("utf-8")


def _source_text():
    path = SOURCE_DIR / "entry-rules.md"
    if not path.is_file():
        raise ProjectorError("VERSION_CONFLICT", "source/entry-rules.md is missing")
    return path.read_text(encoding="utf-8")


def _resolve_root(root):
    if root == "repo":
        return _workspace_contract()["workspaceRoot"]
    if root == "user-home":
        return Path.home()
    raise ProjectorError("INVALID_REQUEST", "unsupported root: " + str(root))


def _within(base, name):
    base = base.resolve()
    path = base / _relative(name)
    _require(path.resolve() == path, "target crosses a link: " + name)
    return path


def _target_path(target):
    root, name = _loc(target)
    return _within(_resolve_root(root), name)


def _primary_target(desc):
    return next(t for t in desc["targets"] if t["role"] == "primary")


def _registry_targets(desc):
    return [t for t in desc["targets"] if t["role"] == "registry"]


def _expected_map(desc_like, source_text, source_sha, renderer_sha):
    primary = (desc_like.get("targets") and _primary_target(desc_like)) or desc_like
    if "targets" in desc_like:
        artifacts = desc_like["projection"]["artifacts"]
    else:
        artifacts = desc_like["artifacts"]
    result = {}
    for artifact in artifacts:
        result[artifact] = _render_artifact(desc_like, artifact, source_text, source_sha, renderer_sha)
    return result


def _estimate(text):
    cjk = len(CJK_RE.findall(text))
    return int(cjk * 1.1 + (len(text) - cjk) / 3.6)


def _split_frontmatter(text):
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[4:end], text[end + 5:]
    return "", text


def _budget_report(descriptors, source_text, source_sha, renderer_sha, include_am=True):
    agents = BASE / "AGENTS.md"
    if not agents.is_file():
        engine_agents = _workspace_contract()["engineRoot"] / "AGENTS.md"
        if engine_agents.is_file():
            agents = engine_agents
    _require(agents.is_file(), "AGENTS.md required to calculate resident context")
    agents_text = agents.read_text(encoding="utf-8-sig")
    shells = []
    hard_failures = []
    for desc in descriptors:
        front_total = 0
        bodies = []
        for entry in ("wf", "wfa", "wfat"):
            artifact = None
            for candidate in desc["projection"]["artifacts"]:
                if _artifact_kind(candidate) == "skill" and _entry_of(candidate) == entry:
                    artifact = candidate
                    break
            if artifact is None:
                raise ProjectorError("VERSION_CONFLICT", "missing skill artifact for " + desc["shellId"])
            text = _render_skill(entry, desc["platform"], desc.get("client"), desc["dispatch"],
                                 source_text, source_sha, renderer_sha, _descriptor_sha(desc))
            front, body = _split_frontmatter(text)
            front_tokens = _estimate(front)
            body_tokens = _estimate(body)
            front_total += front_tokens
            bodies.append({"entry": entry, "bodyTokens": body_tokens, "target": 400, "hard": 600,
                           "softExcess": max(0, body_tokens - 400)})
            if body_tokens > 600:
                hard_failures.append(desc["shellId"] + ":" + entry + ":body-hard-cap")
        resident = _estimate(agents_text) + front_total
        if resident > 1250:
            hard_failures.append(desc["shellId"] + ":resident-hard-cap")
        shells.append({"shellId": desc["shellId"], "residentTokens": resident, "residentTarget": 1000,
                       "residentHard": 1250, "residentSoftExcess": max(0, resident - 1000),
                       "skills": bodies})
    am_artifacts = []
    if include_am:
        am = _am_control()
        for entry in ("wf", "wfa", "wfat"):
            text = _render_skill(entry, am["platform"], None, "control-only",
                                 source_text, source_sha, renderer_sha, _descriptor_sha(am))
            _front, body = _split_frontmatter(text)
            tokens = _estimate(body)
            am_artifacts.append({"entry": entry, "bodyTokens": tokens, "target": 400, "hard": 600,
                                 "softExcess": max(0, tokens - 400)})
            if tokens > 600:
                hard_failures.append(am["shellId"] + ":" + entry + ":body-hard-cap")
    return {"schema": "harness-adapter-budget/v1", "estimator": "cjk-1.1-other-3.6-v1",
            "shells": shells, "architectureManager": am_artifacts,
            "failures": hard_failures, "pass": not hard_failures}


def _check_budget(descriptors, source_text, source_sha, renderer_sha, include_am=True):
    report = _budget_report(descriptors, source_text, source_sha, renderer_sha, include_am)
    if not report["pass"]:
        raise ProjectorError("CONTEXT_BUDGET_EXCEEDED", "budget hard cap exceeded: " + ",".join(report["failures"]))
    return report


IDENTITY_KEYS = ("sourceSha256", "rendererSha256")
REG_FIELDS = ("scope", "installPath", "version", "displayName")
RECEIPT_KEYS = {"shellId", "sourceSha256", "rendererSha256", "installedAt",
                "rollbackAvailable", "appliedTargets"}


def _json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def _read_bytes(path):
    if not path.exists():
        return None
    check_plain(path)
    _require(path.is_file(), "expected a file: " + path.name)
    return path.read_bytes()


def _digest(data):
    return _sha256_bytes(data) if data is not None else None


def _read_obj(data, description):
    try:
        doc = json.loads(data.decode("utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise ProjectorError("VERSION_CONFLICT", "invalid " + description) from exc
    _require(isinstance(doc, dict), "invalid " + description)
    return doc


def _id_pair(obj):
    return {key: obj.get(key) for key in IDENTITY_KEYS}


def _has_identity(obj):
    return all(isinstance(obj.get(key), str) and re.fullmatch("[a-f0-9]{64}", obj[key])
               for key in IDENTITY_KEYS)


def _targets(desc):
    return [{"root": t["root"], "path": t["path"]} for t in desc["targets"]]


def _receipt_path(shell_id):
    _require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", shell_id) is not None, "invalid receipt shell id")
    contract = _workspace_contract()
    rel = _relative(contract["receiptsRel"] + "/" + shell_id + ".json")
    return _within(contract["workspaceRoot"], rel)


def _legacy_receipt_path(desc):
    shell_id = desc["shellId"]
    relative = "." + shell_id + "/harness-adapters/receipt.json"
    try:
        if not _namespace_safe("user-home", relative):
            return None
        target = Path.home() / relative
        parent = target.parent.parent
        base = parent.resolve()
        if shell_id == "codex":
            alias = _target_path(_primary_target(desc)).parent.resolve()
            if base != Path.home().resolve() / parent.name and base != alias:
                return _within(alias, "harness-adapters/receipt.json")
        else:
            if base != Path.home().resolve() / parent.name:
                return None
        return _within(base, target.relative_to(parent).as_posix())
    except (ProjectorError, OSError, ValueError):
        return None


def _legacy_receipt_belongs(desc, receipt, identity=None):
    expected = identity or _identity()
    expected_pair = {"sourceSha256": expected["sourceSha256"],
                     "rendererSha256": expected["rendererSha256"]}
    if _id_pair(receipt) == expected_pair:
        return True
    for key in ("current", "previous"):
        try:
            snapshot = _read_slot(desc, key)
        except (ProjectorError, OSError, ValueError):
            continue
        if not snapshot:
            continue
        meta = snapshot[0]
        if _id_pair(meta) == _id_pair(receipt):
            recorded = meta.get("descriptorSha256")
            if recorded is None or recorded == _descriptor_sha(desc):
                return True
    return False


def _legacy_receipt(desc, identity=None):
    path = _legacy_receipt_path(desc)
    if path is None:
        return None
    try:
        data = _read_bytes(path)
    except (ProjectorError, OSError, ValueError):
        return None
    if data is None:
        return None
    try:
        receipt = _read_obj(data, "legacy receipt")
    except ProjectorError:
        return None
    if not (set(receipt) == RECEIPT_KEYS and receipt["shellId"] == desc["shellId"]
            and _has_identity(receipt) and type(receipt["rollbackAvailable"]) is bool
            and isinstance(receipt["installedAt"], str) and receipt["installedAt"]
            and receipt["appliedTargets"] == _targets(desc)):
        return None
    if not _legacy_receipt_belongs(desc, receipt, identity):
        return None
    return receipt


def _receipt(desc, identity=None):
    path = _receipt_path(desc["shellId"])
    data = _read_bytes(path)
    if data is not None:
        receipt = _read_obj(data, "local receipt")
        _require(set(receipt) == RECEIPT_KEYS and receipt["shellId"] == desc["shellId"]
                 and _has_identity(receipt) and type(receipt["rollbackAvailable"]) is bool
                 and isinstance(receipt["installedAt"], str) and receipt["installedAt"]
                 and receipt["appliedTargets"] == _targets(desc), "invalid receipt: " + desc["shellId"])
        return receipt, _digest(data)
    legacy = _legacy_receipt(desc, identity)
    if legacy is not None:
        return legacy, None
    return None, None


def _owner_path(shell_id):
    relative = "." + shell_id + "/harness-adapters/owner.json"
    _require(_namespace_safe("user-home", relative), "invalid owner root")
    target = Path.home() / relative
    shell_dir = target.parent.parent
    expected = Path.home().resolve() / ("." + shell_id)
    base = shell_dir.resolve()
    _require(base == expected, "invalid owner root")
    return _within(base, "harness-adapters/owner.json")


def _norm_workspace(value):
    raw = Path(value)
    try:
        raw = raw.resolve()
    except OSError:
        raw = Path(os.path.normpath(str(raw)))
    return os.path.normcase(str(raw))


def _user_home_touched(desc, retire):
    for target in desc.get("targets", []):
        if isinstance(target, dict) and target.get("root") == "user-home":
            return True
    for item in retire or []:
        if isinstance(item, dict) and item.get("root") == "user-home":
            return True
    return False


def _ownership_plan(desc, retire, take_ownership):
    if not _user_home_touched(desc, retire):
        return None
    path = _owner_path(desc["shellId"])
    prior = _read_bytes(path)
    workspace_root = str(_workspace_contract()["workspaceRoot"].resolve())
    current_key = os.path.normcase(workspace_root)
    owner = None
    if prior is not None:
        doc = _read_obj(prior, "host owner record")
        _require(set(doc) == {"schema", "workspaceRoot", "shellId"}
                 and doc.get("schema") == OWNER_SCHEMA
                 and isinstance(doc.get("workspaceRoot"), str) and bool(doc["workspaceRoot"])
                 and doc.get("shellId") == desc["shellId"], "invalid host owner record")
        same = _norm_workspace(doc["workspaceRoot"]) == current_key
        if not same and not take_ownership:
            raise ProjectorError(
                "WORKSPACE_OWNERSHIP_CONFLICT",
                "user-home path is owned by another workspace (%s); pass --take-ownership to override"
                % doc["workspaceRoot"],
            )
        if not same:
            owner = {"schema": OWNER_SCHEMA, "workspaceRoot": workspace_root, "shellId": desc["shellId"]}
    else:
        owner = {"schema": OWNER_SCHEMA, "workspaceRoot": workspace_root, "shellId": desc["shellId"]}
    return {"path": path, "bytes": _json_bytes(owner) if owner is not None else None, "prior": prior}


def _registry_doc(target):
    data = _read_bytes(_target_path(target))
    doc = _read_obj(data, "plugin registry") if data is not None else {"version": 2, "plugins": {}}
    _require(isinstance(doc.get("plugins"), dict), "missing plugin registry map")
    return doc, data


def _managed(doc, target):
    rows = doc["plugins"].get(target["pluginKey"])
    if rows is None and target["pluginKey"] not in doc["plugins"]:
        return None
    _require(isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict),
             "ambiguous managed plugin rows; resolve before installing")
    return {field: rows[0].get(field) for field in REG_FIELDS}


def _expected_registration(desc, artifacts):
    if not _registry_targets(desc):
        return None
    plugin = _read_obj(artifacts[".qoder-plugin/plugin.json"], "plugin metadata")
    _require(plugin.get("name") == "ai-workflow-hub" and plugin.get("displayName")
             and isinstance(plugin.get("version"), str), "plugin metadata mismatch")
    return {"scope": "user", "installPath": str(_target_path(_primary_target(desc))),
            "version": plugin["version"], "displayName": plugin["displayName"]}


def _fingerprint(path):
    if not path.exists():
        return None
    if path.is_file():
        return _digest(_read_bytes(path))
    return _digest(_json_bytes({p.relative_to(path).as_posix(): _sha256_file(p) for p in tree_files(path)}))


def _shadows(desc):
    rows = []
    for item in desc.get("shadowPaths", []):
        path = _target_path(item)
        row = dict(item, shellId=desc["shellId"], present=path.exists())
        if row["present"]:
            row["currentSha256"] = _fingerprint(path)
        rows.append(row)
    return rows


def _preflight(desc, shadows):
    hits = {_loc(row) for row in shadows if row["present"]}
    rows = []
    for item in desc.get("preflight", []):
        blocked = [":".join(_loc(entry)) for entry in item.get("paths", []) if _loc(entry) in hits]
        rows.append({"id": item["id"], "blocking": item.get("blocking") is True,
                     "ok": not blocked, "hits": blocked})
    return rows


def _known_previous(desc, actual, receipt, expected):
    """标签不能给自身背书。合法旧版必须与校验过的槽位逐字节一致。"""
    if not receipt or not all(actual.values()):
        return False
    del expected  # descriptor edits legitimately keep the core identity pair.
    for key in ("current", "previous"):
        try:
            snapshot = _read_slot(desc, key)
            if snapshot and _id_pair(snapshot[0]) == _id_pair(receipt) and snapshot[1] == actual:
                return True
        except (ProjectorError, ValueError, OSError):
            continue
    return False


def _coherent_legacy(actual, receipt, expected_identity):
    """已安装字节自洽地携带旧回执身份（含整包旧 rendererSha256）时按旧版处理。"""
    if not receipt:
        return False
    receipt_pair = _id_pair(receipt)
    if receipt_pair == expected_identity:
        return False
    skills = [name for name in actual if _artifact_kind(name) == "skill"]
    if not skills or any(actual[name] is None for name in skills):
        return False
    for name in skills:
        try:
            lines = actual[name].decode("utf-8").splitlines()
        except UnicodeError:
            return False
        if any(line.startswith("coreRendererSha256: ") or line.startswith("descriptorSha256: ")
               for line in lines):
            return False
        for field, value in receipt_pair.items():
            if not isinstance(value, str) or field + ": " + value not in lines:
                return False
    return True


def _legacy_rendered(actual, expected_identity):
    """旧投射格式（无 coreRendererSha256/descriptorSha256 行）一律按旧版处理。"""
    skills = [name for name in actual if _artifact_kind(name) == "skill"]
    if not skills:
        return False
    for name in skills:
        data = actual[name]
        if data is None:
            return False
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeError:
            return False
        if any(line.startswith("coreRendererSha256: ") or line.startswith("descriptorSha256: ")
               for line in lines):
            return False
        renderers = [line for line in lines if line.startswith("rendererSha256: ")]
        sources = [line for line in lines if line.startswith("sourceSha256: ")]
        if len(renderers) != 1 or len(sources) != 1:
            return False
        if renderers[0].split(": ", 1)[1] == expected_identity["rendererSha256"]:
            return False
    return True


def _inspect(desc, source_text, source_sha, renderer_sha, package_sha=None):
    control = desc.get("dispatch") == "control-only"
    shell = desc["shellId"]
    primary = desc if control else _primary_target(desc)
    registry = [] if control else _registry_targets(desc)
    identity = dict(sourceSha256=source_sha, rendererSha256=renderer_sha)
    receipt, receipt_sha = (None, None) if control else _receipt(desc, identity)
    expected = _expected_map(desc, source_text, source_sha, renderer_sha)
    location = _target_path(primary)
    actual = {name: _read_bytes(_within(location, name)) for name in expected}
    descriptor_sha = _descriptor_sha(desc)
    present = any(data is not None for data in actual.values())
    status = None
    if present:
        if actual == expected:
            status = "in-sync"
        elif (_known_previous(desc, actual, receipt, identity)
              or _coherent_legacy(actual, receipt, identity)
              or _legacy_rendered(actual, identity)):
            status = "stale-upstream"
        else:
            status = "local-tamper"
    row = dict(shellId=shell, root=primary["root"], path=primary["path"],
               role="control-only" if control else "primary", present=present,
               descriptorSha256=descriptor_sha)
    if status:
        row["status"] = status
    rows, diff = [row], []
    for name, data in actual.items():
        action = "create" if data is None else "noop" if data == expected[name] else "replace"
        diff.append({"path": name, "action": action, "role": "artifact",
                     "status": "missing" if data is None else "match" if action == "noop" else status,
                     "expectedSha256": _digest(expected[name]), "currentSha256": _digest(data)})
    for target in registry:
        desired = _expected_registration(desc, expected)
        try:
            current = _managed(_registry_doc(target)[0], target)
            current_sha = _digest(_json_bytes(current)) if current is not None else None
            reg_status = "in-sync" if current == desired else None if current is None else "local-tamper"
            if status == "stale-upstream" and current == _expected_registration(desc, actual):
                reg_status = "stale-upstream" if current != desired else "in-sync"
        except ProjectorError:
            current_sha = _fingerprint(_target_path(target))
            reg_status = "local-tamper"
        reg_row = dict(shellId=shell, root=target["root"], path=target["path"],
                       role="registry", present=reg_status is not None)
        if reg_status:
            reg_row["status"] = reg_status
        rows.append(reg_row)
        diff.append({"path": target["path"], "role": "registry", "pluginKey": target["pluginKey"],
                     "action": "noop" if reg_status == "in-sync" else "update",
                     "status": reg_status or "missing", "currentSha256": current_sha,
                     "expectedSha256": _digest(_json_bytes(desired))})
    shadows = _shadows(desc)
    if control:
        return rows, shadows, None, None
    statuses = [r.get("status") for r in rows]
    if all(v is None for v in statuses):
        overall = "absent"
    elif "local-tamper" in statuses or None in statuses:
        overall = "local-tamper"
    else:
        overall = "stale-upstream" if "stale-upstream" in statuses else "in-sync"
    preflight = _preflight(desc, shadows)
    preview = {"verb": "upgrade-apply", "shellId": shell, "to": identity,
               "coreRendererSha256": renderer_sha, "descriptorSha256": descriptor_sha,
               "packageSha256": package_sha,
               "from": dict(_id_pair(receipt or {}), status=overall, receiptSha256=receipt_sha),
               "targets": desc["targets"], "writeSet": desc["writeSet"], "diff": diff,
               "preflight": preflight, "shadows": [r for r in shadows if r["present"]],
               "reload": desc["reload"],
               "riskFlags": {"overwriteTamper": overall == "local-tamper",
                             "retireShadows": any(r["blocking"] and not r["ok"] for r in preflight)}}
    return rows, shadows, receipt, preview


def _descriptor_path(shell_id):
    contract = _workspace_contract()
    for directory in (contract["descriptorRoot"], contract["fallbackRoot"]):
        candidate = directory / (shell_id + ".json")
        if candidate.is_file():
            return candidate
    return None


def _descriptor(shell_id, doc=None):
    doc = doc or _client_map()
    if shell_id not in _shell_order(doc):
        raise ProjectorError("INVALID_REQUEST", "unknown shell: " + str(shell_id))
    path = _descriptor_path(shell_id)
    if path is None:
        raise ProjectorError("VERSION_CONFLICT", "descriptor missing: " + shell_id)
    try:
        desc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ProjectorError("VERSION_CONFLICT", "descriptor unreadable: " + shell_id + ": " + str(exc))
    _validate_descriptor(desc, shell_id, doc)
    return desc


def _normalize_only(only):
    if isinstance(only, str):
        only = [only]
    ids = []
    for item in only or []:
        for part in str(item).split(","):
            part = part.strip()
            if part and part not in ids:
                ids.append(part)
    if not ids:
        raise ProjectorError("INVALID_REQUEST", "--only requires at least one shell id")
    return ids


def validate(only=None):
    identity = _identity()
    source_sha, renderer_sha, package_sha = (identity["sourceSha256"], identity["rendererSha256"],
                                             identity["packageSha256"])
    text = _source_text()
    am = _am_control()
    if only is None:
        descriptors = _descriptors()
        targets = descriptors + [am]
        budget = _check_budget(descriptors, text, source_sha, renderer_sha)
        scope = [d["shellId"] for d in targets]
    else:
        scope = _normalize_only(only)
        doc = _client_map()
        descriptors = []
        include_am = False
        for shell_id in scope:
            if shell_id == am["shellId"]:
                include_am = True
                continue
            descriptors.append(_descriptor(shell_id, doc))
        if len(descriptors) > 1:
            _check_cross_shell({d["shellId"]: d for d in descriptors})
        budget = _check_budget(descriptors, text, source_sha, renderer_sha, include_am=include_am)
        targets = descriptors + ([am] if include_am else [])
    rows, shadows, receipts = [], [], {}
    for desc in targets:
        observed, hits, receipt, _ = _inspect(desc, text, source_sha, renderer_sha, package_sha)
        rows.extend(observed)
        shadows.extend(hits)
        if desc.get("dispatch") != "control-only":
            receipts[desc["shellId"]] = receipt
    ok = all(r.get("status") == "in-sync" if r["present"] else r["root"] != "repo" for r in rows)
    return {"ok": ok, "sourceSha256": source_sha, "rendererSha256": renderer_sha,
            "coreRendererSha256": renderer_sha, "packageSha256": package_sha, "scope": scope,
            "rows": rows, "shadows": shadows, "budget": budget,
            "descriptors": {d["shellId"]: d for d in targets}, "receipts": receipts}


def plan(shell_id):
    identity = _identity()
    source_sha, renderer_sha, package_sha = (identity["sourceSha256"], identity["rendererSha256"],
                                             identity["packageSha256"])
    desc = _descriptor(shell_id)
    text = _source_text()
    _check_budget([desc], text, source_sha, renderer_sha, include_am=False)
    return _inspect(desc, text, source_sha, renderer_sha, package_sha)[-1]


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _slot(desc, key):
    _require(key in ("current", "previous"), "invalid slot")
    return _within(_target_path(desc["rollbackSlot"]), key)


def _read_slot(desc, key):
    root = _slot(desc, key)
    if not root.exists():
        return None
    meta = _read_obj(_read_bytes(root / "slot.json") or b"", "vault slot")
    names = set(desc["projection"]["artifacts"])
    _require(meta.get("shellId") == desc["shellId"] and _has_identity(meta)
             and meta.get("installedAt") and meta.get("restoreHint")
             and isinstance(meta.get("artifacts"), dict) and set(meta["artifacts"]) == names
             and ("descriptorSha256" not in meta
                  or (isinstance(meta["descriptorSha256"], str)
                      and re.fullmatch("[a-f0-9]{64}", meta["descriptorSha256"]))),
             "incomplete vault slot: " + key)
    expected = {"artifacts/" + name for name in names} | {"slot.json"}
    _require({p.relative_to(root).as_posix() for p in tree_files(root)} == expected,
             "unexpected file set in vault: " + key)
    artifacts = {}
    for name in names:
        data = (root / "artifacts" / name).read_bytes()
        _require(_digest(data) == meta["artifacts"][name], "slot digest mismatch: " + name)
        if _artifact_kind(name) == "skill":
            body = data.decode("utf-8").splitlines()
            fields = dict(_id_pair(meta), platform=desc["platform"],
                          dispatch=desc["dispatch"], adapterSourceId=ADAPTER_ID,
                          generated="true")
            if "descriptorSha256" in meta:
                fields["descriptorSha256"] = meta["descriptorSha256"]
            for field, value in fields.items():
                _require(field + ": " + value in body, "slot identity mismatch: " + name)
            has_client_line = any(line.startswith("client: ") for line in body)
            _require("name: " + _entry_of(name) in body and
                     (not has_client_line or "client: " + str(desc.get("client", "")) in body),
                     "slot entry mismatch: " + name)
        artifacts[name] = data
    entry = meta.get("registryEntry")
    if _registry_targets(desc):
        reg = _registry_targets(desc)[0]
        # 首批槽的条目只保存四个字段。scope 固定为 user，由原格式的恢复逻辑保证。
        _require(isinstance(entry, dict) and entry.get("key") == reg["pluginKey"]
                 and dict({"scope": "user"}, **{k: v for k, v in entry.items() if k != "key"})
                 == _expected_registration(desc, artifacts), "slot registration mismatch")
    else:
        _require(entry is None, "unexpected slot registration")
    return meta, artifacts


def _metadata(desc, identity, artifacts):
    entry = _expected_registration(desc, artifacts)
    if entry:
        entry["key"] = _registry_targets(desc)[0]["pluginKey"]
    return dict(identity, shellId=desc["shellId"], installedAt=_now(), registryEntry=entry,
                descriptorSha256=_descriptor_sha(desc),
                restoreHint="按原字节还原本壳产物，注册表只合并受管条目。",
                artifacts={name: _digest(data) for name, data in artifacts.items()})


def _save_slot(tx, desc, key, snapshot):
    path = _slot(desc, key)
    meta, artifacts = snapshot
    temp = tx.sibling(path)
    for name, data in artifacts.items():
        output = temp / "artifacts" / name
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        _require(_sha256_file(output) == meta["artifacts"][name], "slot staging mismatch")
    (temp / "slot.json").write_bytes(_json_bytes(meta))
    tx.replace(path, temp)
    _require(_read_slot(desc, key) == snapshot, "slot readback failed")


def _compare_file(path, prior):
    _require(_read_bytes(path) == prior, "target changed after preview: " + path.name)


def _edit_registration(tx, desc, artifacts, preview):
    for target in _registry_targets(desc):
        path = _target_path(target)
        doc, data = _registry_doc(target)
        key = target["pluginKey"]
        old = _managed(doc, target)
        desired = _expected_registration(desc, artifacts)
        if preview:
            diff = next(item for item in preview["diff"] if item["role"] == "registry")
            _require((_digest(_json_bytes(old)) if old is not None else None) == diff["currentSha256"],
                     "managed registration changed after preview")
        if old == desired:
            return
        entry = dict(doc["plugins"][key][0]) if old is not None else {}
        entry.update(desired)
        entry.setdefault("installedAt", _now())
        entry["lastUpdated"] = _now()
        doc["plugins"][key] = [entry]
        published = _json_bytes(doc)

        def restore(current, prior):
            # 若宿主同时写入其他插件，保留当前文档，只还原本壳四个受管字段。
            now, raw = _registry_doc(target)
            if raw == published:
                return False
            _require(_managed(now, target) == desired, "managed registration changed during restore")
            if old is None:
                now["plugins"].pop(key)
            else:
                original = _read_obj(data, "original registration")["plugins"][key][0]
                record = now["plugins"][key][0]
                for field in REG_FIELDS + ("installedAt", "lastUpdated"):
                    if field in original:
                        record[field] = original[field]
                    else:
                        record.pop(field, None)
            staged = tx.sibling(current)
            staged.write_bytes(_json_bytes(now))
            _compare_file(current, raw)
            os.replace(staged, current)
            return True

        tx.write(path, published, undo=restore, check=lambda: _compare_file(path, data))


def _guard_writes(desc, retire, rolling_back, owner_path=None):
    """只把本壳已核对的写集、获批遮蔽项和记账位置交给内核写门。"""
    kernel = _workspace_contract()["engineRoot"] / "tool" / "wf-kernel" / "kernel.py"
    if not kernel.is_file():
        kernel = BASE / "tool" / "wf-kernel" / "kernel.py"
    _require(kernel.is_file(), "kernel guard is unavailable")
    allowed = [_target_path(t) for t in desc["writeSet"]] + [_receipt_path(desc["shellId"])]
    if owner_path is not None:
        allowed.append(owner_path)
    if not rolling_back:
        allowed.extend(_slot(desc, key) for key in ("current", "previous"))
    allowed.extend(_target_path(row) for row in retire)
    policy = {"writeRoots": [str(p) for p in allowed], "readOnlyEnvironments": []}
    with tempfile.TemporaryDirectory(prefix="harness-guard-") as tmp:
        spec = Path(tmp) / "approved.json"
        spec.write_bytes(_json_bytes(policy))
        for target in allowed:
            result = subprocess.run([sys.executable, "-B", str(kernel), "guard", "--path",
                                     str(target), "--policy", str(spec)], cwd=str(BASE),
                                    capture_output=True, encoding="utf-8", timeout=20)
            _require(result.returncode == 0 and json.loads(result.stdout).get("verdict") == "ALLOWED",
                     "write refused: " + target.name)


def _switch_units(tx, desc, artifacts, preview):
    root = _target_path(_primary_target(desc))
    bundle = bool(_registry_targets(desc))
    units = [root] if bundle else [root / name for name in ENTRIES]
    for unit in units:
        paths = {name: data for name, data in artifacts.items()
                 if unit == root or name.startswith(unit.name + "/")}
        current = {name: _read_bytes(_within(root, name)) for name in paths}
        if preview:
            seen = {d["path"]: d.get("currentSha256") for d in preview["diff"] if d["role"] == "artifact"}
            _require(all(_digest(data) == seen[name] for name, data in current.items()),
                     "artifact changed during apply")
        if current == paths:
            continue
        before = _fingerprint(unit)
        staged = tx.sibling(unit)
        if unit.exists():
            _require(unit.is_dir(), "target is not a skill directory")
            shutil.copytree(unit, staged, copy_function=shutil.copyfile)
        else:
            staged.mkdir()
        for name, data in paths.items():
            candidate = staged / (root / name).relative_to(unit)
            candidate.parent.mkdir(parents=True, exist_ok=True)
            candidate.write_bytes(data)
            _require(candidate.read_bytes() == data, "staged byte mismatch: " + name)
        _require(_fingerprint(unit) == before, "target changed while staging")
        tx.replace(unit, staged)


def _verify_installed(desc, artifacts):
    root = _target_path(_primary_target(desc))
    for name, data in artifacts.items():
        _require(_read_bytes(_within(root, name)) == data, "post-write mismatch: " + name)
    for target in _registry_targets(desc):
        _require(_managed(_registry_doc(target)[0], target) == _expected_registration(desc, artifacts),
                 "post-write registration mismatch")


def _write_receipt(tx, desc, identity, rollback_available, prior_digest):
    receipt = {"shellId": desc["shellId"], **identity, "installedAt": _now(),
               "rollbackAvailable": rollback_available, "appliedTargets": _targets(desc)}
    path = _receipt_path(desc["shellId"])
    prior = _read_bytes(path)
    _require(_digest(prior) == prior_digest, "receipt changed after preview")
    if prior and dict(_read_obj(prior, "receipt"), installedAt=receipt["installedAt"]) == receipt:
        return _read_obj(prior, "receipt")
    tx.write(path, _json_bytes(receipt), check=lambda: _compare_file(path, prior))
    _require(_receipt(desc, {"sourceSha256": identity["sourceSha256"],
                             "rendererSha256": identity["rendererSha256"]})[0] == receipt,
             "receipt readback mismatch")
    return receipt


def _approved_preview(args):
    if sys.stdin is None or sys.stdin.isatty():
        raise ProjectorError("VERSION_CONFLICT", "original preview is required on stdin")
    try:
        data = json.loads(sys.stdin.read(4 * 1024 * 1024 + 1))
    except ValueError as exc:
        raise ProjectorError("VERSION_CONFLICT", "original preview missing or invalid") from exc
    _require(isinstance(data, dict), "invalid preview type")
    envelope = data if data.get("schema") == "ai-bridge-result/v1" else None
    if envelope is not None:
        _require(envelope.get("command") == "upgrade-check", "wrong preview envelope")
        data = envelope.get("machine")
    _require(isinstance(data, dict), "invalid preview machine")
    _require(data.pop("command", "upgrade-check") == "upgrade-check", "wrong preview command")
    current = plan(args.shell)
    # The bridge exposes the exact diff on a local-tamper refusal. Only its
    # transport fields are removed before the complete byte-for-byte comparison.
    if data.get("ok") is False:
        error = data.get("error")
        _require((envelope is None or envelope.get("ok") is False)
                 and isinstance(error, dict) and error.get("code") == "VERSION_CONFLICT"
                 and "reason" not in error and current["riskFlags"]["overwriteTamper"]
                 and args.overwrite_tamper, "local-tamper requires --overwrite-tamper")
        del data["ok"], data["error"]
    elif envelope is not None:
        _require(envelope.get("ok") is True, "wrong preview envelope")
    _require(_json_bytes(data) == _json_bytes(current), "preview changed; re-preview and approve again")
    _require(current["to"] == {"sourceSha256": args.source, "rendererSha256": args.renderer},
             "full source/renderer identity required; re-preview")
    if current["riskFlags"]["overwriteTamper"]:
        _require(args.overwrite_tamper, "local-tamper requires --overwrite-tamper")
    if current["riskFlags"]["retireShadows"]:
        _require(args.retire_shadows, "blocking shadows require --retire-shadows")
    return current


def _install(args):
    desc = _descriptor(args.shell)
    if args.rollback:
        if args.source or args.renderer or args.overwrite_tamper or args.retire_shadows:
            raise ProjectorError("INVALID_REQUEST", "rollback accepts only --shell and --rollback")
        _identity()
        preview = None
        snapshot = _read_slot(desc, "previous")
        _require(snapshot, "rollback slot unavailable: no previous shell")
        meta, artifacts = snapshot
        identity = _id_pair(meta)
        _, prior_sha = _receipt(desc)
        retire = []
        previous = snapshot
        current = None
    else:
        preview = _approved_preview(args)
        identity = preview["to"]
        preview_descriptor = preview.get("descriptorSha256")
        prior_sha = preview["from"]["receiptSha256"]
        expected = _expected_map(desc, _source_text(), identity["sourceSha256"], identity["rendererSha256"])
        artifacts = expected
        current, previous = (_read_slot(desc, name) for name in ("current", "previous"))
        _require(current or not previous, "vault current is missing; recover before upgrade")
        blocked = {hit for check in preview["preflight"] if check["blocking"] for hit in check["hits"]}
        retire = [r for r in preview["shadows"] if ":".join(_loc(r)) in blocked]
    owner_plan = _ownership_plan(desc, retire, bool(getattr(args, "take_ownership", False)))
    _guard_writes(desc, retire, args.rollback,
                  owner_path=owner_plan["path"] if owner_plan and owner_plan["bytes"] is not None else None)
    if preview:
        _require(plan(args.shell) == preview, "disk changed after guard; re-preview")
    with Journal() as tx:
        if owner_plan is not None and owner_plan["bytes"] is not None:
            owner_path = owner_plan["path"]
            owner_prior = owner_plan["prior"]
            tx.write(owner_path, owner_plan["bytes"],
                     check=lambda: _compare_file(owner_path, owner_prior))
        for shadow in retire:
            path = _target_path(shadow)
            _require(_fingerprint(path) == shadow["currentSha256"], "shadow changed after preview")
            tx.replace(path, None)
        _switch_units(tx, desc, artifacts, preview)
        _edit_registration(tx, desc, artifacts, preview)
        _verify_installed(desc, artifacts)
        if not args.rollback:
            _require(not any(not r["ok"] and r["blocking"] for r in _preflight(desc, _shadows(desc))),
                     "blocking shadow reappeared")
            now = _identity()
            _require(now["sourceSha256"] == args.source and now["rendererSha256"] == args.renderer,
                     "adapter changed during apply")
            _require(preview_descriptor in (None, _descriptor_sha(desc)),
                     "descriptor changed during apply")
            _require(_read_slot(desc, "current") == current and _read_slot(desc, "previous") == previous,
                     "vault changed during apply")
            if current is None or _id_pair(current[0]) != identity or current[1] != artifacts:
                if current:
                    _save_slot(tx, desc, "previous", current)
                    previous = current
                _save_slot(tx, desc, "current", (_metadata(desc, identity, artifacts), artifacts))
        else:
            _require(_read_slot(desc, "previous") == snapshot, "rollback slot changed during restore")
        receipt = _write_receipt(tx, desc, identity, previous is not None, prior_sha)
        _verify_installed(desc, artifacts)
        now = _identity()
        same = (now["sourceSha256"] == identity["sourceSha256"]
                and now["rendererSha256"] == identity["rendererSha256"])
        if same and args.rollback:
            meta_descriptor = snapshot[0].get("descriptorSha256")
            if meta_descriptor is not None and meta_descriptor != _descriptor_sha(desc):
                same = False
        elif same and preview_descriptor is not None and preview_descriptor != _descriptor_sha(desc):
            same = False
        status = "in-sync" if same else "stale-upstream"
        _require(args.rollback or status == "in-sync", "adapter changed before completion")
    return {"ok": True, "shellId": args.shell, "rollback": args.rollback, "receipt": receipt,
            "appliedTargets": receipt["appliedTargets"], "reload": desc["reload"],
            "status": status, "warnings": tx.warnings}


def render(shell_id):
    identity = _identity()
    source_sha, renderer_sha, package_sha = (identity["sourceSha256"], identity["rendererSha256"],
                                             identity["packageSha256"])
    am = _am_control()
    source_text = _source_text()
    if shell_id == am["shellId"]:
        desc = am
        descriptors = []
        include_am = True
    else:
        desc = _descriptor(shell_id)
        descriptors = [desc]
        include_am = False
    _check_budget(descriptors, source_text, source_sha, renderer_sha, include_am=include_am)
    expected = _expected_map(desc, source_text, source_sha, renderer_sha)
    if shell_id == am["shellId"]:
        target_info = {"root": am["root"], "path": am["path"]}
    else:
        primary = _primary_target(desc)
        target_info = {"root": primary["root"], "path": primary["path"]}
    rows = []
    for name, data in expected.items():
        rows.append({"path": name, "sha256": _sha256_bytes(data), "bytes": len(data),
                     "content": data.decode("utf-8")})
    return {"ok": True, "shellId": shell_id, "sourceSha256": source_sha,
            "rendererSha256": renderer_sha, "coreRendererSha256": renderer_sha,
            "descriptorSha256": _descriptor_sha(desc), "packageSha256": package_sha,
            "target": target_info, "artifacts": rows}


def main(argv=None):
    global BASE
    parser = argparse.ArgumentParser(prog="projector.py")
    parser.add_argument("--workspace", default=None,
                        help="Sunmao workspace directory (overrides SUNMAO_WORKSPACE)")
    sub = parser.add_subparsers(dest="command", required=True)
    validate_p = sub.add_parser("validate")
    validate_p.add_argument("--only", action="append", default=None)
    budget_p = sub.add_parser("budget")
    budget_p.set_defaults(command="budget")
    plan_p = sub.add_parser("plan")
    plan_p.add_argument("--shell", required=True)
    apply_p = sub.add_parser("apply")
    apply_p.add_argument("--shell", required=True)
    apply_p.add_argument("--source", default=None)
    apply_p.add_argument("--renderer", default=None)
    apply_p.add_argument("--overwrite-tamper", action="store_true")
    apply_p.add_argument("--retire-shadows", action="store_true")
    apply_p.add_argument("--take-ownership", action="store_true")
    apply_p.add_argument("--rollback", action="store_true")
    render_p = sub.add_parser("render")
    render_p.add_argument("--shell", required=True)
    try:
        args = parser.parse_args(argv)
        if getattr(args, "workspace", None):
            os.environ["SUNMAO_WORKSPACE"] = args.workspace
            ws_root = _workspace_env_root()
            _load_workspace_contract(ws_root)
            BASE = ws_root
        if args.command == "validate":
            result = validate(args.only)
        elif args.command == "budget":
            identity = _identity()
            descriptors = _descriptors()
            result = _budget_report(descriptors, _source_text(), identity["sourceSha256"],
                                    identity["rendererSha256"])
        elif args.command == "plan":
            result = plan(args.shell)
        elif args.command == "render":
            result = render(args.shell)
        else:
            result = _install(args)
        _emit(result)
        return 0 if result.get("ok", True) else 1
    except ProjectorError as exc:
        _emit({"ok": False, "error": {"code": exc.code, "message": exc.message}})
        return 2
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    except Exception as exc:  # noqa: BLE001
        _emit({"ok": False, "error": {"code": "INTERNAL_ERROR", "message": str(exc)[:220]}})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
