# -*- coding: utf-8 -*-
"""Cross-platform in-flight run aggregation via owning-end kernel subprocesses.

Never opens any <platform>/runtime/ directory directly (#86 Q1=A).
For brand-new ingests (no existing registry entry), callers invoke
skip_for_new_ingest() so no needless cross-platform runtime query happens.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional


TERMINAL_STATUSES = frozenset({"succeeded", "failed", "stopped"})


class InFlightError(RuntimeError):
    def __init__(
        self,
        code: str,
        message: str,
        run_ids: Optional[list[str]] = None,
        isolated_run_ids: Optional[list[str]] = None,
        mismatches: Optional[list[dict]] = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.run_ids = sorted(set(run_ids or []))
        self.isolated_run_ids = sorted(set(isolated_run_ids or []))
        self.mismatches = list(mismatches or [])


def load_platforms(repo_root: Path) -> list[str]:
    cmap_path = repo_root / "config" / "client-map.json"
    if not cmap_path.is_file():
        raise InFlightError("IN_FLIGHT", "config/client-map.json missing: cannot enumerate platforms")
    data = json.loads(cmap_path.read_text(encoding="utf-8-sig"))
    clients = data.get("clients") or []
    platforms = sorted({str(c["platform"]) for c in clients if isinstance(c, dict) and c.get("platform")})
    if not platforms:
        platforms = sorted(str(p) for p in (data.get("platforms") or []))
    if not platforms:
        raise InFlightError("IN_FLIGHT", "config/client-map.json declares no platforms")
    return platforms


def skip_for_new_ingest() -> dict:
    return {"id": "inflight", "result": "skip", "detail": "new ingest (no existing registry entry)"}


def _default_query_runner(
    repo_root: Path,
    platform: str,
    kind: str,
    ident: str,
    scope: str = "any",
    embedded_parent: Optional[str] = None,
    runs_root: Optional[str] = None,
) -> dict:
    kernel_py = repo_root / "tool" / "wf-kernel" / "kernel.py"
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    argv = [sys.executable, "-B", str(kernel_py), "inflight-query", "--end", platform, "--kind", kind, "--id", ident, "--scope", scope]
    if embedded_parent:
        argv += ["--embedded-parent", embedded_parent]
    if runs_root:
        argv += ["--runs-root", runs_root]
    proc = subprocess.run(
        argv,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=30,
    )
    payload = None
    if proc.stdout.strip():
        try:
            payload = json.loads(proc.stdout.strip().splitlines()[-1])
        except ValueError:
            payload = None
    if isinstance(payload, dict) and not payload.get("ok") and isinstance(payload.get("mismatches"), list):
        return payload
    if proc.returncode != 0:
        raise InFlightError(
            "IN_FLIGHT",
            f"inflight-query failed on platform={platform}: exit={proc.returncode} {proc.stderr.strip() or proc.stdout.strip()}",
        )
    if not isinstance(payload, dict):
        raise InFlightError("IN_FLIGHT", f"inflight-query returned invalid JSON on platform={platform}: {proc.stdout!r}")
    if not payload.get("ok") or not isinstance(payload.get("runs"), list):
        raise InFlightError("IN_FLIGHT", f"inflight-query payload rejected on platform={platform}: {payload!r}")
    return payload


def check_inflight(
    repo_root: Path,
    kind: str,
    ident: str,
    platforms: Optional[list[str]] = None,
    force: bool = False,
    query_fn: Optional[Callable[..., dict]] = None,
    operation: str = "update",
    scope: str = "any",
    embedded_parent: Optional[str] = None,
    runs_root_by_platform: Optional[dict[str, str]] = None,
    legacy_cmd_team_gate: bool = False,
) -> dict:
    """Aggregate in-flight references across platforms with graded isolation gating (#142 Q8).

    Legacy cmd_team anti-penetration gate defaults OFF (False) post #143 Q5 retirement (cmd_team deleted in wf-kernel 1.3.14).
    Returns a checks[] row dict on pass/forced; raises InFlightError on refusal or query failure.
    """
    target_platforms = list(platforms) if platforms else load_platforms(repo_root)
    runner = query_fn or _default_query_runner
    use_default_extra = (query_fn is None) and (scope != "any" or embedded_parent is not None or bool(runs_root_by_platform))
    blocking: list[dict] = []
    isolated_ok: list[dict] = []
    all_mismatches: list[dict] = []
    for plat in target_platforms:
        try:
            if use_default_extra:
                rr = (runs_root_by_platform or {}).get(plat)
                payload = runner(repo_root, plat, kind, ident, scope=scope, embedded_parent=embedded_parent, runs_root=rr)
            else:
                payload = runner(repo_root, plat, kind, ident)
        except InFlightError:
            raise
        except Exception as exc:
            raise InFlightError("IN_FLIGHT", f"inflight-query exception on platform={plat}: {exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("runs"), list):
            raise InFlightError("IN_FLIGHT", f"inflight-query malformed response on platform={plat}")
        mismatches = payload.get("mismatches") or []
        if isinstance(mismatches, list):
            for mm in mismatches:
                if isinstance(mm, dict):
                    all_mismatches.append(dict(mm, platform=plat))
        if not payload.get("ok"):
            if not mismatches:
                all_mismatches.append({"platform": plat, "kind": "query-not-ok", "detail": str(payload.get("error") or "ok=false")})
        for row in payload["runs"]:
            if not isinstance(row, dict) or "runId" not in row or "status" not in row:
                raise InFlightError("IN_FLIGHT", f"inflight-query malformed run row on platform={plat}")
            status = str(row["status"])
            if status in TERMINAL_STATUSES:
                continue
            rec = {"runId": str(row["runId"]), "platform": str(row.get("platform") or plat), "status": status}
            is_isolated_safe = (
                operation in ("update", "recompile")
                and row.get("isolated") is True
                and row.get("storeOk") is True
                and not (legacy_cmd_team_gate and row.get("legacyCmdTeamRisk", True))
            )
            if is_isolated_safe:
                isolated_ok.append(rec)
            else:
                blocking.append(rec)

    blocking_ids = sorted({r["runId"] for r in blocking})
    isolated_ids = sorted({r["runId"] for r in isolated_ok})
    if blocking_ids or all_mismatches:
        parts = []
        if blocking_ids:
            parts.append("; ".join(f"{r['platform']}:{r['runId']}={r['status']}" for r in sorted(blocking, key=lambda x: (x["runId"], x["platform"]))))
        if all_mismatches:
            parts.append("mismatches=" + str(len(all_mismatches)))
        detail = "; ".join(parts)
        if force:
            out = {"id": "inflight", "result": "pass", "detail": "forced: runIds=" + ",".join(blocking_ids) + " (" + detail + ")"}
            if isolated_ids:
                out["isolatedRunIds"] = isolated_ids
            if all_mismatches:
                out["mismatches"] = all_mismatches
            return out
        raise InFlightError("IN_FLIGHT", detail, run_ids=blocking_ids, isolated_run_ids=isolated_ids, mismatches=all_mismatches)
    if isolated_ids:
        return {
            "id": "inflight",
            "result": "pass",
            "detail": f"0 blocking across {len(target_platforms)} platforms ({len(isolated_ids)} isolated in-flight)",
            "isolatedRunIds": isolated_ids,
        }
    return {"id": "inflight", "result": "pass", "detail": f"0 in-flight across {len(target_platforms)} platforms"}
