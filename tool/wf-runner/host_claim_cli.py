# -*- coding: utf-8 -*-
"""Thin sealed CLI for host-claim logical leases (#145 §四.6).

Reads claim token strictly from the environment variable NAMED by --claim-token-env
(never accepts plaintext token on process argv, never logs or emits plaintext token).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.dont_write_bytecode = True

from cli import _resolve_config_paths
from engine import Engine
from runtime_core import Rejected


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='host-claim lease helper bound to wf-runner platform.db.')
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--op', choices=('claim', 'renew', 'takeover', 'release', 'expire', 'inspect'), required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--client', default='')
    parser.add_argument('--session-id', default='')
    parser.add_argument('--epoch', type=int, default=None)
    parser.add_argument('--ttl-seconds', type=int, default=None)
    parser.add_argument('--timeout-seconds', type=int, default=120)
    parser.add_argument('--claim-token-env', default=None, help='Name of env var holding claim token (never pass token value)')
    args = parser.parse_args(argv)

    token = os.environ.get(args.claim_token_env) if args.claim_token_env else None
    try:
        cfg = _resolve_config_paths(json.loads(args.config.read_text(encoding='utf-8-sig')))
        eng = Engine(cfg)
        store = eng.store(args.run_id)
        if args.op == 'inspect':
            row = store.get_host_claim_lease()
            if row is not None:
                row = {k: v for k, v in row.items() if k != 'holder_token'}
            print(json.dumps({'ok': True, 'op': 'inspect', 'runId': args.run_id, 'lease': row}, ensure_ascii=False))
            return 0
        if args.op == 'claim':
            res = store.claim_host_lease(
                client=args.client or None,
                session_id=args.session_id or None,
                timeout_seconds=args.timeout_seconds,
                lease_ttl_seconds=args.ttl_seconds,
                token_override=token,
            )
            # Never echo plaintext token; caller supplied it via env or received hash/epoch only.
            print(json.dumps({'ok': True, 'op': 'claim', 'runId': args.run_id, 'epoch': res['epoch'], 'expiresAt': res['expires_at']}, ensure_ascii=False))
            return 0
        if args.op == 'renew':
            if not token or args.epoch is None:
                raise Rejected('INVALID_REQUEST', 'renew requires --claim-token-env and --epoch', retryable=False)
            res = store.renew_host_lease((token, args.epoch), timeout_seconds=args.timeout_seconds, lease_ttl_seconds=args.ttl_seconds)
            print(json.dumps({'ok': True, 'op': 'renew', 'runId': args.run_id, 'epoch': res['epoch'], 'expiresAt': res['expires_at']}, ensure_ascii=False))
            return 0
        if args.op == 'takeover':
            res = store.takeover_host_lease(
                client=args.client or None,
                session_id=args.session_id or None,
                timeout_seconds=args.timeout_seconds,
                lease_ttl_seconds=args.ttl_seconds,
                token_override=token,
            )
            print(json.dumps({'ok': True, 'op': 'takeover', 'runId': args.run_id, 'epoch': res['epoch'], 'expiresAt': res['expires_at']}, ensure_ascii=False))
            return 0
        if args.op in ('release', 'expire'):
            if args.op == 'expire':
                from datetime import datetime, timezone
                cur = store.get_host_claim_lease()
                if cur is not None and cur.get('expires_at'):
                    try:
                        exp_dt = datetime.fromisoformat(str(cur['expires_at']).replace('Z', '+00:00'))
                    except (ValueError, TypeError):
                        exp_dt = None
                    if exp_dt is not None and exp_dt > datetime.now(timezone.utc):
                        raise Rejected('REVISION_CONFLICT', 'host-claim lease has not expired yet; expire is refused before expiresAt', retryable=False)
            store.tombstone_host_lease(bump_epoch=(args.op == 'release'))
            print(json.dumps({'ok': True, 'op': args.op, 'runId': args.run_id}, ensure_ascii=False))
            return 0
    except Rejected as exc:
        print(json.dumps({'ok': False, 'op': args.op, 'runId': args.run_id, 'error': {'code': exc.code, 'message': str(exc), 'retryable': bool(exc.retryable) if exc.retryable is not None else False}}, ensure_ascii=False))
        return 1
    return 1


if __name__ == '__main__':
    sys.exit(main())
