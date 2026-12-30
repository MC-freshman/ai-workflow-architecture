# -*- coding: utf-8 -*-

import copy
from pathlib import Path
import hashlib
import json
from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import ValidationError
import gate_exec
from permissions import PermissionDenied, effective as effective_permissions
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

from . import helpers_context
from . import helpers_plan

class _EngineDispatchMixin:

    @staticmethod
    def _project_role_tools(task, lock, stage_id, request):
        lock_stage = next((ls for ls in lock['execution']['stages'] if ls.get('id') == stage_id), None)
        if lock_stage is None:
            return
        acl_obj = lock_stage.get('acl') if 'acl' in lock_stage else lock_stage.get('x-acl')
        if acl_obj is None:
            return
        import acl_guard
        try:
            acl_guard.validate_lock_acl_record(acl_obj)
        except acl_guard.AclDenyError as exc:
            raise Rejected('UNAUTHORIZED', str(exc), retryable=False) from exc
        if request.get('schemaVersion') in ('ai-run-protocol/v1.4', 'ai-run-protocol/v1.5'):
            task['roleTools'] = list(acl_obj.get('roleTools') or [])
        else:
            task['x-roleTools'] = list(acl_obj.get('roleTools') or [])

    @staticmethod
    def _project_skill_delivery(task, lock):
        trace = (lock.get('execution') or {}).get('x-skillDeliveryTrace')
        if not isinstance(trace, dict) or trace.get('mode') != 'strict':
            return
        projected = {
            'mode': 'strict',
            'nodeId': trace['nodeId'],
            'contextSkills': list((lock.get('execution') or {}).get('contextSkills') or []),
            'appliedPlan': trace['appliedPlan'],
            'demotedOptionalSkills': list(trace.get('demotedOptionalSkills') or []),
        }
        if 'optOut' in trace:
            projected['optOut'] = trace['optOut']
        task['x-skillDelivery'] = projected

    def _safe_error_envelope(self, request, error):
        if isinstance(request, dict) and all(k in request for k in ('schemaVersion', 'requestId', 'operation', 'runId')):
            try:
                return self.response(request, error=error)
            except Exception:
                pass
        retry_val = bool(getattr(error, 'retryable', None)) if getattr(error, 'retryable', None) is not None else False
        return {
            'schemaVersion': request.get('schemaVersion', 'ai-run-protocol/v1.1') if isinstance(request, dict) else 'ai-run-protocol/v1.1',
            'kind': 'response',
            'requestId': request.get('requestId', 'unknown') if isinstance(request, dict) else 'unknown',
            'operation': request.get('operation', 'unknown') if isinstance(request, dict) else 'unknown',
            'runId': request.get('runId', 'unknown') if isinstance(request, dict) else 'unknown',
            'ok': False,
            'error': {'code': error.code, 'message': str(error), 'retryable': retry_val},
        }

    def dispatch(self, request, host_claim_auth=None, memory_recall_text=None):
        entry = None
        try:
            if isinstance(request, dict) and request.get('operation') == 'prepare':
                (request, entry) = self._entry_resolution(request)
            self.c.validate('protocol', request)
        except Rejected as error:
            return self._safe_error_envelope(request, error)
        if request['operation'] == 'prepare':
            try:
                return self.prepare(request, entry)
            except Rejected as error:
                self.discard_uncommitted_run_dir(request)
                return self._safe_error_envelope(request, error)
            except BaseException:
                self.discard_uncommitted_run_dir(request)
                raise
        try:
            store = self.store(request['runId'])
        except Rejected as error:
            return self._safe_error_envelope(request, error)
        if request['operation'] == 'status':
            try:
                state = store.observe()
                self.verify(store, state, store.read('run-lock.json'))
            except Rejected as error:
                return self._safe_error_envelope(request, error)
            if state['status'] not in helpers_plan.TERMINAL and self.unobserved_processes(store):
                if not store.has_live_executor_lease():
                    return self.response(request, error=Rejected('UNKNOWN_OUTCOME', 'Interrupted dispatch requires diagnosis by next or stop; status performed no recovery writes'))
            return self.response(request, state)
        if request['operation'] == 'delegate':
            if not self.config.get('peerDispatcherModule'):
                return self.response(request, error=Rejected('CAPABILITY_UNAVAILABLE', 'Peer dispatch is not declared/verified on this platform; no child task created'))
        with store.lease():
            try:
                replay = self.replay(store, request, host_claim_auth=host_claim_auth)
            except Rejected as error:
                return self._safe_error_envelope(request, error)
            if replay:
                return replay
            self.reconcile_processes(store)
            before = store.read('state.json')
            state = copy.deepcopy(before)
            lock = store.read('run-lock.json')
            events = []
            extra = {}
            extra_writes_fn = None
            pending_rigor_counters = None

            def change(kind, evidence=None):
                prior = copy.deepcopy(before if not events else last[0])
                events.append(event_for(self.c, lock, state, prior, request['requestId'], kind, evidence))
                last[:] = [copy.deepcopy(state)]
            last = []
            try:
                self.verify(store, state, lock)
                is_resume = (request['operation'] == 'resume')
                if request['expectedStateRevision'] != state['stateRevision']:
                    raise Rejected('REVISION_CONFLICT', 'Expected state revision is stale', retryable=True)
                if state['status'] in helpers_plan.TERMINAL:
                    raise Rejected('TERMINAL_RUN', 'Run is terminal', retryable=False)
                if request['operation'] != 'stop' and state['stopRequested']:
                    raise Rejected('STOP_REQUESTED', 'Stop was requested', retryable=False)
                if is_resume:
                    # #146 §四 step 5: blocked特判在通用 blocked->TERMINAL_RUN 之前
                    if state['status'] != 'interrupted':
                        raise Rejected('REVISION_CONFLICT', 'resume requires status=interrupted, got ' + str(state['status']), retryable=False)
                    payload = request['payload']
                    int_id = payload['interruptId']
                    raised = store.get_raised_interrupt() if hasattr(store, 'get_raised_interrupt') else None
                    if raised is None or raised.get('interrupt_id') != int_id:
                        all_ints = store.list_interrupts() if hasattr(store, 'list_interrupts') else []
                        found = next((r for r in all_ints if r.get('interrupt_id') == int_id), None)
                        if found is None:
                            raise Rejected('INVALID_REQUEST', 'interruptId not found for this run: ' + int_id, retryable=False)
                        raise Rejected('REVISION_CONFLICT', 'interruptId is no longer raised: ' + int_id, retryable=False)
                    import envelope_checks
                    dec_env = {
                        'schema': 'ai-run-interrupt-decision/v1',
                        'runId': lock['runId'],
                        'interruptId': int_id,
                        'actor': payload['actor'],
                        'decision': payload['decision'],
                    }
                    dec_err = envelope_checks.validate_interrupt_decision(dec_env)
                    if dec_err:
                        raise Rejected('INVALID_REQUEST', 'invalid interrupt decision envelope: ' + dec_err, retryable=False)
                    dec_ref = envelope_checks.write_cas_json(store.root, 'interrupts', self.c.canonical(dec_env))
                    state.update(status='running', activeAttempt=None, stopRequested=False, error=None, outcome='known')
                    change('interrupt-resumed', [dec_ref])
                    res_seq = events[-1]['sequence']
                    res_at = events[-1]['at']

                    def _apply_resume_writes(conn, _st, _evs):
                        cur = conn.execute(
                            "UPDATE interrupts SET status='resumed', decision_path=?, decision_sha256=?, decision_size=?, "
                            "actor=?, resumed_event_seq=?, resumed_at=? "
                            "WHERE run_id=? AND interrupt_id=? AND status='raised'",
                            (dec_ref['path'], dec_ref['sha256'], dec_ref['size'], payload['actor'], res_seq, res_at, lock['runId'], int_id),
                        )
                        if cur.rowcount != 1:
                            raise Rejected('REVISION_CONFLICT', 'interrupt row state changed concurrently', retryable=False)
                        # D3 (#149/#155): apply decision.channelWrites via Channel Reducer inside same tx
                        ch_writes = (payload.get('decision') or {}).get('channelWrites')
                        if isinstance(ch_writes, dict) and ch_writes:
                            import v2_runtime
                            ch_defs = (lock.get('execution') or {}).get('channels') or {}
                            for ch_name, incoming in sorted(ch_writes.items()):
                                reducer = (ch_defs.get(ch_name) or {}).get('reducer', 'last_value')
                                row_c = conn.execute(
                                    'SELECT superstep, value_json FROM channel_values WHERE run_id=? AND channel=?',
                                    (lock['runId'], ch_name),
                                ).fetchone()
                                cur_val = None
                                step_n = 1
                                if row_c is not None:
                                    step_n = int(row_c[0]) + 1
                                    if row_c[1] is not None:
                                        cur_val = json.loads(row_c[1])
                                try:
                                    merged = v2_runtime.apply_reducer(reducer, cur_val, incoming)
                                except ValueError as exc:
                                    raise Rejected('INVALID_REQUEST', 'resume channelWrite reducer failed: ' + str(exc), retryable=False) from exc
                                raw_b = v2_runtime.canonical_bytes(merged)
                                val_sha = hashlib.sha256(raw_b).hexdigest()
                                conn.execute(
                                    'INSERT INTO channel_values(run_id, channel, superstep, value_json, value_path, value_sha256, value_size, updated_at) '
                                    'VALUES (?, ?, ?, ?, NULL, ?, ?, ?) '
                                    'ON CONFLICT(run_id, channel) DO UPDATE SET superstep=excluded.superstep, value_json=excluded.value_json, '
                                    'value_path=NULL, value_sha256=excluded.value_sha256, value_size=excluded.value_size, updated_at=excluded.updated_at',
                                    (lock['runId'], ch_name, step_n, raw_b.decode('utf-8'), val_sha, len(raw_b), res_at),
                                )
                    extra_writes_fn = _apply_resume_writes
                    plan = None
                else:
                    plan = self.plan(store, lock)
                if is_resume:
                    pass
                elif request['operation'] == 'stop':
                    state['stopRequested'] = True
                    change('stop-requested')
                    if state['managedProcesses'] or self.unobserved_processes(store):
                        active = state['activeAttempt']
                        for intent in self.unobserved_processes(store):
                            cancel = relative_path(store.root, intent['controlRoot'] + '/cancel.flag')
                            write_bytes(cancel, b'stop\n', exclusive=not cancel.exists())
                    else:
                        (state['status'], state['activeAttempt']) = ('stopped', None)
                        change('stopped')
                        if before['status'] in ('interrupted', 'waiting-children'):
                            cancel_seq = events[-1]['sequence']
                            cancel_at = events[-1]['at']

                            def _apply_stop_suspended(conn, _st, _evs):
                                import uuid as _uuid
                                from datetime import datetime as _dt, timedelta as _td, timezone as _tz
                                if before['status'] == 'interrupted':
                                    conn.execute(
                                        "UPDATE interrupts SET status='cancelled', cancelled_event_seq=?, cancelled_at=? "
                                        "WHERE run_id=? AND status='raised'",
                                        (cancel_seq, cancel_at, lock['runId']),
                                    )
                                tomb_exp = (_dt.now(_tz.utc) - _td(seconds=1)).isoformat()
                                conn.execute(
                                    "UPDATE leases SET holder_token=?, heartbeat_at=?, expires_at=?, epoch=epoch+1 "
                                    "WHERE run_id=? AND kind='host-claim'",
                                    ('tombstone-' + _uuid.uuid4().hex, cancel_at, tomb_exp, lock['runId']),
                                )
                            extra_writes_fn = _apply_stop_suspended
                elif state['status'] == 'blocked':
                    raise Rejected('TERMINAL_RUN', 'Blocked run requires explicit stop and a new run', retryable=False)
                elif state['status'] in ('interrupted', 'waiting-children') and request['operation'] == 'next':
                    extra = {'task': None, 'reason': 'waiting'}
                elif state['status'] in ('interrupted', 'waiting-children') and request['operation'] in ('submit', 'delegate'):
                    raise Rejected('STALE_ATTEMPT', 'Run is suspended in ' + str(state['status']), retryable=False)
                elif request['operation'] == 'next':
                    if state['activeAttempt']:
                        if state['status'] == 'waiting-for-input':
                            extra = {'task': None, 'reason': 'waiting'}
                        elif state['status'] == 'running' and state['activeAttempt']['attempt'] > 1:
                            stage = next((s for s in plan['stages'] if s['id'] == state['activeAttempt']['stageId']))
                            if stage['action'] != 'prompt':
                                if self.dispatch_alive(store, state) is False:
                                    raise Rejected('UNKNOWN_OUTCOME', 'The managed dispatch for stage ' + str(state['activeAttempt']['stageId']) + ' is no longer alive, so its outcome is unknown. The engine does not reclaim or replay it: stop this run explicitly and open ' + 'a new one.')
                                raise Rejected('REVISION_CONFLICT', 'A managed attempt is already running')
                            attempt = state['activeAttempt']
                            task = dict(attempt, initialInputSha256=lock['input']['snapshotSha256'], allowedTools=['submit-evidence'], prompt=stage['prompt'] if attempt['attempt'] == 1 else stage['repairPrompt'])
                            if lock['selection']['agent']:
                                (agent_kind, agent_ident) = helpers_plan.selection_ref(lock['selection']['agent'])
                                agent_root = helpers_plan._agent_root_for_lock(self, lock, agent_ident, store=store) if agent_kind == 'agent' else helpers_plan._lock_resource_root(self, lock, agent_kind, agent_ident, store=store)
                                manifest = self.c.read(agent_root / 'manifest.json')
                                context = [relative_path(agent_root, manifest['prompt']).read_text(encoding='utf-8-sig')]
                                context += helpers_context.policy_documents(agent_root, manifest)
                                task['prompt'] = '\n\n'.join(context + [task['prompt']])
                            documents = helpers_context.context_documents(lock, self, store=store)
                            menu_xml = helpers_context.menu_document_for_lock(store, lock, self)
                            prefix = ([menu_xml] if menu_xml else []) + documents
                            if prefix:
                                task['prompt'] = '\n\n'.join(prefix + [task['prompt']])
                            helpers_context.guard_delivery(store, lock, task)
                            task.update(self.tier_claim(lock))
                            self._project_role_tools(task, lock, attempt['stageId'], request)
                            self._project_skill_delivery(task, lock)
                            state['status'] = 'waiting-for-input'
                            change('prompt-delivered')
                            extra = {'task': task, 'reason': 'claimed'}
                        else:
                            if self.dispatch_alive(store, state) is False:
                                raise Rejected('UNKNOWN_OUTCOME', 'The managed dispatch for stage ' + str(state['activeAttempt']['stageId']) + ' is no longer alive, so its outcome is unknown. The engine does not reclaim or replay it: stop this run explicitly and open a new one.')
                            raise Rejected('REVISION_CONFLICT', 'A managed attempt is already running')
                    else:
                        done = {s['stageId'] for s in state['completed']}
                        stage = next((s for s in plan['stages'] if s['id'] not in done and set(s.get('dependsOn', [])).issubset(done)), None)
                        if stage is None:
                            raise Rejected('INVALID_REQUEST', 'No ready stage')
                        artifacts = sorted([o for s in state['completed'] for o in s['outputs']], key=lambda x: x['path'])
                        attempt = {'stageId': stage['id'], 'attempt': 1, 'action': stage['action'], 'inputSha256': self.c.hash({'initialInputSha256': lock['input']['snapshotSha256'], 'artifacts': artifacts}), 'artifacts': artifacts}
                        state.update(status='running', activeAttempt=attempt)
                        change('stage-claimed')
                        allowed = ['submit-evidence']
                        if stage.get('script'):
                            allowed.append('isolated-stage-tool')
                        task = dict(attempt, initialInputSha256=lock['input']['snapshotSha256'], allowedTools=allowed if stage['action'] == 'prompt' else ['isolated-software-call'] if stage['action'] == 'software-call' else ['isolated-python'])
                        if stage['action'] == 'prompt':
                            task['prompt'] = stage['prompt']
                            if lock['selection']['agent']:
                                (agent_kind, agent_ident) = helpers_plan.selection_ref(lock['selection']['agent'])
                                agent_root = helpers_plan._agent_root_for_lock(self, lock, agent_ident, store=store) if agent_kind == 'agent' else helpers_plan._lock_resource_root(self, lock, agent_kind, agent_ident, store=store)
                                manifest = self.c.read(agent_root / 'manifest.json')
                                context = [relative_path(agent_root, manifest['prompt']).read_text(encoding='utf-8-sig')]
                                context += helpers_context.policy_documents(agent_root, manifest)
                                task['prompt'] = '\n\n'.join(context + [stage['prompt']])
                            documents = helpers_context.context_documents(lock, self, store=store)
                            menu_xml = helpers_context.menu_document_for_lock(store, lock, self)
                            prefix = ([menu_xml] if menu_xml else []) + documents
                            if prefix:
                                task['prompt'] = '\n\n'.join(prefix + [task['prompt']])
                            # #151 delta (ii): inject transient memoryRecall ONLY when v2 prompt node declares reads:['memoryRecall']
                            if memory_recall_text and 'memoryRecall' in (stage.get('reads') or []):
                                import v2_runtime
                                mr_blk, _ = v2_runtime.format_memory_recall_block(memory_recall_text)
                                if mr_blk:
                                    task['prompt'] = mr_blk + '\n\n' + task['prompt']
                            helpers_context.guard_delivery(store, lock, task)
                            task.update(self.tier_claim(lock))
                            state['status'] = 'waiting-for-input'
                            change('prompt-delivered')
                        elif stage['action'] == 'script':
                            arguments = stage.get('arguments', {})
                            task['script'] = {'resourceKey': lock['selection']['workflow'], 'entry': stage['script'], 'argv': arguments.get('argv', []), 'timeoutSeconds': arguments.get('timeoutSeconds', 30)}
                        else:
                            task['software'] = self._software_task(store, stage, lock, attempt)
                        # #148 Q9/Q10: project roleTools separately from protocol allowedTools (shared helper)
                        self._project_role_tools(task, lock, stage['id'], request)
                        self._project_skill_delivery(task, lock)
                        extra = {'task': task, 'reason': 'claimed'}
                elif request['operation'] == 'submit':
                    active = state['activeAttempt']
                    payload = request['payload']
                    if not active or payload['stageId'] != active['stageId'] or payload['attempt'] != active['attempt']:
                        raise Rejected('STALE_ATTEMPT', 'Submission is for another attempt')
                    if payload['inputSha256'] != active['inputSha256'] or payload['artifacts'] != active['artifacts']:
                        raise Rejected('INPUT_MISMATCH', 'Attempt inputs do not match')
                    if state['managedProcesses']:
                        raise Rejected('UNAUTHORIZED', 'Managed script has not ended')
                    stage = next((s for s in plan['stages'] if s['id'] == active['stageId']))
                    (failures, tierReport) = self.check_submission(store, plan, stage, payload, lock['execution'].get('rigor', 'balanced'))
                    prior = {}
                    if (store.root / 'reports/rigor-counters.json').is_file():
                        prior = self.c.read(store.root / 'reports/rigor-counters.json')
                    import v2_runtime
                    is_v2_g = v2_runtime.is_v2_graph(lock)
                    is_v15_proto = (request.get('schemaVersion') == 'ai-run-protocol/v1.5')
                    tierReport = {'schema': 'ai-rigor-counters/v1', 'tier': lock['execution'].get('rigor', 'balanced'), 'stagesSubmitted': prior.get('stagesSubmitted', 0) + 1, 'gatesRequired': prior.get('gatesRequired', 0) + len(stage.get('gates', [])), 'gatesExecuted': prior.get('gatesExecuted', 0) + tierReport['gatesExecuted'], 'processGatesSkipped': prior.get('processGatesSkipped', 0) + tierReport['processGatesSkipped'], 'skippedGateIds': list(prior.get('skippedGateIds', [])) + tierReport['skippedGateIds'], 'evidenceItems': prior.get('evidenceItems', 0) + len(payload['outputs']), 'sealDocuments': len(list((store.root / 'reports').glob('stage-seal-*.json'))) + (1 if lock['execution'].get('rigor') == 'full' and (not failures) else 0)}
                    pending_rigor_counters = tierReport
                    if failures and stage.get('onFail') != 'repair':
                        raise Rejected('GATE_FAILED', 'Required gate failed: ' + failures[0]['gateId'])
                    # #145 (non-v2) vs #147 (v2): write immutable executor-receipt.json AFTER check_submission passes;
                    # non-v2 writes on repair failure too, v2 writes ONLY when accepted:true; Rejected writes ZERO receipt.
                    exec_receipt_ref = None
                    raw_exec_receipt = payload.get('x-executorReceipt')
                    if isinstance(raw_exec_receipt, dict) and (not is_v2_g or not failures):
                        rec_stage_id = payload['stageId']
                        rec_attempt = payload['attempt']
                        rec_rel = f'evidence/{rec_stage_id}/{rec_attempt}/executor-receipt.json'
                        rec_doc = dict(raw_exec_receipt, stageId=rec_stage_id, attempt=rec_attempt, inputSha256=payload['inputSha256'])
                        rec_bytes = self.c.canonical(rec_doc)
                        rec_dest = relative_path(store.root, rec_rel)
                        if rec_dest.exists():
                            if rec_dest.read_bytes() != rec_bytes:
                                raise Rejected('HASH_MISMATCH', 'Immutable executor-receipt.json already exists with different bytes', retryable=False)
                        else:
                            write_bytes(rec_dest, rec_bytes, exclusive=True)
                        exec_receipt_ref = record(store.root, rec_dest)
                    if failures:
                        failed_records = [g['evidence'] for g in payload['gates'] if g['gateId'] in {f['gateId'] for f in failures}]
                        if exec_receipt_ref is not None:
                            failed_records = list(failed_records) + [exec_receipt_ref]
                        detail = '; '.join((f['gateId'] + ': ' + f['reason'] for f in failures))
                        if active['attempt'] >= 1 + stage['maxIterations']:
                            state.update(activeAttempt=None, status='failed', error={'code': 'GATE_FAILED', 'message': 'Repair exhausted after ' + str(active['attempt']) + ' attempt(s): ' + detail, 'retryable': False})
                            change('failed', failed_records)
                            if is_v15_proto and not is_v2_g:
                                extra = {'accepted': False, 'reason': 'repair', 'task': None}
                            elif is_v15_proto and is_v2_g:
                                extra = {'accepted': False}
                            else:
                                extra = {'accepted': True}
                        else:
                            next_attempt_num = active['attempt'] + 1
                            if is_v2_g:
                                new_in_sha = v2_runtime.attempt_input_v2(
                                    lock['input']['snapshotSha256'], active['stageId'], next_attempt_num,
                                    active['artifacts'], active.get('inputChannels') or [], active.get('inputMemoryRecall'),
                                )
                            elif is_v15_proto:
                                new_in_sha = self.c.hash({'initialInputSha256': lock['input']['snapshotSha256'], 'artifacts': active['artifacts']})
                            else:
                                new_in_sha = self.c.hash({'initialInputSha256': lock['input']['snapshotSha256'], 'artifacts': active['artifacts'], 'previousAttempt': active['attempt'], 'failures': failures})
                            new_active = {'stageId': active['stageId'], 'attempt': next_attempt_num, 'action': active['action'], 'inputSha256': new_in_sha, 'artifacts': active['artifacts']}
                            if is_v2_g and 'inputChannels' in active:
                                new_active['inputChannels'] = active['inputChannels']
                            if is_v2_g and 'inputMemoryRecall' in active:
                                new_active['inputMemoryRecall'] = active['inputMemoryRecall']
                            state['activeAttempt'] = new_active
                            state['status'] = 'running'
                            if is_v15_proto:
                                change('attempt-failed', failed_records)
                                if is_v2_g:
                                    extra = {'accepted': False, 'reason': 'repair'}
                                else:
                                    rep_task = dict(new_active, initialInputSha256=lock['input']['snapshotSha256'], allowedTools=['submit-evidence'], prompt=stage.get('repairPrompt') or stage.get('prompt') or 'Repair the failed stage.')
                                    self._project_role_tools(rep_task, lock, active['stageId'], request)
                                    extra = {'accepted': False, 'reason': 'repair', 'task': rep_task}
                            else:
                                change('failed', failed_records)
                                extra = {'accepted': True}
                    else:
                        if lock['execution'].get('rigor') == 'full':
                            store.write('reports/stage-seal-' + active['stageId'] + '.json', {'schema': 'ai-stage-seal/v1', 'stageId': active['stageId'], 'attempt': payload['attempt'], 'tier': 'full', 'outputs': [o['path'] for o in payload['outputs']], 'gates': [g['gateId'] for g in payload['gates']], 'inputSha256': payload['inputSha256']}, exclusive=False)
                        state['completed'].append(copy.deepcopy(payload))
                        state.update(activeAttempt=None, status='running')
                        # Compute is_final BEFORE change('result-accepted') so receipt attaches ONCE to succeeded > result-accepted
                        if is_v2_g:
                            is_final = (len({c['stageId'] for c in state['completed']}) >= len(plan['stages']))
                        else:
                            is_final = (len(state['completed']) == len(plan['stages']))
                        if is_final:
                            if not payload['outputs']:
                                raise Rejected('REQUIRED_GATE_MISSING', 'Final output is empty')
                            change('result-accepted')
                            state.update(status='succeeded', finalOutput=payload['outputs'])
                            change('succeeded', [exec_receipt_ref] if exec_receipt_ref is not None else None)
                        else:
                            change('result-accepted', [exec_receipt_ref] if exec_receipt_ref is not None else None)
                        extra = {'accepted': True}
                elif request['operation'] == 'delegate':
                    payload = request['payload']
                    active = state['activeAttempt']
                    if not active or payload['stageId'] != active['stageId']:
                        raise Rejected('STALE_ATTEMPT', 'Delegation does not target the active stage of this run')
                    inner = payload.get('request')
                    if not isinstance(inner, dict):
                        raise Rejected('INVALID_REQUEST', 'delegate payload.request must be an object')
                    brief = inner.get('brief')
                    if not isinstance(brief, str) or not brief:
                        raise Rejected('INVALID_REQUEST', 'delegate payload.request must carry a non-empty brief')
                    delegation = {'peers': [{'id': payload['peer']}], 'brief': brief, 'idempotencyKey': request['idempotencyKey'], 'timeoutSeconds': inner.get('timeoutSeconds', 120)}
                    if inner.get('requiredPermissions') is not None:
                        delegation['requiredPermissions'] = inner['requiredPermissions']
                    outcome = self.dispatch_delegation(request['runId'], delegation)
                    children = (outcome.get('results') or {}).get('children') or []
                    child_ids = [row.get('childRunId') for row in children if row.get('childRunId')]
                    response_path = relative_path(store.root, 'peer-dispatch/' + str(outcome.get('sequence')) + '/response.json')
                    delegated = {'peer': payload['peer'], 'stageId': payload['stageId'], 'sequence': outcome.get('ordinal'), 'requestSha256': (outcome.get('results') or {}).get('requestSha256'), 'verdict': 'accepted' if outcome.get('ok') else 'rejected', 'peerRunId': child_ids[0] if len(child_ids) == 1 else None}
                    if response_path.is_file():
                        delegated['response'] = {'path': 'peer-dispatch/' + str(outcome.get('sequence')) + '/response.json', 'sha256': file_hash(response_path), 'size': response_path.stat().st_size}
                    delegated['x-dispatchReport'] = outcome
                    extra = {'delegation': delegated}
                response = self.response(request, state, **extra)
            except Rejected as error:
                (state, events) = (copy.deepcopy(before), [])
                extra_writes_fn = None
                pending_rigor_counters = None
                response = self.response(request, error=error)
            hc_fence = host_claim_auth if (events and request['operation'] in ('submit',)) else None
            try:
                store.commit(before, state, events, self.receipt(request, response, events), self.receipt_path(request), host_claim_fence=hc_fence, extra_writes=extra_writes_fn)
            except Rejected as error:
                return self._safe_error_envelope(request, error)
            if pending_rigor_counters is not None and events:
                store.write('reports/rigor-counters.json', pending_rigor_counters, exclusive=False)
            self._after_commit(request, store, lock, state)
            return response

    def check_submission(self, store, plan, stage, payload, rigor='balanced'):
        prefix = f"evidence/{stage['id']}/{payload['attempt']}/"
        outputs = payload['outputs']
        if not outputs or outputs != sorted(outputs, key=lambda row: row['path']) or any((not o['path'].startswith(prefix) for o in outputs)):
            raise Rejected('UNAUTHORIZED', 'Output must be ordered immutable attempt evidence')
        verify_files(store.root, outputs)
        document = next((o for o in outputs if o['path'] == prefix + 'output.json'), None)
        if document is None:
            raise Rejected('REQUIRED_GATE_MISSING', 'Missing output.json evidence')
        try:
            value = self.c.lint.read_json(store.root / document['path'])
            if 'legacyOutputSchema' in plan:
                Draft202012Validator(plan['legacyOutputSchema']).validate(value)
            else:
                helpers_plan.local_schema(self.c, Path(plan['workflowRoot']), stage['outputs'], value)
        except Exception as exc:
            raise Rejected('GATE_FAILED', 'Stage output does not satisfy its schema') from exc
        gates = {g['gateId']: g for g in payload['gates']}
        if len(gates) != len(payload['gates']) or not set(stage.get('gates', [])).issubset(gates):
            raise Rejected('REQUIRED_GATE_MISSING', 'Required gate is absent or duplicated')
        failures = []
        skipped = []
        evidence_contract = gate_exec.evidence_validator()
        for gate in gates.values():
            if gate['inputSha256'] != payload['inputSha256'] or gate['outputManifestSha256'] != self.c.hash(outputs):
                raise Rejected('GATE_FAILED', 'Gate evidence binding is stale')
            if not gate['evidence']['path'].startswith(prefix):
                raise Rejected('UNAUTHORIZED', 'Gate evidence is outside this attempt')
            verify_files(store.root, [gate['evidence']])
            declaration = plan['gateDefinitions'].get(gate['gateId'])
            if declaration is None:
                raise Rejected('REQUIRED_GATE_MISSING', 'Undeclared gate')
            if declaration['type'] == 'output-schema':
                if gate['status'] != 'pass':
                    raise Rejected('GATE_FAILED', 'Required gate failed: ' + gate['gateId'])
            elif declaration['type'] in gate_exec.GENERIC_TYPES:
                if declaration['type'] == 'process' and rigor == 'fast':
                    skipped.append(gate['gateId'])
                    continue
                submitted = self.c.read(store.root / gate['evidence']['path'])
                try:
                    evidence_contract.validate(submitted)
                except ValidationError as exc:
                    raise Rejected('INVALID_REQUEST', 'Gate evidence violates the gate contract: ' + str(exc.message)) from exc
                execution_identity = None
                if declaration['type'] == 'process':
                    execution_identity = {'runId': store.root.name, 'stageId': payload['stageId'], 'attempt': payload['attempt'], 'gateId': gate['gateId'], 'inputSha256': payload['inputSha256'], 'outputManifestSha256': self.c.hash(outputs)}
                derived = gate_exec.evaluate(self.c, store.root, Path(plan['workflowRoot']), declaration, prefix, gate['gateId'], helpers_plan.local_schema, execution_identity=execution_identity)
                if declaration['type'] == 'process':
                    if submitted.get('targets'):
                        raise Rejected('INVALID_REQUEST', 'Process gate evidence must not declare targets')
                elif submitted.get('targets', []) != derived['targets'] or submitted.get('hits', []) != derived['hits']:
                    raise Rejected('HASH_MISMATCH', 'Stale gate evidence binding')
                if gate['status'] != 'pass' or derived['status'] != 'pass':
                    failures.append({'gateId': gate['gateId'], 'reason': derived.get('reason') or 'session-reported failure'})
            else:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'Unknown gate executor')
        return (failures, {'gatesExecuted': len(gates) - len(skipped), 'processGatesSkipped': len(skipped), 'skippedGateIds': skipped})

    def dispatch_delegation(self, parent_run_id, delegation):
        """M5-04..06: peer delegation mechanism (internal capability; workflow syntax stays rejected).

        Every rejection happens before the dispatcher is invoked: zero dispatch
        records and zero business side effects. The dispatcher is platform
        supplied (config['peerDispatcherModule']); without a verified platform
        capability the delegation is refused.
        """
        capabilities = self.c.read(self.config['capabilities'])
        checks = capabilities.get('checks', {})
        if not checks.get('peerDispatch'):
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Platform peer dispatch capability is not verified')
        if not isinstance(delegation, dict) or not isinstance(delegation.get('peers'), list) or (not delegation['peers']):
            raise Rejected('INVALID_REQUEST', 'Delegation requires a nonempty peers list')
        if set(delegation) - {'peers', 'brief', 'requiredPermissions', 'timeoutSeconds', 'idempotencyKey'}:
            raise Rejected('INVALID_REQUEST', 'Unknown delegation fields')
        idempotency = delegation.get('idempotencyKey')
        if not isinstance(idempotency, str) or not idempotency:
            raise Rejected('INVALID_REQUEST', 'Delegation idempotencyKey required')
        brief = delegation.get('brief')
        if not isinstance(brief, str) or not brief:
            raise Rejected('INVALID_REQUEST', 'Delegation brief required')
        store = self.store(parent_run_id)
        sequence_id = 'd' + self.c.hash({'key': idempotency})[:12]
        dispatch_dir = relative_path(store.root, 'peer-dispatch/' + sequence_id)
        if (dispatch_dir / 'response.json').exists():
            return self.c.read(dispatch_dir / 'response.json')
        peers_root = dispatch_dir.parent
        ordinal = 1 + sum((1 for prior in peers_root.iterdir() if prior.is_dir() and prior.name != sequence_id)) if peers_root.is_dir() else 1
        lock = store.read('run-lock.json')
        parent = lock['selection'].get('agent')
        embedded_scope = False
        if parent:
            (parent_kind, parent_ident) = helpers_plan.selection_ref(parent)
            agent_resource = next((r for r in lock['resources'] if r.get('kind') == parent_kind and r.get('id') == parent_ident), None)
            if agent_resource is None or parent_kind != 'agent':
                raise Rejected('UNAUTHORIZED', 'Delegation requires a locked parent resource')
            parent_root = helpers_plan._lock_resource_root(self, lock, 'agent', parent_ident, store=store)
        else:
            selected_wf = lock['selection'].get('workflow') or ''
            (parent_kind, parent_ident) = helpers_plan.selection_ref(selected_wf)
            agent_resource = next((r for r in lock['resources'] if r.get('kind') == parent_kind and r.get('id') == parent_ident), None)
            if agent_resource is None or parent_kind != 'workflow':
                raise Rejected('UNAUTHORIZED', 'Delegation requires a locked parent resource')
            parent_root = helpers_plan._lock_resource_root(self, lock, 'workflow', parent_ident, store=store)
            embedded_scope = True
        parent_manifest = self.c.read(parent_root / 'manifest.json')
        if parent_manifest.get('id') != parent_ident:
            raise Rejected('UNAUTHORIZED', 'Parent manifest does not identify ' + parent_ident)
        peer_lock_rel = parent_manifest.get('peerLock')
        if not peer_lock_rel:
            raise Rejected('UNAUTHORIZED', 'Parent resource declares no peerLock')
        peer_lock_path = relative_path(parent_root, peer_lock_rel)
        if not peer_lock_path.is_file():
            raise Rejected('HASH_MISMATCH', 'Declared peerLock file missing: ' + parent_ident)
        import resource_store
        try:
            resource_store.verify_tree_strict(parent_root, expected_sums_sha256=agent_resource.get('sha256'), verify_subroots=True)
        except (OSError, ValueError) as exc:
            raise Rejected('HASH_MISMATCH', 'Locked parent content changed: ' + parent_ident + ' (' + str(exc) + ')') from exc
        peer_lock = self.c.read(peer_lock_path)
        peers_list = peer_lock.get('peers') if isinstance(peer_lock, dict) else None
        if not isinstance(peer_lock, dict) or peer_lock.get('schema') != 'ai-peer-lock/v2' or (not isinstance(peers_list, list)) or (not all((isinstance(x, str) and x for x in peers_list))):
            raise Rejected('UNAUTHORIZED', 'Parent peer lock must be ai-peer-lock/v2 id array')
        peer_set = set(peers_list)
        requested = []
        peer_sources = []
        for peer in delegation['peers']:
            if not isinstance(peer, dict) or set(peer) - {'id', 'version'} or (not isinstance(peer.get('id'), str)):
                raise Rejected('INVALID_REQUEST', 'Malformed peer entry')
            ident = peer['id']
            if ident not in peer_set:
                raise Rejected('UNAUTHORIZED', 'Peer is not locked by the parent: ' + ident)
            peer_root = parent_root / 'agents' / ident if embedded_scope else self.resource_root('agent', ident)
            if not (peer_root / 'manifest.json').is_file() or not (peer_root / 'SHA256SUMS').is_file():
                raise Rejected('UNAUTHORIZED', 'Locked peer package is missing or incomplete: ' + ident)
            peer_manifest = self.c.read(peer_root / 'manifest.json')
            verifier = self.c.lint.Scanner(self.config['toolRoot'], self.config['agentRoot'])
            verifier.integrity(peer_root, peer_manifest, ('agent', ident, str(peer_manifest.get('version') or '')))
            if verifier.findings:
                raise Rejected('HASH_MISMATCH', 'Locked peer content changed: ' + ident)
            entry = {'id': ident, 'manifestSha256': file_hash(peer_root / 'manifest.json')}
            if peer_manifest.get('version'):
                entry['version'] = str(peer_manifest['version'])
            requested.append(entry)
            peer_sources.append((ident + '@peer-manifest', peer_manifest.get('permissions')))
        try:
            demanded = delegation.get('requiredPermissions')
            if demanded is None:
                demanded = {'network': 'deny', 'process': 'allowlisted-only', 'filesystem': 'project-scoped'}
            permission_report = effective_permissions('delegation', demanded, [('platform', capabilities.get('permissions')), (agent_resource['id'], parent_manifest.get('permissions'))] + peer_sources)
        except PermissionDenied as error:
            raise Rejected('UNAUTHORIZED', 'Delegation permission check failed (' + error.code + '): ' + str(error)) from error
        timeout_seconds = delegation.get('timeoutSeconds', 120)
        if not isinstance(timeout_seconds, int) or not 1 <= timeout_seconds <= 3600:
            raise Rejected('INVALID_REQUEST', 'Delegation timeoutSeconds out of range')
        request_sha = self.c.hash({'peers': requested, 'brief': brief, 'parentRunId': parent_run_id})
        dispatch_dir = relative_path(store.root, 'peer-dispatch/' + sequence_id)
        record = {'parentRunId': parent_run_id, 'sequence': sequence_id, 'ordinal': ordinal, 'agent': agent_resource['id'], 'peers': requested, 'brief': brief, 'requestSha256': request_sha, 'rigor': (lock.get('execution') or {}).get('rigor', 'balanced'), 'permissions': permission_report['effective'], 'permissionsReport': permission_report, 'at': now(), 'timeoutSeconds': timeout_seconds}
        if embedded_scope:
            record['embeddedParent'] = {'kind': parent_kind, 'id': parent_ident}
            try:
                _repo_root = Path(self.config['toolRoot']).resolve().parent
                record['parentAgentsRoot'] = (parent_root / 'agents').resolve().relative_to(_repo_root).as_posix()
            except ValueError:
                pass
        try:
            module = load_module(self.config['peerDispatcherModule'], 'peer_dispatcher')
            options = {'callsLog': str(dispatch_dir / 'calls.log'), 'scenario': self.config.get('peerDispatcherScenario', 'success')}
            if getattr(self.config, '_source_file', None):
                options['configPath'] = self.config._source_file
            dispatcher = module.create(options)
        except Rejected:
            raise
        except Exception as error:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Declared peer dispatcher cannot be loaded: ' + repr(error))
        dispatch_dir.mkdir(parents=True, exist_ok=False)
        write_bytes(dispatch_dir / 'request.json', self.c.canonical(record) + b'\n', exclusive=True)
        outcome = dispatcher.dispatch(record)
        children = outcome.get('children', [])
        (seen_ids, seen_peers) = (set(), set())
        for child in children:
            if child.get('childRunId') in seen_ids:
                raise Rejected('UNAUTHORIZED', 'Dispatcher returned a duplicate child run id: ' + str(child.get('childRunId')))
            seen_ids.add(child.get('childRunId'))
            if (child.get('peerId'), child.get('peerVersion')) not in {(p['id'], p.get('version')) for p in requested}:
                raise Rejected('UNAUTHORIZED', 'Dispatcher returned an unrequested peer: ' + repr(child.get('peerId')))
            if child.get('requestSha256') != request_sha:
                raise Rejected('HASH_MISMATCH', 'Child request hash mismatch for ' + str(child.get('peerId')))
            if child.get('status') not in {'completed', 'failed', 'timeout', 'rejected'}:
                raise Rejected('INVALID_REQUEST', 'Unknown child status: ' + repr(child.get('status')))
            if child['status'] == 'completed' and (not isinstance(child.get('resultSha256'), str)):
                raise Rejected('INVALID_REQUEST', 'Completed child lacks a result hash')
        results = {'children': children, 'status': outcome.get('status', 'completed'), 'dispatcherVersion': outcome.get('dispatcherVersion'), 'requestSha256': request_sha}
        results_sha = self.c.hash(results)
        response = {'schema': 'ai-peer-dispatch/v1', 'sequence': sequence_id, 'ordinal': ordinal, 'peer': [row['id'] for row in requested], 'results': results, 'resultsSha256': results_sha, 'permissions': permission_report, 'ok': True}
        write_bytes(dispatch_dir / 'results.json', self.c.canonical({'results': results, 'resultsSha256': results_sha}) + b'\n', exclusive=True)
        write_bytes(dispatch_dir / 'response.json', self.c.canonical(response) + b'\n', exclusive=True)
        return response
