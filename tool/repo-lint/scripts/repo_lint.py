#!/usr/bin/env python3
"""Read-only registry lint. No imports or execution from inspected releases."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import sys
import stat
from collections import OrderedDict
from copy import deepcopy
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any, Optional

import jsonschema
import yaml

VERSION = '0.11.0'
ID = re.compile(r'^[a-z0-9][a-z0-9._-]*$')
SEMVER = re.compile(r'^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$')
KINDS = {'workflows': 'workflow', 'agents': 'agent', 'skills': 'skill', 'packs': 'pack'}
# Map 3 / 1A (flat resource model): tool/engine candidates live in their own registry
# sections and resolve to a resource root (tool/<id>) carrying manifest.json + SHA256SUMS.
TOOL_SECTIONS = {'tools': 'ai-tool-pointer/v1', 'governance': 'ai-governance-pointer/v1'}
# Profiles the pinned runner honours declaratively; anything else must live outside
# the lock (policies) until engine 0.6.0 makes profile sets declarative.
SUPPORTED_PROFILES = {'renderer': 'matplotlib-adapter-first'}
SCHEMAS = {'workflow': {'ai-workflow/v1', 'ai-workflow/v2', 'ai-workflow/v2.1'},
           'agent': {'ai-agent/v1', 'ai-agent/v2'}, 'skill': {'ai-skill/v1'}, 'pack': {'ai-pack/v1'},
           'tool': {'ai-tool/v1', 'ai-governance-tool/v1'}}
EXEC_SUFFIXES = {'.py', '.ps1', '.js', '.mjs', '.cmd', '.bat', '.sh', '.exe'}
CACHE_NAMES = {'__pycache__', 'node_modules', '.venv', '.pytest_cache', '.mypy_cache', '.cache'}
MAX_METADATA_BYTES = 8 * 1024 * 1024

# ---------------------------------------------------------------------------
# R17 — the prompt-injection budget (3.3.0 P1).
#
# Every prompt stage re-delivers the whole payload (agent prompt + policies + every injected Skill
# document + the stage anchor), and a repair attempt re-delivers it again, so what occupies the
# context window is the cumulative total, not one stage. Two engine behaviours decide that total and
# neither is visible from a workflow document: a Pack's member Skills join the set unconditionally
# (engine.declared_context folds them into execution.contextSkills), and a scenario that names no
# Skills falls back to every Skill the Workflow declares. Both are detected here.
# ---------------------------------------------------------------------------
WINDOW_PROFILES = {'256k': 256_000, '1m': 1_000_000}
DEFAULT_WINDOW_PROFILE = '256k'
# A quarter of the window is the most any run's delivered Skill context may hold; the rest has to
# carry the task input, the work itself and the model's own output.
INJECTION_WINDOW_SHARE = 0.25
# Two extra deliveries are budgeted on top of the declared prompt stages: a gated repair round and a
# frozen final round. Rigor tiers change how often they fire, not whether the budget holds.
INJECTION_REWORK_ALLOWANCE = 2
_CJK = re.compile(r'[\u3000-\u9fff\uff00-\uffef\u0400-\u04ff\u3040-\u30ff]')


def estimate_context_tokens(text: str) -> int:
    """A declared measure, not a claim about any model's real tokenizer.

    One CJK character counts as 1.1 tokens and every other character as 1 token per 3.6 characters.
    Fixing the formula in the rule is the point: two releases of the same bytes must produce the same
    verdict, and the number is only ever compared against another number from this same function.
    """
    cjk = len(_CJK.findall(text))
    return int(cjk * 1.1 + (len(text) - cjk) / 3.6)



class InvalidData(ValueError):
    pass


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidData('Duplicate object key')
        result[key] = value
    return result


class UniqueLoader(yaml.SafeLoader):
    pass


def yaml_mapping(loader, node, deep=False):
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, (str, int, float, bool)) or key in result:
            raise InvalidData('Invalid or duplicate YAML key')
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, yaml_mapping)


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def reparse(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path.lstat(), 'st_file_attributes', 0) & 0x400)


def inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (ValueError, OSError, RuntimeError):
        return False


_ROOT_PATHS = OrderedDict()
_JSON_CONTENT = OrderedDict()
_YAML_CONTENT = OrderedDict()


def _path_identity(path):
    """One fresh non-following stat; a cached result never hides a link or deletion."""
    try:
        value = path.lstat()
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(value.st_mode) or getattr(value, 'st_file_attributes', 0) & 0x400:
        raise InvalidData('Reparse point is forbidden')
    return (value.st_dev, value.st_ino, value.st_mode, value.st_mtime_ns,
            value.st_ctime_ns, getattr(value, 'st_file_attributes', 0))


def _checked_root(root):
    root = Path(root).absolute()
    identity = tuple(_path_identity(path) for path in (root, *root.parents))
    key = str(root)
    cached = _ROOT_PATHS.get(key)
    if cached is None or cached[0] != identity:
        cached = (identity, root.resolve())
        _ROOT_PATHS[key] = cached
    _ROOT_PATHS.move_to_end(key)
    while len(_ROOT_PATHS) > 256:
        _ROOT_PATHS.popitem(last=False)
    return cached[1]


def safe_path(root: Path, relative: str) -> Path:
    root = _checked_root(root)
    if not isinstance(relative, str) or not relative or '\x00' in relative or ':' in relative:
        raise InvalidData('Invalid relative path')
    parts = relative.replace('\\', '/').split('/')
    if PureWindowsPath(relative).is_absolute() or PureWindowsPath(relative).drive or relative.startswith('/'):
        raise InvalidData('Absolute path is forbidden')
    if any(p in {'', '.', '..'} or p.endswith((' ', '.')) for p in parts):
        raise InvalidData('Unsafe path component')
    current = root
    for part in parts:
        current = current / part
        _path_identity(current)
    # Every ancestor/component was freshly checked for links; avoid re-resolving
    # those same ancestors for each of thousands of metadata references.
    current.relative_to(root)
    return current


def read_text(path: Path):
    with path.open('rb') as stream:
        data = stream.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise InvalidData('Metadata exceeds the 8 MiB inspection limit')
    return data.decode('utf-8-sig')


def bounded_tree(value):
    pending = [(value, 0)]
    count = 0
    while pending:
        node, depth = pending.pop()
        count += 1
        if depth > 100 or count > 200000:
            raise InvalidData('Metadata structure exceeds inspection limits')
        if isinstance(node, dict):
            pending.extend((child, depth + 1) for child in node.values())
        elif isinstance(node, list):
            pending.extend((child, depth + 1) for child in node)
    return value


def invalid_constant(value):
    raise InvalidData('Non-finite JSON number is forbidden')


def read_json(path: Path):
    with path.open('rb') as stream:
        raw = stream.read(MAX_METADATA_BYTES + 1)
    if len(raw) > MAX_METADATA_BYTES:
        raise InvalidData('Metadata exceeds the 8 MiB inspection limit')
    content_hash = hashlib.sha256(raw).hexdigest()
    if content_hash not in _JSON_CONTENT:
        _JSON_CONTENT[content_hash] = bounded_tree(json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_object, parse_constant=invalid_constant))
    _JSON_CONTENT.move_to_end(content_hash)
    while len(_JSON_CONTENT) > 128:
        _JSON_CONTENT.popitem(last=False)
    return deepcopy(_JSON_CONTENT[content_hash])


def read_definition(path):
    source = read_text(path)
    content_hash = hashlib.sha256(source.encode('utf-8')).hexdigest()
    if content_hash not in _YAML_CONTENT:
        _YAML_CONTENT[content_hash] = bounded_tree(yaml.load(source, Loader=UniqueLoader))
    _YAML_CONTENT.move_to_end(content_hash)
    while len(_YAML_CONTENT) > 128:
        _YAML_CONTENT.popitem(last=False)
    return deepcopy(_YAML_CONTENT[content_hash])


def valid_version(value) -> bool:
    if not isinstance(value, str) or not SEMVER.fullmatch(value):
        return False
    prerelease = value.split('+')[0].partition('-')[2]
    build = value.partition('+')[2]
    return (not prerelease or all(p and not (p.isdigit() and len(p) > 1 and p[0] == '0') for p in prerelease.split('.'))) and (not build or all(build.split('.')))


class Scanner:
    def __init__(self, tool_root, agent_root, select=None, bridge=None):
        self.tool = Path(tool_root).absolute()
        self.agent = Path(agent_root).absolute()
        self.select = select
        self.bridge = Path(bridge) if bridge else None
        self.findings = []
        self.resources = {}
        self.registered = {k: {} for k in SCHEMAS}
        # Map 3 / 1A: (kind, id) -> (repository root, repo-relative resource root). A registry
        # entry names a resource root directly; there is no current.json pointer to read.
        self.roots = {}
        self.edges = {}
        self.current = {}
        self.checked_files = 0
        self.active = set()
        self.json_cache = {}
        self.catalog_count = 0
        self.extensions = {}
        self.extension_registry = None
        self.index_sources = {}
        self._skill_tokens = {}
        # True once a registry scan ran; without it the scanner answers root questions only (the
        # pinned runner releases/closures from canonical roots and has no registry to authorize).
        self.discovered = False
        # Retained for callers that still pass it; it no longer selects pointer behaviour.
        self.resolve_current = True

    def add(self, rule, severity, code, message, key=None, path=None):
        kind, ident, version = key or ('repository', '', '')
        item = dict(rule=rule, severity=severity, code=code, kind=kind, id=ident,
                    version=version, path=str(path or ''), message=message)
        if item not in self.findings:
            self.findings.append(item)

    def note_extension(self, value, key, path, location=''):
        if isinstance(value, dict):
            for name, child in value.items():
                if isinstance(name, str) and name.startswith('x-'):
                    self.extensions.setdefault(name, []).append((key, str(path), location or str(name)))
                self.note_extension(child, key, path, location + '/' + str(name) if location else str(name))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                self.note_extension(child, key, path, location + '/' + str(index) if location else str(index))

    def declared_extensions(self):
        if self.extension_registry is None:
            self.extension_registry = set()
            registry_path = self.tool / '_registry' / 'x-fields.json'
            if registry_path.is_file():
                document = self.load(registry_path, 'R15')
                if isinstance(document, dict) and document.get('schema') == 'ai-x-field-registry/v1' and isinstance(document.get('fields'), list):
                    self.extension_registry = {name for name in document['fields'] if isinstance(name, str)}
                else:
                    self.add('R15','warning','extension-registry-shape','Extension registry must declare schema ai-x-field-registry/v1 and a fields array.',path=registry_path)
        return self.extension_registry

    def check_extensions(self):
        declared = self.declared_extensions()
        for name in sorted(self.extensions):
            key, path, location = self.extensions[name][0]
            count = len(self.extensions[name])
            if name in declared:
                self.add('R15','info','extension-registered','Registered extension field is recorded without relaxing core validation: '+name+' ('+str(count)+' occurrence(s), first at '+location+')',key,path)
            else:
                self.add('R15','warning','extension-undeclared','Unregistered extension field requires registration or promotion before the next contract revision: '+name+' ('+str(count)+' occurrence(s), first at '+location+')',key,path)

    def load(self, path, rule='R4', key=None):
        try:
            name = str(path)
            self.json_cache[name] = read_json(path)
            return self.json_cache[name]
        except (OSError, ValueError, RecursionError):
            self.add(rule, 'error', 'invalid-json', 'JSON is missing, invalid or contains duplicate keys.', key, path)
            return None

    def path(self, root, relative, rule, key, required=True):
        try:
            path = safe_path(root, relative)
            if required and not path.is_file():
                self.add(rule, 'error', 'missing-file', 'Required referenced file does not exist.', key, path)
                return None
            return path
        except (OSError, ValueError, TypeError, RuntimeError):
            self.add(rule, 'error', 'unsafe-path', 'Reference is not a safe relative non-link path.', key, root)
            return None

    def base(self, kind, ident):
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            raise InvalidData('Invalid resource id')
        root = self.agent if kind == 'agent' else self.tool
        relative = ident if kind in {'agent', 'workflow', 'tool'} else kind + 's/' + ident
        return safe_path(root, relative)

    def discover(self, resolve_current=True):
        self.resolve_current = resolve_current
        self.discovered = True
        for root, schema, sections in [(self.tool, 'ai-tool-registry/v2', ['workflows', 'packs', 'skills']),
                                       (self.agent, 'ai-agent-registry/v2', ['agents'])]:
            registry_path = self.path(root, 'registry.json', 'R1', None)
            if not registry_path:
                continue
            registry = self.load(registry_path, 'R1')
            self.index_sources[str(registry_path)] = digest(registry_path)
            if not isinstance(registry, dict):
                self.add('R1','error','registry-shape','Registry root must be an object.',path=registry_path)
                continue
            if registry.get('schema') != schema:
                self.add('R1', 'error', 'registry-schema', 'Unsupported registry schema.', path=registry_path)
            for section in sections:
                entries = registry.get(section, [])
                if not isinstance(entries, list):
                    self.add('R1', 'error', 'registry-section', 'Registry section must be an array.', path=registry_path)
                    continue
                for entry in entries:
                    if not isinstance(entry, dict):
                        self.add('R1', 'error', 'registry-entry', 'Registry entry must be an object.', path=registry_path)
                        continue
                    if entry.get('enabled') is False:
                        # 3.1-A C-6: `enabled:false` never reaches register(), so the retirement-misuse
                        # check has to fire here too — otherwise marking a resource retired by hiding it
                        # (the exact failure mode D-69 describes) would pass lint silently.
                        if entry.get('deprecated') is True:
                            self.add('R1','error','deprecated-as-hide',
                                     'Retirement must not be expressed through `enabled:false`; that cuts '
                                     'resolution of runs already pinned to this release. Keep enabled:true '
                                     'and mark deprecated instead.', (KINDS.get(section,'repository'),
                                                                      entry.get('id',''), ''), registry_path)
                        continue
                    if section == 'skills' and entry.get('kind') == 'skill-catalog':
                        catalog_path = self.path(root, entry.get('path'), 'R1', None)
                        catalog = self.load(catalog_path, 'R1') if catalog_path else None
                        if catalog_path and catalog is not None:
                            self.index_sources[str(catalog_path)] = digest(catalog_path)
                        if not isinstance(catalog, dict) or catalog.get('schema') not in ('ai-skill-catalog/v1','ai-skill-registry/v1') or not isinstance(catalog.get('skills'), list):
                            self.add('R1','error','catalog-schema','Skill catalog schema or entries are invalid.',path=catalog_path)
                            continue
                        self.catalog_count += 1
                        for skill in catalog['skills']:
                            self.register('skill', skill, root, catalog_path, catalog=True)
                    else:
                        self.register(KINDS[section], entry, root, registry_path)
        # Map 3 / 1A: tool/engine candidates live in their own registry sections and resolve to a
        # resource root. Their manifests carry no KINDS dependency sections, so no further traversal
        # is attempted here; the publisher's closure graph owns that.
        tool_registry_path = self.path(self.tool, 'registry.json', 'R1', None)
        if tool_registry_path:
            tool_registry = self.load(tool_registry_path, 'R1')
            if isinstance(tool_registry, dict):
                for section in TOOL_SECTIONS:
                    entries = tool_registry.get(section, [])
                    if not isinstance(entries, list):
                        self.add('R1', 'error', 'registry-section', 'Registry section must be an array.', path=tool_registry_path)
                        continue
                    for entry in entries:
                        if not isinstance(entry, dict):
                            self.add('R1', 'error', 'registry-entry', 'Registry entry must be an object.', path=tool_registry_path)
                            continue
                        if entry.get('enabled') is False:
                            continue
                        self.register('tool', entry, self.tool, tool_registry_path)
        # Map 3 / 1A (flat resource model): discover() registers registry entries only. A registry
        # entry without `current` is accepted, no versions/<semver> directory is required and no
        # current.json pointer is read here; the resource root recorded by register() is the only
        # location, and release()/integrity() walk it directly.

    def canonical_root(self, kind, ident):
        """The canonical repo-relative resource root for a kind/id (no versions/, no pointer)."""
        return ident if kind in {'agent', 'workflow', 'tool'} else kind + 's/' + ident

    def locate_root(self, kind, ident, entry, repo):
        """Repo-relative root named by a registry entry: `path` when present, else canonical.

        Only the path shape is validated here. A root that is not materialized yet is deferred to
        release(), so one ghost entry never blocks a selection that does not consume it.
        """
        if 'path' in entry:
            relative = entry.get('path')
            if not isinstance(relative, str) or not relative:
                raise InvalidData('Resource path must be a non-empty string')
        else:
            relative = self.canonical_root(kind, ident)
        safe_path(repo, relative)
        return relative

    def root_path(self, kind, ident):
        """Re-derived absolute resource root; a link swap or deletion is never cached away.

        A registry scan records the root named by the entry (`path` or canonical). A caller that
        resolves one root without a registry scan (the pinned runner) gets the canonical root, so
        release()/dependency() never depend on discover() having run.
        """
        registered = self.roots.get((kind, ident))
        if registered is None:
            repo = self.agent if kind == 'agent' else self.tool
            return safe_path(repo, self.canonical_root(kind, ident))
        repo, relative = registered
        return safe_path(repo, relative)

    def read_root_manifest(self, kind, ident):
        """(root, manifest-or-None, manifest path) for a registered resource root."""
        root = self.root_path(kind, ident)
        path = root / 'manifest.json'
        try:
            path = safe_path(root, 'manifest.json')
        except (OSError, ValueError, TypeError, RuntimeError):
            return root, None, path
        if not path.is_file():
            return root, None, path
        try:
            manifest = read_json(path)
        except (OSError, ValueError, RecursionError):
            return root, None, path
        return root, (manifest if isinstance(manifest, dict) else None), path

    def check_current_r2(self):
        """Keep the global R2 identity guard without auditing every resource root in full.

        Map 3 / 1A (flat model): a resource root carries its own bytes, so there is no pointer and
        no versions/<semver> directory to audit. Identity stays enforced against the registry key:
        the root manifest id and, for Workflows, the definition id. The manifest version is a label
        and is never compared to a registry or pointer copy here. Full schema/dependency/checksum
        inspection remains scoped to the selected exact dependency closure and supplied platform
        defaults; this method must not call ``release()`` or ``integrity()`` for unrelated roots.
        """
        for (kind, ident) in sorted(self.roots):
            key = (kind, ident, '')
            try:
                root, manifest, manifest_path = self.read_root_manifest(kind, ident)
            except (OSError, ValueError, TypeError, RuntimeError, KeyError):
                self.add('R2', 'error', 'unsafe-release', 'Release path is invalid or traverses a link.', key)
                continue
            if manifest is None:
                # Invalid/missing metadata remains the ordinary R4 finding when that root belongs
                # to the full inventory or selected closure; it is not identity drift.
                continue
            self.json_cache[str(manifest_path)] = manifest
            if manifest.get('id') != ident:
                self.add('R2', 'error', 'manifest-mismatch',
                         'Manifest id does not match the registered resource.', key, manifest_path)
            if kind != 'workflow' or not isinstance(manifest.get('entry'), str):
                continue
            try:
                definition_path = safe_path(root, manifest['entry'])
                if not definition_path.is_file():
                    continue
                definition = read_definition(definition_path)
            except (OSError, ValueError, TypeError, RuntimeError, yaml.YAMLError, RecursionError):
                continue
            if isinstance(definition, dict) and definition.get('id') != ident:
                self.add('R2', 'error', 'definition-mismatch',
                         'Definition id differs from the registered resource.', key, definition_path)

    def register(self, kind, entry, root, source, catalog=False):
        if not isinstance(entry, dict) or not isinstance(entry.get('id'), str) or not ID.fullmatch(entry['id']):
            self.add('R1','error','invalid-id','Registry entry has an invalid id.',path=source)
            return
        ident = entry['id']
        # 3.1-A C-6 (D-69): retirement is a DESCRIPTION, never a switch. `enabled:false` is a hard
        # switch here (it drops the resource from `registered`, which makes any run pinned to it fail
        # with UNAUTHORIZED at resolution), so a merged-away release must stay enabled:true.
        # This block must stay BEFORE the `enabled:false` early return below, otherwise "retirement
        # expressed through enabled:false" is exactly the case the check cannot see.
        if 'deprecated' in entry and not isinstance(entry['deprecated'], bool):
            self.add('R1','error','deprecated-shape','`deprecated` must be a boolean registry flag.',
                     (kind, ident, ''), source)
        if entry.get('deprecated') is True and entry.get('enabled') is False:
            self.add('R1','error','deprecated-as-hide',
                     'Retirement must not be expressed through `enabled:false`; that cuts resolution of '
                     'runs already pinned to this release. Keep enabled:true and mark deprecated instead.',
                     (kind, ident, ''), source)
        if 'supersededBy' in entry and not isinstance(entry['supersededBy'], str):
            self.add('R1','error','supersededBy-shape','`supersededBy` must name a single resource id.',
                     (kind, ident, ''), source)
        if entry.get('enabled') is False:
            return
        if ident in self.registered[kind]:
            self.add('R1','error','duplicate-id','Duplicate enabled resource id.',(kind,ident,''),source)
            return
        # Map 3 / 1A (flat model): the entry names a resource root directly. `entry.path` locates it
        # when present, otherwise the canonical root is used. The former pointer-location and
        # pointer-existence checks are retired together with the `current` field itself.
        try:
            relative = self.locate_root(kind, ident, entry, root)
        except (OSError, ValueError, TypeError, RuntimeError):
            self.add('R1','error','unsafe-path',
                     'Reference is not a safe relative non-link path.',(kind,ident,''),source)
            return
        self.roots[(kind, ident)] = (Path(root), relative)
        self.registered[kind][ident] = entry

    def files(self, release, key):
        found = []
        def walk(directory):
            try:
                entries = sorted(directory.iterdir(), key=lambda p:p.name.casefold())
            except OSError:
                self.add('R3','error','unreadable-directory','Release directory cannot be read.',key,directory)
                return
            names = set()
            for entry in entries:
                folded = entry.name.casefold()
                if folded in names:
                    self.add('R3','error','path-alias','Case-insensitive path aliases exist.',key,directory)
                names.add(folded)
                try:
                    if reparse(entry):
                        self.add('R3','error','reparse-point','Published entries cannot be symbolic links or junctions.',key,entry)
                        continue
                    if entry.is_dir():
                        if entry.name in CACHE_NAMES:
                            self.add('R11','error','generated-cache','Generated dependency/cache directory in release.',key,entry)
                        walk(entry)
                    elif entry.is_file():
                        found.append(entry)
                        if entry.suffix.lower() in {'.pyc','.log'} or entry.name == '.env' or entry.name.startswith('.env.'):
                            self.add('R11','error','forbidden-file','Potential credential, log or generated cache file in release.',key,entry)
                except OSError:
                    self.add('R3','error','unreadable-entry','Release entry cannot be inspected.',key,entry)
        walk(release)
        return found

    def integrity(self, release, manifest, key):
        declared = manifest.get('integrity', {})
        if not isinstance(declared, dict) or declared.get('sha256Manifest') != 'SHA256SUMS':
            self.add('R4','error','integrity-declaration','Integrity must declare SHA256SUMS.',key,release/'manifest.json')
        files = self.files(release,key)
        sums = self.path(release,'SHA256SUMS','R3',key)
        listed = set()
        if sums:
            try:
                lines = read_text(sums).splitlines()
            except (OSError, ValueError):
                lines = []
                self.add('R3','error','unreadable-checksums','Checksum list cannot be read.',key,sums)
            for line in lines:
                if not line.strip():
                    continue
                match = re.fullmatch(r'([A-Fa-f0-9]{64})\s+\*?(.+)',line)
                if not match:
                    self.add('R3','error','checksum-format','Checksum entry is malformed.',key,sums)
                    continue
                name = match[2]
                target = self.path(release,name,'R3',key)
                alias = name.replace('\\','/').casefold()
                if alias in listed:
                    self.add('R3','error','duplicate-checksum','Duplicate or aliased checksum entry.',key,sums)
                listed.add(alias)
                if alias == 'sha256sums':
                    self.add('R3','error','checksum-self-reference','Checksum manifest cannot include itself.',key,sums)
                if target:
                    try:
                        self.checked_files += 1
                        if digest(target) != match[1].lower():
                            self.add('R3','error','hash-mismatch','File hash differs from the published checksum.',key,target)
                    except OSError:
                        self.add('R3','error','unreadable-file','File cannot be hashed.',key,target)
        UNSEALED_FIXED_TABLES = {('tool/team-group', 'registry.json')}
        try:
            rel_root = release.resolve().relative_to(self.tool.resolve().parent).as_posix()
        except ValueError:
            rel_root = release.name
        for file in files:
            relative = file.relative_to(release).as_posix()
            if (rel_root, relative) in UNSEALED_FIXED_TABLES:
                continue
            if file != sums and relative.casefold() not in listed:
                self.add('R3','error','unlisted-file','File is absent from SHA256SUMS.',key,file)

    def schema_file(self, release, name, key):
        path = self.path(release,name,'R9',key)
        value = self.load(path,'R9',key) if path else None
        if value is None:
            return
        try:
            jsonschema.validators.validator_for(value).check_schema(value)
        except (jsonschema.SchemaError, TypeError, AttributeError):
            self.add('R9','error','invalid-schema','JSON Schema is structurally invalid.',key,path)
            return
        if value is True or value == {} or (isinstance(value, dict) and value.get('type') == 'object' and not value.get('properties') and value.get('additionalProperties',True) is True):
            strict=self.resources.get(key,{}).get('manifestSchema')=='ai-workflow/v2.1'
            self.add('R9','error' if strict else 'warning','placeholder-schema','Schema has no meaningful field constraints.',key,path)
        def check_refs(node):
            if isinstance(node, dict):
                ref=node.get('$ref')
                if isinstance(ref,str) and not ref.startswith('#'):
                    filename=ref.partition('#')[0]
                    if '://' in filename or filename.startswith('urn:'):
                        self.add('R9','error','remote-schema-reference','Remote schema references are not fetched or trusted.',key,path)
                    else:
                        self.path(path.parent,filename,'R9',key)
                for child in node.values():
                    check_refs(child)
            elif isinstance(node,list):
                for child in node: check_refs(child)
        check_refs(value)

    def entries(self, value, key, field):
        if value is None:
            return []
        if isinstance(value,dict):
            pairs=list(value.items())
        elif isinstance(value,list):
            pairs=[]
            for item in value:
                if isinstance(item,str):
                    ident, sep, version = item.rpartition('@')
                    pairs.append((ident if sep else item,version if sep else None))
                elif isinstance(item,dict):
                    pairs.append((item.get('id'),item.get('version')))
                else:
                    self.add('R12','error','lock-shape','Dependency entries must be id/version objects or exact mappings.',key)
        else:
            self.add('R12','error','lock-shape','Dependency section has an unsupported shape.',key)
            return []
        result=[]
        seen=set()
        for ident,version in pairs:
            if not isinstance(ident,str) or not ID.fullmatch(ident) or not valid_version(version):
                self.add('R12','error','unlocked-dependency','Dependency id and exact semantic version are required.',key)
                continue
            if ident in seen:
                self.add('R12','error','duplicate-dependency','Dependency id appears more than once.',key)
            seen.add(ident)
            result.append((ident,version))
        return result

    def dependency(self, parent, kind, ident, version):
        child=(kind,ident,version)
        self.edges.setdefault(parent,set()).add(child)
        if self.discovered and ident not in self.registered[kind]:
            alternatives=[k for k in SCHEMAS if ident in self.registered[k]]
            code='dependency-kind-mismatch' if alternatives else 'unregistered-dependency'
            self.add('R12','error',code,'Locked resource is not enabled in the declared resource namespace.',parent)
            return
        # Map 3 / 1A: exact pins still name a semantic version, but the root carries one set of
        # bytes and its manifest version is the label that pin must match. The former
        # versions/<semver>/manifest.json existence check is retired with the flat model.
        # Without a registry scan (closure resolution for the pinned runner) the canonical root is
        # the only authorization the flat model offers; a missing root still fails right below.
        try:
            root = self.root_path(kind, ident)
        except (OSError, ValueError, TypeError, RuntimeError, KeyError):
            self.add('R12','error','unsafe-path','Locked resource root is not a safe local path.',parent)
            return
        manifest_path = self.path(root, 'manifest.json', 'R12', parent)
        if manifest_path is None:
            return
        try:
            manifest = read_json(manifest_path)
        except (OSError, ValueError, RecursionError):
            manifest = None  # release() reports the unreadable manifest as R4
        if isinstance(manifest, dict) and str(manifest.get('version')) != version:
            self.add('R12','error','unlocked-dependency',
                     'Locked version does not match the resource root manifest version label.',parent)
            return
        self.release(kind,ident,version)

    def dependency_sections(self, value, parent):
        if not isinstance(value,dict):
            if isinstance(value,list):
                for item in value:
                    if isinstance(item,str) and '@' in item:
                        ident, _, version = item.rpartition('@')
                        matches=[kind for kind in SCHEMAS if ident in self.registered[kind]]
                        # Legacy internal typing is a registry judgment. Without a registry scan
                        # the reference is recorded as an unpinned external requirement instead of
                        # inventing a type for it (the pinned runner treats it the same way).
                        if len(matches)==1 and valid_version(version):
                            self.dependency(parent,matches[0],ident,version)
                        elif self.discovered:
                            self.add('R12','error','ambiguous-legacy-dependency','Legacy internal dependency cannot be uniquely typed and exactly locked.',parent)
                        else:
                            self.add('R12','info','external-requirements','Legacy external requirements require an independently pinned platform environment.',parent)
                    else:self.add('R12','info','external-requirements','Legacy external requirements require an independently pinned platform environment.',parent)
            elif value:
                self.add('R12','info','external-requirements','Legacy external requirements require an independently pinned platform environment.',parent)
            return
        for section,kind in KINDS.items():
            if section == 'agents': continue
            for ident,version in self.entries(value.get(section),parent,section):
                self.dependency(parent,kind,ident,version)

    def validate_definition(self, release, manifest, key):
        path=self.path(release,manifest.get('entry'),'R5',key)
        if not path: return
        try:
            source=read_text(path)
            if any(isinstance(token,yaml.tokens.AliasToken) for token in yaml.scan(source)):
                raise InvalidData('YAML aliases are outside the supported inspection profile')
            definition=bounded_tree(yaml.load(source,Loader=UniqueLoader))
        except (OSError,ValueError,yaml.YAMLError,RecursionError):
            self.add('R5','error','invalid-yaml','Workflow YAML is invalid or has duplicate keys.',key,path)
            return
        if not isinstance(definition,dict):
            self.add('R5','error','definition-shape','Workflow definition must be an object.',key,path)
            return
        if definition.get('id') != key[1] or (key[2] and definition.get('version') not in (None, key[2])):
            self.add('R2','error','definition-mismatch','Definition id/version differs from manifest.',key,path)
        schema=definition.get('schema')
        new=schema in ('ai-workflow-definition/v2','ai-workflow-definition/v3')
        if schema not in (None,'ai-workflow-definition/v1','ai-workflow-definition/v2','ai-workflow-definition/v3'):
            self.add('R5','error','definition-schema','Unsupported definition schema.',key,path)
            return
        if schema=='ai-workflow-definition/v3':
            # 3.1-A F-3 guards for the scenario generation (C-1 / C-2 / C-4).
            stage_ids=[s.get('id') for s in definition.get('stages',[]) if isinstance(s,dict)]
            default=definition.get('defaultScenario')
            if not isinstance(default,str) or not default:
                self.add('R5','error','scenario-default-missing',
                         'A v3 definition must declare a non-empty `defaultScenario`; an omitted scenario '
                         'parameter may never be guessed from the request.',key,path)
            required=definition.get('requiredStages')
            if not isinstance(required,list):
                self.add('R5','error','required-stages-missing',
                         'A v3 definition must declare `requiredStages` (possibly empty) so that a '
                         'scenario cannot silently drop a mandatory stage.',key,path)
            else:
                for sid in required:
                    if sid not in stage_ids:
                        self.add('R5','error','required-stage-unknown',
                                 '`requiredStages` names a stage that is not in the stage list: '+str(sid),key,path)
            scenarios=definition.get('scenarios')
            if not isinstance(scenarios,dict) or not scenarios:
                self.add('R5','error','scenario-map-missing',
                         'A v3 definition must carry a non-empty `scenarios` map.',key,path)
            else:
                if isinstance(default,str) and default and default not in scenarios:
                    self.add('R5','error','scenario-default-unknown',
                             '`defaultScenario` names a scenario absent from `scenarios`: '+default,key,path)
                for name,body in sorted(scenarios.items()):
                    if not isinstance(body,dict):
                        self.add('R5','error','scenario-shape','Each scenario must be an object.',key,path)
                        continue
                    for field in ('add','replace','remove','order','gates','skills','defaults'):
                        for value in (body.get(field) or []) if isinstance(body.get(field),(list,dict)) else []:
                            pass
                    for ref in (body.get('skills') or []):
                        ref_id=ref.split('@')[0] if isinstance(ref,str) else None
                        # Registry membership is a lint judgment; a caller that resolves one root
                        # without a registry scan (the pinned runner) still gets the pin-shape half.
                        if not ref_id or (self.discovered and ref_id not in self.registered.get('skill',{})):
                            self.add('R5','error','scenario-skill-ghost',
                                     'Scenario "'+str(name)+'" references a skill that is not registered: '+str(ref),key,path)
                        elif '@' not in str(ref) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+',str(ref).split('@')[-1]):
                            self.add('R5','error','scenario-skill-unpinned',
                                     'Scenario "'+str(name)+'" must pin an exact skill version (skill@semver): '+str(ref),key,path)
                    for sid in (body.get('remove') or []):
                        if sid in (required or []):
                            self.add('R5','error','scenario-drops-required-stage',
                                     'Scenario "'+str(name)+'" removes a mandatory stage: '+str(sid),key,path)
        if schema is None and definition.get('mode') not in ('prompt','executable-with-evidence'):
            self.add('R5','error','legacy-definition','Unrecognized legacy workflow format.',key,path)
        if new:
            try:
                # T-P4: v3 has its own contract, derived from the v2 file so a stage item means the
                # same thing in both generations. 0.5.0's interim stripped the three new keys and
                # re-labelled the document as v2, which let a malformed scenario block pass schema
                # validation; that path is gone. Cross-key rules (a scenario naming a stage, skill or
                # gate that does not exist) stay in the R5 guards, where JSON Schema cannot reach.
                contract_file = ('workflow-definition-v3.schema.json'
                                 if schema == 'ai-workflow-definition/v3'
                                 else 'workflow-definition-v2.schema.json')
                contract=read_json(Path(__file__).resolve().parents[1]/'schemas'/contract_file)
                payload = dict(definition)
                jsonschema.Draft202012Validator(contract).validate(payload)
            except (OSError,ValueError,jsonschema.ValidationError,jsonschema.SchemaError):
                self.add('R5','error','definition-contract','New definition does not satisfy the v2 contract.',key,path)
                return
            if definition.get('mode') != manifest.get('mode'):
                self.add('R5','error','mode-mismatch','Manifest and definition modes must agree.',key,path)
        else:
            self.add('R5','info','legacy-definition','Supported legacy definition is inspected without assuming runner capability.',key,path)
        self.note_extension(definition,key,path)
        stages=definition.get('stages')
        if not isinstance(stages,list) or not stages:
            self.add('R5','error','missing-stages','Definition requires a nonempty stages array.',key,path)
            return
        ids=[]
        graph={}
        for stage in stages:
            if not isinstance(stage,dict) or not isinstance(stage.get('id'),str):
                self.add('R5','error','stage-shape','Stage requires a string id.',key,path)
                continue
            sid=stage['id'];ids.append(sid)
            deps=stage.get('dependsOn',[])
            if not isinstance(deps,list) or not all(isinstance(d,str) for d in deps):
                self.add('R5','error','dependency-shape','Stage dependencies must be string ids.',key,path)
                deps=[]
            graph[sid]=deps
            if new:
                worker=stage.get('worker')
                roles=definition.get('roles',[])
                # A registered-Agent worker is only knowable after a registry scan; without one the
                # declared roles remain the whole worker vocabulary for this root.
                if worker != 'none' and worker not in roles and (
                        self.discovered and worker not in self.registered['agent']):
                    self.add('R6','error','unknown-worker','Worker is not a declared role or registered Agent.',key,path)
                action=stage.get('action')
                if action=='script':
                    self.path(release,stage.get('script'),'R7',key)
                elif action=='prompt':
                    self.prompt_ref(release,stage.get('promptRef'),key)
                elif action=='peer-agent':
                    self.peer_stage(stage,key,path)
                elif action=='subworkflow':
                    self.subworkflow_stage(stage,key,path)
                elif action=='software-call':
                    self.software_stage(stage,key,path)
                elif action not in {'script','prompt'}:
                    self.add('R7','error','unknown-action','Action is not supported by the Phase 0 contract.',key,path)
                for field in ['inputs','outputs']:
                    if field in stage: self.schema_file(release,stage[field],key)
                if stage.get('onFail')=='repair' and not (stage.get('repairScript') or stage.get('repairPromptRef')):
                    self.add('R8','error','missing-repair','Repair requires a bounded implementation entry.',key,path)
                if stage.get('repairScript'):self.path(release,stage['repairScript'],'R8',key)
                if stage.get('repairPromptRef'):self.prompt_ref(release,stage['repairPromptRef'],key)
                for gate in stage.get('gates',[]):
                    declarations=definition.get('gateDefinitions',{})
                    if not declarations.get(gate):
                        self.add('R8','error','missing-gate','Required gate has no versioned local definition.',key,path)
                    elif (release/'tests'/'contract.json').is_file():
                        self.add('R8','info','gate-execution-evidenced','Gate execution is evidenced by the release contract test (tests/contract.json); runtime capability still depends on the runner.',key,path)
                    else:
                        self.add('R8','warning','gate-unverified','Gate declaration exists; actual execution capability is not validated by lint.',key,path)
            elif not stage.get('workers'):
                self.add('R6','warning','legacy-empty-workers','Legacy stage has no worker binding; no execution semantics are inferred.',key,path)
        if len(set(ids))!=len(ids):self.add('R5','error','duplicate-stage','Stage ids are not unique.',key,path)
        active=set();done=set()
        def visit(sid):
            if sid in active:
                self.add('R5','error','stage-cycle','Stage graph contains a cycle.',key,path);return
            if sid in done:return
            active.add(sid)
            for dep in graph.get(sid,[]):
                if dep not in graph:self.add('R5','error','missing-stage-dependency','Stage dependency does not exist.',key,path)
                else:visit(dep)
            active.discard(sid);done.add(sid)
        for sid in graph:visit(sid)
        self.dependency_sections(definition.get('requires'),key)

    def software_stage(self,stage,key,path):
        """3.0 R7: a software-call stage names a recipe and one of its capabilities, maps its
        arguments by name, and carries neither a script nor a prompt. The gate chain that decides
        whether the platform may actually run it lives in the engine, not here."""
        software=stage.get('software')
        if not isinstance(software,str) or not ID.fullmatch(software):
            self.add('R7','error','software-target','software-call stage must name one software recipe id.',key,path)
        capability=stage.get('capability')
        if not isinstance(capability,str) or not ID.fullmatch(capability):
            self.add('R7','error','software-capability','software-call stage must name one capability of that recipe.',key,path)
        if stage.get('script') or stage.get('promptRef'):
            self.add('R7','error','software-mixed-entry','software-call stage carries neither a script nor a prompt reference.',key,path)
        arguments=stage.get('arguments') or {}
        if not isinstance(arguments,dict):
            self.add('R7','error','software-arguments','software-call arguments must be a mapping.',key,path)
            return
        if 'argv' in arguments:
            self.add('R7','error','software-argv','software-call arguments are mapped by name, never as argv.',key,path)
        for name,value in sorted(arguments.items()):
            if name=='timeoutSeconds':
                continue
            if not isinstance(name,str) or not ID.fullmatch(name) or not isinstance(value,str) or not ID.fullmatch(value):
                self.add('R7','error','software-argument-mapping',
                         'software-call argument mapping is parameter name -> capability argument name.',key,path)
        boundary=stage.get('externalBoundary')
        if boundary is not None:
            if not isinstance(boundary,dict) or not boundary or set(boundary)-{'hosts','ports','pathRoots'}:
                self.add('R7','error','software-boundary','externalBoundary declares hosts, ports or pathRoots only.',key,path)
            else:
                for dimension,values in sorted(boundary.items()):
                    if not isinstance(values,list) or not values or any(not values[0] or (isinstance(values[0],str) and ('*' in values[0] or values[0]=='0.0.0.0/0')) for value in values):
                        self.add('R7','error','software-boundary-unbounded',
                                 'an unbounded value is not a boundary declaration: '+dimension,key,path)

    def peer_stage(self,stage,key,path):
        peers=stage.get('peers')
        if not isinstance(peers,list) or not peers or not all(isinstance(item,str) and ID.fullmatch(item) for item in peers):
            self.add('R7','error','peer-list','peer-agent stage requires a nonempty peers array of Agent ids.',key,path)
            peers=[]
        if stage.get('worker')!='none':
            self.add('R7','error','peer-worker','peer-agent stage must declare worker: none; the peer runs under its own lock.',key,path)
        if not stage.get('outputs'):
            self.add('R7','error','missing-aggregate-outputs','peer-agent stage requires an aggregate outputs schema.',key,path)
        self.resources[key].setdefault('peerStages',[]).append(dict(stage=stage.get('id'),peers=list(peers)))
        for peer in peers:
            # Registry membership needs a registry scan; without one no claim is made.
            if self.discovered and peer not in self.registered['agent']:
                self.add('R7','warning','peer-unregistered','Declared peer is not an enabled Agent release: '+peer,key,path)
        self.add('R7','warning','peer-stage-registered','peer-agent syntax is accepted conditionally; execution needs a platform capability declaration and future engine support.',key,path)

    def subworkflow_stage(self,stage,key,path):
        target=stage.get('subworkflow')
        if not isinstance(target,dict) or not isinstance(target.get('id'),str) or not isinstance(target.get('version'),str):
            self.add('R7','error','subworkflow-shape','subworkflow stage requires an explicit {id, version}.',key,path)
            return
        if not ID.fullmatch(target['id']) or not valid_version(target['version']):
            self.add('R7','error','subworkflow-shape','subworkflow id/version must be an exact resource id and semantic version.',key,path)
            return
        # Map 3 / 1A: the target is the flat workflow root; its manifest version label must be the
        # pinned version, otherwise the exact subworkflow pin cannot be resolved.
        try:
            child, child_manifest, _ = self.read_root_manifest('workflow', target['id'])
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):
            self.add('R7','error','subworkflow-unresolved','subworkflow target path is invalid or traverses a link.',key,path)
            return
        if not child.is_dir() or not isinstance(child_manifest, dict) \
                or str(child_manifest.get('version')) != target['version']:
            self.add('R7','error','subworkflow-unresolved','subworkflow version cannot be resolved from the shared repository.',key,path)
        else:
            self.dependency(key,'workflow',target['id'],target['version'])
        if stage.get('worker')!='none':
            self.add('R7','error','subworkflow-worker','subworkflow stage must declare worker: none.',key,path)
        if not stage.get('outputs'):
            self.add('R7','error','missing-aggregate-outputs','subworkflow stage requires an aggregate outputs schema.',key,path)
        self.add('R7','warning','subworkflow-stage-registered','subworkflow syntax is accepted conditionally; execution needs future engine support.',key,path)

    def check_peer_coverage(self):
        for key,record in sorted(self.resources.items()):
            if key[0]!='agent':continue
            locked=record.get('lockedWorkflows')
            if not locked:continue
            covered=record.get('peerLockEntries')
            for _,child,child_version in locked:
                target=self.resources.get(('workflow',child,child_version))
                if not target:continue
                for stage in target.get('peerStages',[]):
                    for peer in stage['peers']:
                        if covered is None:
                            self.add('R7','error','peer-not-covered','Agent mode requires an R14 peerLock covering the peer-agent stages of its locked Workflows.',key)
                        elif peer not in covered:
                            self.add('R7','error','peer-not-covered','Agent peerLock does not cover a peer declared by its locked Workflow: '+peer,key)

    def prompt_ref(self,release,ref,key):
        if not isinstance(ref,str) or '#stage:' not in ref:
            self.add('R7','error','prompt-reference','Prompt reference requires file#stage:ID.',key,release);return
        filename,anchor=ref.split('#stage:',1)
        path=self.path(release,filename,'R7',key)
        if not path:return
        try:text=path.read_text(encoding='utf-8-sig')
        except (OSError,UnicodeError):
            self.add('R7','error','prompt-unreadable','Prompt file cannot be read.',key,path);return
        tokens=re.findall(r'<!--\s*(/?)stage:([A-Za-z0-9_-]+)\s*-->',text)
        open_id=None;seen=set();valid=True
        for closing,ident in tokens:
            if closing:
                if open_id != ident:valid=False
                open_id=None
            else:
                if open_id or ident in seen:valid=False
                open_id=ident;seen.add(ident)
        if open_id or anchor not in seen or not valid:
            self.add('R7','error','prompt-anchor','Prompt anchors are missing, duplicated, nested or unbalanced.',key,path)

    def release(self, kind, ident, version):
        # Map 3 / 1A (flat model): a resource root carries manifest.json + SHA256SUMS + content.
        # `version` is the requested label (registry/pin/selection); the root's manifest version
        # must agree with it, and every path below stays root-relative.
        key=(kind,ident,version)
        if key in self.active:
            self.add('R12','error','resource-cycle','Dependency graph contains a resource cycle.',key)
            return
        if key in self.resources:return
        self.resources[key]=dict(kind=kind,id=ident,version=version,path='',manifestSchema=None)
        try:release=self.root_path(kind,ident)
        except (OSError,ValueError,KeyError,TypeError,RuntimeError):
            self.add('R2','error','unsafe-release','Release path is invalid or traverses a link.',key);return
        self.resources[key]['path']=str(release)
        if not release.is_dir():
            self.add('R1','error','missing-file','Registered resource root does not exist.',key,release);return
        path=self.path(release,'manifest.json','R4',key)
        manifest=self.load(path,'R4',key) if path else None
        if not isinstance(manifest,dict):return
        if version and not valid_version(version):
            self.add('R2','error','invalid-version','Resource version must be exact semantic version.',key);return
        self.note_extension(manifest,key,path)
        self.active.add(key)
        try:
            self.resources[key]['manifestSchema']=manifest.get('schema')
            if manifest.get('schema') not in SCHEMAS[kind]:self.add('R4','error','manifest-schema','Unsupported resource manifest schema.',key,path)
            if manifest.get('schema')=='ai-workflow/v2.1':
                contract=read_json(Path(__file__).resolve().parents[1]/'schemas'/'manifest-v2.1.schema.json')
                errors=list(jsonschema.Draft202012Validator(contract).iter_errors(manifest))
                if errors:
                    self.add('R4','error','manifest-contract','New manifest does not satisfy the v2.1 contract.',key,path)
                    return
                if 'runtime' in manifest:
                    self.path(release,manifest['runtime']['entry'],'R4',key)
                    self.path(release,manifest['runtime']['environmentLock'],'R4',key)
            if manifest.get('id') != ident or (version and manifest.get('version') not in (None, version)):self.add('R2','error','manifest-mismatch','Manifest id does not match requested release.',key,path)
            self.integrity(release,manifest,key)
            if kind=='workflow':
                for field in ['entry','inputSchema','outputSchema','permissions','dependencies']:
                    if field not in manifest:self.add('R4','error','missing-field','Required Workflow field is absent: '+field,key,path)
                for field in ['inputSchema','outputSchema']:
                    if field in manifest:self.schema_file(release,manifest[field],key)
                self.validate_definition(release,manifest,key)
                deps = manifest.get('dependencies')
                if manifest.get('kind') != 'engine' and ident not in {'wf-runner', 'repo-lint'} and isinstance(deps, dict) and any(deps.get(sec) for sec in ('workflows', 'skills', 'packs')):
                    self.add('R12','error','legacy-dependencies-nonempty','Non-empty manifest.dependencies retired; bundle under skills/ or declare in tool-lock.json (ai-tool-lock/v3).',key,path)
            elif kind=='agent':
                if manifest.get('schema') != 'ai-agent/v2':
                    self.add('R4','error','unsupported-agent-schema','Agent manifest schema must be ai-agent/v2.',key,path)
                for field in ['prompt']:
                    if field not in manifest:self.add('R4','error','missing-field','Required Agent field is absent: '+field,key,path)
                self.path(release,manifest.get('prompt'),'R4',key)
                policies=manifest.get('policies',[])
                if not isinstance(policies,list):
                    self.add('R4','error','policy-shape','Agent policies must be an array of labels or local file references.',key,path)
                else:
                    for policy in policies:
                        if not isinstance(policy,str) or not policy:
                            self.add('R4','error','policy-shape','Agent policy must be a nonempty string.',key,path)
                        elif ID.fullmatch(policy) and '.' not in policy:
                            self.add('R4','info','legacy-policy-label','Legacy policy label retained as a requirement, without claiming enforcement: '+policy,key,path)
                        else:self.path(release,policy,'R4',key)
                tl_rel = manifest.get('toolLock') or 'tool-lock.json'
                if (release / tl_rel).is_file():
                    lock_path=self.path(release,tl_rel,'R12',key)
                    lock=self.load(lock_path,'R12',key) if lock_path else None
                    if not isinstance(lock,dict) or lock.get('schema') != 'ai-tool-lock/v3':
                        self.add('R12','error','tool-lock-schema','Agent tool-lock must be ai-tool-lock/v3.',key,lock_path)
                    else:
                        self._check_tool_lock_v3(lock, key, lock_path)
                if manifest.get('peerLock'):
                    peer_path=self.path(release,manifest['peerLock'],'R14',key)
                    peer=self.load(peer_path,'R14',key) if peer_path else None
                    if not isinstance(peer,dict) or peer.get('schema')!='ai-peer-lock/v2' or not isinstance(peer.get('peers'),list) or not all(isinstance(x,str) and ID.fullmatch(x) for x in peer['peers']):
                        self.add('R14','error','peer-lock-schema','Peer lock schema must be ai-peer-lock/v2 id array.',key,peer_path)
                    else:
                        self.resources[key]['peerLockEntries']={child:'' for child in peer['peers']}
            elif kind=='skill':
                self.path(release,manifest.get('entry'),'R4',key)
                self.dependency_sections(manifest.get('dependencies'),key)
                if manifest.get('requires'):self.add('R12','info','skill-requires','Skill requirements need a separately pinned platform environment.',key,path)
            elif kind=='tool':
                # Tool/engine releases are root-level identities; their dependency prose is not
                # the KINDS lock shape, so the publisher's closure graph owns that traversal.
                pass
            else:
                ids=manifest.get('skillIds',[])
                if not isinstance(ids,list):
                    self.add('R12','error','pack-shape','Pack skillIds must be an array.',key,path)
                else:
                    if 'skillVersions' in manifest or 'pinning' in manifest:
                        self.add('R12','error','pack-legacy-field','Pack skillVersions/pinning are retired (use skillIds only).',key,path)
                    self.resources[key]['selectorIds'] = [item for item in ids if isinstance(item,str)]
                    for child in ids:
                        if not isinstance(child,str) or (self.discovered and child not in self.registered['skill']):
                            self.add('R12','error','pack-skill-missing','Pack references an unregistered Skill.',key,path);continue
                self.resources[key]['conflicts']=manifest.get('conflicts',[])
        except (TypeError,ValueError,AttributeError,RecursionError,OSError) as error:
            self.add('R4','error','invalid-resource-structure','Resource metadata cannot be safely interpreted: '+type(error).__name__,key,path)
        finally:self.active.discard(key)

    def skill_document_tokens(self, ident, version, key, resolved_from):
        """Estimate one Skill release's delivered body, caching by identity (R17)."""
        cached = self._skill_tokens.get((ident, str(version)))
        if cached is not None:
            return cached
        tokens = 0
        try:
            root = self.root_path('skill', ident)
            manifest_path = root / 'manifest.json'
            if manifest_path.is_file():
                entry = (self.load(manifest_path, 'R17', key) or {}).get('entry') or 'SKILL.md'
                body = root / entry
                if body.is_file() and not body.is_symlink():
                    tokens = estimate_context_tokens(read_text(body))
        except (OSError, ValueError, KeyError, RecursionError):
            tokens = 0
        self._skill_tokens[(ident, str(version))] = (tokens, resolved_from)
        return tokens, resolved_from

    def check_injection_budget(self):
        from context_budget import audit_agent
        for key in sorted(k for k in self.resources if k[0] == 'agent'):
            try:
                report = audit_agent(self.agent, self.tool, key[1], key[2])
                for budget in report['budget']:
                    self.add('R17', 'info' if budget['pass'] else 'error',
                             'injection-budget' if budget['pass'] else 'injection-budget-exceeded',
                             json.dumps(budget, ensure_ascii=False, sort_keys=True), key)
                for failure in report['failures']:
                    self.add('R17', 'error', 'content-budget-incomplete', failure, key)
            except (OSError, ValueError, TypeError, KeyError) as error:
                self.add('R17', 'error', 'content-budget-unresolved', str(error), key)


    def _check_tool_lock_v3(self, lock, key, lock_path):
        from datetime import datetime
        section_map = {
            'workflows': (self.tool / 'registry.json', 'workflows', True),
            'skills': (self.tool / 'registry.json', 'skills', False),
            'packs': (self.tool / 'registry.json', 'packs', True),
            'agents': (self.agent / 'registry.json', 'agents', True),
        }
        allowed_keys = {'schema', 'workflows', 'skills', 'packs', 'agents', 'profiles'}
        if set(lock) - allowed_keys:
            self.add('R12','error','tool-lock-shape','Unknown ai-tool-lock/v3 field(s).',key,lock_path)
        for sec, (reg_path, reg_sec, has_enabled) in section_map.items():
            items = lock.get(sec)
            if items is None:
                continue
            if not isinstance(items, list) or not all(isinstance(x, str) and ID.fullmatch(x) for x in items):
                self.add('R12','error','lock-shape','ai-tool-lock/v3 section must be pure id array: '+sec,key,lock_path)
                continue
            if len(items) != len(set(items)):
                self.add('R12','error','duplicate-dependency','Duplicate id in ai-tool-lock/v3 section: '+sec,key,lock_path)
            if not reg_path.is_file():
                continue
            try:
                rows = read_json(reg_path).get(reg_sec) or []
            except (OSError, ValueError):
                continue
            by_id = {r.get('id'): r for r in rows if isinstance(r, dict)}
            for ref_id in items:
                row = by_id.get(ref_id)
                if row is None:
                    self.add('R12','error','unregistered-dependency','Referenced id missing from registry: '+sec+':'+ref_id,key,lock_path)
                    continue
                if row.get('state') not in {'active', 'temporary'}:
                    self.add('R12','error','invalid-dependency-state','Referenced id has non-directly-usable state: '+sec+':'+ref_id,key,lock_path)
                if has_enabled and row.get('enabled', True) is False:
                    self.add('R12','error','disabled-dependency','Referenced entry is disabled (enabled:false): '+sec+':'+ref_id,key,lock_path)
                if row.get('state') == 'temporary' and row.get('expiresAt'):
                    try:
                        exp = datetime.fromisoformat(str(row['expiresAt']).replace('Z','+00:00'))
                        if datetime.now(exp.tzinfo) > exp:
                            self.add('R12','error','expired-dependency','Referenced temporary entry expired: '+sec+':'+ref_id,key,lock_path)
                    except ValueError:
                        self.add('R12','error','invalid-expiry','Invalid expiresAt on '+sec+':'+ref_id,key,lock_path)

    def _seal_check_raw(self, root_dir, exclude=()):
        excl = {'SHA256SUMS'} | set(exclude)
        sums = root_dir / 'SHA256SUMS'
        if not sums.is_file():
            return False, None, ['SHA256SUMS missing']
        listed = {}
        errs = []
        for line in sums.read_text(encoding='utf-8').splitlines():
            if not line:
                continue
            if '  ' not in line:
                errs.append('malformed SHA256SUMS line'); continue
            h, rel = line.split('  ', 1)
            if rel in excl:
                errs.append('excluded file listed: ' + rel); continue
            listed[rel] = h
        actual = set()
        for p in root_dir.rglob('*'):
            if not p.is_file() or '__pycache__' in p.parts or p.suffix == '.pyc':
                continue
            rel = p.relative_to(root_dir).as_posix()
            if rel in excl:
                continue
            actual.add(rel)
            if rel in listed and digest(p) != listed[rel]:
                errs.append('hash mismatch: ' + rel)
        for m in sorted(set(listed) - actual):
            errs.append('listed missing: ' + m)
        for u in sorted(actual - set(listed)):
            errs.append('unlisted: ' + u)
        return not errs, digest(sums), errs

    def check_team_resources(self):
        # Map 78 P4.3: R18 team-resource-consistency (D1-D7, README excluded from D3, slim SOURCE.json)
        treg_file = self.tool / 'team-group' / 'registry.json'
        tool_reg_file = self.tool / 'registry.json'
        if tool_reg_file.is_file():
            try:
                treg_doc = read_json(tool_reg_file)
                if isinstance(treg_doc, dict):
                    for wf in (treg_doc.get('workflows') or []):
                        if not isinstance(wf, dict):
                            continue
                        wid = wf.get('id', '')
                        if wid == 'team-group' or wid.startswith('team-'):
                            self.add('R18','error','team-in-tool-workflows','tool/registry.json workflows must not contain team-* or team-group: '+wid,path=tool_reg_file)
            except (OSError, ValueError):
                self.add('R18','error','registry-unreadable','Cannot read tool/registry.json',path=tool_reg_file)
        tg_sums = self.tool / 'team-group' / 'SHA256SUMS'
        if tg_sums.is_file():
            for ln in tg_sums.read_text(encoding='utf-8').splitlines():
                if '  ' in ln and ln.split('  ', 1)[1] == 'registry.json':
                    self.add('R18','error','REGISTRY_INCONSISTENT','tool/team-group/SHA256SUMS must NOT seal mutable registry.json.',path=tg_sums)
        if not treg_file.is_file():
            has_team_area = (self.tool / 'team-group').is_dir() or (
                self.tool.is_dir() and any(
                    p.is_dir() and p.name.startswith('team-') for p in self.tool.iterdir()
                )
            )
            if has_team_area:
                self.add('R18','error','team-registry-missing','Fourth management table tool/team-group/registry.json is missing.',path=treg_file)
            return
        try:
            doc = read_json(treg_file)
        except (OSError, ValueError):
            self.add('R18','error','team-registry-invalid','Cannot parse tool/team-group/registry.json.',path=treg_file)
            return
        reg_schema_path = self.tool / 'team-group' / 'schemas' / 'team-registry.schema.json'
        if reg_schema_path.is_file():
            try:
                schema = read_json(reg_schema_path)
                for err in jsonschema.Draft202012Validator(schema).iter_errors(doc):
                    self.add('R18','error','team-registry-schema',err.message,path=treg_file)
            except Exception as exc:
                self.add('R18','error','team-registry-schema',str(exc),path=treg_file)
        team_schema_path = self.tool / 'team-group' / 'schemas' / 'team.schema.json'
        team_schema = read_json(team_schema_path) if team_schema_path.is_file() else None
        src_schema_path = self.tool / 'team-group' / 'schemas' / 'workflow-source.schema.json'
        src_schema = read_json(src_schema_path) if src_schema_path.is_file() else None
        seen_ids = set()
        seen_paths = set()
        for row in (doc.get('teams') or []):
            tid = row.get('id', '')
            rel = row.get('path', '')
            if tid in seen_ids:
                self.add('R18','error','duplicate-team-id','Duplicate team id: '+tid,path=treg_file); continue
            seen_ids.add(tid)
            if not rel:
                self.add('R18','error','missing-team-path','Team entry missing path: '+tid,path=treg_file); continue
            troot = self.tool / rel
            seen_paths.add(rel.replace('\\', '/').rstrip('/'))
            if not troot.is_dir():
                self.add('R18','error','team-root-missing','Registered team root missing: '+tid,path=troot); continue
            # D6: full seal check (includes optional README.md and embedded agents/)
            ok_seal, full_sha, seal_errs = self._seal_check_raw(troot)
            if not ok_seal:
                self.add('R18','error','D6','; '.join(seal_errs[:5]),('workflow',tid,''),troot)
            elif full_sha and full_sha[:12] != row.get('sha256'):
                self.add('R18','error','registry-sha-drift','Team registry sha256 mismatch for '+tid,('workflow',tid,''),treg_file)
            # D1: team.yaml valid
            ty_path = troot / 'team.yaml'
            team_def = None
            if not ty_path.is_file():
                self.add('R18','error','D1','Missing team.yaml in '+tid,('workflow',tid,''),ty_path)
            else:
                try:
                    team_def = yaml.load(ty_path.read_text(encoding='utf-8-sig'), Loader=UniqueLoader)
                    if team_schema:
                        for err in jsonschema.Draft202012Validator(team_schema).iter_errors(team_def):
                            self.add('R18','error','D1',err.message,('workflow',tid,''),ty_path)
                except Exception as exc:
                    self.add('R18','error','D1',str(exc),('workflow',tid,''),ty_path)
            # #148 Q3/Q9: non-blocking v1 role ACL XOR self-consistency warning (does not modify team.yaml)
            if isinstance(team_def, dict):
                stage_by_worker = {}
                for node in (team_def.get('graph') or []):
                    if isinstance(node, dict) and isinstance(node.get('stage'), str) and isinstance(node.get('worker'), str):
                        stage_by_worker.setdefault(node['worker'], []).append(node['stage'])
                for role in (team_def.get('roles') or []):
                    if not isinstance(role, dict):
                        continue
                    rname = role.get('name') or ''
                    cw = (role.get('canWrite') is True)
                    fw = ('fs-write' in (role.get('tools') or []))
                    if cw != fw:
                        rule_kind = 'canWrite-true-without-fs-write' if cw else 'canWrite-false-with-fs-write'
                        self.add('R18','warning','team-role-acl-conflict',
                                 f'{tid}/{rname}: {rule_kind} (disposition=narrowed-deny-write, blocking=false)',
                                 ('workflow',tid,''),ty_path)
            # D2: workflow.md anchors
            wm_path = troot / 'workflow.md'
            if not wm_path.is_file():
                self.add('R18','error','D2','Missing workflow.md in '+tid,('workflow',tid,''),wm_path)
            elif team_def:
                wmd = wm_path.read_text(encoding='utf-8-sig')
                needed = []
                for node in (team_def.get('graph') or []):
                    if 'stage' in node: needed.append(node['stage'])
                    elif 'group' in node: needed.extend(node['group'])
                needed.append('REPAIR_HINT')
                for sid in dict.fromkeys(needed):
                    if not re.search(r'<!--\s*stage:' + re.escape(sid) + r'\s*-->', wmd):
                        self.add('R18','error','D2','Missing anchor <!-- stage:'+sid+' --> in '+tid,('workflow',tid,''),wm_path)
            # D4: peer-lock v2 id array == sorted unique roles[].agent == embedded agents/<id>/ dirs
            if team_def:
                expected_peers = sorted({r['agent'] for r in (team_def.get('roles') or []) if isinstance(r, dict) and r.get('agent')})
                pl_path = troot / 'peer-lock.json'
                if not pl_path.is_file():
                    self.add('R18','error','D4','Missing peer-lock.json in '+tid,('workflow',tid,''),pl_path)
                else:
                    try:
                        pl = read_json(pl_path)
                        if pl.get('schema') != 'ai-peer-lock/v2' or pl.get('peers') != expected_peers:
                            self.add('R18','error','D4','peer-lock.json mismatch vs roles[].agent in '+tid,('workflow',tid,''),pl_path)
                    except (OSError, ValueError):
                        self.add('R18','error','D4','Unreadable peer-lock.json in '+tid,('workflow',tid,''),pl_path)
                agents_dir = troot / 'agents'
                actual_agents = sorted(p.name for p in agents_dir.iterdir() if p.is_dir()) if agents_dir.is_dir() else []
                if actual_agents != expected_peers:
                    self.add('R18','error','D4','agents/ dirs do not match roles[].agent in '+tid,('workflow',tid,''),agents_dir)
                for aid in expected_peers:
                    aroot = agents_dir / aid
                    ok_a, _, a_errs = self._seal_check_raw(aroot) if aroot.is_dir() else (False, None, ['missing'])
                    if not ok_a:
                        self.add('R18','error','D4','Embedded agent incomplete/unsealed '+aid+': '+'; '.join(a_errs[:3]),('workflow',tid,''),aroot)
            # D5: slim SOURCE.json (ai-workflow-source/v2: schema, derivedFrom, compiledSha256)
            src_path = troot / 'SOURCE.json'
            if not src_path.is_file():
                self.add('R18','error','D5','Missing SOURCE.json in '+tid,('workflow',tid,''),src_path)
            elif src_schema:
                try:
                    sd = read_json(src_path)
                    for err in jsonschema.Draft202012Validator(src_schema).iter_errors(sd):
                        self.add('R18','error','D5',err.message,('workflow',tid,''),src_path)
                except (OSError, ValueError):
                    self.add('R18','error','D5','Unreadable SOURCE.json in '+tid,('workflow',tid,''),src_path)
            # D6 manifest declarations
            mf_path = troot / 'manifest.json'
            if mf_path.is_file():
                try:
                    mf = read_json(mf_path)
                    for k in ('entry', 'stageMap', 'peerLock', 'inputSchema', 'outputSchema'):
                        val = mf.get(k)
                        if not val or not (troot / val).is_file():
                            self.add('R18','error','D6','Manifest declaration missing/unreachable: '+k,('workflow',tid,''),mf_path)
                    # D6b: validate team manifest.json and entry workflow definition so static R18 matches runtime Scanner.release()
                    if mf.get('schema') == 'ai-workflow/v2.1':
                        mf_contract = read_json(Path(__file__).resolve().parents[1] / 'schemas' / 'manifest-v2.1.schema.json')
                        for err in jsonschema.Draft202012Validator(mf_contract).iter_errors(mf):
                            self.add('R18','error','manifest-contract',err.message,('workflow',tid,''),mf_path)
                    entry_rel = mf.get('entry')
                    if entry_rel and (troot / entry_rel).is_file():
                        try:
                            wf_doc = read_json(troot / entry_rel)
                            wf_schema_name = wf_doc.get('schema')
                            if wf_schema_name in ('ai-workflow-definition/v2', 'ai-workflow-definition/v3'):
                                cname = 'workflow-definition-v3.schema.json' if wf_schema_name == 'ai-workflow-definition/v3' else 'workflow-definition-v2.schema.json'
                                def_contract = read_json(Path(__file__).resolve().parents[1] / 'schemas' / cname)
                                for err in jsonschema.Draft202012Validator(def_contract).iter_errors(wf_doc):
                                    self.add('R18','error','definition-contract',err.message,('workflow',tid,''),troot/entry_rel)
                            # #141 S1 (Q6): validate non-output-schema gateDefinitions against wf-runner gate.schema.json#/$defs/declaration
                            gdefs = wf_doc.get('gateDefinitions')
                            if isinstance(gdefs, dict):
                                non_out = {gid: gval for gid, gval in gdefs.items() if not (isinstance(gval, dict) and gval.get('type') == 'output-schema')}
                                if non_out:
                                    gate_schema_path = self.tool / 'wf-runner' / 'schemas' / 'gate.schema.json'
                                    if not gate_schema_path.is_file():
                                        self.add('R18','error','gate-declaration','Missing wf-runner/schemas/gate.schema.json to validate non-output-schema gateDefinitions',('workflow',tid,''),troot/entry_rel)
                                    else:
                                        try:
                                            gate_schema = read_json(gate_schema_path)
                                            decl_validator = jsonschema.Draft202012Validator({
                                                '$schema': 'https://json-schema.org/draft/2020-12/schema',
                                                '$defs': gate_schema['$defs'],
                                                '$ref': '#/$defs/declaration',
                                            })
                                            for gid, gval in sorted(non_out.items()):
                                                for err in decl_validator.iter_errors(gval):
                                                    self.add('R18','error','gate-declaration',f'{gid}: {err.message}',('workflow',tid,''),troot/entry_rel)
                                        except (OSError, ValueError, KeyError) as gexc:
                                            self.add('R18','error','gate-declaration',f'Unreadable gate.schema.json: {gexc}',('workflow',tid,''),gate_schema_path)
                        except (OSError, ValueError):
                            self.add('R18','error','definition-contract','Unreadable workflow definition: '+str(entry_rel),('workflow',tid,''),troot/entry_rel)
                    # D7: schemas match team-group/schemas/ template bytes
                    sdir = troot / 'schemas'
                    tdir = self.tool / 'team-group' / 'schemas'
                    if sdir.is_dir() and tdir.is_dir():
                        for sf in sorted(sdir.glob('*.json')):
                            tpl = tdir / sf.name
                            if tpl.is_file() and sf.read_bytes() != tpl.read_bytes():
                                self.add('R18','error','D7','Schema differs from team-group template: '+sf.name,('workflow',tid,''),sf)
                except (OSError, ValueError):
                    self.add('R18','error','D6','Unreadable manifest.json in '+tid,('workflow',tid,''),mf_path)
            # Optional sidecar tool-lock.json (ai-tool-lock/v3)
            if (troot / 'tool-lock.json').is_file():
                try:
                    tl = read_json(troot / 'tool-lock.json')
                    if not isinstance(tl, dict) or tl.get('schema') != 'ai-tool-lock/v3':
                        self.add('R18','error','tool-lock-schema','Team tool-lock.json must be ai-tool-lock/v3.',('workflow',tid,''),troot/'tool-lock.json')
                    else:
                        self._check_tool_lock_v3(tl, ('workflow',tid,''), troot/'tool-lock.json')
                except (OSError, ValueError):
                    self.add('R18','error','tool-lock-schema','Unreadable tool-lock.json',('workflow',tid,''),troot/'tool-lock.json')
        # Detect unregistered tool/team-* directories
        for child in sorted(self.tool.iterdir()):
            if child.is_dir() and child.name.startswith('team-') and child.name != 'team-group':
                if child.name not in seen_paths and ('team-' + child.name[5:]) not in seen_ids:
                    self.add('R18','error','unregistered-team-root','Unregistered team directory: '+child.name,path=child)

    def check_agent_packages(self):
        # Map 78 P4.4: R19 agent-package-consistency (A1-A7, standalone agent/registry.json only)
        areg_file = self.agent / 'registry.json'
        if not areg_file.is_file():
            return
        try:
            doc = read_json(areg_file)
        except (OSError, ValueError):
            self.add('R19','error','agent-registry-invalid','Cannot parse agent/registry.json.',path=areg_file)
            return
        if not isinstance(doc, dict):
            return
        seen_paths = set()
        for row in (doc.get('agents') or []):
            aid = row.get('id', '')
            rel = row.get('path', '')
            st = row.get('state')
            if st not in {'active', 'temporary'}:
                self.add('R19','error','A7','Invalid state in agent/registry.json: '+aid+'='+str(st),('agent',aid,''),areg_file)
            aroot = self.agent / rel
            seen_paths.add(rel.replace('\\', '/').rstrip('/'))
            if not aroot.is_dir():
                self.add('R19','error','A7','Agent root missing: '+aid,('agent',aid,''),aroot); continue
            ok_seal, full_sha, errs = self._seal_check_raw(aroot)
            if not ok_seal:
                self.add('R19','error','A1','; '.join(errs[:5]),('agent',aid,''),aroot)
            elif full_sha and full_sha[:12] != row.get('sha256'):
                self.add('R19','error','A7','Agent registry sha256 mismatch: '+aid,('agent',aid,''),areg_file)
            mf_path = aroot / 'manifest.json'
            if not mf_path.is_file():
                self.add('R19','error','A2','Agent manifest.json missing: '+aid,('agent',aid,''),mf_path); continue
            try:
                m = read_json(mf_path)
            except (OSError, ValueError):
                self.add('R19','error','A2','Unreadable manifest.json: '+aid,('agent',aid,''),mf_path); continue
            if m.get('schema') != 'ai-agent/v2' or m.get('id') != aid or not m.get('prompt') or not m.get('runnerWorkflow'):
                self.add('R19','error','A2','Agent manifest must be ai-agent/v2 with id==registry id, prompt, runnerWorkflow: '+aid,('agent',aid,''),mf_path)
            # A5: prompt / bundled workflow reachable
            if m.get('prompt') and not (aroot / m['prompt']).is_file():
                self.add('R19','error','A5','Agent prompt missing: '+m['prompt'],('agent',aid,''),aroot)
            if not (aroot / 'workflow' / 'manifest.json').is_file():
                self.add('R19','error','A4','Bundled workflow/manifest.json missing: '+aid,('agent',aid,''),aroot/'workflow')
            # A3: bundled skills/<sid>/ subroots
            skills_dir = aroot / 'skills'
            if skills_dir.is_dir():
                for sd in sorted(p for p in skills_dir.iterdir() if p.is_dir()):
                    ok_s, _, s_errs = self._seal_check_raw(sd)
                    if not ok_s:
                        self.add('R19','error','A3','Bundled skill unsealed '+sd.name+': '+'; '.join(s_errs[:3]),('agent',aid,''),sd)
                    smf = sd / 'manifest.json'
                    if not smf.is_file() or read_json(smf).get('schema') != 'ai-skill/v1':
                        self.add('R19','error','A3','Bundled skill manifest must be ai-skill/v1: '+sd.name,('agent',aid,''),sd)
            # A6: optional tool-lock.json (ai-tool-lock/v3)
            tl_rel = m.get('toolLock') or 'tool-lock.json'
            if (aroot / tl_rel).is_file():
                try:
                    tl = read_json(aroot / tl_rel)
                    if not isinstance(tl, dict) or tl.get('schema') != 'ai-tool-lock/v3':
                        self.add('R19','error','A6','tool-lock.json must be ai-tool-lock/v3: '+aid,('agent',aid,''),aroot/tl_rel)
                    else:
                        self._check_tool_lock_v3(tl, ('agent',aid,''), aroot/tl_rel)
                except (OSError, ValueError):
                    self.add('R19','error','A6','Unreadable tool-lock.json: '+aid,('agent',aid,''),aroot/tl_rel)

    def check_skill_resources(self):
        # Map 78 P4.4: R20 skill-resource-consistency (S1-S5, registered ONLY; NEVER scans 1646 market)
        treg_file = self.tool / 'registry.json'
        if not treg_file.is_file():
            return
        try:
            doc = read_json(treg_file)
        except (OSError, ValueError):
            self.add('R20','error','tool-registry-invalid','Cannot parse tool/registry.json.',path=treg_file)
            return
        if not isinstance(doc, dict):
            return
        for row in (doc.get('skills') or []):
            sid = row.get('id', '')
            rel = row.get('path', '')
            st = row.get('state')
            if st not in {'active', 'declared', 'temporary'}:
                self.add('R20','error','S5','Invalid skill state: '+sid+'='+str(st),('skill',sid,''),treg_file)
            sroot = self.tool / rel
            if not sroot.is_dir():
                self.add('R20','error','S5','Skill root missing: '+sid,('skill',sid,''),sroot); continue
            ok_seal, full_sha, errs = self._seal_check_raw(sroot)
            if not ok_seal:
                self.add('R20','error','S1','; '.join(errs[:5]),('skill',sid,''),sroot)
            elif full_sha and full_sha[:12] != row.get('sha256'):
                self.add('R20','error','S5','Skill registry sha256 mismatch: '+sid,('skill',sid,''),treg_file)
            mf_path = sroot / 'manifest.json'
            if not mf_path.is_file():
                self.add('R20','error','S2','Skill manifest.json missing: '+sid,('skill',sid,''),mf_path); continue
            try:
                m = read_json(mf_path)
            except (OSError, ValueError):
                self.add('R20','error','S2','Unreadable manifest.json: '+sid,('skill',sid,''),mf_path); continue
            if m.get('schema') != 'ai-skill/v1' or m.get('id') != sid or not m.get('entry'):
                self.add('R20','error','S2','Skill manifest must be ai-skill/v1 with id==registry id and entry: '+sid,('skill',sid,''),mf_path)
            elif not (sroot / m['entry']).is_file():
                self.add('R20','error','S3','Skill entry missing: '+m['entry'],('skill',sid,''),sroot)

    def closure(self,key):
        seen=set();todo=[key]
        while todo:
            item=todo.pop()
            if item in seen:continue
            seen.add(item);todo.extend(self.edges.get(item,[]))
        return seen

    def check_closures(self):
        for root in list(self.resources):
            if root[0] not in {'agent','workflow'}:continue
            closure=self.closure(root)
            groups={}
            for kind,ident,version in closure:groups.setdefault((kind,ident),set()).add(version)
            if any(len(versions)>1 for versions in groups.values()):self.add('R12','error','version-conflict','Dependency closure selects conflicting versions of one resource.',root)
            if root[0]=='agent':
                allowed={tuple(item) for item in self.resources[root].get('allowedDependencies',[])}
                if any(item[0] in {'workflow','skill','pack'} and item not in allowed for item in closure):
                    self.add('R12','error','closure-not-authorized','A transitive resource is not authorized by the consuming Agent exact tool-lock.',root)
            pack_ids={ident for kind,ident,version in closure if kind=='pack'}
            for key in closure:
                conflicts=self.resources.get(key,{}).get('conflicts',[])
                if isinstance(conflicts,list) and any(c in pack_ids for c in conflicts if isinstance(c,str)):
                    self.add('R12','error','pack-conflict','Selected Pack closure contains explicitly conflicting Packs.',root)
                # Map 78 #95: pack skillIds expand under id-only tool-lock/v3, not exact version pins.
                pass

    def governance(self):
        for root in [self.tool,self.agent]:
            try:safe_path(root,'registry.json')
            except (ValueError,OSError,RuntimeError):continue
            if not root.is_dir():continue
            for entry in sorted(root.iterdir()):
                if not entry.is_dir() or reparse(entry):continue
                if entry.name=='_registry':
                    for file in entry.iterdir():
                        if file.is_file() and file.suffix.lower() in EXEC_SUFFIXES:self.add('R10','warning','metadata-script','Historical metadata script is classified only; it is not executed.',path=file)
                elif entry.name=='_sources':
                    self.add('R10','info','source-snapshots','Source snapshots are classified separately; their content is not executed or release-audited.',path=entry)
                # Map 3 / 1A: the former unversioned-root-items warning keyed off current.json and
                # a versions/ sibling. A flat resource root legitimately carries its own content at
                # the root, so there is no versions/current shape left to validate here.

    def run(self):
        self.discover()
        if self.select:
            self.check_current_r2()
        else:
            # Inventory scope: every enabled registry entry is released from its resource root.
            # The manifest version is read as a label; a root with no readable label is released
            # with an empty one so the missing manifest reports under R4/R2 instead of vanishing.
            for kind in SCHEMAS:
                for ident in sorted(self.registered[kind]):
                    try:
                        _root, manifest, _manifest_path = self.read_root_manifest(kind, ident)
                    except (OSError,ValueError,KeyError,TypeError,RuntimeError):
                        manifest=None
                    label=manifest.get('version') if isinstance(manifest,dict) else None
                    label=label if isinstance(label,str) else ''
                    self.current[(kind,ident)]=label
                    self.release(kind,ident,label)
        if self.bridge:
            config=self.load(self.bridge,'R1')
            section=config.get('defaults',{}) if isinstance(config,dict) else {}
            defaults=section.get('agentVersions',{}) if isinstance(section,dict) else None
            if isinstance(defaults,dict):
                for ident,version in defaults.items():
                    if ident in self.registered['agent'] and valid_version(version):
                        self.release('agent',ident,version)
                        self.add('R13','info','platform-default','Explicit platform default is tracked independently of shared current.',('agent',ident,version),self.bridge)
                    else:self.add('R13','error','invalid-platform-default','Platform default must identify a registered exact Agent release.',path=self.bridge)
            else:self.add('R13','error','invalid-platform-default','Platform defaults must be an object.',path=self.bridge)
            peer_workflows=[key for key,record in self.resources.items() if record.get('peerStages')]
            if peer_workflows:
                capabilities=config.get('capabilities') if isinstance(config,dict) else None
                checks=config.get('checks') if isinstance(config,dict) else None
                declared=(isinstance(capabilities,dict) and capabilities.get('peerDispatch') is True) or \
                         (isinstance(checks,dict) and checks.get('peerDispatch') is True)
                if not declared:
                    for key in peer_workflows:
                        self.add('R7','error','peer-capability-undeclared','Peer delegation needs an explicit peerDispatch capability declaration in the supplied platform configuration.',key,self.bridge)
        selected=None
        if self.select:
            match=re.fullmatch(r'(workflow|agent|skill|pack|tool):([a-z0-9][a-z0-9._-]*)@(.+)',self.select)
            if match and valid_version(match[3]) and match[2] in self.registered[match[1]]:
                selected=(match[1],match[2],match[3]);self.release(*selected)
            else:self.add('R1','error','invalid-selection','Selection must name an enabled resource and exact version.')
        self.check_extensions();self.check_peer_coverage();self.check_closures();self.governance()
        self.check_team_resources();self.check_agent_packages();self.check_skill_resources()
        self.check_injection_budget()
        closure=self.closure(selected) if selected else set(self.resources)
        # 3.1-A F-3 (T-P2) kept R2 global so drift stays visible. 0.9.0 (Map 2 P3, #19/#26):
        # in SELECTION scope R2 blocks only when it is the candidate itself -- R2 is an identity
        # label on that resource's own published bytes, and only a new release of it can fix it.
        # Every other pre-existing error stays in findings[] and is listed in decision.preExisting,
        # so nothing is hidden while a candidate is not held hostage by bytes it cannot change.
        # Inventory scope keeps the global blocker set unchanged (D-66 protection).
        def blocks(finding):
            if finding['severity'] != 'error':
                return False
            if not selected:
                return True
            if finding['kind'] == 'repository':
                return True
            if finding['rule'] == 'R2':
                if (finding['kind'], finding['id'], finding['version']) == selected:
                    return True
                return (not finding['version'] and finding['kind'] == selected[0]
                        and finding['id'] == selected[1])
            return ((finding['kind'], finding['id'], finding['version']) in closure
                    or (not finding['version'] and any(k == finding['kind'] and i == finding['id']
                                                       for k, i, v in closure)))
        blockers=[f for f in self.findings if blocks(f)]
        pre_existing=[f for f in self.findings if selected and f['severity']=='error' and f not in blockers]
        counts=Counter(f['severity'] for f in self.findings)
        exit_code=1 if blockers else 2 if counts['warning'] else 0
        return dict(schema='ai-repo-lint-report/v1',version=VERSION,generatedAt=datetime.now(timezone.utc).isoformat(),
                    roots=dict(tool=str(self.tool),agent=str(self.agent)),selection=self.select,
                    summary=dict(errors=counts['error'],warnings=counts['warning'],infos=counts['info'],
                                 resourceCount=len(self.resources),checkedFiles=self.checked_files,catalogCount=self.catalog_count,
                                 registeredCounts={k:len(v) for k,v in self.registered.items()},exitCode=exit_code),
                    decision=dict(scope='selection' if self.select else 'inventory',status='blocked' if blockers else 'static-pass',
                                  runtimeStatus='not-validated',blockingFindings=blockers,preExisting=pre_existing),
                    coverage=dict(releases=('global resource-root manifest/Workflow-definition identity checks plus full selected closure and supplied platform defaults'
                                            if selected else 'enabled resource roots, exact dependencies, requested explicit release and supplied platform defaults'),
                                  globalR2=('all registered resource-root manifest id and Workflow definition id checks'
                                            if selected else 'included in full resource-root audit'),
                                  historicalVersions='not exhaustive',sourceSnapshots='classified only',execution='none',
                                  pointers='not read (flat resource roots; see Map 3 1A)'),
                    resources=[self.resources[k] for k in sorted(self.resources)],findings=self.findings)


def software_lint_merge(report: dict, findings: list) -> dict:
    """Fold a companion linter's findings into the same report and decision (no parallel surface)."""
    counts_key = {'error': 'errors', 'warning': 'warnings', 'info': 'infos'}
    for finding in findings:
        if finding not in report['findings']:
            report['findings'].append(finding)
            report['summary'][counts_key[finding['severity']]] += 1
    blockers = [f for f in findings if f['severity'] == 'error']
    for f in blockers:
        if f not in report['decision']['blockingFindings']:
            report['decision']['blockingFindings'].append(f)
    if blockers:
        report['decision']['status'] = 'blocked'
        report['summary']['exitCode'] = 1
    elif report['summary']['warnings'] and report['summary']['exitCode'] == 0:
        report['summary']['exitCode'] = 2
    return report


def check_new_release(report: dict, args) -> None:
    """F-3: a release that is being staged must carry SOURCE.json and agree with its own bytes."""
    m = re.fullmatch(r'(workflow|agent|skill|pack|tool):([a-z0-9][a-z0-9._-]*)@([0-9]+\.[0-9]+\.[0-9]+)',
                     args.new_release or '')
    finding = None
    if not m:
        finding = dict(rule='R16', severity='error', code='new-release-selector', kind='repository',
                       id='', version='', path='', message='--new-release must name kind:id@exact-semver.')
    else:
        kind, ident, version = m.group(1), m.group(2), m.group(3)
        root = args.agent_root if kind == 'agent' else args.tool_root
        folder = {'workflow': '', 'agent': '', 'skill': 'skills/', 'pack': 'packs/', 'tool': ''}.get(kind, '')
        # Map 3 / 1A: the staged resource is its flat root (manifest.json + SHA256SUMS + SOURCE.json).
        release = root / (folder + ident)
        for name, code in (('SOURCE.json', 'new-release-source-missing'),
                          ('SHA256SUMS', 'new-release-manifest-missing')):
            if not (release / name).is_file():
                finding = dict(rule='R16', severity='error', code=code, kind=kind, id=ident, version=version,
                               path=str(release / name),
                               message='A staged release must carry ' + name + ' (provenance and two-way seal).')
                break
        if finding is None:
            try:
                manifest = read_json(release / 'manifest.json')
                if manifest.get('id') != ident or manifest.get('version') != version:
                    finding = dict(rule='R2', severity='error', code='new-release-manifest-mismatch', kind=kind,
                                   id=ident, version=version, path=str(release / 'manifest.json'),
                                   message='Staged release manifest id/version differs from the selector.')
            except (OSError, ValueError, RecursionError):
                finding = dict(rule='R2', severity='error', code='new-release-manifest-unreadable', kind=kind,
                               id=ident, version=version, path=str(release / 'manifest.json'),
                               message='Staged release manifest cannot be read.')
    if finding:
        report['findings'].append(finding)
        report['summary']['errors'] += 1
        report['decision']['blockingFindings'].append(finding)
        report['decision']['status'] = 'blocked'
        report['summary']['exitCode'] = 1


def scan(tool_root: Path, agent_root: Path, select: Optional[str]=None, bridge: Optional[Path]=None):
    return Scanner(tool_root,agent_root,select,bridge).run()


def markdown(report):
    summary=report['summary']
    lines=['# Repository Health Report','',f"Generated: {report['generatedAt']}",'',
           f"Resources: {summary['resourceCount']}; hashed files: {summary['checkedFiles']}; errors: {summary['errors']}; warnings: {summary['warnings']}.",'',
           f"Static decision: {report['decision']['status']}. Runtime capability: not validated. No resource code was executed.",'',
           '| Rule | Severity | Resource | Code | Path |','|---|---|---|---|---|']
    for f in report['findings']:
        values=[f['rule'],f['severity'],f"{f['kind']}:{f['id']}@{f['version']}",f['code'],f['path']]
        lines.append('| '+' | '.join(str(v).replace('|','\\|').replace('\n',' ') for v in values)+' |')
    return '\n'.join(lines)+'\n'




def canonical(value):
    return str(Path(value)).replace('\\', '/').rstrip('/')


def root_parts(value):
    return [part for part in canonical(value).split('/') if part]


def snapshot_root(value, expected):
    parts = root_parts(value)
    return len(parts) >= 3 and parts[-1] == expected and parts[-2] == 'snapshot' and parts[-3] == 'work'


def write_probe(root):
    """D04 enforcement probe: the platform-declared shared mounts must be read-only.
    A successful write means the bind is not read-only -> blocking violation."""
    probe = Path(root) / '.repo-lint-write-probe'
    try:
        with probe.open('x', encoding='utf-8') as stream:
            stream.write('probe')
    except FileExistsError:
        return 'violation-stale-probe'
    except OSError:
        return 'denied'
    try:
        probe.unlink()
    except OSError:
        pass
    return 'violation-writable'

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tool-root',type=Path,required=True)
    parser.add_argument('--agent-root',type=Path,required=True)
    parser.add_argument('--software-root',type=Path)
    parser.add_argument('--software-new-release',action='store_true')
    parser.add_argument('--governance-root',type=Path,
                        help='Governance repository root; enables the R16 restatement-vs-authority check (D-66).')
    parser.add_argument('--new-release',
                        help='kind:id@version of a release being staged; it must carry SOURCE.json (F-3).')
    parser.add_argument('--select')
    parser.add_argument('--bridge',type=Path)
    parser.add_argument('--report',type=Path,required=True)
    parser.add_argument('--markdown',type=Path)
    parser.add_argument('--scope',choices=['live','snapshot'],required=True)
    args=parser.parse_args()
    outputs=[p for p in [args.report,args.markdown] if p]
    if len({str(p.resolve()).casefold() for p in outputs}) != len(outputs):
        parser.error('Report outputs must be distinct physical paths')
    for output in outputs:
        if any(inside(output,root) for root in [args.tool_root,args.agent_root,args.software_root] if root):
            parser.error('Reports must be outside the inspected shared repositories')
        if output.exists():parser.error('Refusing to overwrite an existing report')
    if args.scope=='live':
        if canonical(args.tool_root)!='/shared/tool' or canonical(args.agent_root)!='/shared/agent' or (
                args.software_root and canonical(args.software_root)!='/shared/software'):
            parser.error("live scope requires the platform's read-only jail mounts for every root it is "
                         "given: /shared/tool, /shared/agent and, when a software root is passed, "
                         "/shared/software (D04 declaration; BP-1: one binding set for all three roots)")
    else:
        if canonical(args.tool_root)=='/shared/tool' or canonical(args.agent_root)=='/shared/agent':
            parser.error("snapshot scope cannot point at the live jail shared mounts; use scope=live")
    probes={'tool':write_probe(args.tool_root),'agent':write_probe(args.agent_root)} if args.scope=='live' else {}
    report=scan(args.tool_root,args.agent_root,args.select,args.bridge)
    if args.governance_root:
        # 3.1-A F-3 (T-P2, D-66): the five restatements must not drift from the authority block.
        import governance_lint
        report = software_lint_merge(report, governance_lint.lint_governance(args.governance_root))
    if args.new_release:
        check_new_release(report, args)
    if args.software_root:
        # 3.0 S-P3a: the third shared repository joins the same decision, not a parallel one.
        import software_lint
        report = software_lint.merge(report, software_lint.lint_software_root(
            args.software_root, new_release=args.software_new_release), args.software_root)
    report['scope']=args.scope
    report['processExitPolicy']='blockers-only'
    report['sharedWriteProbe']=dict(applied=args.scope=='live',**probes)
    for name,probe_result in probes.items():
        if str(probe_result).startswith('violation'):
            finding=dict(rule='R1',severity='error',code='shared-write-enabled',kind='repository',id='',version='',
                         path='/shared/'+name,message='Declared read-only shared mount accepted a write probe ('+str(probe_result)+'); D04 read-only enforcement failed.')
            if finding not in report['findings']:
                report['findings'].append(finding);report['summary']['errors']+=1
            if finding not in report['decision']['blockingFindings']:
                report['decision']['blockingFindings'].append(finding)
            report['decision']['status']='blocked';report['summary']['exitCode']=1
    for output in outputs:output.parent.mkdir(parents=True,exist_ok=True)
    with args.report.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=False,indent=2);stream.write('\n')
    if args.markdown:
        with args.markdown.open('x',encoding='utf-8') as stream:stream.write(markdown(report))
    print(json.dumps(dict(report=str(args.report),summary=report['summary'],decision=report['decision']['status'],scope=report['scope'])))
    # 0.3.0 executable-via-runner policy: only blockers fail the process; warnings
    # remain report data (classic exitCode 0/1/2 is preserved in summary.exitCode).
    return 1 if report['summary']['exitCode']==1 else 0


if __name__=='__main__':
    raise SystemExit(main())
