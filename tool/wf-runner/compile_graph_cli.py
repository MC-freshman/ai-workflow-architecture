# -*- coding: utf-8 -*-
"""Thin CLI wrapper for compile_graph (#144/#148/#151). Never imports runtime_core."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True

import compile_graph as cg


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Compile and validate ai-team-graph/v2 JSON.')
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=None)
    parser.add_argument('--schema', type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        raw = json.loads(args.input.read_text(encoding='utf-8-sig'))
        refs = cg.collect_refs(raw, args.input.resolve().parent) if isinstance(raw, dict) else []
        compiled = cg.compile_graph(raw, schema_path=args.schema, referenced_files=refs)
    except cg.GraphCompileError as exc:
        err = {'ok': False, 'error': {'code': exc.code, 'message': exc.message}}
        if exc.error_reason:
            err['error']['x-errorReason'] = exc.error_reason
        print(json.dumps(err, ensure_ascii=False))
        return 1
    except (OSError, ValueError) as exc:
        print(json.dumps({'ok': False, 'error': {'code': 'INVALID_REQUEST', 'message': str(exc)}}, ensure_ascii=False))
        return 1

    if args.output is not None:
        out_bytes = (json.dumps(compiled, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        tmp = args.output.with_name(args.output.name + '.tmp')
        try:
            with tmp.open('xb') as fh:
                fh.write(out_bytes)
            tmp.replace(args.output)
        except BaseException:
            if tmp.exists():
                tmp.unlink()
            raise
    print(json.dumps({'ok': True, 'graphHashKind': compiled['graphHashKind'], 'graphSha256': compiled['graphSha256'], 'nodeCount': len(compiled['nodes'])}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
