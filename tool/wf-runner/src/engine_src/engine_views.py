# -*- coding: utf-8 -*-

import copy
from pathlib import Path
import re
from resolution import Resolver, _resolve_embedded_agent_root, source
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

from . import helpers_plan

class _EngineViewsMixin:

    def response(self, request, state=None, error=None, **extra):
        response = {k: request[k] for k in ('schemaVersion', 'requestId', 'operation', 'runId')}
        response.update(kind='response', ok=error is None)
        if error:
            exp_retry = getattr(error, 'retryable', None)
            retry_val = bool(exp_retry) if exp_retry is not None else False
            err_obj = {'code': error.code, 'message': str(error), 'retryable': retry_val}
            try:
                import acl_guard
                er = acl_guard.extract_error_reason(str(error))
                if er is not None:
                    err_obj['x-errorReason'] = er
            except Exception:
                pass
            response['error'] = err_obj
        else:
            response['result'] = dict(lockSha256=state['lockSha256'], state=state, **extra)
        self.c.validate('protocol', response)
        return response

    def receipt(self, request, response, events):
        return {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': request['requestId'], 'platform': self.platform, 'runId': request['runId'], 'idempotencyKey': request['idempotencyKey'], 'requestSha256': self.c.hash({k: v for (k, v) in request.items() if k != 'requestId'}), 'request': request, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [e['sequence'] for e in events], 'response': response}

    def receipt_path(self, request):
        return 'transactions/' + self.c.hash(request['idempotencyKey']) + '.json'

    def replay(self, store, request, host_claim_auth=None):
        prior = store.get_receipt(request['idempotencyKey'])
        if prior is not None:
            if prior['requestSha256'] != self.c.hash({k: v for (k, v) in request.items() if k != 'requestId'}):
                raise Rejected('IDEMPOTENCY_CONFLICT', 'Same key has a different complete request', retryable=False)
            # #145 §四.2 replay() security hard gate for host-claim leases
            if hasattr(store, 'get_host_claim_lease'):
                hrow = store.get_host_claim_lease()
                if hrow is not None and request.get('operation') in ('next', 'submit'):
                    from datetime import datetime, timezone
                    if host_claim_auth is None:
                        raise Rejected('REVISION_CONFLICT', 'host-claim auth required for replay', retryable=False)
                    tok, epoch = host_claim_auth
                    now_dt = datetime.now(timezone.utc)
                    try:
                        exp_dt = datetime.fromisoformat(str(hrow['expires_at']).replace('Z', '+00:00'))
                    except (ValueError, TypeError) as exc:
                        raise Rejected('INVALID_REQUEST', 'malformed host-claim lease expires_at', retryable=False) from exc
                    live_match = (
                        hrow.get('holder_token') == tok
                        and int(hrow['epoch']) == int(epoch)
                        and exp_dt > now_dt
                    )
                    if request.get('operation') == 'next':
                        st_now = store.observe()
                        if (not live_match) or st_now.get('stopRequested') or st_now.get('status') in helpers_plan.TERMINAL:
                            raise Rejected('REVISION_CONFLICT', 'host-claim lease invalid or run stopped for next replay', retryable=False)
                    elif request.get('operation') == 'submit':
                        # Allow committed submit replay by same (token, epoch) if no subsequent takeover bumped epoch
                        same_owner = (hrow.get('holder_token') == tok and int(hrow['epoch']) == int(epoch))
                        prior_ok = bool((prior.get('response') or {}).get('ok'))
                        if not (live_match or (same_owner and prior_ok)):
                            raise Rejected('REVISION_CONFLICT', 'host-claim lease superseded for submit replay', retryable=False)
            return prior['response']
        return None

    def _resolver(self):
        return Resolver(self.c, self.config['toolRoot'], self.config['agentRoot'], self.config['bridge'], self.config['runner'], self.config.get('environmentManifest'), self.config.get('capabilities'))

    def resource_root(self, kind, ident):
        """The flat root a locked (kind, id) refers to (Map 3 §2 consumer surface)."""
        return helpers_plan.flat_root(self.config, self.c, kind, ident)

    def _entry_resolution(self, request):
        """G-A (requirement #3): a prepare request may omit target.version or pass the
        entry alias "current". The engine then resolves the entry selection once, in the
        documented order explicit > platform-default override > shared current, and
        rewrites the request with the resolved EXACT semver plus an x-resolvedFrom
        provenance record. Validation, persistence, receipts and the run lock all see
        only the normalized request: the version-freeze invariant holds because the
        resolution happens exactly once and the exact version is then pinned.
        Returns (request, (selected, origin, resolver)) or (request, None) when no entry
        resolution applies (explicit exact version / malformed / foreign platform)."""
        payload = request.get('payload') if isinstance(request, dict) else None
        if not isinstance(payload, dict) or payload.get('platform') != self.platform:
            return (request, None)
        target = payload.get('target')
        if not isinstance(target, dict) or target.get('mode') not in ('workflow', 'agent') or (not isinstance(target.get('id'), str)):
            return (request, None)
        if 'version' in target and target.get('version') != 'current':
            return (request, None)
        resolver = self._resolver()
        (selected, origin) = resolver.choose(target['mode'], target['id'], None, embedded_parent=target.get('x-embeddedParent'))
        normalized = copy.deepcopy(request)
        t = normalized['payload']['target']
        t['version'] = selected[2]
        t['x-resolvedFrom'] = origin or source('explicit', Path(self.config['bridge']))
        return (normalized, (selected, t['x-resolvedFrom'], resolver))

    def _version_view(self, lock):
        """handoff-bundle/v1 still pins one version per resource; rebuild the labels here.

        A flat lock row keeps only {kind, id, sha256} (Map 3 §2), so the bundle's version view is
        derived from the resource root's own manifest label -- after the root digest is checked
        against the row -- and never stored back into the lock. Environment rows keep the snapshot
        representation prepare already normalised (``.postN`` -> ``-postN``, two-part versions
        carry a pep440 local segment), derived from the very bytes the row pins.
        """
        view = []
        for row in lock.get('resources') or []:
            (kind, ident) = (row['kind'], row['id'])
            root = self.resource_root(kind, ident)
            if kind in ('interpreter', 'library', 'renderer'):
                if file_hash(root) != row['sha256']:
                    raise Rejected('HASH_MISMATCH', 'Environment snapshot changed: ' + kind + ':' + ident)
                document = self.c.read(root)
                if kind == 'interpreter':
                    label = document.get('pythonVersion')
                else:
                    label = next((value for (name, value) in sorted((document.get('packages') or {}).items()) if name.lower().replace('_', '-') == ident), None)
                if not isinstance(label, str) or not label:
                    raise Rejected('CAPABILITY_UNAVAILABLE', 'The pinned environment snapshot does not name ' + kind + ':' + ident)
                actual = label
                label = re.sub('\\.post(\\d+)$', '-post\\1', actual)
                if re.fullmatch('\\d+\\.\\d+', label):
                    label = label + '.0+pep440.' + actual
            else:
                label = self.c.read(root / 'manifest.json').get('version')
            if not isinstance(label, str) or not label:
                raise Rejected('HASH_MISMATCH', 'Locked resource root carries no version label: ' + kind + ':' + ident)
            view.append({'key': kind + ':' + ident, 'kind': kind, 'id': ident, 'version': label})
        return view

    def _after_commit(self, request, store, lock, state):
        """The two writes that must never race the ledger: they happen after the commit, and a
        failure here is reported by the absence of the file, never by pretending success."""
        self.close_run_handoff(store, lock, state)
        export_to = ((request['payload'] or {}).get('x-handoff') or {}).get('exportTo')
        root = self.config.get('handoffRoot')
        if not root:
            return
        from handoff import Handoff
        layer = Handoff(root)
        if request['operation'] == 'stop' and export_to and (state['status'] in helpers_plan.TERMINAL):
            try:
                summary = layer.export(store.root, dict(lock, resources=self._version_view(lock)), state, export_to)
            except (FileNotFoundError, FileExistsError) as exc:
                store.write('reports/handoff-export-failed.json', {'schema': 'ai-handoff-export/v1', 'error': type(exc).__name__, 'detail': str(exc), 'requestedTo': str(export_to)}, exclusive=False)
                raise
            store.write('reports/handoff-export.json', dict(summary, schema='ai-handoff-export/v1', requestedTo=str(export_to)), exclusive=False)
        held = (state.get('x-arbitration') or {}).get('key')
        if held and state['status'] in helpers_plan.TERMINAL:
            layer.release(held, request['runId'])

    def _handoff_in(self, store, request, lock, plan, version, environment=None):
        """P5: the `in` half of the run-handoff projection (ai-run-handoff/v1.0), written once
        at prepare and never rewritten by the run.

        Project-facing content travels by reference only: `projectBrief` and `promptRef` point
        at files inside this run package, `environmentSnapshot` copies the lock's own
        {ref, snapshotRev} pair (null when the lock carries none), and `continuity` carries
        revs -- lock v1.2/v1.3 records no project rev, so it stays empty rather than inventing
        one. Parameter VALUES never enter the projection: names and the lock's own digest do.
        """
        execution = lock.get('execution') or {}
        acceptance = []
        for stage in plan['stages']:
            for gate in stage.get('gates') or []:
                declaration = plan['gateDefinitions'].get(gate) or {}
                acceptance.append({'gate': gate, 'require': 'result:pass', 'criteriaRef': declaration.get('schema') or 'gate-type:' + str(declaration.get('type') or 'unknown')})
        snapshot = lock.get('environmentSnapshot')
        return {'schemaVersion': 'ai-run-handoff/v1.0', 'runId': request['runId'], 'in': {'identity': {'runId': request['runId'], 'platform': self.platform, 'parentRunId': request['payload']['parentRunId'], 'target': {'mode': request['payload']['target']['mode'], 'id': request['payload']['target']['id'], 'version': version}, 'preparedAt': lock['createdAt']}, 'task': {'workflow': lock['selection']['workflow'], 'agent': lock['selection'].get('agent'), 'scenario': execution.get('scenario'), 'parameters': sorted(request['payload']['parameters']), 'parametersSha256': lock['input']['parametersSha256'], 'expandedGraphSha256': execution.get('expandedGraphSha256'), 'rigor': execution.get('rigor'), 'rigorSource': execution.get('rigorSource')}, 'scope': {'runPackage': '.', 'stageIds': [stage['id'] for stage in plan['stages']], 'actions': sorted({stage['action'] for stage in plan['stages']}), 'inputFiles': [row['path'] for row in lock['input']['files']]}, 'projectBrief': record(store.root, store.root / 'prepare-request.json'), 'environmentSnapshot': {'ref': snapshot['ref'], 'snapshotRev': snapshot['snapshotRev']} if isinstance(snapshot, dict) else None, 'acceptance': acceptance, 'capabilities': dict({'gated': bool(execution.get('gated')), 'frozen': bool(execution.get('frozen')), 'execPath': execution.get('execPath'), 'environmentSealed': bool(execution.get('environmentSealed'))}, **{'environment': environment} if environment is not None else {}), 'promptRef': record(store.root, store.root / 'run-lock.json'), 'constraints': {'maxParallel': execution.get('maxParallel'), 'resume': execution.get('resume'), 'permissions': plan['manifest'].get('permissions')}, 'continuity': {}}, 'out': None}

    def close_run_handoff(self, store, lock, state):
        """P6: the `out` half, written exactly once after the terminal commit.

        The projection is not an authority: every digest here is copied from run-lock, state
        or evidence -- never recomputed from project content -- `stateDelta` is a proposal the
        loop may apply, and nothing about models, harness details or grading is collected. A
        closed `out` is never rewritten; a failure is reported by a diagnostic file instead of
        pretending the projection exists, and it never unmakes the commit."""
        if state.get('status') not in helpers_plan.TERMINAL:
            return
        try:
            if not (store.root / 'run-handoff.json').is_file():
                store.write('reports/run-handoff-error.json', {'schema': 'ai-run-handoff-error/v1', 'reason': 'the prepare-time in projection is missing; out is not rebuilt from guesses'}, exclusive=False)
                return
            document = store.read('run-handoff.json')
            if document.get('out') is not None:
                return
            document['out'] = self._handoff_out(store, lock, state)
            if 'run-handoff.schema.json' in self.c.validators:
                self.c.validate('run-handoff', document)
            store.write('run-handoff.json', document, exclusive=False)
        except Exception as error:
            try:
                store.write('reports/run-handoff-error.json', {'schema': 'ai-run-handoff-error/v1', 'error': type(error).__name__, 'detail': str(error)[:300]}, exclusive=False)
            except Exception:
                pass

    def _handoff_out(self, store, lock, state):
        from datetime import datetime, timezone
        completed = state.get('completed') or []
        (acceptance, evidence, seen) = ([], [], set())
        for completion in completed:
            for gate in completion.get('gates') or []:
                acceptance.append({'gate': gate['gateId'], 'result': {'pass': 'pass', 'fail': 'fail'}.get(gate.get('status'), 'not-verified'), 'evidence': {'path': gate['evidence']['path'], 'sha256': gate['evidence']['sha256'], 'size': gate['evidence']['size']}})
            for item in completion.get('outputs') or []:
                if item['path'] in seen:
                    continue
                seen.add(item['path'])
                evidence.append({'path': item['path'], 'sha256': item['sha256'], 'size': item['size']})
        acceptance.sort(key=lambda row: (row['gate'], row['evidence']['path']))
        evidence.sort(key=lambda row: row['path'])
        final_rows = state.get('finalOutput') or []
        final = next((row for row in final_rows if row['path'].endswith('/output.json')), final_rows[0] if final_rows else None)
        outcome = {'status': state['status']}
        error = state.get('error')
        if isinstance(error, dict) and error.get('message'):
            outcome['summary'] = str(error['message'])[:280]
            if error.get('code'):
                outcome['x-errorCode'] = str(error['code'])
        snapshot = lock.get('environmentSnapshot')
        base_rev = int(snapshot['snapshotRev']) if isinstance(snapshot, dict) else 0
        total = len((lock.get('execution') or {}).get('stages') or [])
        done = len(completed)
        evidence_line = '证据引用见本运行包 evidence/ 与 run-lock.json。'
        if state['status'] == 'succeeded':
            human = {'happened': '本次运行共 ' + str(total) + ' 个阶段，完成 ' + str(done) + ' 个。', 'why': '全部阶段完成且验收通过。', 'next': '结果作为提议交给环，由环决定是否写入项目状态。', 'evidence': evidence_line}
        elif state['status'] == 'failed':
            human = {'happened': '本次运行共 ' + str(total) + ' 个阶段，完成 ' + str(done) + ' 个。', 'why': '存在未通过验收或执行失败的阶段。', 'next': '按证据引用核查后另开一次新运行。', 'evidence': evidence_line}
        else:
            human = {'happened': '本次运行在 ' + str(done) + ' 个已完成阶段后停止。', 'why': '收到停止请求，运行随即收口。', 'next': '如需继续，请重新发起一次运行。', 'evidence': evidence_line}
        try:
            started = datetime.fromisoformat(str(lock['createdAt']))
            duration_ms = max(0, int((datetime.now(timezone.utc) - started).total_seconds() * 1000))
        except (KeyError, TypeError, ValueError):
            duration_ms = 0
        resources = sorted(({'ref': row['kind'] + ':' + row['id'], 'contentManifestSha256': row['sha256']} for row in lock.get('resources') or []), key=lambda row: row['ref'])
        return {'platform': self.platform, 'runId': state['runId'], 'parentRunId': lock.get('parentRunId'), 'outcome': outcome, 'acceptance': acceptance, 'evidence': evidence, 'finalOutput': {'path': final['path'], 'sha256': final['sha256'], 'size': final['size']} if isinstance(final, dict) else None, 'resources': resources, 'lockSha': state['lockSha256'], 'stateDelta': {'from': base_rev, 'to': base_rev, 'proposal': True, 'x-basis': 'environmentSnapshot' if isinstance(snapshot, dict) else 'none'}, 'durationMs': duration_ms, 'humanSummary': human}

    def _acquire_project_locks(self, input_sources):
        """C5 / ADR-4: declared project write targets (config['projectWriteRoots']) are
        serialized with the platform writeback helper through the same normalized
        project mutex. The runner holds each touched project's lock for the exact
        window it reads project files into a run; a held target rejects with
        RESOURCE_BUSY before any business side effect. Different projects never
        contend. Without the declaration the behavior is identical to 0.7.5."""
        roots = self.config.get('projectWriteRoots') or []
        if not roots:
            return []
        from project_lock import ProjectLock, normalize_project_path
        wanted = {}
        for root in roots:
            (canonical, key) = normalize_project_path(root)
            wanted[key] = canonical
        holding = []
        try:
            claimed = set()
            for item in input_sources:
                original = unlinked(item['sourcePath'])
                (ocanon, _) = normalize_project_path(original)
                for (key, canonical) in wanted.items():
                    if key not in claimed and (ocanon == canonical or ocanon.startswith(canonical + '/')):
                        holding.append(ProjectLock(canonical).acquire())
                        claimed.add(key)
        except BaseException:
            for lock in holding:
                lock.release()
            raise
        return holding

    @staticmethod
    def tier_claim(lock):
        """The effective tier, as it must be visible on the claim (D-62)."""
        execution = lock.get('execution') or {}
        rigor = execution.get('rigor', 'balanced')
        source = execution.get('rigorSource', 'default')
        gated = execution.get('gated', rigor != 'fast')
        frozen = execution.get('frozen', False)
        origin = 'declared by the request' if source == 'declared' else 'defaulted, and no tier written means draft'
        notice = 'effective tier=' + rigor + ' (' + origin + '); gates=' + ('on' if gated else 'off') + '; frozen=' + str(bool(frozen))
        if not frozen:
            notice += '; not a submission-grade or frozen result'
        return {'rigor': rigor, 'rigorSource': source, 'gated': bool(gated), 'frozen': bool(frozen), 'tierNotice': notice}

    def plan(self, store, lock):
        recorded = next((r for r in lock['resources'] if r.get('kind') == 'contracts' and r.get('id') == 'runtime-contracts'), None)
        if recorded is not None:
            current = file_hash(self.c.release / 'SHA256SUMS')
            if recorded.get('sha256') != current:
                raise Rejected('VERSION_CONFLICT', 'This run was prepared under runtime-contracts ' + str(recorded.get('sha256'))[:12] + ' but the platform config now resolves ' + str(current)[:12] + '; stop and open a run against the new generation (D-97)')
        (kind, ident) = helpers_plan.selection_ref(lock['selection']['workflow'])
        if kind != 'workflow':
            raise Rejected('VERSION_CONFLICT', 'Locked workflow selection is not a workflow: ' + str(lock['selection']['workflow']))
        expected = helpers_plan.compile_plan(self.c, helpers_plan._lock_resource_root(self, lock, 'workflow', ident, store=store), lock['input']['parameters'], scenario=lock['execution'].get('scenario'))
        pinned = lock['execution'].get('expandedGraphSha256')
        if pinned and pinned != expected['expandedGraphSha256']:
            raise Rejected('VERSION_CONFLICT', 'This run is pinned to expanded graph ' + str(pinned)[:16] + ' but the workflow release now resolves ' + str(expected['expandedGraphSha256'])[:16] + ' for scenario ' + str(expected['scenario']) + '; stop and open a run against the new bytes')
        if store.read('plan.json') != expected:
            raise Rejected('HASH_MISMATCH', 'Derived plan differs from locked source')
        return expected

    def history(self, path):
        value = self.c.lint.read_json(unlinked(path))
        return {'classification': self.c.reference.history_classification(value), 'sourceSha256': file_hash(path), 'businessStatus': 'information-insufficient', 'changed': False}
