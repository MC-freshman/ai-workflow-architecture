#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Minimal stdio MCP Hub server (Map 103 PC.1 + #154/#155 S-09).

Pure Python 3.9+ standard library. Exposes strictly 3 read-only tools:
- `wf_summary(project)` -> `bridge.py summary --project <project>` (no --end/--client/ownerEnd)
- `wf_run_trace(runId, maxNodes?)` -> `bridge.py run-trace --end <pinned> --client <pinned> --run-id <id> --projection narrow`
- `wf_run_metrics(windowStartMs?, windowEndMs?, asOfMs?)` -> `bridge.py run-metrics --end <pinned> --client <pinned> --projection narrow`

Never exposes override keys (`end`/`client`/`stateRoot`/`runsRoot`/`projection`), never exposes
interrupt or write tools, verifies `projection == "narrow"` and `ownerEnd == pinned_end` on
audit views, kills the full process tree on timeout, and emits newline-delimited UTF-8 JSON-RPC 2.0.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional, Tuple

ROOT_MARKERS = ('tool', 'agent', 'software')
ROOT_MAX_UP = 6
PROTOCOL_VERSION = '2024-11-05'
SERVER_NAME = 'wf-hub-mcp'
SERVER_VERSION = '0.2.0'
BRIDGE_REL = Path('tool') / 'environment-bridge' / 'bridge.py'
CLIENT_MAP_REL = Path('config') / 'client-map.json'
BRIDGE_TIMEOUT_SECONDS = 30
PROJECT_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
RUN_ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')

WF_SUMMARY_TOOL = {
    'name': 'wf_summary',
    'description': (
        'Read-only project summary wrapper around '
        'tool/environment-bridge/bridge.py summary --project <project>. '
        'Never accepts end/client/root overrides and never mutates state.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'project': {
                'type': 'string',
                'pattern': r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$',
                'description': 'Target project id (no end/client/root overrides accepted).',
            }
        },
        'required': ['project'],
        'additionalProperties': False,
    },
}

WF_RUN_TRACE_TOOL = {
    'name': 'wf_run_trace',
    'description': (
        'Read-only narrow-projected run trace view via bridge.py run-trace. '
        'Uses pinned server --end/--client and enforces ownerEnd == pinned_end.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'runId': {
                'type': 'string',
                'pattern': r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$',
                'description': 'Target run id belonging to the pinned platform.',
            },
            'maxNodes': {
                'type': 'integer',
                'minimum': 1,
                'maximum': 2000,
                'description': 'Optional span cap (default 2000).',
            },
        },
        'required': ['runId'],
        'additionalProperties': False,
    },
}

WF_RUN_METRICS_TOOL = {
    'name': 'wf_run_metrics',
    'description': (
        'Read-only narrow-projected platform metrics view via bridge.py run-metrics. '
        'Uses pinned server --end/--client and enforces ownerEnd == pinned_end.'
    ),
    'inputSchema': {
        'type': 'object',
        'properties': {
            'windowStartMs': {'type': 'integer', 'minimum': 0},
            'windowEndMs': {'type': 'integer', 'minimum': 0},
            'asOfMs': {'type': 'integer', 'minimum': 0},
        },
        'additionalProperties': False,
    },
}

EXPOSED_TOOLS = [WF_SUMMARY_TOOL, WF_RUN_TRACE_TOOL, WF_RUN_METRICS_TOOL]
ALLOWED_TOOL_NAMES = frozenset(t['name'] for t in EXPOSED_TOOLS)


class RootResolutionError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _find_workspace_root(start: Path) -> Optional[Path]:
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / marker).is_dir() for marker in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _load_workspace_env() -> Optional[Path]:
    raw = os.environ.get('SUNMAO_WORKSPACE')
    if not raw or not raw.strip():
        return None
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    if not resolved.is_dir():
        raise RootResolutionError('ROOT_NOT_FOUND', 'SUNMAO_WORKSPACE is not a directory: ' + raw)
    manifest = resolved / 'sunmao.workspace.json'
    if not manifest.is_file():
        raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'SUNMAO_WORKSPACE has no sunmao.workspace.json: ' + raw)
    try:
        doc = json.loads(manifest.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'sunmao.workspace.json unreadable or invalid: ' + str(exc))
    if not isinstance(doc, dict) or doc.get('schema') != 'sunmao.workspace/v1':
        raise RootResolutionError('WORKSPACE_SCHEMA_INVALID', 'workspace schema must be sunmao.workspace/v1')
    engine = doc.get('engine')
    if not isinstance(engine, dict) or not isinstance(engine.get('version'), str) or not engine.get('version'):
        raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.version is missing')
    root_rel = engine.get('root', '.')
    if not isinstance(root_rel, str) or not root_rel:
        raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.root is invalid')
    manifest_name = engine.get('manifest', 'sunmao.engine.json')
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or '..' in Path(manifest_name).parts:
        raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'workspace engine.manifest is invalid')
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        try:
            edoc = json.loads(engine_manifest.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError) as exc:
            raise RootResolutionError('WORKSPACE_CONTRACT_INVALID', 'sunmao.engine.json unreadable or invalid: ' + str(exc))
        if not isinstance(edoc, dict) or edoc.get('schema') != 'sunmao.engine/v1':
            raise RootResolutionError('WORKSPACE_SCHEMA_INVALID', 'engine schema must be sunmao.engine/v1')
        if edoc.get('version') != engine['version']:
            raise RootResolutionError('ENGINE_VERSION_MISMATCH', 'workspace requires engine %s but engine manifest is %s' % (engine['version'], edoc.get('version')))
    return resolved


def locate_repo_root(explicit: Optional[str] = None) -> Path:
    if explicit:
        cand = Path(explicit).expanduser().resolve()
        if all((cand / marker).is_dir() for marker in ROOT_MARKERS):
            return cand
        raise ValueError('explicit --repo-root does not contain tool/, agent/, software/')
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    workspace_root = _load_workspace_env()
    env_root = os.environ.get('AI_ROOT')
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            raise RootResolutionError('ROOT_NOT_FOUND', 'AI_ROOT does not contain tool/, agent/, software/')
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if workspace_root is None or os.path.normcase(str(resolved)) != os.path.normcase(str(workspace_root)):
                raise RootResolutionError(
                    'ROOT_CONFLICT',
                    'AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. '
                    'Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT.'
                    % (resolved, script_root),
                )
        return resolved
    if workspace_root is not None:
        return workspace_root
    if script_root is not None:
        return script_root
    raise RootResolutionError('ROOT_NOT_FOUND', 'cannot locate repo root containing tool/, agent/, software/')


def validate_binding(repo_root: Path, end: str, client: str) -> None:
    cmap_path = repo_root / CLIENT_MAP_REL
    if not cmap_path.is_file():
        raise ValueError('missing client map: ' + str(cmap_path))
    try:
        doc = json.loads(cmap_path.read_bytes().decode('utf-8-sig'))
    except (OSError, ValueError) as exc:
        raise ValueError('invalid client map: ' + str(exc))
    if not isinstance(doc, dict) or doc.get('schema') != 'ai-client-map/v1':
        raise ValueError('client map schema must be ai-client-map/v1')
    platforms = doc.get('platforms')
    clients = doc.get('clients')
    if not isinstance(platforms, list) or end not in platforms:
        raise ValueError('unknown platform --end: %r' % (end,))
    if not isinstance(clients, list):
        raise ValueError('client map clients field must be a list')
    matched = None
    for row in clients:
        if isinstance(row, dict) and row.get('client') == client:
            matched = row
            break
    if matched is None:
        raise ValueError('unknown --client: %r' % (client,))
    if matched.get('platform') != end:
        raise ValueError(
            'client %r belongs to platform %r, not --end %r'
            % (client, matched.get('platform'), end)
        )


def _py_env() -> Dict[str, str]:
    env = dict(os.environ)
    env['PYTHONUTF8'] = '1'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    return env


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def _kill_proc_tree(proc: subprocess.Popen) -> None:
    if os.name == 'nt':
        try:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)], capture_output=True, timeout=5)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass
    else:
        try:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass


def _run_bridge(repo_root: Path, command: str, bridge_args: List[str]) -> Tuple[Optional[Dict[str, Any]], int, str]:
    bridge_path = repo_root / BRIDGE_REL
    argv = [sys.executable, '-B', str(bridge_path), command] + list(bridge_args)
    popen_kwargs: Dict[str, Any] = {
        'cwd': str(repo_root),
        'env': _py_env(),
        'stdout': subprocess.PIPE,
        'stderr': subprocess.PIPE,
        'text': True,
        'encoding': 'utf-8',
        'errors': 'replace',
        'shell': False,
    }
    if os.name != 'nt':
        popen_kwargs['start_new_session'] = True
    try:
        proc = subprocess.Popen(argv, **popen_kwargs)
    except OSError as exc:
        err_doc = {
            'schema': 'ai-bridge-result/v1',
            'ok': False,
            'command': command,
            'error': {'code': 'INTERNAL_ERROR', 'message': str(exc)},
        }
        return err_doc, 1, _canonical_json(err_doc)
    try:
        stdout, stderr = proc.communicate(timeout=BRIDGE_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        _kill_proc_tree(proc)
        try:
            proc.communicate(timeout=2)
        except Exception:
            pass
        err_doc = {
            'schema': 'ai-bridge-result/v1',
            'ok': False,
            'command': command,
            'error': {'code': 'TIMEOUT', 'message': 'bridge %s timed out' % command},
        }
        return err_doc, 1, _canonical_json(err_doc)

    raw_out = (stdout or '').strip()
    parsed = None
    if raw_out:
        try:
            parsed = json.loads(raw_out)
        except ValueError:
            parsed = None
    if isinstance(parsed, dict):
        return parsed, proc.returncode, _canonical_json(parsed)

    err_doc = {
        'schema': 'ai-bridge-result/v1',
        'ok': False,
        'command': command,
        'error': {
            'code': 'INTERNAL_ERROR',
            'message': (stderr or raw_out or 'bridge returned non-JSON output')[:400],
        },
    }
    return err_doc, proc.returncode or 1, _canonical_json(err_doc)


def run_wf_summary(repo_root: Path, project: str) -> Tuple[str, bool]:
    # Per #154/#155 S-09: bridge.py summary does NOT accept --end/--client and carries no ownerEnd.
    parsed, rc, raw = _run_bridge(repo_root, 'summary', ['--project', project])
    is_error = (rc != 0) or (not isinstance(parsed, dict)) or (parsed.get('ok') is not True)
    return raw, is_error


def _check_audit_ownership(parsed: Optional[Dict[str, Any]], command: str, pinned_end: str) -> Optional[str]:
    if not isinstance(parsed, dict) or parsed.get('ok') is not True:
        return None
    machine = parsed.get('machine')
    if not isinstance(machine, dict):
        err_doc = {
            'schema': 'ai-bridge-result/v1',
            'ok': False,
            'command': command,
            'error': {'code': 'UNAUTHORIZED', 'message': 'missing machine payload in audit view'},
        }
        return _canonical_json(err_doc)
    if machine.get('projection') != 'narrow' or machine.get('ownerEnd') != pinned_end:
        err_doc = {
            'schema': 'ai-bridge-result/v1',
            'ok': False,
            'command': command,
            'error': {'code': 'UNAUTHORIZED', 'message': 'audit view ownerEnd or projection mismatch'},
        }
        return _canonical_json(err_doc)
    return None


def run_wf_run_trace(repo_root: Path, pinned_end: str, pinned_client: str, run_id: str, max_nodes: Optional[int] = None) -> Tuple[str, bool]:
    bargs = ['--end', pinned_end, '--client', pinned_client, '--run-id', run_id, '--projection', 'narrow']
    if max_nodes is not None:
        bargs += ['--max-nodes', str(max_nodes)]
    parsed, rc, raw = _run_bridge(repo_root, 'run-trace', bargs)
    mismatch = _check_audit_ownership(parsed, 'run-trace', pinned_end)
    if mismatch is not None:
        return mismatch, True
    is_error = (rc != 0) or (not isinstance(parsed, dict)) or (parsed.get('ok') is not True)
    return raw, is_error


def run_wf_run_metrics(
    repo_root: Path,
    pinned_end: str,
    pinned_client: str,
    window_start_ms: Optional[int] = None,
    window_end_ms: Optional[int] = None,
    as_of_ms: Optional[int] = None,
) -> Tuple[str, bool]:
    bargs = ['--end', pinned_end, '--client', pinned_client, '--projection', 'narrow']
    if window_start_ms is not None:
        bargs += ['--window-start-ms', str(window_start_ms)]
    if window_end_ms is not None:
        bargs += ['--window-end-ms', str(window_end_ms)]
    if as_of_ms is not None:
        bargs += ['--as-of-ms', str(as_of_ms)]
    parsed, rc, raw = _run_bridge(repo_root, 'run-metrics', bargs)
    mismatch = _check_audit_ownership(parsed, 'run-metrics', pinned_end)
    if mismatch is not None:
        return mismatch, True
    is_error = (rc != 0) or (not isinstance(parsed, dict)) or (parsed.get('ok') is not True)
    return raw, is_error


def _jsonrpc_result(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {'jsonrpc': '2.0', 'id': req_id, 'result': result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {'jsonrpc': '2.0', 'id': req_id, 'error': {'code': code, 'message': message}}


def _is_nonneg_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool) and val >= 0


def handle_message(msg: Any, repo_root: Path, pinned_end: Optional[str] = None, pinned_client: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not isinstance(msg, dict) or msg.get('jsonrpc') != '2.0':
        req_id = msg.get('id') if isinstance(msg, dict) else None
        return _jsonrpc_error(req_id, -32600, 'Invalid Request')

    method = msg.get('method')
    has_id = 'id' in msg
    req_id = msg.get('id')

    if not has_id:
        return None

    if not isinstance(method, str) or not method:
        return _jsonrpc_error(req_id, -32600, 'Invalid Request: missing method')

    params = msg.get('params')
    if params is not None and not isinstance(params, dict):
        return _jsonrpc_error(req_id, -32602, 'Invalid params: expected object')
    params = params or {}

    if method == 'initialize':
        req_proto = params.get('protocolVersion')
        proto = req_proto if isinstance(req_proto, str) and req_proto else PROTOCOL_VERSION
        return _jsonrpc_result(
            req_id,
            {
                'protocolVersion': proto,
                'capabilities': {'tools': {}},
                'serverInfo': {'name': SERVER_NAME, 'version': SERVER_VERSION},
            },
        )

    if method == 'ping':
        return _jsonrpc_result(req_id, {})

    if method == 'tools/list':
        return _jsonrpc_result(req_id, {'tools': list(EXPOSED_TOOLS)})

    if method == 'tools/call':
        name = params.get('name')
        arguments = params.get('arguments')
        if name not in ALLOWED_TOOL_NAMES:
            return _jsonrpc_error(req_id, -32602, 'Unknown tool: %r' % (name,))
        if not isinstance(arguments, dict):
            return _jsonrpc_error(req_id, -32602, 'Invalid params: arguments must be an object')

        if name == 'wf_summary':
            extra = sorted(k for k in arguments.keys() if k != 'project')
            if extra:
                return _jsonrpc_error(req_id, -32602, 'Unexpected arguments: ' + ', '.join(extra))
            project = arguments.get('project')
            if not isinstance(project, str) or not PROJECT_ID_RE.fullmatch(project):
                return _jsonrpc_error(req_id, -32602, 'Invalid params: project must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
            text, is_error = run_wf_summary(repo_root, project)
        elif name == 'wf_run_trace':
            if not pinned_end or not pinned_client:
                return _jsonrpc_error(req_id, -32602, 'Server binding --end/--client missing')
            extra = sorted(k for k in arguments.keys() if k not in ('runId', 'maxNodes'))
            if extra:
                return _jsonrpc_error(req_id, -32602, 'Unexpected arguments: ' + ', '.join(extra))
            run_id = arguments.get('runId')
            if not isinstance(run_id, str) or not RUN_ID_RE.fullmatch(run_id):
                return _jsonrpc_error(req_id, -32602, 'Invalid params: runId invalid')
            max_nodes = arguments.get('maxNodes')
            if max_nodes is not None and (not isinstance(max_nodes, int) or isinstance(max_nodes, bool) or not (1 <= max_nodes <= 2000)):
                return _jsonrpc_error(req_id, -32602, 'Invalid params: maxNodes must be integer 1..2000')
            text, is_error = run_wf_run_trace(repo_root, pinned_end, pinned_client, run_id, max_nodes=max_nodes)
        else:
            if not pinned_end or not pinned_client:
                return _jsonrpc_error(req_id, -32602, 'Server binding --end/--client missing')
            allowed_keys = ('windowStartMs', 'windowEndMs', 'asOfMs')
            extra = sorted(k for k in arguments.keys() if k not in allowed_keys)
            if extra:
                return _jsonrpc_error(req_id, -32602, 'Unexpected arguments: ' + ', '.join(extra))
            for k in allowed_keys:
                if arguments.get(k) is not None and not _is_nonneg_int(arguments[k]):
                    return _jsonrpc_error(req_id, -32602, 'Invalid params: %s must be non-negative integer' % k)
            text, is_error = run_wf_run_metrics(
                repo_root,
                pinned_end,
                pinned_client,
                window_start_ms=arguments.get('windowStartMs'),
                window_end_ms=arguments.get('windowEndMs'),
                as_of_ms=arguments.get('asOfMs'),
            )

        return _jsonrpc_result(
            req_id,
            {
                'content': [{'type': 'text', 'text': text}],
                'isError': is_error,
            },
        )

    return _jsonrpc_error(req_id, -32601, 'Method not found: ' + method)


def _emit_line(stream: Any, obj: Dict[str, Any]) -> None:
    stream.write(_canonical_json(obj) + '\n')
    stream.flush()


def serve_stdio(repo_root: Path, pinned_end: Optional[str] = None, pinned_client: Optional[str] = None, stdin: Any = None, stdout: Any = None) -> int:
    inp = stdin if stdin is not None else sys.stdin
    out = stdout if stdout is not None else sys.stdout
    for raw_line in inp:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            _emit_line(out, _jsonrpc_error(None, -32700, 'Parse error'))
            continue
        resp = handle_message(msg, repo_root, pinned_end=pinned_end, pinned_client=pinned_client)
        if resp is not None:
            _emit_line(out, resp)
    return 0


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Minimal read-only wf-hub MCP stdio server')
    parser.add_argument('--end', required=True, help='Pinned runtime platform id')
    parser.add_argument('--client', required=True, help='Pinned client id matching config/client-map.json')
    parser.add_argument('--repo-root', default=None, help='Optional explicit workspace root')
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    try:
        sys.stdin.reconfigure(encoding='utf-8')
    except (AttributeError, ValueError):
        pass
    try:
        sys.stdout.reconfigure(encoding='utf-8', newline='\n')
    except (AttributeError, ValueError):
        pass
    try:
        sys.stderr.reconfigure(encoding='utf-8', newline='\n')
    except (AttributeError, ValueError):
        pass

    args = parse_args(argv)
    try:
        repo_root = locate_repo_root(args.repo_root)
        validate_binding(repo_root, args.end, args.client)
    except ValueError as exc:
        code = getattr(exc, 'code', 'INVALID_REQUEST')
        sys.stderr.write(_canonical_json({'ok': False, 'code': code, 'message': str(exc)}) + '\n')
        sys.stderr.flush()
        return 2
    return serve_stdio(repo_root, pinned_end=args.end, pinned_client=args.client)


if __name__ == '__main__':
    sys.exit(main())
