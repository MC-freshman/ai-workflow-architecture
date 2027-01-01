# -*- coding: utf-8 -*-
"""Thin read-only wrappers for wf-runner/audit_view_cli.py (#152/#154/#155 S-06)."""

import json
import subprocess
import sys
from pathlib import Path

from . import memory_fts
from . import platform_paths


def recall_for_objective(objective, end):
    """Read-only memoryRecall lookup via memory_fts.recall_memory_block (never raises, never writes)."""
    if not isinstance(objective, str) or not objective.strip():
        return ''
    try:
        blk, _ = memory_fts.recall_memory_block(objective, end=end, allow_rebuild=False)
        return blk if isinstance(blk, str) else ''
    except Exception:
        return ''


def _invoke_audit_view(view, args):
    end = args.end
    if platform_paths._config_name_for(end) is None:
        out = {
            'schemaVersion': 'ai-run-trace-view/v1' if view == 'trace' else 'ai-run-metrics-view/v1',
            'ok': False,
            'error': {'code': 'UNAUTHORIZED', 'message': 'unknown owner end', 'retryable': False},
        }
        print(json.dumps(out, ensure_ascii=False))
        return 1
    cli_path = Path(platform_paths.ENDS[end]['runner']) / 'audit_view_cli.py'
    argv = [sys.executable, '-B', str(cli_path), '--view', view, '--end', end, '--projection', args.projection]
    if args.runs_root:
        argv += ['--runs-root', str(args.runs_root)]
    if view == 'trace':
        if not args.run_id:
            out = {
                'schemaVersion': 'ai-run-trace-view/v1',
                'ok': False,
                'error': {'code': 'INVALID_REQUEST', 'message': 'run-trace requires --run-id', 'retryable': False},
            }
            print(json.dumps(out, ensure_ascii=False))
            return 1
        argv += ['--run-id', str(args.run_id), '--max-nodes', str(args.max_nodes)]
    else:
        if args.window_start_ms is not None:
            argv += ['--window-start-ms', str(args.window_start_ms)]
        if args.window_end_ms is not None:
            argv += ['--window-end-ms', str(args.window_end_ms)]
        if args.as_of_ms is not None:
            argv += ['--as-of-ms', str(args.as_of_ms)]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', timeout=30, env=platform_paths._py_env())
    except subprocess.TimeoutExpired:
        out = {
            'schemaVersion': 'ai-run-trace-view/v1' if view == 'trace' else 'ai-run-metrics-view/v1',
            'ok': False,
            'error': {'code': 'EXECUTION_TIMEOUT', 'message': 'audit_view_cli timed out after 30s', 'retryable': True},
        }
        print(json.dumps(out, ensure_ascii=False))
        return 1
    lines = [ln for ln in (proc.stdout or '').splitlines() if ln.strip().startswith('{')]
    if lines:
        print(lines[-1])
        try:
            return 0 if json.loads(lines[-1]).get('ok') else 1
        except ValueError:
            return 1
    out = {
        'schemaVersion': 'ai-run-trace-view/v1' if view == 'trace' else 'ai-run-metrics-view/v1',
        'ok': False,
        'error': {'code': 'PERSISTENCE_ERROR', 'message': 'audit_view_cli produced no JSON response', 'retryable': True},
    }
    print(json.dumps(out, ensure_ascii=False))
    return 1


def cmd_run_trace(args):
    return _invoke_audit_view('trace', args)


def cmd_run_metrics(args):
    return _invoke_audit_view('metrics', args)
