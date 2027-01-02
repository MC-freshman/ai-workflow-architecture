"""Shared env resolution for conformance tests. A platform runs this suite by
exporting PCONF_CONFIG (its runner config json). No hardcoded platform root.
"""
import json
import os
from pathlib import Path, PureWindowsPath

ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6
PATH_KEYS = ("runner", "scannerRelease", "contracts", "bridge", "capabilities",
             "invocationMatrixRelease", "toolRoot", "agentRoot", "softwareRoot",
             "softwareRuntimeRoot", "softwareGateway", "softwareGatewayConfig",
             "softwareEnvironment", "platformRoot", "runsRoot", "peerDispatcherModule",
             "peerContentRoot", "hostEnvironmentManifest", "environmentManifest",
             "resourceEnvironmentManifest", "scriptEnvironment", "executionBackend", "handoffRoot")
LIST_PATH_KEYS = ("projectWriteRoots", "inputRoots", "artifactRoots")
RUNG_PATH_KEYS = ("executionBackend", "scriptEnvironment", "environmentManifest",
                  "hostEnvironmentManifest")


def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / marker).is_dir() for marker in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            raise RuntimeError("ROOT_NOT_FOUND: AI_ROOT does not contain tool/, agent/ and software/")
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise RuntimeError(
                "ROOT_CONFLICT: AI_ROOT (%s) does not match script workspace root (%s); "
                "refusing cross-workspace access. Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) "
                "or run the script inside AI_ROOT." % (resolved, script_root)
            )
        return resolved
    if script_root is not None:
        return script_root
    raise RuntimeError("ROOT_NOT_FOUND: cannot locate repo root containing tool/, agent/ and software/")


def resolve_path(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise RuntimeError("INVALID_REQUEST: config." + key + " must be a non-empty path string")
    if "${" in value or value.startswith("~"):
        raise RuntimeError("INVALID_REQUEST: config." + key + " must not be a placeholder")
    path = Path(value)
    if (path.is_absolute() or PureWindowsPath(value).drive or value != value.strip()
            or any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00", "\r", "\n"))
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise RuntimeError("INVALID_REQUEST: config." + key + " must be a relative / path")
    candidate = (root / path).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        raise RuntimeError("INVALID_REQUEST: config." + key + " escapes the repo root: " + repr(value))
    return str(candidate)


def resolve_config(config):
    if not isinstance(config, dict):
        raise RuntimeError("INVALID_REQUEST: platform config must be a JSON object")
    root = repo_root()
    output = dict(config)
    for key in PATH_KEYS:
        if output.get(key) is not None:
            output[key] = resolve_path(output[key], root, key)
    for key in LIST_PATH_KEYS:
        if output.get(key) is not None:
            if not isinstance(output[key], list):
                raise RuntimeError("INVALID_REQUEST: config." + key + " must be a list")
            output[key] = [resolve_path(item, root, key + "[]") for item in output[key]]
    interpreters = output.get("interpreters")
    if interpreters is not None:
        if not isinstance(interpreters, dict):
            raise RuntimeError("INVALID_REQUEST: config.interpreters must be an object")
        output["interpreters"] = {name: resolve_path(path, root, "interpreters." + str(name))
                                  for name, path in interpreters.items()}
    rungs = output.get("scriptEnvironmentRungs")
    if rungs is not None:
        if not isinstance(rungs, list):
            raise RuntimeError("INVALID_REQUEST: config.scriptEnvironmentRungs must be a list")
        output["scriptEnvironmentRungs"] = [dict(r) if isinstance(r, dict) else r for r in rungs]
        for rung in output["scriptEnvironmentRungs"]:
            if not isinstance(rung, dict):
                raise RuntimeError("INVALID_REQUEST: invalid scriptEnvironmentRungs entry")
            for key in RUNG_PATH_KEYS:
                if rung.get(key) is not None:
                    rung[key] = resolve_path(rung[key], root, "scriptEnvironmentRungs[]. " + key)
    return output


def config_path():
    p = os.environ.get("PCONF_CONFIG")
    if not p:
        raise RuntimeError("set PCONF_CONFIG to the platform runner config json path")
    return Path(p)


def load():
    return resolve_config(json.loads(config_path().read_text(encoding="utf-8-sig")))
