# -*- coding: utf-8 -*-
"""Project and platform SQLite state control-plane CLI commands (Map 103 PB.1 + PB.2b).

Permanent ops verbs: state-export, state-repair, state-reconcile.
Migration verbs: state-migrate-project, state-migrate-run.
All errors surface via ps.Reject (control-plane layer, outside runner protocol envelope).
Run-domain operations execute strictly through the owning platform's pinned wf-runner
module with strict runtime boundary containment (never cross-end WAL mode=ro).
"""

import json
import sys
from pathlib import Path

from . import bootstrap
from . import platform_paths


def _load_runner_platform_db(end):
    platform_paths._validate_platform(end)
    platform_paths._prepare_runtime(end)
    spec = platform_paths.ENDS[end]
    runner_dir = str(Path(spec['runner']).resolve())
    if runner_dir not in sys.path:
        sys.path.insert(0, runner_dir)
    import engine as eng_mod
    contracts = platform_paths.Contracts(spec['contracts'], spec.get('scanner') or spec.get('scannerRelease'))
    return eng_mod, contracts, spec


def _resolve_owned_runs_root(args):
    ps = platform_paths._prepare_state()
    end = getattr(args, 'end', None)
    if not end:
        raise ps.Reject('INVALID_REQUEST', '--scope run / state-migrate-run requires --end')
    platform_paths._validate_platform(end)
    platform_root = (bootstrap.BASE / end).resolve()
    allowed_runtime = (platform_root / 'runtime').resolve()
    raw_runs = getattr(args, 'runs_root', None)
    if raw_runs:
        runs_root = Path(raw_runs).resolve()
    else:
        runs_root = platform_paths._runs_root(end).resolve()
    try:
        runs_root.relative_to(allowed_runtime)
    except ValueError as exc:
        raise ps.Reject('PLATFORM_BOUNDARY', 'runs_root escapes owning platform runtime: ' + str(end)) from exc
    return end, runs_root, platform_root


def cmd_state_export(args):
    ps = platform_paths._prepare_state()
    scope = getattr(args, 'scope', 'project')
    if scope == 'run':
        end, runs_root, platform_root = _resolve_owned_runs_root(args)
        eng_mod, contracts, _ = _load_runner_platform_db(end)
        try:
            res = eng_mod.export_platform_runs(
                runs_root, end, contracts,
                run_id=getattr(args, 'run_id', None),
                export_all=bool(getattr(args, 'all', False)),
                seal=bool(getattr(args, 'seal', False)),
                platform_root=platform_root,
            )
        except Exception as exc:
            if hasattr(exc, 'code'):
                raise ps.Reject(exc.code, str(exc)) from exc
            raise
        print(json.dumps({'command': 'state-export', 'scope': 'run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
        return 0
    res = ps.db_export_projects(
        state_root=ps.ROOT,
        pid=getattr(args, 'project', None),
        export_all=bool(getattr(args, 'all', False)),
        seal=bool(getattr(args, 'seal', False)),
    )
    print(json.dumps({'command': 'state-export', 'scope': 'project', 'ok': True, **res}, ensure_ascii=False))
    return 0


def cmd_state_repair(args):
    ps = platform_paths._prepare_state()
    scope = getattr(args, 'scope', 'project')
    if scope == 'run':
        end, runs_root, platform_root = _resolve_owned_runs_root(args)
        eng_mod, contracts, _ = _load_runner_platform_db(end)
        try:
            res = eng_mod.repair_platform_runs(
                runs_root, end, contracts,
                run_id=getattr(args, 'run_id', None),
                platform_root=platform_root,
            )
        except Exception as exc:
            if hasattr(exc, 'code'):
                raise ps.Reject(exc.code, str(exc)) from exc
            raise
        print(json.dumps({'command': 'state-repair', 'scope': 'run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
        return 0
    res = ps.db_repair_projects(state_root=ps.ROOT, pid=getattr(args, 'project', None))
    print(json.dumps({'command': 'state-repair', 'scope': 'project', 'ok': True, **res}, ensure_ascii=False))
    return 0


def cmd_state_reconcile(args):
    ps = platform_paths._prepare_state()
    scope = getattr(args, 'scope', 'project')
    if scope == 'run':
        end, runs_root, platform_root = _resolve_owned_runs_root(args)
        eng_mod, contracts, _ = _load_runner_platform_db(end)
        try:
            res = eng_mod.reconcile_platform_runs(
                runs_root, end, contracts,
                run_id=getattr(args, 'run_id', None),
                platform_root=platform_root,
            )
        except Exception as exc:
            if hasattr(exc, 'code'):
                raise ps.Reject(exc.code, str(exc)) from exc
            raise
        print(json.dumps({'command': 'state-reconcile', 'scope': 'run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
        return 0
    actor = getattr(args, 'end', None) or 'shared'
    res = ps.db_reconcile_projects(state_root=ps.ROOT, pid=getattr(args, 'project', None), actor=actor)
    print(json.dumps({'command': 'state-reconcile', 'scope': 'project', 'ok': True, **res}, ensure_ascii=False))
    return 0


def cmd_state_migrate_project(args):
    ps = platform_paths._prepare_state()
    actor = getattr(args, 'end', None) or 'shared'
    if getattr(args, 'all', False):
        root = Path(ps.ROOT)
        results = []
        if root.is_dir():
            for entry in sorted(root.iterdir(), key=lambda p: p.name):
                if entry.is_dir() and (entry / 'state.json').is_file():
                    results.append(ps.db_migrate_project(entry.name, actor=actor, state_root=root))
        print(json.dumps({'command': 'state-migrate-project', 'ok': True, 'count': len(results), 'results': results}, ensure_ascii=False))
        return 0
    pid = getattr(args, 'project', None)
    if not pid:
        raise ps.Reject('INVALID_REQUEST', 'state-migrate-project requires --project or --all')
    res = ps.db_migrate_project(pid, actor=actor, state_root=ps.ROOT)
    print(json.dumps({'command': 'state-migrate-project', 'ok': True, **res}, ensure_ascii=False))
    return 0


def cmd_state_migrate_run(args):
    ps = platform_paths._prepare_state()
    end, runs_root, platform_root = _resolve_owned_runs_root(args)
    eng_mod, contracts, _ = _load_runner_platform_db(end)
    try:
        if getattr(args, 'all', False):
            results = []
            if runs_root.is_dir():
                for entry in sorted(runs_root.iterdir(), key=lambda p: p.name):
                    if entry.is_dir() and (entry / 'run-lock.json').is_file() and (entry / 'state.json').is_file():
                        results.append(eng_mod.migrate_legacy_run(runs_root, end, entry.name, contracts, platform_root=platform_root))
            print(json.dumps({'command': 'state-migrate-run', 'end': end, 'ok': True, 'count': len(results), 'results': results}, ensure_ascii=False))
            return 0
        rid = getattr(args, 'run_id', None)
        if not rid:
            raise ps.Reject('INVALID_REQUEST', 'state-migrate-run requires --run-id or --all')
        res = eng_mod.migrate_legacy_run(runs_root, end, rid, contracts, platform_root=platform_root)
    except Exception as exc:
        if hasattr(exc, 'code'):
            raise ps.Reject(exc.code, str(exc)) from exc
        raise
    print(json.dumps({'command': 'state-migrate-run', 'end': end, 'ok': True, **res}, ensure_ascii=False))
    return 0
