"""Declarative execution backend adapter (C2d / gate 2).

The shared core carries no host path, launcher, distro or interpreter literals.
A platform supplies an ``wf-runner-execution-backend/v1`` document (inline dict or a
path to one) through ``config['executionBackend']``; the engine ships no backend
default. ``backends/wsl2-ubuntu.json`` inside this release is only an optional
reference declaration of one accepted shape -- loading it is a platform decision.
Configuration values come from the trusted platform config, never from request authority.
"""
import json
import os
import re
import sys
from pathlib import Path
import subprocess

from runtime_core import Rejected, file_hash, relative_path, unlinked, write_bytes

BACKEND_SCHEMA = "wf-runner-execution-backend/v1"
BIND_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


ROOT_MARKERS = ("tool", "agent", "software")
ROOT_MAX_UP = 6
ROOT_CONFLICT_MESSAGE = (
    "AI_ROOT (%s) does not match script workspace root (%s); refusing cross-workspace access. "
    "Unset AI_ROOT (PowerShell: Remove-Item Env:AI_ROOT) or run the script inside AI_ROOT."
)
MACHINE_DICT_KEYS = ("bodies", "interpreters", "interpreterAliases")
MACHINE_STR_KEYS = ("wslExecutable", "clientExecutable")
_CLIENT_MAP_REL = "config/client-map.json"
_CLIENT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_DISPATCH_VALUES = ("runnable", "delegated", "cli", "control-only")
_STATUS_VALUES = ("active", "unverified")
_CLIENT_MAP_CACHE = {}
_CLIENT_MAP_ERRORS = {}


def _find_workspace_root(start):
    here = Path(start).resolve()
    for _ in range(ROOT_MAX_UP + 1):
        if all((here / marker).is_dir() for marker in ROOT_MARKERS):
            return here
        if here.parent == here:
            break
        here = here.parent
    return None


def _repo_root():
    script_root = _find_workspace_root(Path(__file__).resolve().parent)
    env_root = os.environ.get("AI_ROOT")
    if env_root:
        candidate = Path(env_root).expanduser()
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if not all((resolved / marker).is_dir() for marker in ROOT_MARKERS):
            raise Rejected("ROOT_NOT_FOUND", "AI_ROOT does not contain tool/, agent/ and software/")
        if script_root is not None and os.path.normcase(str(resolved)) != os.path.normcase(str(script_root)):
            raise Rejected("ROOT_CONFLICT", ROOT_CONFLICT_MESSAGE % (resolved, script_root))
        return resolved
    if script_root is not None:
        return script_root
    raise Rejected("ROOT_NOT_FOUND", "cannot locate repo root containing tool/, agent/ and software/")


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


def _platform_dirs(root):
    key = str(Path(root).resolve())
    if key in _CLIENT_MAP_CACHE:
        return _CLIENT_MAP_CACHE[key]
    if key in _CLIENT_MAP_ERRORS:
        raise Rejected("CLIENT_MAP_INVALID", _CLIENT_MAP_ERRORS[key])
    path = Path(root) / "config" / "client-map.json"
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        _CLIENT_MAP_ERRORS[key] = _CLIENT_MAP_REL + ": missing or unreadable: " + str(exc)
        raise Rejected("CLIENT_MAP_INVALID", _CLIENT_MAP_ERRORS[key])
    try:
        doc = json.loads(raw)
    except ValueError as exc:
        _CLIENT_MAP_ERRORS[key] = _CLIENT_MAP_REL + ": invalid JSON: " + str(exc)
        raise Rejected("CLIENT_MAP_INVALID", _CLIENT_MAP_ERRORS[key])
    problem = _validate_client_map_doc(doc)
    if problem:
        _CLIENT_MAP_ERRORS[key] = _CLIENT_MAP_REL + ": " + problem
        raise Rejected("CLIENT_MAP_INVALID", _CLIENT_MAP_ERRORS[key])
    dirs = tuple(doc["platforms"])
    _CLIENT_MAP_CACHE[key] = dirs
    return dirs


try:
    PLATFORM_DIRS = _platform_dirs(_repo_root())
except Rejected:
    PLATFORM_DIRS = ()


def _outside_target(value, root, key):
    if not isinstance(value, str) or not value.strip():
        raise Rejected("INVALID_REQUEST", "machine-local." + key + " must be a non-empty path string")
    if "${" in value or value.startswith("~"):
        raise Rejected("INVALID_REQUEST", "machine-local." + key + " must not be a placeholder")
    target = Path(value)
    if (not target.is_absolute() or ".." in target.parts or value.strip() != value
            or any(c in value for c in ("$", "{", "}", "<", ">", "%", "\x00", "\r", "\n"))):
        raise Rejected("INVALID_REQUEST", "machine-local." + key + " must be absolute")
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError:
        return str(target)
    raise Rejected("INVALID_REQUEST", "machine-local." + key + " must not point inside the repo")


def _platform_from_path(config_path, root):
    if not config_path:
        return None
    try:
        parts = Path(config_path).resolve().relative_to(root.resolve()).parts
    except ValueError:
        return None
    return parts[0] if parts and parts[0] in _platform_dirs(root) else None


def _load_machine_local(platform, root):
    if not platform:
        return {}
    path = root / platform / "runtime" / "machine-local.json"
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise Rejected("INVALID_REQUEST", "invalid machine-local location")
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Rejected("INVALID_REQUEST", "machine-local.json is not valid JSON: " + str(exc))
    if not isinstance(data, dict) or data.get("schema") != "ai-machine-local/v1":
        raise Rejected("INVALID_REQUEST", "machine-local.json schema must be ai-machine-local/v1")
    if data.get("platform") != platform:
        raise Rejected("INVALID_REQUEST", "machine-local.json platform mismatch for " + platform)
    overrides = {}
    for key, value in data.items():
        if key in ("schema", "platform"):
            continue
        if key in MACHINE_DICT_KEYS:
            if not isinstance(value, dict):
                raise Rejected("INVALID_REQUEST", "machine-local." + key + " must be an object")
            clean = {}
            for leaf, target in value.items():
                if (not isinstance(leaf, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", leaf)
                        or leaf in {".", "..", "__proto__", "constructor", "prototype"}):
                    raise Rejected("INVALID_REQUEST", "machine-local." + key + " has an invalid leaf")
                clean[leaf] = _outside_target(target, root, key + "." + leaf)
            overrides[key] = clean
        elif key in MACHINE_STR_KEYS:
            overrides[key] = _outside_target(value, root, key)
        else:
            raise Rejected("INVALID_REQUEST", "unknown machine-local key: " + str(key))
    return overrides


def _executable(path):
    return (path.is_file() and os.access(str(path), os.X_OK)
            and (os.name != "nt" or path.suffix.lower() in (".exe", ".com", ".bat", ".cmd")))


def _auto_tool(root, names):
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        directory = Path(folder.strip('"'))
        if not directory.is_absolute():
            continue
        for name in names:
            try:
                candidate = (directory / name).resolve()
                if root not in candidate.parents and _executable(candidate):
                    return str(candidate)
            except (OSError, ValueError, RuntimeError):
                continue
    return None


def _resolve_interpreters(bundled, overrides, root, platform, resolved_from=None):
    explicit = overrides.get("interpreters", {})
    result = dict(bundled, **explicit)
    for leaf in sorted(set(result) | {".py"}):
        kind = "explicit" if leaf in explicit else "bundled"
        path = Path(result[leaf]) if leaf in result else None
        if path and kind == "bundled" and root / platform not in path.parents:
            raise Rejected("INVALID_REQUEST", "config.interpreters." + leaf + " is outside selected platform")
        if kind != "explicit" and leaf == ".py" and (not path or not path.exists()):
            names = ("python.exe", "python3.exe") if os.name == "nt" else ("python3", "python")
            found = _auto_tool(root, names)
            if found:
                kind, path, result[leaf] = "auto-detected", Path(found), found
        if path is None:
            continue
        if not _executable(path):
            raise Rejected("CAPABILITY_UNAVAILABLE", kind + " interpreters." + leaf + " missing or invalid")
        if resolved_from is not None:
            resolved_from[leaf] = {"kind": kind, "path": str(path), "sha256": file_hash(path)}
    return result


def _wsl_executable(explicit, root):
    if explicit is not None:
        if not _executable(Path(explicit)):
            raise Rejected("CAPABILITY_UNAVAILABLE", "explicit machine-local wslExecutable is unusable")
        return explicit
    bundled = Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "wsl.exe"
    if bundled.exists():
        if not _executable(bundled):
            raise Rejected("CAPABILITY_UNAVAILABLE", "bundled wslExecutable is unusable")
        return str(bundled)
    found = _auto_tool(root, ("wsl.exe", "wsl"))
    if found:
        return found
    raise Rejected("CAPABILITY_UNAVAILABLE",
                   "wslExecutable not found via explicit machine-local, bundled System32, or PATH")


def _wsl2_layout(backend, root, explicit_wsl=None):
    drive = root.drive
    derived = None
    if len(drive) >= 2 and drive[1] == ":":
        derived = {"windows": drive[0].upper() + ":/", "linux": "/mnt/" + drive[0].lower() + "/"}
    rules = backend.get("pathMap")
    if rules is None:
        rules = []
    if not isinstance(rules, list):
        raise Rejected("INVALID_REQUEST", "Execution backend requires a pathMap list")
    normalized = []
    for rule in rules:
        if not isinstance(rule, dict):
            raise Rejected("INVALID_REQUEST", "pathMap entries must be objects")
        win, lin = rule.get("windows"), rule.get("linux")
        if (not isinstance(win, str) or not isinstance(lin, str) or not win.endswith("/")
                or not lin.startswith("/") or not lin.endswith("/") or "\x00" in win + lin):
            raise Rejected("INVALID_REQUEST", "pathMap entries need canonical 'windows:/' and '/linux/' prefixes")
        normalized.append({"windows": win, "linux": lin})
    if derived:
        normalized = [rule for rule in normalized
                      if rule["windows"].casefold() != derived["windows"].casefold()]
        normalized.insert(0, derived)
    if not normalized:
        raise Rejected("INVALID_REQUEST", "Execution backend requires a non-empty pathMap")
    normalized.sort(key=lambda pair: len(pair["windows"]), reverse=True)
    binds = backend.get("sharedReadOnlyBinds", [])
    if binds is None:
        binds = []
    if not isinstance(binds, list):
        raise Rejected("INVALID_REQUEST", "sharedReadOnlyBinds must be a list")
    resolved_binds = []
    for item in binds:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str) \
                or not BIND_NAME.fullmatch(item["name"]):
            raise Rejected("INVALID_REQUEST", "sharedReadOnlyBinds entries need a host path and a [a-z0-9-] name")
        if item["name"] in ("tool", "agent", "software"):
            windows = str(root / item["name"])
        else:
            windows = item.get("windows") or str(root / item["name"])
        if not isinstance(windows, str) or not windows:
            raise Rejected("INVALID_REQUEST", "sharedReadOnlyBinds entries need a host path and a [a-z0-9-] name")
        resolved_binds.append({"windows": windows, "name": item["name"]})
    resolved = dict(backend)
    resolved["wslExecutable"] = _wsl_executable(explicit_wsl, root)
    resolved["pathMap"] = normalized
    resolved["sharedReadOnlyBinds"] = resolved_binds
    return resolved


def _validated(backend):
    source_path = Path(backend) if isinstance(backend, (str, Path)) else None
    if source_path is not None:
        try:
            backend = json.loads(source_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise Rejected("INVALID_REQUEST", "Execution backend document cannot be read") from exc
    if not isinstance(backend, dict) or backend.get("schema") != BACKEND_SCHEMA:
        raise Rejected("CAPABILITY_UNAVAILABLE", "Execution backend must declare " + BACKEND_SCHEMA)
    root = _repo_root()
    platform = _platform_from_path(source_path, root)
    overrides = _load_machine_local(platform, root)
    if backend.get("kind") == "host":
        value = backend.get("interpreter")
        if not isinstance(value, str) or not value or "\x00" in value:
            raise Rejected("INVALID_REQUEST", "Execution backend field is not a usable string: interpreter")
        if not Path(value).is_absolute():
            candidate = (root / value).resolve()
            try:
                candidate.relative_to(root.resolve())
            except ValueError:
                raise Rejected("INVALID_REQUEST", "Execution backend interpreter escapes the repo root")
            value = str(candidate)
        host = dict(backend)
        host["interpreter"] = value
        host["pathMap"], host["sharedReadOnlyBinds"] = [], []
        host["verifyTimeoutSeconds"] = backend.get("verifyTimeoutSeconds", 120)
        return host
    if backend.get("kind") != "wsl2":
        raise Rejected("CAPABILITY_UNAVAILABLE", "Unsupported execution backend kind: " + str(backend.get("kind")))
    for field in ("distro", "interpreter"):
        value = backend.get(field)
        if not isinstance(value, str) or not value or "\x00" in value:
            raise Rejected("INVALID_REQUEST", "Execution backend field is not a usable string: " + field)
    timeout = backend.get("verifyTimeoutSeconds", 120)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= 3600:
        raise Rejected("INVALID_REQUEST", "verifyTimeoutSeconds must be an integer 1..3600")
    explicit_wsl = overrides.get("wslExecutable")
    if explicit_wsl is None and source_path is None and isinstance(backend.get("wslExecutable"), str):
        explicit_wsl = backend["wslExecutable"]
    resolved = _wsl2_layout(backend, root, explicit_wsl)
    resolved["verifyTimeoutSeconds"] = timeout
    return resolved

def linux(path, backend):
    """Translate an absolute host path into the declared distro path space."""
    backend = _validated(backend)
    posix = unlinked(path).as_posix()
    if backend.get("kind") == "host":
        return posix
    for rule in backend["pathMap"]:
        stem = rule["windows"][:-1].casefold()  # drop trailing slash for matching
        lowered = posix.casefold()
        if lowered == stem or lowered.startswith(stem + "/"):
            return rule["linux"] + posix[len(stem):].lstrip("/")
    raise Rejected("UNAUTHORIZED", "Path is outside the execution backend pathMap")


def shared_binds(backend):
    """Translate declared read-only shared roots into jail bind specifications."""
    backend = _validated(backend)
    return [{"source": linux(item["windows"], backend), "target": "shared/" + item["name"]}
            for item in backend["sharedReadOnlyBinds"]]


def _launch_command(backend, controller, config_path):
    """Render the host launch command. Never kill the launcher to infer Linux
    termination: the controller owns the namespace and cancellation is a control file."""
    if backend.get("kind") == "host":
        return [backend["interpreter"], str(controller), str(config_path)]
    return [backend["wslExecutable"], "-d", backend["distro"], "--exec", backend["interpreter"],
            "-B", linux(controller, backend), linux(config_path, backend)]


def check_seal(seal_manifest, seal_digest, environment):
    """Re-verify the seal at the sandbox entry itself, before anything exists on disk.

    D-53: the runner-side chain verifies the sealed environment, but `start_script` was callable
    directly and a platform tool that bypassed the runner got the jail with no integrity check at
    all. The rule is therefore on the entry: a dispatch must name the file that attests its
    environment and the digest it was pinned to. Cheap (one file hash, the tree is never walked),
    and it holds for every caller, not only for the one that remembered to check.
    """
    if not seal_manifest or not seal_digest:
        raise Rejected("INVALID_REQUEST",
                       "Script dispatch requires sealManifest plus sealDigest: a caller that bypasses "
                       "the runner must not receive sealed-environment protection for free")
    manifest = unlinked(seal_manifest)
    if not manifest.is_file():
        raise Rejected("INVALID_REQUEST",
                       "Seal manifest is not a readable file, so the environment root cannot be "
                       "verified before dispatch: " + str(manifest) + " (scriptEnvironment / "
                       "scriptEnvironmentRungs[].executionBackend of the pinned rung)")
    if len(str(seal_digest)) != 64 or file_hash(manifest) != str(seal_digest):
        raise Rejected("INTEGRITY_MISMATCH",
                       "Seal manifest digest differs from the digest handed to the dispatch: "
                       + str(manifest) + " for environment " + str(environment))


def start_script(release, entry, argv, work, environment, attempt_root, timeout=30, gated=False, backend=None,
                 seal_manifest=None, seal_digest=None):
    check_seal(seal_manifest, seal_digest, environment)
    if backend is None:
        raise Rejected("CAPABILITY_UNAVAILABLE", "Script dispatch requires a declared execution backend")
    backend = _validated(backend)
    release = unlinked(release)
    relative_path(release, entry)
    if not entry.endswith(".py") or not isinstance(argv, list) or not all(isinstance(a, str) and "\x00" not in a for a in argv):
        raise Rejected("UNAUTHORIZED", "Only locked Python entries and structured argv are supported")
    attempt_root = unlinked(attempt_root)
    attempt_root.mkdir(parents=True, exist_ok=False)
    work = unlinked(work)
    work.mkdir(parents=True, exist_ok=True)
    config = {"release": linux(release, backend), "entry": entry, "argv": argv, "work": linux(work, backend), "environment": linux(environment, backend), "timeoutSeconds": timeout}
    config.update({key: linux(attempt_root / name, backend) for key, name in {"jail": "jail", "scratch": "scratch", "stdout": "stdout.log", "stderr": "stderr.log", "result": "result.json", "processRecord": "process.json", "cancel": "cancel.flag"}.items()})
    config['authorize'] = linux(attempt_root / 'authorize.flag', backend) if gated else None
    config['sharedReadOnlyBinds'] = shared_binds(backend)
    config_path = attempt_root / "config.json"
    write_bytes(config_path, json.dumps(config).encode("utf-8"), exclusive=True)
    controller = Path(__file__).with_name("sandbox_host.py" if backend.get("kind") == "host"
                                           else "sandbox_linux.py")
    try:
        process = subprocess.Popen(_launch_command(backend, controller, config_path), stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as exc:
        raise Rejected("CAPABILITY_UNAVAILABLE", "Failed to spawn isolation controller: " + str(exc)) from exc
    return process


def wait_script(process, attempt_root):
    attempt_root = Path(attempt_root)
    _, diagnostic = process.communicate()
    result_path = attempt_root / "result.json"
    if not result_path.exists():
        write_bytes(attempt_root / "controller-error.log", diagnostic, exclusive=True)
        raise Rejected("UNKNOWN_OUTCOME", "Isolation controller did not confirm process-tree termination")
    result = json.loads(result_path.read_text(encoding="utf-8"))
    result["controllerExitCode"] = process.returncode
    if process.returncode != 0 or result.get("processTreeEnded") is not True:
        raise Rejected("UNKNOWN_OUTCOME", "Isolation controller outcome is uncertain")
    return result


def run_script(release, entry, argv, work, environment, attempt_root, timeout=30, started=None, backend=None,
               seal_manifest=None, seal_digest=None):
    process = start_script(release, entry, argv, work, environment, attempt_root, timeout, backend=backend,
                           seal_manifest=seal_manifest, seal_digest=seal_digest)
    if started:
        started(process.pid)
    return wait_script(process, attempt_root)
