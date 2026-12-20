"""P8c: failure handling and the auto re-render / re-probe trials.

- Four approval actions (reselect / skip / fix-environment / stop), each recorded with the
  authorizing person (授权人) and the reason (原因). ``skip`` records unverified, never passed.
- Auto re-render trial: deterministic rendering runs automatically, artifacts are marked
  trial (产物标试行), the previous manifest is kept for rollback (保留上一份). A render
  failure returns CAPABILITY_UNAVAILABLE + reason=render_failed and rejects only that run.
  Rendering that needs a model decision is not automatic.
- Re-probe verification trial: a failed re-probe is only recorded and never rejects a run
  (补探失败只记不拒).
- Local status query: the latest drift record (1) on this machine.
"""

import hashlib
import json
import shutil
from pathlib import Path

from .drift import read_latest_drift
from .envelope import capability_unavailable
from .probe import (
    ProbeError,
    atomic_write_json,
    capture_probe,
    iso_now,
    load_json_file,
    read_probe,
    write_probe,
)

ACTION_KINDS = ("reselect", "skip", "fix-environment", "stop")
ACTIONS_FILE = "actions.json"
RUN_ACTIONS_FILE = "environment-approvals.json"
TRIAL_MANIFEST = "render-manifest.json"
PREVIOUS_MANIFEST = "render-manifest.previous.json"


class RenderError(ValueError):
    """Render input refused; surfaced as CAPABILITY_UNAVAILABLE + render_failed."""


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_action(kind, approver, reason, state_dir=None, run_dir=None, now=None):
    """Append one approval-action record; every action needs the authorizer and the reason."""
    if kind not in ACTION_KINDS:
        raise ProbeError(
            "unknown approval action %r (expected one of %s)" % (kind, ", ".join(ACTION_KINDS))
        )
    if not isinstance(approver, str) or not approver.strip():
        raise ProbeError("approver (授权人) is required")
    if not isinstance(reason, str) or not reason.strip():
        raise ProbeError("reason (原因) is required")
    record = {
        "schema": "ai-environment-approval/v1",
        "action": kind,
        "approver": approver.strip(),
        "reason": reason.strip(),
        "recordedAt": now or iso_now(),
        "verification": "unverified" if kind == "skip" else "unchanged",
    }
    if run_dir:
        target = Path(run_dir) / RUN_ACTIONS_FILE
    elif state_dir:
        target = Path(state_dir) / ACTIONS_FILE
    else:
        raise ProbeError("either run_dir or state_dir is required")
    history = []
    if target.exists():
        loaded = load_json_file(target, "approval record file")
        if not isinstance(loaded, list):
            raise ProbeError("approval record file must contain a JSON array: %s" % (target,))
        history = loaded
    history.append(record)
    atomic_write_json(target, history)
    return {"record": record, "path": str(target)}


def _clean_relative(path_text):
    if not isinstance(path_text, str) or not path_text.strip():
        raise RenderError("artifact path must be a non-empty relative path")
    candidate = Path(path_text.replace("\\", "/"))
    if candidate.is_absolute() or not candidate.parts or ".." in candidate.parts:
        raise RenderError("artifact path must stay inside the render root: %r" % (path_text,))
    return candidate


def _prepare_spec(spec):
    if not isinstance(spec, dict):
        raise RenderError("render spec must be a JSON object")
    artifacts = spec.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise RenderError("render spec needs a non-empty artifacts array")
    prepared = []
    seen_paths = set()
    for artifact in artifacts:
        if not isinstance(artifact, dict):
            raise RenderError("artifacts entries must be objects")
        kind = artifact.get("kind")
        ident = artifact.get("id")
        version = artifact.get("version")
        content = artifact.get("content")
        if not isinstance(kind, str) or not kind:
            raise RenderError("artifact kind is required")
        if not isinstance(ident, str) or not ident:
            raise RenderError("artifact id is required")
        if not isinstance(version, str) or not version:
            raise RenderError("artifact version is required")
        if not isinstance(content, str):
            raise RenderError("artifact content must be a string (deterministic input)")
        rel = _clean_relative(artifact.get("path"))
        key = str(rel).lower()
        if key in seen_paths:
            raise RenderError("duplicate artifact path: %r" % (artifact.get("path"),))
        seen_paths.add(key)
        prepared.append(
            {"kind": kind, "id": ident, "version": version, "path": rel, "content": content}
        )
    return prepared


def rerender_trial(spec, render_root, now=None):
    """Deterministic render -> artifacts + trial manifest; previous manifest kept for rollback."""
    if isinstance(spec, dict) and spec.get("deterministic") is False:
        return {
            "status": "manual",
            "note": "需要模型决定适配的渲染不自动执行（确定性渲染才自动重渲染）",
            "manifest": None,
            "envelope": None,
        }
    try:
        prepared = _prepare_spec(spec)
    except RenderError as exc:
        return {
            "status": "unavailable",
            "note": None,
            "manifest": None,
            "envelope": capability_unavailable(
                "render_failed", "疑似渲染不落地：%s；只拒该 run，上一份保留。" % (exc,)
            ),
        }
    root = Path(render_root)
    manifest_path = root / TRIAL_MANIFEST
    previous_path = root / PREVIOUS_MANIFEST
    try:
        root.mkdir(parents=True, exist_ok=True)
        if manifest_path.exists():
            shutil.copyfile(str(manifest_path), str(previous_path))
        rows = []
        for item in sorted(prepared, key=lambda entry: str(entry["path"]).lower()):
            target = root / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            with open(target, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(item["content"])
            rows.append(
                {
                    "kind": item["kind"],
                    "id": item["id"],
                    "version": item["version"],
                    "path": item["path"].as_posix(),
                    "sha256": _sha256(item["content"]),
                }
            )
        manifest = {
            "schema": "environment-render-manifest/v1",
            "generatedAt": now or iso_now(),
            "rendererVersion": spec.get("rendererVersion"),
            "trial": True,
            "deterministic": True,
            "specSha256": _sha256(json.dumps(spec, ensure_ascii=False, sort_keys=True)),
            "artifacts": rows,
        }
        atomic_write_json(manifest_path, manifest)
    except OSError as exc:
        return {
            "status": "unavailable",
            "note": None,
            "manifest": None,
            "envelope": capability_unavailable(
                "render_failed", "疑似渲染不落地：%s；只拒该 run，上一份保留。" % (exc,)
            ),
        }
    return {
        "status": "rendered",
        "note": "产物已标试行（trial），上一份 manifest 保留可回退",
        "manifest": manifest,
        "manifestPath": str(manifest_path),
        "previousPath": str(previous_path) if previous_path.exists() else None,
        "envelope": None,
    }


def reprobe_trial(state_dir, capture_kwargs=None, now=None):
    """Trial re-probe verification: a failed re-probe is only recorded, never rejects the run."""
    kwargs = dict(capture_kwargs or {})
    try:
        record = capture_probe(now=now, **kwargs)
        paths = write_probe(state_dir, record)
        event = {
            "ok": True,
            "trial": True,
            "recordedAt": now or iso_now(),
            "capturedAt": record["capturedAt"],
        }
        result = {"ok": True, "event": event, "probe": paths, "envelope": None}
    except Exception as exc:  # noqa: BLE001 - the trial path must never reject the run
        event = {"ok": False, "trial": True, "recordedAt": now or iso_now(), "error": str(exc)}
        result = {"ok": False, "event": event, "envelope": None}
    events_path = Path(state_dir) / "events" / "reprobe.jsonl"
    events_path.parent.mkdir(parents=True, exist_ok=True)
    with open(events_path, "a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    result["eventsPath"] = str(events_path)
    return result


def status(state_dir):
    """Local status query: the most recent drift record (1) on this machine, if any."""
    current = read_probe(state_dir, "current")
    latest = read_latest_drift(state_dir)
    return {
        "stateDir": str(Path(state_dir)),
        "probe": (
            {"capturedAt": current["capturedAt"], "harness": current["harness"]}
            if current is not None
            else None
        ),
        "latestDrift": latest,
    }