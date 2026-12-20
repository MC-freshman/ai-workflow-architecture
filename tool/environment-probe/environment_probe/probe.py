"""P7 probe capture.

A probe record has exactly five keys and nothing else:

- ``capturedAt``  ISO-8601 timestamp
- ``harness``     harness ``id@version``
- ``native``      sorted array of kind-prefixed ``kind:id@version`` entries
- ``interpreters`` name -> version
- ``mcp``         id -> status

It never records capability declarations (expected side, already in platform config),
``platform``, interpreter availability, ``schema``, absolute paths or model. Records are
written to the platform-private environment state (``--state-dir``); the current record is
kept plus at most one previous record. Three triggers (session-start / run-start /
pre-upgrade) are the same command with a different ``--trigger``. Fixture mode turns a fixed
input file into a reproducible probe record for tests.
"""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

PROBE_KEYS = ("capturedAt", "harness", "native", "interpreters", "mcp")
TRIGGERS = ("session-start", "run-start", "pre-upgrade")

ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
VERSION_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$"
)
KIND_RE = re.compile(r"^[a-z][a-z0-9-]*$")
# Real interpreters print shapes like "3.13.0rc1"; the probe is not a contract version field.
INTERPRETER_VERSION_RE = re.compile(r"^[0-9][0-9A-Za-z.+_-]*$")
ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|/|\\\\)")

DEFAULT_INTERPRETERS = ("python",)
DEFAULT_STATE_DIRNAME = ".environment-probe"


class ProbeError(ValueError):
    """Capture refused or state unreadable; surfaced as CAPABILITY_UNAVAILABLE + probe_failed."""


def iso_now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def split_id_version(text, where="value"):
    """Split exact ``id@version``; ranges (``node>=24``) are out of scope in v1."""
    if not isinstance(text, str):
        raise ProbeError("%s must be a string" % (where,))
    at = text.rfind("@")
    if at <= 0 or at == len(text) - 1:
        raise ProbeError("%s must be id@version, got %r" % (where, text))
    ident, version = text[:at], text[at + 1:]
    if not ID_RE.match(ident):
        raise ProbeError("%s has an invalid id: %r" % (where, ident))
    if not VERSION_RE.match(version):
        raise ProbeError("%s has an invalid version: %r" % (where, version))
    return ident, version


def split_native_entry(text):
    """``kind:id@version`` -> (kind, ``kind:id``, version)."""
    if not isinstance(text, str):
        raise ProbeError("native entry must be a string")
    colon = text.find(":")
    if colon <= 0:
        raise ProbeError("native entry needs a kind prefix (kind:id@version), got %r" % (text,))
    kind = text[:colon]
    if not KIND_RE.match(kind):
        raise ProbeError("native entry has an invalid kind prefix: %r" % (kind,))
    ident, version = split_id_version(text[colon + 1:], "native entry")
    return kind, kind + ":" + ident, version


def _walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            for text in _walk_strings(item):
                yield text
    elif isinstance(value, (list, tuple)):
        for item in value:
            for text in _walk_strings(item):
                yield text


def _reject_absolute_paths(payload):
    for text in _walk_strings(payload):
        if ABS_PATH_RE.match(text):
            raise ProbeError("probe must not record absolute paths: %r" % (text,))


def normalize_probe(raw, now=None):
    """Validate a probe-shaped mapping and return the canonical five-key record."""
    if not isinstance(raw, dict):
        raise ProbeError("probe input must be a JSON object")
    unknown = sorted(set(raw) - set(PROBE_KEYS))
    if unknown:
        raise ProbeError(
            "probe records exactly five keys; refusing unknown key(s) %s "
            "(capability declarations, platform, schema, model and paths are out of scope)"
            % (", ".join(unknown),)
        )
    captured_at = raw.get("capturedAt") or now or iso_now()
    if not isinstance(captured_at, str) or not captured_at.strip():
        raise ProbeError("capturedAt must be a non-empty string")

    harness = raw.get("harness")
    if not harness:
        raise ProbeError("harness (id@version) is required")
    split_id_version(harness, "harness")

    native_raw = raw.get("native") or []
    if not isinstance(native_raw, list):
        raise ProbeError("native must be an array")
    native = []
    seen_native = set()
    for entry in native_raw:
        _, ident, version = split_native_entry(entry)
        key = ident + "@" + version
        if key in seen_native:
            raise ProbeError("native entry duplicated: %r" % (entry,))
        seen_native.add(key)
        native.append(entry)

    interpreters_raw = raw.get("interpreters") or {}
    if not isinstance(interpreters_raw, dict):
        raise ProbeError("interpreters must be an object of name -> version")
    interpreters = {}
    for name, version in interpreters_raw.items():
        if not isinstance(name, str) or not ID_RE.match(name):
            raise ProbeError("invalid interpreter name: %r" % (name,))
        if not isinstance(version, str) or not INTERPRETER_VERSION_RE.match(version):
            raise ProbeError("invalid interpreter version for %s: %r" % (name, version))
        interpreters[name] = version

    mcp_raw = raw.get("mcp") or {}
    if not isinstance(mcp_raw, dict):
        raise ProbeError("mcp must be an object of id -> status")
    mcp = {}
    for ident, status in mcp_raw.items():
        if not isinstance(ident, str) or not ID_RE.match(ident):
            raise ProbeError("invalid mcp id: %r" % (ident,))
        if not isinstance(status, str) or not status.strip():
            raise ProbeError("invalid mcp status for %s: %r" % (ident, status))
        mcp[ident] = status

    record = {
        "capturedAt": captured_at,
        "harness": harness,
        "native": sorted(native),
        "interpreters": {name: interpreters[name] for name in sorted(interpreters)},
        "mcp": {ident: mcp[ident] for ident in sorted(mcp)},
    }
    _reject_absolute_paths(record)
    return record


def _parse_version_output(text):
    match = re.search(r"(\d+(?:\.\d+)+(?:[0-9A-Za-z.+-]*))", text or "")
    return match.group(1) if match else None


def _probe_interpreter(name):
    command = shutil.which(name)
    if not command:
        return None
    try:
        completed = subprocess.run(
            [command, "--version"], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return None
    output = (completed.stdout or "") + "\n" + (completed.stderr or "")
    version = _parse_version_output(output)
    if not version or not INTERPRETER_VERSION_RE.match(version):
        return None
    return version


def probe_real(harness, native=(), interpreters=DEFAULT_INTERPRETERS, mcp=None, now=None):
    """Capture from the running machine; platforms supply the native list and mcp statuses."""
    resolved = {}
    for name in interpreters or ():
        version = _probe_interpreter(name)
        if version:
            resolved[name] = version
    raw = {
        "capturedAt": now or iso_now(),
        "harness": harness,
        "native": list(native or ()),
        "interpreters": resolved,
        "mcp": dict(mcp or {}),
    }
    return normalize_probe(raw, now=now)


def capture_probe(fixture=None, harness=None, native=(), interpreters=DEFAULT_INTERPRETERS, mcp=None, now=None):
    if fixture is not None:
        return normalize_probe(fixture, now=now)
    if not harness:
        raise ProbeError("harness (id@version) is required outside fixture mode (pass --harness)")
    return probe_real(harness=harness, native=native, interpreters=interpreters, mcp=mcp, now=now)


def default_state_dir():
    from_env = os.environ.get("ENVIRONMENT_PROBE_STATE")
    if from_env:
        return Path(from_env).expanduser()
    return Path.home() / DEFAULT_STATE_DIRNAME


def resolve_state_dir(value=None):
    """Resolve the platform-private state dir; a path inside a ``share`` area is refused."""
    path = Path(value).expanduser() if value else default_state_dir()
    path = path.resolve()
    if "share" in {part.lower() for part in path.parts}:
        raise ProbeError(
            "state dir must be platform-private (tool never writes the shared area): %s" % (path,)
        )
    return path


def probe_dir(state_dir):
    return Path(state_dir) / "probe"


def read_json(path):
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def load_json_file(path, what="json file"):
    try:
        return read_json(path)
    except FileNotFoundError:
        raise ProbeError("%s not found: %s" % (what, path))
    except json.JSONDecodeError as exc:
        raise ProbeError("%s is not valid JSON (%s): %s" % (what, exc, path))


def atomic_write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(str(tmp), str(path))


def write_probe(state_dir, record):
    """Keep the current probe plus at most one previous probe (T7)."""
    directory = probe_dir(state_dir)
    directory.mkdir(parents=True, exist_ok=True)
    current = directory / "current.json"
    previous = directory / "previous.json"
    if current.exists():
        data = current.read_bytes()
        tmp = previous.with_name(previous.name + ".tmp")
        with open(tmp, "wb") as handle:
            handle.write(data)
        os.replace(str(tmp), str(previous))
    atomic_write_json(current, record)
    return {
        "current": str(current),
        "previous": str(previous) if previous.exists() else None,
    }


def read_probe(state_dir, which="current"):
    path = probe_dir(Path(state_dir)) / ("%s.json" % (which,))
    if not path.exists():
        return None
    return normalize_probe(load_json_file(path, "probe file"))


def load_probe_file(path):
    return normalize_probe(load_json_file(path, "probe file"))