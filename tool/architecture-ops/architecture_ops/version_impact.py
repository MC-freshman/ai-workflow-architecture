"""Reverse-dependency impact for a resource@version (read-only).

Answers "who pins X?" so a release can check closure before publishing (agent tool-lock
entries that reference the target). Pure static scan; no writes.

Map 3 / 1A: the resource model is flat. A resource root is the resource directory itself
(`tool/<id>`, `tool/skills/<id>`, `tool/packs/<id>`, `agent/<id>`); its manifest.json version
is a label only. No current.json is read and no versions/<semver> directory is required.

  python -B -m architecture_ops.version_impact --config CFG --kind workflow --id ID --version VER
"""
import argparse
import json
import sys
from pathlib import Path


def _load(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True); ap.add_argument("--kind", required=True)
    ap.add_argument("--id", required=True); ap.add_argument("--version")
    args = ap.parse_args()
    cfg = _load(args.config)
    agent = Path(cfg["agentRoot"])
    hits = []
    for ad in sorted(p for p in agent.iterdir() if p.is_dir()):
        lock = ad / "tool-lock.json"
        manifest_path = ad / "manifest.json"
        if manifest_path.is_file():
            try:
                lock_name = _load(manifest_path).get("toolLock") or "tool-lock.json"
                lock = ad / str(lock_name)
            except Exception:
                pass
        if lock.is_file():
            data = _load(lock)
            if args.id in (data.get("workflows") or {}):
                pinned = data["workflows"][args.id]
                if args.version is None or pinned == args.version:
                    hits.append({"agent": ad.name, "pins": {args.id: pinned}, "exact": True})
    print(json.dumps({"schema": "ai-version-impact/v1", "target": "%s:%s@%s" % (args.kind, args.id, args.version or "*"),
                      "reverseDependencies": hits, "note": "Agent tool-lock pins are exact labels; a release that changes a pinned target must be paired with a new agent release, not auto-followed."},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()


# ---------------------------------------------------------------------------
# Map 2 P5 (append-only): read-only active-surface graph helpers shared with
# architecture_ops.publish. The ai-version-impact/v1 command above is unchanged.
# Map 3 / 1A flattened these helpers onto resource roots (no pointer / versions).
# ---------------------------------------------------------------------------
import re

SURFACE_KINDS = ("workflow", "agent", "skill", "pack", "tool")
VERSION_RE = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
SAFE_RELATIVE_RE = re.compile(r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$")
DEPENDENCY_SECTIONS = (("workflows", "workflow"), ("skills", "skill"), ("packs", "pack"))
CATALOG_SCHEMAS = ("ai-skill-catalog/v1", "ai-skill-registry/v1")
TOOL_LOCK_SCHEMAS = ("ai-tool-lock/v1", "ai-tool-lock/v2")


class ScanError(Exception):
    """A release byte or a declared dependency could not be read (fail-closed)."""


def is_safe_ident(ident):
    """Reject anything that could escape the resource root; ids stay opaque otherwise."""
    return (isinstance(ident, str) and bool(ident) and not ident.startswith(".")
            and "/" not in ident and "\\" not in ident and ":" not in ident and ".." not in ident)


def safe_child(base, relative):
    if not isinstance(relative, str) or not SAFE_RELATIVE_RE.fullmatch(relative) or ".." in relative.split("/"):
        raise ScanError("unsafe relative path: " + str(relative))
    return Path(base) / relative


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ScanError("cannot read JSON: " + str(path)) from exc


def resource_base(kind, ident, tool_root, agent_root):
    """Resource root exactly as repo-lint resolves it."""
    if kind not in SURFACE_KINDS or not is_safe_ident(ident):
        raise ScanError("invalid resource identity: %s:%s" % (kind, ident))
    root = Path(agent_root) if kind == "agent" else Path(tool_root)
    relative = ident if kind in ("agent", "workflow", "tool") else kind + "s/" + ident
    return root / relative


def read_resource_version(base):
    """Version label of one flat resource root; None when its manifest is missing or unusable.

    The label comes from `<root>/manifest.json`. It is an identity label only: callers never
    build a `versions/<label>` path from it (Map 3 / 1A flat resource model).
    """
    path = Path(base) / "manifest.json"
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return version if isinstance(version, str) and VERSION_RE.fullmatch(version) else None


def _entries(value):
    """Normalize a lock/dependency section into (id, version-or-None) pairs."""
    if value is None:
        return []
    if isinstance(value, dict):
        return list(value.items())
    if isinstance(value, list):
        pairs = []
        for item in value:
            if isinstance(item, str):
                ident, sep, version = item.rpartition("@")
                pairs.append((ident if sep else item, version if sep else None))
            elif isinstance(item, dict):
                pairs.append((item.get("id"), item.get("version")))
            else:
                raise ScanError("dependency entry has an unsupported shape")
        return pairs
    raise ScanError("dependency section has an unsupported shape")


def node_edges(kind, ident, version, tool_root, agent_root):
    """Declared exact edges of one resource root (tool-lock / manifest dependencies / peer-lock).

    `version` is the manifest label the caller read from the same root; it is recorded on the
    edges but never turned into a `versions/<v>` path.
    """
    release = resource_base(kind, ident, tool_root, agent_root)
    manifest_path = release / "manifest.json"
    if not manifest_path.is_file():
        raise ScanError("release manifest is missing: " + str(manifest_path))
    manifest = load_json(manifest_path)
    if not isinstance(manifest, dict):
        raise ScanError("release manifest is not an object: " + str(manifest_path))
    source = {"fromKind": kind, "fromId": ident, "fromVersion": str(version)}
    edges, floating = [], []

    def collect(value, edge_type, target_kind):
        for dep_id, dep_version in _entries(value):
            if not is_safe_ident(dep_id):
                raise ScanError("dependency id is invalid in %s:%s@%s" % (kind, ident, version))
            if isinstance(dep_version, str) and VERSION_RE.fullmatch(dep_version):
                edges.append(dict(source, toKind=target_kind, toId=dep_id, toVersion=dep_version, edge=edge_type))
            else:
                floating.append(dict(source, toKind=target_kind, toId=dep_id, declared=dep_version, edge=edge_type))

    dependencies = manifest.get("dependencies")
    if dependencies is not None:
        if not isinstance(dependencies, dict):
            raise ScanError("manifest dependencies must be an object: " + str(manifest_path))
        for section, target_kind in DEPENDENCY_SECTIONS:
            collect(dependencies.get(section), "manifest-dependencies", target_kind)
    if kind == "agent":
        lock_name = manifest.get("toolLock") or "tool-lock.json"
        lock_path = safe_child(release, lock_name)
        if not lock_path.is_file():
            raise ScanError("agent tool lock is missing: " + str(lock_path))
        lock = load_json(lock_path)
        if not isinstance(lock, dict) or lock.get("schema") not in TOOL_LOCK_SCHEMAS:
            raise ScanError("unsupported tool lock schema: " + str(lock_path))
        for section, target_kind in DEPENDENCY_SECTIONS:
            collect(lock.get(section), "tool-lock", target_kind)
        peer_name = manifest.get("peerLock")          # only a manifest-declared peerLock is read
        if peer_name:
            peer_path = safe_child(release, peer_name)
            if not peer_path.is_file():
                raise ScanError("declared peer lock is missing: " + str(peer_path))
            peer = load_json(peer_path)
            if not isinstance(peer, dict) or peer.get("schema") != "ai-peer-lock/v1" or not isinstance(peer.get("peers"), dict):
                raise ScanError("unsupported peer lock schema: " + str(peer_path))
            collect(peer.get("peers"), "peer-lock", "agent")
    edges.sort(key=lambda item: (item["toKind"], item["toId"], item["toVersion"], item["edge"]))
    floating.sort(key=lambda item: (item["toKind"], item["toId"], item["edge"]))
    return {"release": release, "manifest": manifest, "edges": edges, "floating": floating}


def _registry_entries(registry, section, source):
    entries = registry.get(section, [])
    if not isinstance(entries, list):
        raise ScanError("registry section is not an array: %s (%s)" % (section, source))
    result = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ScanError("registry entry is not an object: %s (%s)" % (section, source))
        if entry.get("enabled") is False:
            continue
        if not is_safe_ident(entry.get("id")):
            raise ScanError("registry entry has an invalid id: %s (%s)" % (section, source))
        result.append(entry)
    return result


def _surface_node(kind, ident, tool_root, agent_root):
    base = resource_base(kind, ident, tool_root, agent_root)
    return {"kind": kind, "id": ident, "version": read_resource_version(base), "base": base}


def active_surface(tool_root, agent_root):
    """Enabled registry entries at their resource-root manifest label (skills expanded from catalogs)."""
    tool_root, agent_root = Path(tool_root), Path(agent_root)
    nodes = []
    tool_registry_path = tool_root / "registry.json"
    if not tool_registry_path.is_file():
        raise ScanError("tool registry is missing: " + str(tool_registry_path))
    tool_registry = load_json(tool_registry_path)
    if not isinstance(tool_registry, dict):
        raise ScanError("tool registry is not an object: " + str(tool_registry_path))
    for section, kind in (("workflows", "workflow"), ("packs", "pack")):
        for entry in _registry_entries(tool_registry, section, tool_registry_path):
            nodes.append(_surface_node(kind, entry["id"], tool_root, agent_root))
    for entry in _registry_entries(tool_registry, "skills", tool_registry_path):
        if entry.get("kind") != "skill-catalog":
            nodes.append(_surface_node("skill", entry["id"], tool_root, agent_root))
            continue
        catalog_path = safe_child(tool_root, entry.get("path"))
        if not catalog_path.is_file():
            raise ScanError("skill catalog is missing: " + str(catalog_path))
        catalog = load_json(catalog_path)
        if (not isinstance(catalog, dict) or catalog.get("schema") not in CATALOG_SCHEMAS
                or not isinstance(catalog.get("skills"), list)):
            raise ScanError("skill catalog schema is invalid: " + str(catalog_path))
        for skill in catalog["skills"]:
            if not isinstance(skill, dict) or skill.get("enabled") is False:
                continue
            if not is_safe_ident(skill.get("id")):
                raise ScanError("skill catalog entry has an invalid id: " + str(catalog_path))
            nodes.append(_surface_node("skill", skill["id"], tool_root, agent_root))
    for section in ("tools", "governance", "contracts"):
        for entry in _registry_entries(tool_registry, section, tool_registry_path):
            nodes.append(_surface_node("tool", entry["id"], tool_root, agent_root))
    agent_registry_path = agent_root / "registry.json"
    if not agent_registry_path.is_file():
        raise ScanError("agent registry is missing: " + str(agent_registry_path))
    agent_registry = load_json(agent_registry_path)
    if not isinstance(agent_registry, dict):
        raise ScanError("agent registry is not an object: " + str(agent_registry_path))
    for entry in _registry_entries(agent_registry, "agents", agent_registry_path):
        nodes.append(_surface_node("agent", entry["id"], tool_root, agent_root))
    return nodes


def collect_edges(tool_root, agent_root):
    """Edges declared by the active surface only (resource roots, no history scan)."""
    nodes = active_surface(tool_root, agent_root)
    edges, floating, unreadable, read = [], [], [], []
    for node in nodes:
        if node["version"] is None:
            unreadable.append("%s:%s: resource root manifest is missing or has no version label"
                              % (node["kind"], node["id"]))
            continue
        try:
            result = node_edges(node["kind"], node["id"], node["version"], tool_root, agent_root)
        except ScanError as exc:
            unreadable.append("%s:%s@%s: %s" % (node["kind"], node["id"], node["version"], exc))
            continue
        edges.extend(result["edges"])
        floating.extend(result["floating"])
        read.append(str(result["release"]))
    return {"nodes": nodes, "edges": edges, "floating": floating, "unreadable": unreadable, "read": read}


def count_resource_roots(tool_root, agent_root):
    """Resource roots that carry a manifest.json: tool/<id>, tool/skills/<id>, tool/packs/<id>, agent/<id>.

    Directory shape only; no manifest, pointer or checksum file is read. Replaces the Map 2
    `count_version_dirs` statistic now that a resource has one root instead of version dirs.
    """
    total = 0
    for base in (Path(tool_root), Path(tool_root) / "skills", Path(tool_root) / "packs", Path(agent_root)):
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_dir() and (entry / "manifest.json").is_file():
                    total += 1
            except OSError:
                continue
    return total
