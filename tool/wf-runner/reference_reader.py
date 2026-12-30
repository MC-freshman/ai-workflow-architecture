"""Read a bounded section from an exactly locked text resource, with a hash receipt."""
import argparse, hashlib, json, pathlib, sys
from context_budget import safe, estimate, release_hash


def _resolve_flat_root(args, kind, ident):
    if args.resource_root:
        return pathlib.Path(args.resource_root)
    if kind == 'skill':
        if args.agent_root:
            cand = pathlib.Path(args.agent_root) / 'skills' / ident
            if cand.is_dir():
                return cand
        if args.tool_root:
            return pathlib.Path(args.tool_root) / 'skills' / ident
    elif kind == 'pack' and args.tool_root:
        return pathlib.Path(args.tool_root) / 'packs' / ident
    elif kind == 'agent' and args.agent_root:
        return pathlib.Path(args.agent_root) / ident
    elif kind in ('workflow', 'tool') and args.tool_root:
        return pathlib.Path(args.tool_root) / ident
    raise ValueError('flat lock requires --resource-root or matching --tool-root/--agent-root')


def _select_row(lock, args):
    resources = lock.get('resources') or []
    key = args.resource_key
    kind = args.resource_kind
    ident = args.resource_id
    if key:
        legacy = [r for r in resources if r.get('key') == key]
        if len(legacy) == 1:
            return legacy[0], True, key
        if len(legacy) > 1:
            raise ValueError('resource is not exactly pinned')
        if ':' in key and not (kind or ident):
            kind, _, ident = key.partition(':')
    if kind and ident:
        flat = [r for r in resources if r.get('kind') == kind and r.get('id') == ident]
        if len(flat) != 1:
            raise ValueError('resource is not exactly pinned')
        return flat[0], False, kind + ':' + ident
    raise ValueError('resource is not exactly pinned')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run-lock', required=True)
    ap.add_argument('--resource-key', default=None)
    ap.add_argument('--resource-kind', default=None)
    ap.add_argument('--resource-id', default=None)
    ap.add_argument('--resource-root', default=None)
    ap.add_argument('--tool-root', default=None)
    ap.add_argument('--agent-root', default=None)
    ap.add_argument('--path', required=True)
    ap.add_argument('--start', type=int, required=True)
    ap.add_argument('--end', type=int, required=True)
    ap.add_argument('--receipt', required=True)
    args = ap.parse_args()
    if not args.resource_key and not (args.resource_kind and args.resource_id):
        raise ValueError('require --resource-key or (--resource-kind and --resource-id)')
    lock = json.loads(pathlib.Path(args.run_lock).read_text(encoding='utf-8-sig'))
    row, is_legacy, res_key = _select_row(lock, args)
    import resource_store
    iso_meta = resource_store.validate_isolation_meta(lock)
    if iso_meta is not None and row.get('kind') in resource_store.ISOLATED_KINDS and not (row.get('kind') == 'workflow' and row.get('id') == 'repo-lint'):
        # Derive store strictly from the on-disk run directory position (#142 Q5); zero live fallback.
        runs_root = pathlib.Path(args.run_lock).resolve().parent.parent
        root = resource_store.resolve_isolated_root(runs_root, None, lock, row['kind'], row['id'])
        expected_sha = row.get('contentManifestSha256') if is_legacy else row['sha256']
        resource_store.verify_tree_strict(root, expected_sums_sha256=expected_sha, verify_subroots=True)
    elif is_legacy:
        root = pathlib.Path(row['path'])
        expected_sha = row['contentManifestSha256']
        if release_hash(root) != expected_sha:
            raise ValueError('locked resource digest changed')
    else:
        root = _resolve_flat_root(args, row['kind'], row['id'])
        expected_sha = row['sha256']
        if release_hash(root) != expected_sha:
            raise ValueError('locked resource digest changed')
    file = safe(root, args.path)
    lines = file.read_text(encoding='utf-8-sig').splitlines()
    if not 1 <= args.start <= args.end <= len(lines):
        raise ValueError('explicit line range is invalid')
    body = '\n'.join(lines[args.start - 1:args.end])
    tokens = estimate(body)
    cap = lock.get('execution', {}).get('contextBudget', {}).get('policy', {}).get('deepReadBatchMax', 4000)
    if tokens > cap:
        raise ValueError('section exceeds deep-read budget; choose a smaller explicit range; no truncation')
    receipt = pathlib.Path(args.receipt).resolve()
    run = pathlib.Path(lock['runRoot']).resolve()
    receipt.relative_to(run)
    if receipt.exists():
        raise ValueError('receipt already exists')
    receipt.parent.mkdir(parents=True, exist_ok=True)
    receipt.write_text(
        json.dumps(
            {
                'schema': 'ai-reference-read/v1',
                'resourceKey': res_key,
                'version': row.get('version'),
                'resourceContentManifestSha256': expected_sha,
                'path': args.path,
                'fileSha256': hashlib.sha256(file.read_bytes()).hexdigest(),
                'startLine': args.start,
                'endLine': args.end,
                'estimatedTokens': tokens,
                'estimateNotTokenizer': True,
            },
            ensure_ascii=False,
            indent=2,
        )
        + '\n',
        encoding='utf-8',
    )
    sys.stdout.buffer.write(body.encode('utf-8') + b'\n')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)
