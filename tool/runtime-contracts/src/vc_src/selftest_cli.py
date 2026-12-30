# -*- coding: utf-8 -*-

from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path, PureWindowsPath

from . import bundle_check
from . import core_io
from . import schema_load

def contract_extension_cases(checks):
    """0.2.0: x- extension slots, state/protocol/event v1.2, unchanged v1.1 strictness.
    1.1.0: entry version resolution cases S28-S33 (prepare target.version optional / `current` alias)."""
    (stamp, lock_hash, other) = ('2026-09-14T00:00:00Z', 'a' * 64, 'b' * 64)

    def state(version):
        return {'schemaVersion': 'ai-run-state/' + version, 'runId': 'run-contract-02', 'lockSha256': lock_hash, 'stateRevision': 0, 'lastEventSequence': 1, 'lastEventSha256': other, 'status': 'prepared', 'outcome': 'known', 'stopRequested': False, 'activeAttempt': None, 'completed': [], 'managedProcesses': [], 'finalOutput': [], 'error': None, 'updatedAt': stamp}

    def event(version, event_type):
        return {'schemaVersion': 'ai-run-event/' + version, 'runId': 'run-contract-02', 'lockSha256': lock_hash, 'sequence': 2, 'transactionId': 'tx-1', 'previousRevision': 0, 'newRevision': 1, 'previousEventSha256': other, 'eventSha256': other, 'type': event_type, 'status': 'running', 'at': stamp, 'evidence': []}

    def envelope(version, kind, operation):
        return {'schemaVersion': 'ai-run-protocol/' + version, 'kind': kind, 'requestId': 'req-contract-02', 'operation': operation, 'runId': 'run-contract-02'}

    def delegate_request(version):
        message = envelope(version, 'request', 'delegate')
        message.update({'idempotencyKey': 'key-contract-02', 'expectedStateRevision': 0, 'payload': {'peer': 'peer-expert', 'stageId': 'delegate', 'request': {'parameters': {}}}})
        return message

    def delegate_response(version, with_delegation=True):
        message = envelope(version, 'response', 'delegate')
        message.update({'ok': True, 'result': {'lockSha256': lock_hash, 'state': state('v1.2')}})
        if with_delegation:
            message['result']['delegation'] = {'peer': 'peer-expert', 'stageId': 'delegate', 'sequence': 1, 'requestSha256': other, 'verdict': 'accepted', 'peerRunId': 'run-contract-02-child', 'response': None}
        return message

    def submit_response(version, accepted, reason=None, with_task=False):
        message = envelope(version, 'response', 'submit')
        message.update({'ok': True, 'result': {'lockSha256': lock_hash, 'state': state(version), 'accepted': accepted}})
        if reason is not None:
            message['result']['reason'] = reason
        if with_task:
            message['result']['task'] = {'stageId': 'draft', 'attempt': 2, 'action': 'prompt', 'initialInputSha256': other, 'inputSha256': other, 'artifacts': [], 'allowedTools': [], 'prompt': 'Repair the failed stage.'}
        return message

    def prepare_entry(omit=False, version=None, extra_target=None):
        message = envelope('v1.1', 'request', 'prepare')
        message.update({'idempotencyKey': 'key-contract-02', 'payload': {'platform': 'codex', 'parentRunId': None, 'target': {'mode': 'workflow', 'id': 'example-workflow'}, 'parameters': {}, 'inputSources': []}})
        if not omit:
            message['payload']['target']['version'] = version
        if extra_target:
            message['payload']['target'].update(extra_target)
        return message
    cases = [('S10', 'state.schema.json', dict(state('v1.2'), repairLedger={'draft': {'attemptsUsed': 1, 'lastFailures': ['output-check'], 'exhausted': False}}), True), ('S11', 'state.schema.json', dict(state('v1.1'), repairLedger={'draft': {'attemptsUsed': 1, 'exhausted': False}}), False), ('S12', 'state.schema.json', dict(state('v1.2'), repairLedger={'draft': {'lastFailures': []}}), False), ('S13', 'state.schema.json', dict(state('v1.2'), **{'x-note': 'extension slot'}), True), ('S14', 'state.schema.json', dict(state('v1.2'), extensionField=1), False), ('S15', 'event.schema.json', event('v1.2', 'attempt-failed'), True), ('S16', 'event.schema.json', event('v1.1', 'attempt-failed'), False), ('S17', 'event.schema.json', dict(event('v1.2', 'stage-claimed'), **{'x-trace': 'synthetic'}), True), ('S18', 'protocol.schema.json', delegate_request('v1.2'), True), ('S19', 'protocol.schema.json', delegate_request('v1.1'), False), ('S20', 'protocol.schema.json', submit_response('v1.2', False, 'repair', with_task=True), True), ('S21', 'protocol.schema.json', submit_response('v1.1', False, 'repair', with_task=True), False), ('S22', 'protocol.schema.json', submit_response('v1.2', True), True), ('S23', 'protocol.schema.json', submit_response('v1.1', True, None, with_task=True), False), ('S24', 'protocol.schema.json', submit_response('v1.2', False, 'repair', with_task=False), False), ('S25', 'protocol.schema.json', delegate_response('v1.2'), True), ('S26', 'protocol.schema.json', delegate_response('v1.2', with_delegation=False), False), ('S27', 'protocol.schema.json', delegate_response('v1.1'), False), ('S28', 'protocol.schema.json', prepare_entry(omit=True), True), ('S29', 'protocol.schema.json', prepare_entry(version='current'), True), ('S30', 'protocol.schema.json', prepare_entry(version='latest'), False), ('S31', 'protocol.schema.json', prepare_entry(version='1.0.0'), True), ('S32', 'protocol.schema.json', prepare_entry(omit=True, extra_target={'x-resolvedFrom': {'kind': 'platform-default', 'path': 'C:/contract-fixture/codex/bridge.json', 'sha256': lock_hash}}), True), ('S33', 'protocol.schema.json', prepare_entry(omit=True, extra_target={'ver': '1.0.0'}), False)]

    # P2-3 (#146/#148) S34+: v1.3 state/event, v1.4 protocol/resume, v1.5 lock, descriptors, task.roleTools
    def resume_req(version, payload=None, rev=1):
        m = envelope(version, 'request', 'resume')
        m.update({'idempotencyKey': 'key-resume', 'expectedStateRevision': rev, 'payload': payload if payload is not None else {'interruptId': 'int-1', 'decision': {'action': 'continue'}, 'actor': 'human-1'}})
        return m

    def resume_resp(extra_result=None, st_status='running', st_ver='v1.3'):
        m = envelope('v1.4', 'response', 'resume')
        res = {'lockSha256': lock_hash, 'state': dict(state(st_ver), status=st_status)}
        if extra_result:
            res.update(extra_result)
        m.update({'ok': True, 'result': res})
        return m

    def base_lock(ver, sel_extra=None, exec_extra=None, stage_extra=None):
        st = {'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'requiredGates': []}
        if stage_extra:
            st.update(stage_extra)
        sel = {'agent': None, 'workflow': 'workflow:ex', 'runner': 'runner:wf-runner', 'environment': []}
        if sel_extra:
            sel.update(sel_extra)
        ex = {'maxParallel': 1, 'resume': False, 'stages': [st]}
        if exec_extra:
            ex.update(exec_extra)
        return {'schemaVersion': 'ai-run-lock/' + ver, 'recordType': 'execution', 'runId': 'run-contract-02', 'parentRunId': None, 'platform': 'codex', 'createdAt': stamp, 'runRoot': 'C:/contract-fixture/codex/runtime/runs/run-contract-02', 'canonicalization': 'sha256-cjson-safe-v1', 'selection': sel, 'resources': [{'kind': 'workflow', 'id': 'ex', 'sha256': lock_hash}, {'kind': 'runner', 'id': 'wf-runner', 'sha256': lock_hash}, {'kind': 'contracts', 'id': 'runtime-contracts', 'sha256': lock_hash}], 'input': {'parameters': {}, 'parametersSha256': lock_hash, 'files': [], 'manifestSha256': lock_hash, 'snapshotSha256': lock_hash}, 'execution': ex}

    iso_formal = {'schema': 'ai-resource-isolation/v1', 'mode': 'platform-store-tree', 'hashAlgo': 'sha256', 'rootResources': [{'kind': 'workflow', 'id': 'ex', 'sha256': lock_hash}]}
    ep_formal = {'kind': 'workflow', 'id': 'team-sw-dev', 'sha256': lock_hash}
    acl_formal = {'role': 'architect', 'roleTools': ['repo-read'], 'canWrite': False, 'effectiveWrite': False, 'writeRoots': [], 'allowedCapabilities': []}
    task_base = {'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'initialInputSha256': other, 'inputSha256': other, 'artifacts': [], 'allowedTools': ['submit-evidence'], 'prompt': 'do work'}
    next_ok_with_task = lambda t: dict(envelope('v1.4', 'response', 'next'), ok=True, result={'lockSha256': lock_hash, 'state': dict(state('v1.3'), status='waiting-for-input', activeAttempt={'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'inputSha256': other, 'artifacts': []}), 'task': t, 'reason': 'claimed'})
    unknown_op = dict(envelope('v1.4', 'request', 'not-a-real-operation'), idempotencyKey='k', expectedStateRevision=0, payload={})
    status_bad_task = dict(envelope('v1.4', 'response', 'status'), ok=True, result={'lockSha256': lock_hash, 'state': state('v1.3'), 'task': task_base})
    stop_bad_reason = dict(envelope('v1.4', 'response', 'stop'), ok=True, result={'lockSha256': lock_hash, 'state': dict(state('v1.3'), status='stopped', stopRequested=True), 'reason': 'terminal'})

    cases.extend([
        ('S34', 'state.schema.json', dict(state('v1.3'), status='interrupted'), True),
        ('S35', 'state.schema.json', dict(state('v1.3'), status='waiting-children'), True),
        ('S36', 'state.schema.json', dict(state('v1.2'), status='interrupted'), False),
        ('S37', 'state.schema.json', dict(state('v1.1'), status='waiting-children'), False),
        ('S38', 'event.schema.json', dict(event('v1.3', 'interrupt-raised'), status='interrupted'), True),
        ('S39', 'event.schema.json', dict(event('v1.3', 'interrupt-raised'), status='running'), False),
        ('S40', 'event.schema.json', dict(event('v1.2', 'superstep-started'), status='running'), False),
        ('S41', 'event.schema.json', dict(event('v1.3', 'children-scheduled'), status='waiting-children'), True),
        ('S42', 'event.schema.json', dict(event('v1.1', 'children-settled'), status='running'), False),
        ('S43', 'protocol.schema.json', resume_req('v1.4'), True),
        ('S44', 'protocol.schema.json', resume_req('v1.3'), False),
        ('S45', 'protocol.schema.json', resume_req('v1.4', payload={'interruptId': 'int-1', 'actor': 'human-1'}), False),
        ('S46', 'protocol.schema.json', resume_req('v1.4', payload={'interruptId': 'int-1', 'decision': {}, 'actor': 'human-1', 'to': 'X'}), False),
        ('S47', 'protocol.schema.json', resume_req('v1.4', rev='bad'), False),
        ('S48', 'protocol.schema.json', resume_resp(), True),
        ('S49', 'protocol.schema.json', resume_resp(extra_result={'reason': 'claimed'}), False),
        ('S50', 'protocol.schema.json', resume_resp(st_status='prepared'), False),
        ('S51', 'protocol.schema.json', status_bad_task, False),
        ('S52', 'protocol.schema.json', stop_bad_reason, False),
        ('S53', 'protocol.schema.json', unknown_op, False),
        ('S54', 'run-lock.schema.json', base_lock('v1.5', sel_extra={'embeddedParent': ep_formal}, exec_extra={'resourceIsolation': iso_formal, 'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}, stage_extra={'acl': acl_formal}), True),
        ('S55', 'run-lock.schema.json', base_lock('v1.5', sel_extra={'x-embeddedParent': ep_formal}, exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}), False),
        ('S56', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'resourceIsolation': iso_formal, 'x-resourceIsolation': iso_formal, 'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}), False),
        ('S57', 'run-lock.schema.json', base_lock('v1.5', sel_extra={'embeddedParent': {'kind': 'workflow', 'id': 'p'}}, exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}), False),
        ('S58', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'graphHashKind': 'ai-expanded-graph/unknown', 'expandedGraphSha256': lock_hash}), False),
        ('S59', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': None}), False),
        ('S60', 'run-lock.schema.json', base_lock('v1.4', sel_extra={'embeddedParent': ep_formal}), False),
        ('S61', 'run-lock.schema.json', base_lock('v1.4', exec_extra={'graphHashKind': 'ai-expanded-graph/v1'}), False),
        ('S62', 'run-lock.schema.json', base_lock('v1.2', stage_extra={'acl': acl_formal}), False),
        ('S63', 'protocol.schema.json', next_ok_with_task(dict(task_base, roleTools=['repo-read'])), True),
        ('S64', 'protocol.schema.json', next_ok_with_task(dict(task_base, roleTools=['repo-read'], **{'x-roleTools': ['repo-read']})), False),
        ('S65', 'platform-descriptor.schema.json', {'schema': 'ai-platform-descriptor/v2', 'platformId': 'codex', 'protocols': ['ai-run-protocol/v1.3', 'ai-run-protocol/v1.4', 'ai-run-protocol/v2'], 'operations': ['prepare', 'resume'], 'actions': {'prompt': {'supported': True}}}, True),
        ('S66', 'platform-descriptor.schema.json', {'schema': 'ai-platform-descriptor/v2', 'platformId': 'codex', 'protocols': ['ai-run-protocol/v9.9'], 'operations': ['prepare'], 'actions': {'prompt': {'supported': True}}}, False),
        ('S67', 'error-envelope.schema.json', {'schemaVersion': 'ai-run-error/v2.1', 'requestId': 'req-1', 'runId': None, 'operation': 'resume', 'phase': 'request', 'code': 'INVALID_REQUEST', 'message': 'bad', 'retryable': False, 'outcome': 'known'}, True),
        ('S68', 'error-envelope.schema.json', {'schemaVersion': 'ai-run-error/v2.1', 'requestId': 'req-1', 'runId': None, 'operation': 'bogus-op', 'phase': 'request', 'code': 'INVALID_REQUEST', 'message': 'bad', 'retryable': False, 'outcome': 'known'}, False),
    ])
    results = []
    for (identifier, kind, document, expected) in cases:
        errors = [error.message for error in checks[kind].iter_errors(document)]
        results.append({'id': identifier, 'kind': 'extension-and-version-1.2-boundary', 'expectedValid': expected, 'passed': (not errors) == expected, 'errors': errors[:4]})
    # S69-S71: history_classification for v1.3/v1.4/v1.5
    for idx, ver in enumerate(('ai-run-lock/v1.3', 'ai-run-lock/v1.4', 'ai-run-lock/v1.5'), start=69):
        rec = {'schemaVersion': ver}
        got = schema_load.history_classification(rec)
        results.append({'id': f'S{idx}', 'kind': 'historical-read-only-classification', 'expectedValid': True, 'passed': got == 'new-contract-requires-validation', 'errors': [] if got == 'new-contract-requires-validation' else [got]})
    # S72-S81: S-02 (#147/#155/#156) optional fields, v1.5 propertyNames & non-v2 repair (v1.3/v1.4 unchanged)
    def submit_v15(accepted, st_status='running', reason=None, task_val='omit', extra=None, err_val=None):
        st = dict(state('v1.3'), status=st_status)
        if err_val is not None:
            st['error'] = err_val
        res = {'lockSha256': lock_hash, 'state': st, 'accepted': accepted}
        if reason is not None:
            res['reason'] = reason
        if task_val != 'omit':
            res['task'] = task_val
        if extra:
            res.update(extra)
        return dict(envelope('v1.5', 'response', 'submit'), ok=True, result=res)

    gate_err = {'code': 'GATE_FAILED', 'message': 'repair exhausted', 'retryable': False}
    s72_attempt = {'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'inputSha256': other, 'artifacts': [], 'inputChannels': [{'channel': 'ch-a', 'valueSha256': other, 'size': 10}], 'inputMemoryRecall': {'blockSha256': other, 'blockSize': 5}}
    s80_task = {'stageId': 'draft', 'attempt': 2, 'action': 'prompt', 'initialInputSha256': other, 'inputSha256': other, 'artifacts': [], 'allowedTools': [], 'prompt': 'Repair attempt.'}
    s02_cases = [
        ('S72', 'state.schema.json', dict(state('v1.3'), status='running', activeAttempt=s72_attempt), True),
        ('S73', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}, stage_extra={'skippableFastGates': ['output-check']}), True),
        ('S74', 'run-lock.schema.json', base_lock('v1.4', stage_extra={'skippableFastGates': ['output-check']}), False),
        ('S75', 'protocol.schema.json', dict(prepare_entry(version='1.0.0'), schemaVersion='ai-run-protocol/v1.5', payload=dict(prepare_entry(version='1.0.0')['payload'], graphHashKind='ai-expanded-graph/v2')), True),
        ('S76', 'protocol.schema.json', dict(prepare_entry(version='1.0.0'), schemaVersion='ai-run-protocol/v1.3', payload=dict(prepare_entry(version='1.0.0')['payload'], graphHashKind='ai-expanded-graph/v2')), False),
        ('S77', 'protocol.schema.json', submit_v15(True, st_status='running'), True),
        ('S78', 'protocol.schema.json', submit_v15(True, st_status='running', extra={'x-extra': 1}), False),
        ('S79', 'protocol.schema.json', dict(envelope('v1.4', 'response', 'submit'), ok=True, result={'lockSha256': lock_hash, 'state': dict(state('v1.3'), status='running'), 'accepted': True, 'x-extra': 1}), True),
        ('S80', 'protocol.schema.json', submit_v15(False, st_status='running', reason='repair', task_val=s80_task), True),
        ('S81', 'protocol.schema.json', submit_v15(False, st_status='failed', reason='repair', task_val=None, err_val=gate_err), True),
        ('S82', 'protocol.schema.json', submit_v15(False, st_status='failed', err_val=gate_err), True),
        ('S83', 'platform-descriptor.schema.json', {'schema': 'ai-platform-descriptor/v2', 'platformId': 'codex', 'protocols': ['ai-run-protocol/v1.5'], 'operations': ['prepare'], 'actions': {'prompt': {'supported': True}}}, True),
    ]
    for (identifier, kind, document, expected) in s02_cases:
        errs = [error.message for error in checks[kind].iter_errors(document)]
        results.append({'id': identifier, 'kind': 's02-v15-and-optional-fields', 'expectedValid': expected, 'passed': (not errs) == expected, 'errors': errs[:4]})

    # S84-S85: offline validate_bundle for non-v2 v1.5 repair (non-exhausted -> succeeded, and exhausted -> task:null)
    def _build_repair_bundle(exhausted=False):
        b = bundle_check.example_bundle()
        seed = core_io.strict_load(core_io.ROOT / 'examples' / 'valid-scenario.json')
        lock = b['lock']
        lock['schemaVersion'] = 'ai-run-lock/v1.5'
        lock['execution']['graphHashKind'] = 'ai-expanded-graph/v1'
        lock['execution']['expandedGraphSha256'] = core_io.digest({'kind': 'ai-expanded-graph/v1'})
        lock_hash_r = core_io.digest(lock)
        snap = lock['input']['snapshotSha256']
        ah = core_io.digest({'initialInputSha256': snap, 'artifacts': []})
        att1 = {'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'inputSha256': ah, 'artifacts': []}
        att2 = {'stageId': 'draft', 'attempt': 2, 'action': 'prompt', 'inputSha256': ah, 'artifacts': []}
        out1 = core_io.file_record(seed['output']['path'], seed['output']['content'])
        ev1 = core_io.file_record(seed['gateEvidence']['path'], seed['gateEvidence']['content'])
        out2 = core_io.file_record('evidence/draft/2/output.json', seed['output']['content'])
        ev2 = core_io.file_record('evidence/draft/2/gate.json', seed['gateEvidence']['content'])
        sub1 = {'stageId': 'draft', 'attempt': 1, 'inputSha256': ah, 'artifacts': [], 'outputs': [out1], 'gates': [{'gateId': 'output-check', 'status': 'pass', 'inputSha256': ah, 'outputManifestSha256': core_io.digest([out1]), 'evidence': ev1}]}
        sub2 = {'stageId': 'draft', 'attempt': 2, 'inputSha256': ah, 'artifacts': [], 'outputs': [out2], 'gates': [{'gateId': 'output-check', 'status': 'pass', 'inputSha256': ah, 'outputManifestSha256': core_io.digest([out2]), 'evidence': ev2}]}
        evs, sts = [], []

        def app(ev_t, st_s, active=None, completed=None, err=None, tx='tx-0'):
            idx = len(evs)
            ev = {'schemaVersion': 'ai-run-event/v1.3', 'runId': seed['runId'], 'lockSha256': lock_hash_r, 'sequence': idx + 1, 'transactionId': tx, 'previousRevision': idx - 1 if idx else None, 'newRevision': idx, 'previousEventSha256': evs[-1]['eventSha256'] if idx else None, 'type': ev_t, 'status': st_s, 'at': seed['createdAt'], 'evidence': []}
            ev['eventSha256'] = core_io.digest(ev)
            evs.append(ev)
            sts.append({'schemaVersion': 'ai-run-state/v1.3', 'runId': seed['runId'], 'lockSha256': lock_hash_r, 'stateRevision': idx, 'lastEventSequence': idx + 1, 'lastEventSha256': ev['eventSha256'], 'status': st_s, 'outcome': 'known', 'stopRequested': False, 'activeAttempt': copy.deepcopy(active), 'completed': copy.deepcopy(completed or []), 'managedProcesses': [], 'finalOutput': [out2] if st_s == 'succeeded' else [], 'error': copy.deepcopy(err), 'updatedAt': seed['createdAt']})

        app('prepared', 'prepared', tx='tx-0')
        app('stage-claimed', 'running', att1, tx='tx-1')
        app('prompt-delivered', 'waiting-for-input', att1, tx='tx-1')
        if exhausted:
            app('failed', 'failed', None, err={'code': 'GATE_FAILED', 'message': 'repair exhausted', 'retryable': False}, tx='tx-2')
        else:
            app('attempt-failed', 'running', att2, tx='tx-2')
            app('stage-completed', 'running', None, completed=[sub2], tx='tx-3')
            app('succeeded', 'succeeded', None, completed=[sub2], tx='tx-3')
        msgs, txs = [], []

        def ex(op, payload, st_obj, rev=None, extra=None):
            idx = len(msgs) // 2
            req = {'schemaVersion': 'ai-run-protocol/v1.5', 'kind': 'request', 'requestId': f'req-{idx}', 'operation': op, 'runId': seed['runId'], 'payload': copy.deepcopy(payload)}
            if op != 'status':
                req['idempotencyKey'] = f'key-{idx}'
            if rev is not None:
                req['expectedStateRevision'] = rev
            resp = {k: req[k] for k in ('schemaVersion', 'requestId', 'operation', 'runId')}
            resp.update({'kind': 'response', 'ok': True, 'result': {'lockSha256': lock_hash_r, 'state': copy.deepcopy(st_obj), **(extra or {})}})
            msgs.extend([req, resp])
            if op != 'status':
                tid = f'tx-{idx}'
                txs.append({'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': tid, 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': req['idempotencyKey'], 'requestSha256': core_io.digest({k: v for (k, v) in req.items() if k != 'requestId'}), 'request': copy.deepcopy(req), 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [e['sequence'] for e in evs if e['transactionId'] == tid], 'response': copy.deepcopy(resp)})

        prep_p = {'platform': 'codex', 'parentRunId': None, 'target': {'mode': 'workflow', 'id': 'example-workflow', 'version': '1.0.0'}, 'parameters': seed['parameters'], 'inputSources': [{'sourcePath': 'C:/contract-fixture/codex/fixtures/source.txt', 'snapshotPath': lock['input']['files'][0]['path']}], 'graphHashKind': 'ai-expanded-graph/v1'}
        ex('prepare', prep_p, sts[0])
        t1 = {**att1, 'initialInputSha256': snap, 'allowedTools': [], 'prompt': 'draft 1'}
        ex('next', {}, sts[2], rev=0, extra={'task': t1, 'reason': 'claimed'})
        if exhausted:
            ex('submit', sub1, sts[3], rev=2, extra={'accepted': False, 'reason': 'repair', 'task': None})
        else:
            t2 = {**att2, 'initialInputSha256': snap, 'allowedTools': [], 'prompt': 'repair 2'}
            ex('submit', sub1, sts[3], rev=2, extra={'accepted': False, 'reason': 'repair', 'task': t2})
            ex('submit', sub2, sts[5], rev=3, extra={'accepted': True})
        return {'lock': lock, 'events': evs, 'states': sts, 'messages': msgs, 'transactions': txs}

    for (sid, exh) in (('S84', False), ('S85', True)):
        errs = bundle_check.validate_bundle(_build_repair_bundle(exhausted=exh), checks)
        results.append({'id': sid, 'kind': 's02-non-v2-repair-bundle', 'expectedValid': True, 'passed': not errs, 'errors': errs[:6]})
    return results

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', required=True, type=Path, help='Existing caller-owned runtime root; this path check is not a sandbox')
    parser.add_argument('--report', required=True, type=Path)
    args = parser.parse_args()
    try:
        allowed_root = args.runtime_root.resolve(strict=True)
    except OSError as error:
        parser.error('runtime root must exist: ' + str(error))
    if not allowed_root.is_dir():
        parser.error('runtime root must be an existing directory')
    report_path = args.report.resolve()
    if not report_path.is_relative_to(allowed_root):
        parser.error('resolved report output must remain under --runtime-root')
    example_path = report_path.with_name('positive-example-bundles.json').resolve()
    if not example_path.is_relative_to(allowed_root):
        parser.error('resolved example output must remain under --runtime-root')
    if report_path == example_path:
        parser.error('report and positive example output paths must be distinct')
    for output_path in (report_path, example_path):
        if output_path.exists() or output_path.is_symlink():
            parser.error('refusing to overwrite existing output: ' + str(output_path))
    checks = schema_load.validators()
    results = []
    bundles = [bundle_check.example_bundle(), bundle_check.example_bundle(stopped=True, graph_lock=True)]
    for (index, bundle) in enumerate(bundles):
        errors = bundle_check.validate_bundle(bundle, checks)
        results.append({'id': 'P0' + str(index + 1), 'kind': 'static-positive', 'passed': not errors, 'errors': errors})
    for case in core_io.strict_load(core_io.ROOT / 'examples' / 'negative-cases.json'):
        errors = bundle_check.validate_bundle(bundle_check.mutate(bundles[0], case), checks)
        results.append({'id': case['id'], 'description': case['description'], 'kind': 'static-negative', 'passed': any((error.startswith(case['expect']) for error in errors)), 'expectedPrefix': case['expect'], 'errors': errors})
    vectors = [({'z': 1, 'a': [True, None, 'x']}, b'{"a":[true,null,"x"],"z":1}'), ({'é': '中', 'a': -0}, '{"a":0,"é":"中"}'.encode('utf-8')), ({'x': '\n\t"\\'}, b'{"x":"\\n\\t\\"\\\\"}')]
    for (index, (value, expected)) in enumerate(vectors):
        results.append({'id': 'H0' + str(index + 1), 'kind': 'canonical-vector', 'passed': core_io.canonical_bytes(value) == expected})
    for (index, value) in enumerate([1.5, float('nan'), '\ud800', core_io.SAFE_INTEGER + 1]):
        rejected = False
        try:
            core_io.canonical_bytes(value)
        except (ValueError, UnicodeError):
            rejected = True
        results.append({'id': 'H1' + str(index), 'kind': 'canonical-rejection', 'passed': rejected})
    for (index, value) in enumerate(['{"x":1,"x":2}', '{"x":1e2}', '{"x":NaN}', '\ufeff{"x":1}']):
        rejected = False
        try:
            core_io.strict_loads(value)
        except ValueError:
            rejected = True
        results.append({'id': 'J0' + str(index), 'kind': 'strict-json-rejection', 'passed': rejected})
    replay = copy.deepcopy(bundles[0])
    replay['transactions'].append(copy.deepcopy(replay['transactions'][0]))
    replay_errors = bundle_check.validate_bundle(replay, checks)
    results.append({'id': 'P03', 'kind': 'static-identical-receipt-replay', 'passed': not replay_errors, 'errors': replay_errors})
    history = [({'schemaVersion': 'ai-run-lock/v1', 'status': 'prepared'}, 'historical-v1-read-only-information-insufficient'), ({'schemaVersion': 'ai-run-lock/v1.2'}, 'new-contract-requires-validation'), ({'schema': 'ai-run-lock/v1', 'recordType': 'maintenance'}, 'maintenance-not-executable'), ({'schemaVersion': 'unrecognized'}, 'unsupported-read-only'), ({'Schema': 'ai-maintenance-run-lock/v1', 'Agent': None, 'Workflow': None, 'WorkflowExecutionStarted': False}, 'maintenance-not-executable')]
    for (index, (record, expected)) in enumerate(history):
        before = copy.deepcopy(record)
        results.append({'id': 'V0' + str(index), 'kind': 'historical-read-only-classification', 'passed': schema_load.history_classification(record) == expected and record == before})
    results.extend(contract_extension_cases(checks))
    # B01: v1.3/v1.4/v1.5 interrupt-raised -> interrupted -> resume -> running + replay
    def _extra_bundle_interrupt():
        seed = core_io.strict_load(core_io.ROOT / 'examples' / 'valid-scenario.json')
        lock_sha = 'd' * 64
        ini_f = core_io.file_record(seed['input']['path'], seed['input']['content'])
        inputs = {'parameters': seed['parameters'], 'parametersSha256': core_io.digest(seed['parameters']), 'files': [ini_f], 'manifestSha256': core_io.digest([ini_f])}
        inputs['snapshotSha256'] = core_io.digest({k: inputs[k] for k in ('parametersSha256', 'manifestSha256')})
        lock = {'schemaVersion': 'ai-run-lock/v1.5', 'recordType': 'execution', 'runId': seed['runId'], 'parentRunId': None, 'platform': 'codex', 'createdAt': seed['createdAt'], 'runRoot': 'C:/contract-fixture/codex/runtime/runs/' + seed['runId'], 'canonicalization': 'sha256-cjson-safe-v1', 'selection': {'agent': None, 'workflow': 'workflow:example-workflow', 'runner': 'runner:wf-runner', 'environment': []}, 'resources': [{'kind': 'workflow', 'id': 'example-workflow', 'sha256': 'c' * 64}, {'kind': 'runner', 'id': 'wf-runner', 'sha256': 'c' * 64}, {'kind': 'contracts', 'id': 'runtime-contracts', 'sha256': 'c' * 64}], 'input': inputs, 'execution': {'maxParallel': 1, 'resume': False, 'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_sha, 'stages': [{'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'requiredGates': []}]}}
        lh = core_io.digest(lock)
        ev_file = core_io.file_record('evidence/interrupts/' + 'e' * 64 + '.json', core_io.canonical_bytes({'schema': 'ai-run-interrupt-raised/v1'}).decode('utf-8'))
        dec_file = core_io.file_record('evidence/interrupts/' + 'f' * 64 + '.json', core_io.canonical_bytes({'schema': 'ai-run-interrupt-decision/v1'}).decode('utf-8'))
        evs, sts = [], []
        def app(etype, status, txid, evs_ref=None):
            idx = len(evs)
            ev = {'schemaVersion': 'ai-run-event/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'sequence': idx + 1, 'transactionId': txid, 'previousRevision': idx - 1 if idx else None, 'newRevision': idx, 'previousEventSha256': evs[-1]['eventSha256'] if idx else None, 'type': etype, 'status': status, 'at': seed['createdAt'], 'evidence': evs_ref or []}
            ev['eventSha256'] = core_io.digest(ev)
            evs.append(ev)
            sts.append({'schemaVersion': 'ai-run-state/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'stateRevision': idx, 'lastEventSequence': idx + 1, 'lastEventSha256': ev['eventSha256'], 'status': status, 'outcome': 'known', 'stopRequested': False, 'activeAttempt': None, 'completed': [], 'managedProcesses': [], 'finalOutput': [], 'error': None, 'updatedAt': seed['createdAt']})
        app('prepared', 'prepared', 'tx-0')
        app('interrupt-raised', 'interrupted', 'tx-1', [ev_file])
        app('interrupt-resumed', 'running', 'tx-2', [dec_file])
        r_prep = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'request', 'requestId': 'tx-0', 'operation': 'prepare', 'runId': seed['runId'], 'idempotencyKey': 'kp-0', 'payload': {'platform': 'codex', 'parentRunId': None, 'target': {'mode': 'workflow', 'id': 'example-workflow', 'version': '1.0.0'}, 'parameters': seed['parameters'], 'inputSources': [{'sourcePath': 'C:/contract-fixture/codex/fixtures/source.txt', 'snapshotPath': ini_f['path']}]}}
        p_resp = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'response', 'requestId': 'tx-0', 'operation': 'prepare', 'runId': seed['runId'], 'ok': True, 'result': {'lockSha256': lh, 'state': copy.deepcopy(sts[0])}}
        r_res = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'request', 'requestId': 'tx-2', 'operation': 'resume', 'runId': seed['runId'], 'idempotencyKey': 'kr-2', 'expectedStateRevision': 1, 'payload': {'interruptId': 'int-1', 'decision': {'action': 'continue'}, 'actor': 'human-1'}}
        res_resp = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'response', 'requestId': 'tx-2', 'operation': 'resume', 'runId': seed['runId'], 'ok': True, 'result': {'lockSha256': lh, 'state': copy.deepcopy(sts[2])}}
        r_nxt = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'request', 'requestId': 'tx-3', 'operation': 'next', 'runId': seed['runId'], 'idempotencyKey': 'kn-3', 'expectedStateRevision': 1, 'payload': {}}
        nxt_resp = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'response', 'requestId': 'tx-3', 'operation': 'next', 'runId': seed['runId'], 'ok': True, 'result': {'lockSha256': lh, 'state': copy.deepcopy(sts[1]), 'task': None, 'reason': 'waiting'}}
        txs = [
            {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-0', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kp-0', 'requestSha256': core_io.digest({k: v for k, v in r_prep.items() if k != 'requestId'}), 'request': r_prep, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [1], 'response': p_resp},
            {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-2', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kr-2', 'requestSha256': core_io.digest({k: v for k, v in r_res.items() if k != 'requestId'}), 'request': r_res, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [3], 'response': res_resp},
            {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-3', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kn-3', 'requestSha256': core_io.digest({k: v for k, v in r_nxt.items() if k != 'requestId'}), 'request': r_nxt, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [], 'response': nxt_resp},
        ]
        # Duplicate identical resume receipt tests replay safety
        txs.append(copy.deepcopy(txs[1]))
        return {'lock': lock, 'events': evs, 'states': sts, 'messages': [r_prep, p_resp, r_nxt, nxt_resp, r_res, res_resp], 'transactions': txs}

    # B02: v1.3 waiting-children -> settled -> superstep-completed
    def _extra_bundle_children():
        b = _extra_bundle_interrupt()
        lh = b['states'][0]['lockSha256']
        seed = core_io.strict_load(core_io.ROOT / 'examples' / 'valid-scenario.json')
        cf = core_io.file_record('evidence/children/' + '1' * 64 + '.json', core_io.canonical_bytes({'schema': 'ai-run-children-scheduled/v1'}).decode('utf-8'))
        sf = core_io.file_record('evidence/channels/' + '2' * 64 + '.json', core_io.canonical_bytes({'schema': 'ai-run-channel-snapshot/v1'}).decode('utf-8'))
        evs, sts = [b['events'][0]], [b['states'][0]]
        def app(etype, status, txid, evs_ref=None):
            idx = len(evs)
            ev = {'schemaVersion': 'ai-run-event/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'sequence': idx + 1, 'transactionId': txid, 'previousRevision': idx - 1 if idx else None, 'newRevision': idx, 'previousEventSha256': evs[-1]['eventSha256'] if idx else None, 'type': etype, 'status': status, 'at': seed['createdAt'], 'evidence': evs_ref or []}
            ev['eventSha256'] = core_io.digest(ev)
            evs.append(ev)
            sts.append({'schemaVersion': 'ai-run-state/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'stateRevision': idx, 'lastEventSequence': idx + 1, 'lastEventSha256': ev['eventSha256'], 'status': status, 'outcome': 'known', 'stopRequested': False, 'activeAttempt': None, 'completed': [], 'managedProcesses': [], 'finalOutput': [], 'error': None, 'updatedAt': seed['createdAt']})
        app('superstep-started', 'running', 'tx-1', [])
        app('children-scheduled', 'waiting-children', 'tx-1', [cf])
        app('children-settled', 'running', 'tx-2', [])
        app('superstep-completed', 'running', 'tx-2', [sf])
        r_prep, p_resp = b['messages'][0], b['messages'][1]
        r_nxt = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'request', 'requestId': 'tx-1', 'operation': 'next', 'runId': seed['runId'], 'idempotencyKey': 'kn-1', 'expectedStateRevision': 0, 'payload': {}}
        nxt_resp = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'response', 'requestId': 'tx-1', 'operation': 'next', 'runId': seed['runId'], 'ok': True, 'result': {'lockSha256': lh, 'state': copy.deepcopy(sts[2]), 'task': None, 'reason': 'waiting'}}
        txs = [b['transactions'][0], {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-1', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kn-1', 'requestSha256': core_io.digest({k: v for k, v in r_nxt.items() if k != 'requestId'}), 'request': r_nxt, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [2, 3], 'response': nxt_resp}]
        return {'lock': b['lock'], 'events': evs, 'states': sts, 'messages': [r_prep, p_resp, r_nxt, nxt_resp], 'transactions': txs}

    extra_bundles = [_extra_bundle_interrupt(), _extra_bundle_children()]
    for (idx, eb) in enumerate(extra_bundles, start=1):
        eb_errs = bundle_check.validate_bundle(eb, checks)
        results.append({'id': 'B0' + str(idx), 'kind': 'static-positive-v1.3', 'passed': not eb_errs, 'errors': eb_errs})
    report = {'schemaVersion': 'runtime-contract-test-report/v1', 'scope': 'Phase 0 static contracts only', 'runtimeImplemented': False, 'schemasValidated': len(checks), 'total': len(results), 'passed': sum((item['passed'] for item in results)), 'failed': sum((not item['passed'] for item in results)), 'results': results}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    for (output_path, content) in ((report_path, report), (example_path, bundles)):
        if not output_path.resolve().is_relative_to(allowed_root):
            parser.error('output parent changed outside --runtime-root: ' + str(output_path))
        try:
            with output_path.open('x', encoding='utf-8') as stream:
                stream.write(json.dumps(content, indent=2, ensure_ascii=True) + '\n')
        except OSError as error:
            parser.error('output creation failed; preserve any partial evidence: ' + str(error))
    print(json.dumps({'passed': report['passed'], 'failed': report['failed'], 'report': str(report_path), 'examples': str(example_path)}))
    return 0 if report['failed'] == 0 else 1

if __name__ == '__main__':
    sys.exit(main())
