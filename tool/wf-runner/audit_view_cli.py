# -*- coding: utf-8 -*-
"""Sealed read-only CLI for audit_views.py (#152 Q5)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import audit_views


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Read-only derived trace/metrics CLI over platform.db.")
    parser.add_argument("--view", choices=("trace", "metrics"), required=True)
    parser.add_argument("--end", required=True)
    parser.add_argument("--runs-root", type=Path, default=None)
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--projection", choices=("full", "narrow"), default="full")
    parser.add_argument("--window-start-ms", type=int, default=None)
    parser.add_argument("--window-end-ms", type=int, default=None)
    parser.add_argument("--as-of-ms", type=int, default=None)
    parser.add_argument("--max-nodes", type=int, default=2000)
    args = parser.parse_args(argv)

    if args.view == "trace":
        if not args.run_id:
            out = {
                "schemaVersion": audit_views.TRACE_SCHEMA_VER,
                "ok": False,
                "error": {"code": "INVALID_REQUEST", "message": "--view trace requires --run-id", "retryable": False},
            }
            print(json.dumps(out, ensure_ascii=False))
            return 1
        out = audit_views.build_trace_view(
            end=args.end,
            run_id=args.run_id,
            runs_root=args.runs_root,
            projection=args.projection,
            max_nodes=args.max_nodes,
        )
    else:
        out = audit_views.build_metrics_view(
            end=args.end,
            runs_root=args.runs_root,
            projection=args.projection,
            window_start_ms=args.window_start_ms,
            window_end_ms=args.window_end_ms,
            as_of_ms=args.as_of_ms,
        )
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
