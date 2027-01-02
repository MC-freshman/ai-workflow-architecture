#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""environment-bridge / bridge.py — 唯一薄桥门面（Map #45 P3）。

所有动词向 stdout 输出单份 UTF-8 `ai-bridge-result/v1` JSON：machine 保留
下游结构化载荷与错误码，humanSummary/header 由 environment-renderer 渲染。
只用 Python 3.9 标准库；不导入 harness-adapters、内核或引擎代码。
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

ROOT_MARKERS = ('tool', 'agent', 'software')

ROOT_MAX_UP = 6

BASE = None

TOOL = None

TERMINAL_STATES = {'succeeded', 'failed', 'stopped', 'blocked'}

KNOWN_VERBS = ['summary', 'menu', 'guard', 'notice', 'env', 'upgrade-check', 'upgrade-apply', 'dispatch', 'next', 'execute', 'submit', 'status', 'stop', 'probe', 'delegate', 'run-trace', 'run-metrics']

CAPABILITY_REASONS = {'missing_capability', 'resource_unavailable', 'selection_out_of_pool', 'permission_denied', 'binding_missing', 'profile_invalid', 'probe_failed', 'render_failed'}

CLIENT_MAP_REL = 'config/client-map.json'

_DISPATCH_VALUES = ('runnable', 'delegated', 'cli', 'control-only')

_STATUS_VALUES = ('active', 'unverified')

_CLIENT_ID_RE = re.compile('^[a-z0-9][a-z0-9-]{0,63}$')

_CLIENT_MAP_CACHE = None

_CLIENT_MAP_ERROR = None

class CliError(Exception):

    def __init__(self, code, message, reason=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.reason = None
        if code == 'CAPABILITY_UNAVAILABLE':
            self.reason = reason if reason in CAPABILITY_REASONS else 'resource_unavailable'

class _Parser(argparse.ArgumentParser):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **dict(kwargs, allow_abbrev=False))

    def error(self, message):
        if any((marker in message for marker in ('argument cmd: invalid choice', 'unrecognized arguments', 'the following arguments are required', 'expected one argument'))):
            raise CliError('VERSION_CONFLICT', '调用面不兼容：' + message)
        raise CliError('INVALID_REQUEST', message)

def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all(((here / marker).is_dir() for marker in ROOT_MARKERS)):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None

def _load_workspace_env():
    raw = os.environ.get('SUNMAO_WORKSPACE')
    if not raw or not raw.strip():
        return None
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    if not resolved.is_dir():
        raise CliError('ROOT_NOT_FOUND', 'SUNMAO_WORKSPACE is not a directory: ' + raw)
    manifest = resolved / 'sunmao.workspace.json'
    if not manifest.is_file():
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'SUNMAO_WORKSPACE has no sunmao.workspace.json: ' + raw)
    try:
        doc = json.loads(manifest.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'sunmao.workspace.json unreadable or invalid: ' + str(exc))
    if not isinstance(doc, dict) or doc.get('schema') != 'sunmao.workspace/v1':
        raise CliError('WORKSPACE_SCHEMA_INVALID', 'workspace schema must be sunmao.workspace/v1')
    engine = doc.get('engine')
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or not engine.get('version'):
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', 'sunmao.engine.json')
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or '..' in Path(manifest_name).parts:
        raise CliError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.manifest is invalid')
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        try:
            edoc = json.loads(engine_manifest.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise CliError('WORKSPACE_CONTRACT_INVALID', 'sunmao.engine.json unreadable or invalid: ' + str(exc))
        if not isinstance(edoc, dict) or edoc.get('schema') != 'sunmao.engine/v1':
            raise CliError('WORKSPACE_SCHEMA_INVALID', 'engine schema must be sunmao.engine/v1')
        if edoc.get('version') != engine['version']:
            raise CliError('ENGINE_VERSION_MISMATCH', 'workspace requires engine %s but engine manifest is %s' % (engine['version'], edoc.get('version')))
    return resolved


def _repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    workspace_root = _load_workspace_env()
    env_root = os.environ.get('AI_ROOT')
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all(((resolved / marker).is_dir() for marker in ROOT_MARKERS)):
            raise CliError('ROOT_NOT_FOUND', 'AI_ROOT does not contain tool/, agent/ and software/')
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if workspace_root is None or os.path.normcase(str(resolved)) != os.path.normcase(str(workspace_root)):
                raise CliError(
                    'ROOT_CONFLICT',
                    f'AI_ROOT ({resolved}) does not match script workspace root ({script_root}); '
                    'refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) '
                    'or run the script inside AI_ROOT.'
                )
        return resolved
    if workspace_root is not None:
        return workspace_root
    if script_root is not None:
        return script_root
    raise CliError('ROOT_NOT_FOUND', 'cannot locate repo root containing tool/, agent/ and software/')

def _emit_obj(obj):
    try:
        sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    except (AttributeError, ValueError):
        pass
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + '\n')
    sys.stdout.flush()

def _base():
    if BASE is None:
        raise CliError('ROOT_NOT_FOUND', 'repository root is not resolved')
    return BASE

def _validate_client_map_doc(doc):
    if not isinstance(doc, dict):
        return 'root must be a JSON object'
    if set(doc) != {'schema', 'platforms', 'clients'}:
        return 'unknown or missing top-level field: ' + ','.join(sorted(doc))
    if doc.get('schema') != 'ai-client-map/v1':
        return 'schema must be ai-client-map/v1'
    platforms = doc.get('platforms')
    if not isinstance(platforms, list) or not platforms:
        return 'platforms must be a non-empty array'
    if any((not isinstance(item, str) or not _CLIENT_ID_RE.fullmatch(item) for item in platforms)):
        return 'platforms contains an invalid id'
    if len(set(platforms)) != len(platforms):
        return 'platforms contains a duplicate'
    clients = doc.get('clients')
    if not isinstance(clients, list) or not clients:
        return 'clients must be a non-empty array'
    allowed = {'client', 'platform', 'dispatch', 'status', 'displayName'}
    seen = set()
    for (index, row) in enumerate(clients):
        if not isinstance(row, dict):
            return 'clients[%d] must be an object' % index
        if set(row) - allowed:
            return 'clients[%d] has unknown field: %s' % (index, ','.join(sorted(set(row) - allowed)))
        for key in ('client', 'platform', 'dispatch', 'status'):
            if not isinstance(row.get(key), str) or not row[key]:
                return 'clients[%d].%s must be a non-empty string' % (index, key)
        if 'displayName' in row and (not isinstance(row['displayName'], str) or not row['displayName']):
            return 'clients[%d].displayName must be a non-empty string' % index
        name = row['client']
        if not _CLIENT_ID_RE.fullmatch(name):
            return 'clients[%d].client has an invalid id' % index
        if name in seen:
            return 'duplicate client ' + name
        seen.add(name)
        if row['platform'] not in platforms:
            return 'client %s references unknown platform %s' % (name, row['platform'])
        if row['dispatch'] not in _DISPATCH_VALUES:
            return 'client %s has invalid dispatch %s' % (name, row['dispatch'])
        if row['status'] not in _STATUS_VALUES:
            return 'client %s has invalid status %s' % (name, row['status'])
        if row['dispatch'] == 'runnable' and row['platform'] != name:
            return 'runnable client %s must use platform %s' % (name, name)
        if row['dispatch'] == 'delegated' and row['platform'] == name:
            return 'delegated client %s must use another platform' % name
    return None

def _client_map():
    global _CLIENT_MAP_CACHE, _CLIENT_MAP_ERROR
    if _CLIENT_MAP_CACHE is not None:
        return _CLIENT_MAP_CACHE
    if _CLIENT_MAP_ERROR:
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    path = _base() / 'config' / 'client-map.json'
    try:
        raw = path.read_text(encoding='utf-8-sig')
    except OSError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': missing or unreadable: ' + str(exc)
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': invalid JSON: ' + str(exc)
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    problem = _validate_client_map_doc(doc)
    if problem:
        _CLIENT_MAP_ERROR = CLIENT_MAP_REL + ': ' + problem
        raise CliError('CLIENT_MAP_INVALID', _CLIENT_MAP_ERROR)
    _CLIENT_MAP_CACHE = doc
    return doc

def _default_end():
    """Omitted --end: auto-select single platform only; multi-platform workspace rejects."""
    platforms = _client_map()['platforms']
    if len(platforms) != 1:
        raise CliError('CLIENT_MAP_INVALID', '--end is required: config/client-map.json lists %d platforms (%s)' % (len(platforms), ', '.join(platforms)))
    return platforms[0]

def _validate_platform(end):
    platforms = _client_map()['platforms']
    if end not in platforms:
        raise CliError('INVALID_REQUEST', 'unknown platform "%s"; expected one of: %s' % (end, ', '.join(platforms)))
    return platforms

def _validate_client(end, client):
    if client is None:
        return None
    doc = _client_map()
    rows = {row['client']: row for row in doc['clients']}
    if not isinstance(client, str) or not client or client not in rows:
        raise CliError('INVALID_REQUEST', 'unknown client "%s"; expected one of: %s' % (client, ', '.join(rows)))
    platform = rows[client]['platform']
    if platform != end:
        raise CliError('INVALID_REQUEST', 'client "%s" belongs to platform "%s", not --end "%s"' % (client, platform, end))
    return client

def _validate_invocation(end, client):
    _validate_platform(end)
    return _validate_client(end, client)
