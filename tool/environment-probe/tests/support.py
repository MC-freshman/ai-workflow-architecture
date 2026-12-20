"""Shared helpers and fixtures for the environment-probe selftests."""

import contextlib
import io
import json
import os

from environment_probe import cli


def base_probe():
    return {
        "capturedAt": "2026-12-11T10:00:00+08:00",
        "harness": "qoder@1.2.3",
        "native": ["skill:repo-lint@0.3.0", "workflow:game-pipeline@1.2.0"],
        "interpreters": {"node": "24.22.1", "python": "3.9.13"},
        "mcp": {"playwright": "ready@1.0.0"},
    }


def environment_snapshot(requires=None, pins=None, rev=1):
    return {
        "environment": {
            "schema": "environmentSnapshot/v1",
            "mode": "pinned",
            "pins": pins if pins is not None else [{"id": "repo-lint", "version": "0.3.0"}],
            "contract": "1.7.0",
            "updatedAt": "2026-12-11T00:00:00+08:00",
            "rev": rev,
            "domainProfile": {"domain": {"id": "general"}, "requires": requires or {}},
        }
    }


def run_cli(*argv):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    text = out.getvalue().strip()
    payload = json.loads(text) if text else None
    return code, payload, err.getvalue()


def write_json(directory, name, data):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False)
    return path