"""Command line entry: probe / diff / model / rerender / reprobe / action / status.

Run from the version root: ``python -B -m environment_probe <command> ...``.
Every command needs a platform-private state dir; the default is ``~/.environment-probe``
(override with ``--state-dir`` or ``ENVIRONMENT_PROBE_STATE``); a ``share`` area is refused.
"""

import argparse
import json
import sys

from . import __version__
from .approval import ACTION_KINDS, record_action, reprobe_trial, rerender_trial, status
from .drift import run_diff
from .envelope import capability_unavailable, error_envelope
from .model_lane import evaluate
from .probe import (
    DEFAULT_INTERPRETERS,
    TRIGGERS,
    ProbeError,
    capture_probe,
    load_json_file,
    resolve_state_dir,
    write_probe,
)


def _dump(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def _utf8_stdio():
    """Fixed UTF-8 delivery even when stdout is a redirected pipe on a non-UTF-8 console."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass


def _fail(reason_or_code, message):
    if reason_or_code == "INVALID_REQUEST":
        _dump(error_envelope("INVALID_REQUEST", message))
    else:
        _dump(capability_unavailable(reason_or_code, message))
    return 2


def _parse_interpreters(value):
    if not value:
        return DEFAULT_INTERPRETERS
    return tuple(part.strip() for part in value.split(",") if part.strip())


def _mcp_map(items):
    resolved = {}
    for item in items or ():
        if "=" not in item:
            raise ProbeError("--mcp expects id=status, got %r" % (item,))
        ident, status_text = item.split("=", 1)
        resolved[ident.strip()] = status_text.strip()
    return resolved


def _capture_kwargs(args):
    fixture = load_json_file(args.fixture, "fixture") if args.fixture else None
    return {
        "fixture": fixture,
        "harness": args.harness,
        "native": tuple(args.native or ()),
        "interpreters": _parse_interpreters(args.interpreters),
        "mcp": _mcp_map(args.mcp),
        "now": args.now,
    }


def build_parser():
    parser = argparse.ArgumentParser(
        prog="python -m environment_probe",
        description=(
            "Environment loop: P7 probe capture, P8 drift rule lane, P8b model lane, "
            "P8c approval actions / auto re-render / re-probe / status."
        ),
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_state(target):
        target.add_argument(
            "--state-dir",
            default=None,
            help="platform-private environment state dir (default: ~/.environment-probe; a share area is refused)",
        )

    def add_capture(target, required_trigger=False):
        if required_trigger:
            target.add_argument(
                "--trigger",
                required=True,
                choices=TRIGGERS,
                help="session-start / run-start / pre-upgrade",
            )
        target.add_argument("--fixture", default=None, help="fixture JSON: fixed input producing a reproducible record")
        target.add_argument("--harness", default=None, help="harness id@version (real mode)")
        target.add_argument("--native", action="append", default=[], help="kind:id@version (repeatable)")
        target.add_argument(
            "--interpreters",
            default=None,
            help="comma list of interpreter names to probe in real mode (default: python)",
        )
        target.add_argument("--mcp", action="append", default=[], help="id=status (repeatable)")
        target.add_argument("--now", default=None, help="fixed capturedAt (tests)")

    probe = sub.add_parser("probe", help="capture one five-key probe into the platform-private state dir")
    add_state(probe)
    add_capture(probe, required_trigger=True)

    diff = sub.add_parser("diff", help="rule lane: previous vs current probe -> one drift record (latest only)")
    add_state(diff)
    diff.add_argument("--now", default=None)

    model = sub.add_parser(
        "model",
        help="model lane: expected vs current probe -> one-line notice or CAPABILITY_UNAVAILABLE + reason",
    )
    add_state(model)
    model.add_argument("--probe", default=None, help="probe file override (default: <state-dir>/probe/current.json)")
    model.add_argument(
        "--environment",
        default=None,
        help="state.json or environment section carrying domainProfile.requires",
    )
    model.add_argument("--run-lock", default=None, help="run-lock JSON whose resources[] pins join the expectation")
    model.add_argument(
        "--render-manifest",
        default=None,
        help="render manifest override (default: <state-dir>/render/render-manifest.json when present)",
    )

    rerender = sub.add_parser(
        "rerender",
        help="auto re-render trial: deterministic spec -> artifacts + trial manifest, previous kept",
    )
    add_state(rerender)
    rerender.add_argument("--spec", required=True, help="render spec JSON (artifacts: kind/id/version/path/content)")
    rerender.add_argument("--render-root", default=None, help="render root (default: <state-dir>/render)")
    rerender.add_argument("--now", default=None)

    reprobe = sub.add_parser(
        "reprobe", help="re-probe trial: a failure is only recorded, never rejects the run"
    )
    add_state(reprobe)
    add_capture(reprobe, required_trigger=False)

    action = sub.add_parser(
        "action", help="record one approval action (reselect / skip / fix-environment / stop)"
    )
    add_state(action)
    action.add_argument("--kind", required=True, choices=ACTION_KINDS)
    action.add_argument("--approver", required=True, help="授权人")
    action.add_argument("--reason", required=True, help="原因")
    action.add_argument("--run-dir", default=None, help="record into the run package (environment-approvals.json)")
    action.add_argument("--now", default=None)

    status_cmd = sub.add_parser("status", help="local status query: the latest drift record (1) on this machine")
    add_state(status_cmd)
    return parser


def main(argv=None):
    _utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        state_dir = resolve_state_dir(args.state_dir)
    except ProbeError as exc:
        return _fail("probe_failed", "疑似探测失败：环境侧状态目录不可用（%s）。" % (exc,))

    try:
        if args.command == "probe":
            try:
                record = capture_probe(**_capture_kwargs(args))
            except ProbeError as exc:
                return _fail("probe_failed", "疑似探测失败：%s；只拒该 run。" % (exc,))
            paths = write_probe(state_dir, record)
            _dump(
                {
                    "trigger": args.trigger,
                    "stateDir": str(state_dir),
                    "record": record,
                    "paths": paths,
                }
            )
            return 0
        if args.command == "diff":
            _dump(run_diff(state_dir, now=args.now))
            return 0
        if args.command == "model":
            result = evaluate(
                state_dir=state_dir,
                probe_path=args.probe,
                environment_path=args.environment,
                run_lock_path=args.run_lock,
                render_manifest_path=args.render_manifest,
            )
            _dump(result)
            return 2 if result.get("envelope") else 0
        if args.command == "rerender":
            spec = load_json_file(args.spec, "render spec")
            render_root = args.render_root or (state_dir / "render")
            result = rerender_trial(spec, render_root, now=args.now)
            _dump(result)
            return 2 if result.get("envelope") else 0
        if args.command == "reprobe":
            capture_kwargs = _capture_kwargs(args)
            capture_kwargs.pop("now", None)
            result = reprobe_trial(state_dir, capture_kwargs=capture_kwargs, now=args.now)
            _dump(result)
            return 0
        if args.command == "action":
            result = record_action(
                args.kind,
                args.approver,
                args.reason,
                state_dir=state_dir,
                run_dir=args.run_dir,
                now=args.now,
            )
            _dump(result)
            return 0
        if args.command == "status":
            _dump(status(state_dir))
            return 0
    except ProbeError as exc:
        return _fail("INVALID_REQUEST", "环境侧请求不成立：%s" % (exc,))
    return 1


if __name__ == "__main__":
    sys.exit(main())