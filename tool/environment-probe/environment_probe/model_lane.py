"""P8b model lane: expected (requires + run-lock pins + rendered artifacts) vs the current probe.

Read-only: it reports, never changes the environment (只报不改). Suspected drift is worded
「疑似」 and carries its basis (requires / render / run-lock / environment). Exact
``id@version`` matching only (2026-12-11 ruling): a version difference is a notice and never
blocking; a missing or unavailable capability is blocking. Alignable drift -> one Chinese
notification line (<= 80 chars, same change once, not a four-paragraph summary); otherwise ->
CAPABILITY_UNAVAILABLE with reason ``probe_failed`` / ``missing_capability`` / ``render_failed``.
"""

from pathlib import Path

from .drift import UNAVAILABLE_STATUSES
from .envelope import capability_unavailable, error_envelope
from .probe import (
    ProbeError,
    load_json_file,
    load_probe_file,
    read_probe,
    split_id_version,
    split_native_entry,
)

REQUIRES_CATEGORIES = ("native", "interpreters", "mcp")
PROBE_CATEGORIES = ("native", "interpreters", "mcp")
MAX_NOTICE_CHARS = 80


def _status_version(status):
    if "@" not in status:
        return None
    try:
        _, version = split_id_version(status, "mcp status")
    except ProbeError:
        return None
    return version


def load_environment(path):
    """Accept a full ``state.json`` or the bare ``environment`` section."""
    raw = load_json_file(path, "environment file")
    if not isinstance(raw, dict):
        raise ProbeError("environment file must contain a JSON object")
    env = raw.get("environment", raw)
    if not isinstance(env, dict):
        raise ProbeError("environment section must be an object")
    requires = {}
    profile = env.get("domainProfile")
    if isinstance(profile, dict) and isinstance(profile.get("requires"), dict):
        declared = profile["requires"]
        for category in REQUIRES_CATEGORIES:
            items = declared.get(category) or []
            if not isinstance(items, list):
                raise ProbeError("domainProfile.requires.%s must be an array" % (category,))
            parsed = []
            for item in items:
                ident, version = split_id_version(item, "domainProfile.requires.%s entry" % (category,))
                parsed.append((ident, version))
            requires[category] = parsed
    pins = []
    for pin in env.get("pins") or []:
        if isinstance(pin, dict) and isinstance(pin.get("id"), str) and isinstance(pin.get("version"), str):
            pins.append({"id": pin["id"], "version": pin["version"], "source": "environment"})
    return {"requires": requires, "pins": pins}


def load_run_lock(path):
    raw = load_json_file(path, "run-lock file")
    pins = []
    if isinstance(raw, dict):
        for resource in raw.get("resources") or []:
            if (
                isinstance(resource, dict)
                and isinstance(resource.get("id"), str)
                and isinstance(resource.get("version"), str)
            ):
                pins.append(
                    {
                        "id": resource["id"],
                        "version": resource["version"],
                        "kind": resource.get("kind"),
                        "source": "run-lock",
                    }
                )
    return pins


def load_render_manifest(path):
    raw = load_json_file(path, "render manifest")
    artifacts = raw.get("artifacts") if isinstance(raw, dict) else None
    if not isinstance(artifacts, list):
        raise ProbeError("render manifest must carry an artifacts array: %s" % (path,))
    entries = []
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            raise ProbeError("render manifest artifacts must be objects")
        ident, version = split_id_version(
            "%s@%s" % (artifact.get("id"), artifact.get("version")), "render artifact id@version"
        )
        entries.append({"kind": artifact.get("kind"), "id": ident, "version": version})
    return entries


def _actual_value(probe, category, ident):
    if category == "native":
        for entry in probe["native"]:
            _, native_id, version = split_native_entry(entry)
            if native_id == ident:
                return version
        return None
    if category == "interpreters":
        return probe["interpreters"].get(ident)
    return probe["mcp"].get(ident)


def _finding(category, ident, expected, actual, impact, basis, note):
    return {
        "category": category,
        "id": ident,
        "expected": expected,
        "actual": actual,
        "impact": impact,
        "basis": basis,
        "note": note,
    }


def _compare_expected(entries, probe, basis):
    """Compare (category, id, version) expectations against the probe for one basis."""
    findings = []
    for category, ident, version in entries:
        actual = _actual_value(probe, category, ident)
        if actual is None:
            findings.append(_finding(category, ident, version, None, "blocking", basis, "capability-missing"))
        elif category == "mcp":
            if actual.lower() in UNAVAILABLE_STATUSES:
                findings.append(
                    _finding(category, ident, version, actual, "blocking", basis, "capability-unavailable")
                )
            else:
                actual_version = _status_version(actual)
                if actual_version is not None and actual_version != version:
                    findings.append(
                        _finding(category, ident, version, actual_version, "notice", basis, "version-difference")
                    )
        elif actual != version:
            findings.append(_finding(category, ident, version, actual, "notice", basis, "version-difference"))
    return findings


def _pin_matches(pin_id, entry_id):
    return entry_id == pin_id or entry_id.endswith(":" + pin_id)


def _compare_pins(pins, render_entries):
    findings = []
    for pin in pins:
        for entry in render_entries:
            if _pin_matches(pin["id"], entry["id"]) and entry["version"] != pin["version"]:
                findings.append(
                    _finding(
                        entry.get("kind") or "pin",
                        pin["id"],
                        pin["version"],
                        entry["version"],
                        "notice",
                        pin.get("source", "run-lock"),
                        "render-pin-mismatch",
                    )
                )
    return findings


def build_notification(findings):
    """One Chinese line, <= 80 chars, same change once (环境变化通知 trial)."""
    notes = [item for item in findings if item["impact"] == "notice"]
    first = notes[0]
    extra = len(notes) - 1
    suffix = "，另 %d 处" % (extra,) if extra else ""
    candidates = [
        "疑似环境变化：%s %s→%s（依据 %s）%s，仅记 notice，不阻断。"
        % (first["id"], first["expected"], first["actual"], first["basis"], suffix),
        "疑似环境变化：%s 版本不一致（依据 %s）%s，仅记 notice，不阻断。"
        % (first["id"], first["basis"], suffix),
        "疑似环境变化：%d 处不一致（依据 %s），仅记 notice，不阻断。" % (len(notes), first["basis"]),
    ]
    for text in candidates:
        if len(text) <= MAX_NOTICE_CHARS:
            return text
    return candidates[-1]


def _unavailable(reason, message, findings):
    return {
        "status": "unavailable",
        "notification": None,
        "findings": findings,
        "envelope": capability_unavailable(reason, message),
    }


def evaluate(state_dir, probe_path=None, environment_path=None, run_lock_path=None, render_manifest_path=None):
    """Return {status, notification, findings, envelope}; nothing is written anywhere."""
    try:
        if probe_path is not None:
            probe = load_probe_file(probe_path)
        else:
            probe = read_probe(state_dir, "current")
        if probe is None:
            raise ProbeError("no probe captured in this state dir")
    except ProbeError as exc:
        return _unavailable(
            "probe_failed",
            "疑似探测失败：probe 不可用（%s）；只拒该 run，补探失败只记不拒。" % (exc,),
            [],
        )

    findings = []
    requires = {}
    pins = []
    if environment_path is not None:
        try:
            environment = load_environment(environment_path)
        except ProbeError as exc:
            return {
                "status": "invalid",
                "notification": None,
                "findings": [],
                "envelope": error_envelope("INVALID_REQUEST", "项目 environment 不可读：%s" % (exc,)),
            }
        requires = environment["requires"]
        pins.extend(environment["pins"])
    if run_lock_path is not None:
        try:
            pins.extend(load_run_lock(run_lock_path))
        except ProbeError as exc:
            return {
                "status": "invalid",
                "notification": None,
                "findings": [],
                "envelope": error_envelope("INVALID_REQUEST", "run-lock 不可读：%s" % (exc,)),
            }

    render_entries = []
    explicit_manifest = render_manifest_path is not None
    manifest_path = Path(render_manifest_path) if explicit_manifest else Path(state_dir) / "render" / "render-manifest.json"
    if manifest_path.exists() or explicit_manifest:
        try:
            render_entries = load_render_manifest(manifest_path)
        except ProbeError as exc:
            return _unavailable(
                "render_failed",
                "疑似渲染不落地：环渲染产物不可用（%s）；只拒该 run。" % (exc,),
                findings,
            )

    for category in REQUIRES_CATEGORIES:
        for ident, version in requires.get(category, []):
            findings.extend(_compare_expected([(category, ident, version)], probe, "requires"))
    for entry in render_entries:
        if entry.get("kind") in PROBE_CATEGORIES:
            findings.extend(
                _compare_expected([(entry["kind"], entry["id"], entry["version"])], probe, "render")
            )
    findings.extend(_compare_pins(pins, render_entries))

    blocking = [item for item in findings if item["impact"] == "blocking"]
    if blocking:
        missing = ", ".join(sorted(item["id"] for item in blocking))
        return _unavailable(
            "missing_capability",
            "疑似能力缺失：%s（依据 %s）；只拒该 run，不自动选版、不自动改环境。"
            % (missing, blocking[0]["basis"]),
            findings,
        )

    notices = [item for item in findings if item["impact"] == "notice"]
    if notices:
        return {
            "status": "notice",
            "notification": build_notification(notices),
            "findings": findings,
            "envelope": None,
        }
    return {"status": "aligned", "notification": None, "findings": [], "envelope": None}