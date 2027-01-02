"""JSON protocol adapter. Configuration is supplied by the platform launcher.

wf-runner 0.7.0 — C2a (ADR-2): unified machine-readable error envelope.
Every failure path emits exactly ONE JSON document on stdout; the full traceback
goes to a de-identified platform diagnostic file referenced by diagnosticRef.
The v1 shape {ok:false, error:{code,message,retryable}} is preserved (callers keep
working) and extended with requestId/operation/runId/phase/outcome/diagnosticRef so
rejections are mechanically classifiable across CLI/MCP/Skill entrances (gate 1 format).
"""
import sys

# D-46: a driver importing this package without -B used to drop __pycache__ into the published
# release tree; the integrity gate then refused every prepare until a human cleaned it. The guard
# must precede every other import so no module bytecode is ever written from this entry point.
sys.dont_write_bytecode = True

import argparse
import json
import os
import re
import tempfile
import traceback
import uuid
import time
from invocation_smoke import invocation_smoke
from pathlib import Path, PureWindowsPath

from engine import Engine
from runtime_core import Rejected
from jsonschema.exceptions import ValidationError

# Rejections whose same configuration must NOT be retried unchanged (ADR-2, #145, #147 G4 Option A).
NON_RETRYABLE = {
    "CONTEXT_BUDGET_EXCEEDED", "UNSUPPORTED_PROTOCOL", "UNSUPPORTED_OPERATION", "CAPABILITY_UNAVAILABLE",
    "VERSION_CONFLICT", "INTEGRITY_MISMATCH", "HASH_MISMATCH", "IDEMPOTENCY_CONFLICT",
    "UNAUTHORIZED", "TERMINAL_RUN", "PERSISTENCE_ERROR", "STALE_ATTEMPT", "INPUT_MISMATCH",
    "INTERNAL_ERROR", "TIMEOUT", "EXECUTION_TIMEOUT", "GATE_FAILED",
    "ROOT_CONFLICT", "ROOT_NOT_FOUND",
}


def _emit(envelope):
    """Write exactly one protocol document to stdout, as UTF-8, whatever the console codepage.

    D-15 (2.0.x repair): the previous one-liner encoded with the *ambient* codepage, so on a
    Windows ANSI console any response carrying characters outside it - emoji in a workflow
    definition is enough - raised UnicodeEncodeError inside the runner and the caller either
    got nothing or got a misclassified envelope. Writing bytes through the binary layer removes
    the dependency; the ASCII-escaped retry is a last resort so that the protocol promise
    "one JSON document on stdout" can never be broken by an encoding problem.
    """
    text = json.dumps(envelope, ensure_ascii=False)
    buf = getattr(sys.stdout, "buffer", None)
    try:
        if buf is not None:
            buf.write(text.encode("utf-8") + b"\n")
            buf.flush()
            return
        print(text)
    except (UnicodeError, ValueError, OSError):
        if buf is None:
            raise
        buf.write(json.dumps(envelope, ensure_ascii=True).encode("ascii") + b"\n")
        buf.flush()


ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6
ROOT_CONFLICT_MESSAGE = (
    "AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. "
    "Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT."
)


def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / marker).is_dir() for marker in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _load_workspace_env():
    raw = os.environ.get("SUNMAO_WORKSPACE")
    if not raw or not raw.strip():
        return None
    candidate = Path(raw).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        resolved = candidate
    if not resolved.is_dir():
        raise Rejected("ROOT_NOT_FOUND", "SUNMAO_WORKSPACE is not a directory: " + raw)
    manifest = resolved / "sunmao.workspace.json"
    if not manifest.is_file():
        raise Rejected("WORKSPACE_CONTRACT_INVALID", "SUNMAO_WORKSPACE has no sunmao.workspace.json: " + raw)
    try:
        doc = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Rejected("WORKSPACE_CONTRACT_INVALID", "sunmao.workspace.json unreadable or invalid: " + str(exc))
    if not isinstance(doc, dict) or doc.get("schema") != "sunmao.workspace/v1":
        raise Rejected("WORKSPACE_SCHEMA_INVALID", "workspace schema must be sunmao.workspace/v1")
    engine = doc.get("engine")
    if not isinstance(engine, dict) or not isinstance(engine.get("version"), str) or not engine.get("version"):
        raise Rejected("WORKSPACE_CONTRACT_INVALID", "workspace engine.version is missing")
    root_rel = engine.get("root", ".")
    if not isinstance(root_rel, str) or not root_rel:
        raise Rejected("WORKSPACE_CONTRACT_INVALID", "workspace engine.root is invalid")
    try:
        engine_root = (resolved / root_rel).resolve() if not Path(root_rel).is_absolute() else Path(root_rel).resolve()
    except OSError:
        raise Rejected("WORKSPACE_CONTRACT_INVALID", "workspace engine.root is invalid")
    manifest_name = engine.get("manifest", "sunmao.engine.json")
    if not isinstance(manifest_name, str) or not manifest_name or Path(manifest_name).is_absolute() or ".." in Path(manifest_name).parts:
        raise Rejected("WORKSPACE_CONTRACT_INVALID", "workspace engine.manifest is invalid")
    engine_manifest = engine_root / manifest_name
    if engine_manifest.is_file():
        try:
            edoc = json.loads(engine_manifest.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise Rejected("WORKSPACE_CONTRACT_INVALID", "sunmao.engine.json unreadable or invalid: " + str(exc))
        if not isinstance(edoc, dict) or edoc.get("schema") != "sunmao.engine/v1":
            raise Rejected("WORKSPACE_SCHEMA_INVALID", "engine schema must be sunmao.engine/v1")
        if edoc.get("version") != engine["version"]:
            raise Rejected("ENGINE_VERSION_MISMATCH", "workspace requires engine %s but engine manifest is %s" % (engine["version"], edoc.get("version")))
    return resolved


def _repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    workspace_root = _load_workspace_env()
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            raise Rejected('ROOT_NOT_FOUND', 'AI_ROOT does not contain tool/, agent/ and software/')
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            if workspace_root is None or os.path.normcase(str(resolved)) != os.path.normcase(str(workspace_root)):
                raise Rejected('ROOT_CONFLICT', ROOT_CONFLICT_MESSAGE % (resolved, script_root))
        return resolved
    if workspace_root is not None:
        return workspace_root
    if script_root is not None:
        return script_root
    raise Rejected('ROOT_NOT_FOUND', 'cannot locate repo root containing tool/, agent/ and software/; set AI_ROOT')


def _config_path(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise Rejected('INVALID_REQUEST', 'config.' + key + ' must be a non-empty path string')
    if '${' in value or value.startswith('~'):
        raise Rejected('INVALID_REQUEST', 'config.' + key + ' must not be a placeholder')
    path = Path(value)
    if (value.strip() != value or PureWindowsPath(value).drive or
            any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00", "\r", "\n")) or
            any(part in ("", ".", "..") for part in value.split("/"))):
        raise Rejected('INVALID_REQUEST', 'config.' + key + ' must be a relative / path')
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise Rejected('INVALID_REQUEST', 'config.' + key + ' escapes the repo root: ' + repr(value))
    return candidate


def _diag_dir(config):
    root = config.get("platformRoot") if isinstance(config, dict) else None
    base = None
    if isinstance(root, str) and root:
        try:
            platform = config.get("platform")
            if not isinstance(platform, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", platform):
                raise ValueError("invalid diagnostic platform")
            repo = _repo_root()
            expected = repo / platform
            root_path = (Path(root) if getattr(config, "_paths_resolved", False)
                         else _config_path(root, repo, "platformRoot"))
            if root_path != expected or expected.resolve() != expected:
                raise ValueError("diagnostic path outside selected platform")
            base = root_path / "runtime" / "logs" / "wf-runner"
        except (Rejected, OSError, ValueError):
            base = None
    if base is None:
        base = Path(tempfile.gettempdir())
    try:
        base.mkdir(parents=True, exist_ok=True)
        return base, (root is not None and base != Path(tempfile.gettempdir()))
    except OSError:
        return Path(tempfile.gettempdir()), False


def _write_diagnostic(config, exc):
    ident = uuid.uuid4().hex
    base, under_platform = _diag_dir(config)
    try:
        (base / (ident + ".log")).write_text(
            "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)), encoding="utf-8")
    except OSError:
        return None
    return ("runtime/logs/wf-runner/" + ident + ".log") if under_platform else str(base / (ident + ".log"))


def _identity(args):
    """Best-effort request correlation; never trusts malformed input."""
    rid = op = run_id = None
    identity_path = getattr(args, 'request', None) or getattr(args, 'invocation_smoke', None)
    if identity_path:
        try:
            raw = json.loads(Path(identity_path).read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                rid, op, run_id = raw.get("requestId"), raw.get("operation"), raw.get("runId")
        except (OSError, ValueError):
            pass
    if op is None:
        if getattr(args, "history", None):
            op = "history"
        elif getattr(args, "execute", None):
            op = "execute"
        else:
            op = "config"
    return rid, op, run_id


def _envelope(code, message, *, rid, op, run_id, phase, outcome="known", retryable=None, diag=None):
    if retryable is None:
        retryable = code not in NON_RETRYABLE
    err_obj = {"code": code, "message": message, "retryable": bool(retryable)}
    try:
        import acl_guard
        er = acl_guard.extract_error_reason(message)
        if er is not None:
            err_obj["x-errorReason"] = er
    except Exception:
        pass
    return {
        "ok": False,
        "error": err_obj,
        "requestId": rid, "operation": op, "runId": run_id,
        "phase": phase, "outcome": outcome, "diagnosticRef": diag,
    }


def _rejected(e, rid, op, run_id, phase, config):
    explicit = getattr(e, "retryable", None)
    _emit(_envelope(e.code, str(e), rid=rid, op=op, run_id=run_id, phase=phase, retryable=explicit, diag=_write_diagnostic(config, e)))
    return 1


PATH_KEYS = ('runner', 'scannerRelease', 'contracts', 'bridge', 'capabilities',
             'invocationMatrixRelease', 'toolRoot', 'agentRoot', 'softwareRoot',
             'softwareRuntimeRoot', 'softwareGateway', 'softwareGatewayConfig',
             'softwareEnvironment', 'platformRoot', 'runsRoot', 'peerDispatcherModule',
             'peerContentRoot', 'hostEnvironmentManifest', 'environmentManifest',
             'resourceEnvironmentManifest', 'scriptEnvironment', 'executionBackend',
             'handoffRoot')
LIST_PATH_KEYS = ('projectWriteRoots', 'inputRoots', 'artifactRoots')
RUNG_PATH_KEYS = ('executionBackend', 'scriptEnvironment', 'environmentManifest', 'hostEnvironmentManifest')


class ResolvedConfig(dict):
    _paths_resolved = True


def _resolve_config_paths(config):
    """Resolve every explicitly consumed config path against AI_ROOT or the component-file root."""
    if getattr(config, '_paths_resolved', False):
        return config
    root = _repo_root()
    if not isinstance(config, dict):
        raise Rejected('INVALID_REQUEST', 'platform config must be a JSON object')
    config = ResolvedConfig(config)
    platform = config.get("platform")
    if (not isinstance(platform, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,30}", platform)
            or config.get("platformRoot") != platform):
        raise Rejected("INVALID_REQUEST", "config.platformRoot must name the selected platform")
    for key in PATH_KEYS:
        value = config.get(key)
        if value is not None:
            config[key] = str(_config_path(value, root, key))
    for key in LIST_PATH_KEYS:
        value = config.get(key)
        if value is not None:
            if not isinstance(value, list):
                raise Rejected('INVALID_REQUEST', 'config.' + key + ' must be a list')
            config[key] = [str(_config_path(item, root, key + '[]')) for item in value]
    interpreters = config.get('interpreters')
    if interpreters is not None:
        if not isinstance(interpreters, dict):
            raise Rejected('INVALID_REQUEST', 'config.interpreters must be an object')
        config['interpreters'] = {name: str(_config_path(path, root, 'interpreters.' + str(name)))
                                  for name, path in interpreters.items()}
    if Path(config["platformRoot"]) != root / platform:
        raise Rejected("INVALID_REQUEST", "config.platformRoot must not redirect")
    from sandbox import _load_machine_local, _resolve_interpreters
    config["interpreters"] = _resolve_interpreters(config.get("interpreters") or {},
                                                   _load_machine_local(platform, root), root, platform)
    rungs = config.get('scriptEnvironmentRungs')
    if rungs is not None:
        if not isinstance(rungs, list):
            raise Rejected('INVALID_REQUEST', 'config.scriptEnvironmentRungs must be a list')
        config['scriptEnvironmentRungs'] = [dict(r) if isinstance(r, dict) else r for r in rungs]
        for rung in config['scriptEnvironmentRungs']:
            if not isinstance(rung, dict):
                raise Rejected("INVALID_REQUEST", "invalid scriptEnvironmentRungs entry")
            for key in RUNG_PATH_KEYS:
                if rung.get(key) is not None:
                    rung[key] = str(_config_path(rung[key], root, 'scriptEnvironmentRungs[].' + key))
    return config


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--request', type=Path)
    parser.add_argument('--invocation-smoke', type=Path, help='One-process prepare/next/stop maintenance interface; never executes a task')
    parser.add_argument('--execute', metavar='RUN_ID')
    parser.add_argument('--tool', default=None)
    parser.add_argument('--review', type=Path)
    parser.add_argument('--history', type=Path)
    parser.add_argument('--memory-recall-file', type=Path, default=None, help='Transient read-only memoryRecall text file (deleted by caller; never persisted)')
    args = parser.parse_args()
    rid, op, run_id = _identity(args)

    # 1) config read
    try:
        config = json.loads(args.config.read_text(encoding='utf-8-sig'))
    except FileNotFoundError as e:
        _emit(_envelope("INVALID_REQUEST", "config file not found", rid=rid, op="config", run_id=None,
                        phase="config", retryable=False, diag=_write_diagnostic(None, e))); return 1
    except (ValueError, OSError) as e:
        _emit(_envelope("INVALID_REQUEST", "config is not valid JSON", rid=rid, op="config", run_id=None,
                        phase="config", retryable=False, diag=_write_diagnostic(None, e))); return 1

    engine_started = time.perf_counter()
    # 2) engine init
    try:
        config = _resolve_config_paths(config)
        # Keep the selected runner config for peer children, including isolated runs.
        config._source_file = str(args.config.resolve())
        engine = Engine(config)
    except Rejected as e:
        return _rejected(e, rid, "config", run_id, "config", config)
    except (ValueError, ValidationError) as e:
        _emit(_envelope("CONTRACT_VIOLATION", "engine configuration rejected", rid=rid, op="config", run_id=run_id,
                        phase="config", retryable=False, diag=_write_diagnostic(config, e))); return 1
    except Exception as e:
        _emit(_envelope("INTERNAL_ERROR", "engine initialization failed", rid=rid, op="config", run_id=run_id,
                        phase="config", outcome="unknown", diag=_write_diagnostic(config, e))); return 2

    initialization_ms = (time.perf_counter()-engine_started)*1000
    def smoke_rejection(error, request):
        if isinstance(error, Rejected):
            code, phase = error.code, 'engine'
        elif isinstance(error, (ValueError, ValidationError)):
            code, phase = 'INVALID_REQUEST', 'request'
        else:
            code, phase = 'INTERNAL_ERROR', 'internal'
        return _envelope(code, str(error), rid=request.get('requestId'), op=request.get('operation'), run_id=request.get('runId'), phase=phase, retryable=False if phase=='request' else None,outcome='unknown' if code=='INTERNAL_ERROR' else 'known', diag=_write_diagnostic(config, error))

    # 3) dispatch / execute / history
    try:
        if args.invocation_smoke:
            if any((args.request, args.execute, args.history, args.tool, args.review)):
                raise Rejected('INVALID_REQUEST', 'Invocation smoke cannot be combined with other operations')
            result = invocation_smoke(engine, engine.c.read(args.invocation_smoke), smoke_rejection)
            result['timings']['initializationMs'] = round(initialization_ms, 3)
        elif args.history:
            result = engine.history(args.history)
        elif args.execute:
            result = engine.execute_claimed(args.execute, args.tool,
                                            json.loads(args.review.read_text(encoding='utf-8')) if args.review else None)
        elif args.request:
            recall_text = None
            if args.memory_recall_file is not None:
                try:
                    if args.memory_recall_file.is_file():
                        recall_text = args.memory_recall_file.read_text(encoding='utf-8')
                except (OSError, UnicodeError):
                    recall_text = ''
            result = engine.dispatch(engine.c.read(args.request), memory_recall_text=recall_text)
        else:
            parser.error('A request, claimed execution or history record is required')
            return 2
    except Rejected as e:
        return _rejected(e, rid, op, run_id, "engine", config)
    except (ValueError, ValidationError) as e:
        # strict_load / schema validation on request|review payloads -> caller-correctable
        _emit(_envelope("INVALID_REQUEST", "request or review payload is not valid: " + str(e)[:300], rid=rid, op=op, run_id=run_id,
                        phase="request", retryable=False, diag=_write_diagnostic(config, e))); return 1
    except Exception as e:
        _emit(_envelope("INTERNAL_ERROR", "unexpected runner failure", rid=rid, op=op, run_id=run_id,
                        phase="internal", outcome="unknown", diag=_write_diagnostic(config, e))); return 2
    # Delivery happens outside the handler above (D-16): a transaction may already have
    # committed by now, so an undeliverable response must never be dressed up as the
    # caller-correctable INVALID_REQUEST. It is reported as the runner's own failure with
    # outcome=unknown, which tells the caller to reconcile through `status`.
    try:
        _emit(result)
    except Exception as e:
        _emit(_envelope("INTERNAL_ERROR", "runner could not deliver its response", rid=rid, op=op, run_id=run_id,
                        phase="internal", outcome="unknown", diag=_write_diagnostic(config, e))); return 2
    return 0 if result.get('ok', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
