# -*- coding: utf-8 -*-

from __future__ import annotations

import copy
import json
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath

from . import core_io

def example_bundle(stopped=False, graph_lock=False):
    seed = core_io.strict_load(core_io.ROOT / 'examples' / 'valid-scenario.json')
    source = {'kind': 'explicit', 'path': 'C:/contract-fixture/codex/fixtures/request.json', 'sha256': 'a' * 64}

    def resource(ident, kind):
        return {'kind': kind, 'id': ident, 'sha256': 'c' * 64}
    initial_file = core_io.file_record(seed['input']['path'], seed['input']['content'])
    inputs = {'parameters': seed['parameters'], 'parametersSha256': core_io.digest(seed['parameters']), 'files': [initial_file], 'manifestSha256': core_io.digest([initial_file])}
    inputs['snapshotSha256'] = core_io.digest({key: inputs[key] for key in ('parametersSha256', 'manifestSha256')})
    lock = {'schemaVersion': 'ai-run-lock/v1.3' if graph_lock else 'ai-run-lock/v1.2', 'recordType': 'execution', 'runId': seed['runId'], 'parentRunId': None, 'platform': 'codex', 'createdAt': seed['createdAt'], 'runRoot': 'C:/contract-fixture/codex/runtime/runs/' + seed['runId'], 'canonicalization': 'sha256-cjson-safe-v1', 'selection': {'agent': None, 'workflow': 'workflow:example-workflow', 'runner': 'runner:wf-runner', 'environment': ['interpreter:python']}, 'resources': [resource('example-workflow', 'workflow'), resource('wf-runner', 'runner'), resource('python', 'interpreter')], 'input': inputs, 'execution': {'maxParallel': 1, 'resume': False, 'rigor': 'full', 'gated': True, 'frozen': True, 'environmentSealed': True, 'execPath': 'kernel-sandbox', 'stages': [{'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'requiredGates': ['output-check']}]}}
    if graph_lock:
        graph = {'kind': 'ai-expanded-graph/v1', 'workflow': 'example-workflow@1.0.0', 'scenario': None, 'requiredStages': ['draft'], 'skills': [], 'roles': [], 'stages': [{'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'promptRef': 'prompts/draft.md', 'gates': ['output-check']}], 'gateDefinitions': {'output-check': {'type': 'output-check', 'schema': 'schemas/output.schema.json'}}}
        lock['execution']['scenario'] = None
        lock['execution']['expandedGraphSha256'] = core_io.digest(graph)
    locked_hash = core_io.digest(lock)
    attempt_hash = core_io.digest({'initialInputSha256': inputs['snapshotSha256'], 'artifacts': []})
    attempt = {'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'inputSha256': attempt_hash, 'artifacts': []}
    output = core_io.file_record(seed['output']['path'], seed['output']['content'])
    evidence = core_io.file_record(seed['gateEvidence']['path'], seed['gateEvidence']['content'])
    completion = {'stageId': 'draft', 'attempt': 1, 'inputSha256': attempt_hash, 'artifacts': [], 'outputs': [output], 'gates': [{'gateId': 'output-check', 'status': 'pass', 'inputSha256': attempt_hash, 'outputManifestSha256': core_io.digest([output]), 'evidence': evidence}]}
    (events, states) = ([], [])

    def append(event_type, status, active=None, completed=None, stop=False, transaction_id=None):
        index = len(events)
        event = {'schemaVersion': 'ai-run-event/v1.1', 'runId': seed['runId'], 'lockSha256': locked_hash, 'sequence': index + 1, 'transactionId': transaction_id or 'tx-' + str(index), 'previousRevision': index - 1 if index else None, 'newRevision': index, 'previousEventSha256': events[-1]['eventSha256'] if index else None, 'type': event_type, 'status': status, 'at': seed['createdAt'], 'evidence': []}
        event['eventSha256'] = core_io.digest(event)
        events.append(event)
        states.append({'schemaVersion': 'ai-run-state/v1.1', 'runId': seed['runId'], 'lockSha256': locked_hash, 'stateRevision': index, 'lastEventSequence': index + 1, 'lastEventSha256': event['eventSha256'], 'status': status, 'outcome': 'known', 'stopRequested': stop, 'activeAttempt': copy.deepcopy(active), 'completed': copy.deepcopy(completed or []), 'managedProcesses': [], 'finalOutput': [output] if status == 'succeeded' else [], 'error': None, 'updatedAt': seed['createdAt']})
    append('prepared', 'prepared')
    if stopped:
        append('stop-requested', 'prepared', stop=True)
        append('stopped', 'stopped', stop=True, transaction_id='tx-1')
    else:
        append('stage-claimed', 'running', attempt)
        append('prompt-delivered', 'waiting-for-input', attempt, transaction_id='tx-1')
        append('stage-completed', 'running', completed=[completion], transaction_id='tx-2')
        append('succeeded', 'succeeded', completed=[completion], transaction_id='tx-2')
    (messages, transactions) = ([], [])

    def exchange(operation, payload, state, revision=None, extra=None, error=None):
        index = len(messages) // 2
        request = {'schemaVersion': 'ai-run-protocol/v1.1', 'kind': 'request', 'requestId': 'req-' + str(index), 'operation': operation, 'runId': seed['runId'], 'payload': copy.deepcopy(payload)}
        if operation != 'status':
            request['idempotencyKey'] = 'key-' + str(index)
        if revision is not None:
            request['expectedStateRevision'] = revision
        response = {key: request[key] for key in ('schemaVersion', 'requestId', 'operation', 'runId')}
        response.update({'kind': 'response', 'ok': error is None})
        if error:
            response['error'] = {'code': error, 'message': 'Synthetic contract rejection', 'retryable': False}
        else:
            response['result'] = {'lockSha256': locked_hash, 'state': copy.deepcopy(state), **(extra or {})}
        messages.extend([request, response])
        if operation != 'status':
            transaction_id = 'tx-' + str(index)
            transactions.append({'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': transaction_id, 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': request['idempotencyKey'], 'requestSha256': core_io.digest({k: v for (k, v) in request.items() if k != 'requestId'}), 'request': copy.deepcopy(request), 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [event['sequence'] for event in events if event['transactionId'] == transaction_id] if error is None else [], 'response': copy.deepcopy(response)})
    prepare = {'platform': 'codex', 'parentRunId': None, 'target': {'mode': 'workflow', 'id': 'example-workflow', 'version': '1.0.0'}, 'parameters': seed['parameters'], 'inputSources': [{'sourcePath': 'C:/contract-fixture/codex/fixtures/source.txt', 'snapshotPath': initial_file['path']}]}
    exchange('prepare', prepare, states[0])
    if stopped:
        exchange('stop', {'reason': 'User requested stop'}, states[-1], revision=0)
    else:
        task = {**attempt, 'initialInputSha256': inputs['snapshotSha256'], 'allowedTools': [], 'prompt': 'Return the requested synthetic draft.'}
        exchange('next', {}, states[2], revision=0, extra={'task': task, 'reason': 'claimed'})
        exchange('submit', completion, states[-1], revision=2, extra={'accepted': True})
    exchange('status', {}, states[-1])
    exchange('stop', {'reason': 'Late stop'}, states[-1], revision=states[-1]['stateRevision'], error='TERMINAL_RUN')
    exchange('next', {}, states[-1], revision=states[-1]['stateRevision'], extra={'task': None, 'reason': 'terminal'})
    return {'lock': lock, 'events': events, 'states': states, 'messages': messages, 'transactions': transactions}

def validate_bundle(bundle, checks, agent_context=None):
    errors = []

    def require(condition, code):
        if not condition:
            errors.append(code)
    try:
        core_io.canonical_bytes(bundle)
    except (ValueError, UnicodeError) as error:
        return ['canonical:' + str(error)]
    groups = [('run-lock', [bundle['lock']]), ('event', bundle['events']), ('state', bundle['states']), ('protocol', bundle['messages']), ('transaction', bundle['transactions'])]
    for (name, documents) in groups:
        for (index, document) in enumerate(documents):
            for error in checks[name + '.schema.json'].iter_errors(document):
                errors.append('schema:' + name + ':' + str(index) + ':' + '/'.join(map(str, error.absolute_path)) + ':' + error.message)
    if errors:
        return errors
    lock = bundle['lock']
    lock_hash = core_io.digest(lock)
    run_id = lock['runId']
    resources = {item['kind'] + ':' + item['id']: item for item in lock['resources']}
    require(len(resources) == len(lock['resources']), 'resource:duplicate')
    require(PureWindowsPath(lock['runRoot']).name == run_id, 'path:run-id')
    require(lock['parentRunId'] != run_id, 'run:parent-self')
    selection = lock['selection']
    for role in ('agent', 'workflow', 'runner'):
        key = selection[role]
        if key is not None:
            require(key in resources and resources[key]['kind'] == role, 'selection:' + role)
    for key in selection['environment']:
        require(key in resources and resources[key]['kind'] in {'interpreter', 'library', 'renderer'}, 'selection:environment')
    if selection['agent'] is not None:
        if not agent_context:
            require(False, 'authority:tool-lock')
        else:
            (_, agent_id) = selection['agent'].split(':', 1)
            agent_root = Path(agent_context['agentRoot'])
            reg_path = agent_root / 'registry.json'
            certified = False
            if reg_path.is_file():
                reg = json.loads(reg_path.read_text(encoding='utf-8-sig'))
                row = next((r for r in reg.get('agents', []) if r.get('id') == agent_id), None)
                not_expired = True
                if row and row.get('state') == 'temporary' and row.get('expiresAt'):
                    now_raw = agent_context.get('now')
                    now_dt = datetime.fromisoformat(str(now_raw).replace('Z', '+00:00')) if now_raw else datetime.now(datetime.fromisoformat(row['expiresAt'].replace('Z', '+00:00')).tzinfo)
                    exp_dt = datetime.fromisoformat(row['expiresAt'].replace('Z', '+00:00'))
                    not_expired = now_dt <= exp_dt
                if row and row.get('state') in {'active', 'temporary'} and (row.get('enabled', True) is not False) and not_expired:
                    aroot = agent_root / row['path']
                    mf = aroot / 'manifest.json'
                    sums = aroot / 'SHA256SUMS'
                    if mf.is_file() and sums.is_file():
                        m = json.loads(mf.read_text(encoding='utf-8-sig'))
                        runner_wf = m.get('runnerWorkflow')
                        tl_path = aroot / (m.get('toolLock') or 'tool-lock.json')
                        tl_ok = True
                        if tl_path.is_file():
                            tl = json.loads(tl_path.read_text(encoding='utf-8-sig'))
                            tl_ok = isinstance(tl, dict) and tl.get('schema') == 'ai-tool-lock/v3'
                        if m.get('schema') == 'ai-agent/v2' and tl_ok and (selection['workflow'] == 'workflow:' + str(runner_wf)):
                            certified = True
            require(certified, 'authority:tool-lock')

    def files_valid(files, prefix=None):
        paths = [item['path'] for item in files]
        require(paths == sorted(paths), 'files:order')
        require(len({path.casefold() for path in paths}) == len(paths), 'files:alias')
        for path in paths:
            require(not any((re.fullmatch('(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\\..*)?', part) for part in path.split('/'))), 'path:device')
            if prefix:
                require(path.startswith(prefix), 'input:prefix' if prefix == 'inputs/' else 'evidence:prefix')
    inputs = lock['input']
    files_valid(inputs['files'], 'inputs/')
    require(core_io.digest(inputs['parameters']) == inputs['parametersSha256'], 'hash:parameters')
    require(core_io.digest(inputs['files']) == inputs['manifestSha256'], 'hash:input-manifest')
    require(core_io.digest({key: inputs[key] for key in ('parametersSha256', 'manifestSha256')}) == inputs['snapshotSha256'], 'hash:snapshot')
    stages = {item['id']: item for item in lock['execution']['stages']}
    require(len(stages) == len(lock['execution']['stages']), 'stage:duplicate')
    is_v2_graph = (lock.get('execution') or {}).get('graphHashKind') == 'ai-expanded-graph/v2'
    (visited, visiting) = (set(), set())

    def visit_stage(key):
        if key in visiting:
            errors.append('stage:cycle')
        if key in visited or key not in stages:
            return
        visited.add(key)
        visiting.add(key)
        for parent in stages[key]['dependsOn']:
            require(parent in stages, 'stage:missing-dependency')
            visit_stage(parent)
        visiting.remove(key)
    for stage_id in stages:
        visit_stage(stage_id)

    def attempt_hash(record):
        return core_io.digest({'initialInputSha256': inputs['snapshotSha256'], 'artifacts': record['artifacts']})

    def attempt_hash_v2(record, channels_override=None, mem_override=None, has_mem_override=False):
        ch = channels_override if channels_override is not None else record.get('inputChannels')
        require(isinstance(ch, list), 'attempt:missing-input-channels')
        ch_names = [item.get('channel') for item in ch if isinstance(item, dict)] if isinstance(ch, list) else []
        require(len(ch_names) == (len(ch) if isinstance(ch, list) else -1) and ch_names == sorted(ch_names) and len(ch_names) == len(set(ch_names)), 'attempt:input-channels-order')
        preimage = {
            'schema': 'ai-attempt-input/v2',
            'initialInputSha256': inputs['snapshotSha256'],
            'nodeId': record['stageId'],
            'attempt': record['attempt'],
            'artifacts': record['artifacts'],
            'channels': ch if isinstance(ch, list) else [],
        }
        if has_mem_override:
            if mem_override is not None:
                preimage['memoryRecall'] = mem_override
        elif 'inputMemoryRecall' in record:
            preimage['memoryRecall'] = record['inputMemoryRecall']
        return core_io.digest(preimage)

    def completion_valid(record, known_outputs):
        stage = stages.get(record['stageId'])
        require(stage is not None, 'stage:unknown')
        if is_v2_graph:
            require(record['inputSha256'] == attempt_hash_v2(record), 'attempt:input')
        else:
            require(record['inputSha256'] == attempt_hash(record), 'attempt:input')
        files_valid(record['artifacts'])
        require(all((item in known_outputs for item in record['artifacts'])), 'attempt:unproven-artifact')
        prefix = 'evidence/' + record['stageId'] + '/' + str(record['attempt']) + '/'
        files_valid(record['outputs'], prefix)
        gates = {item['gateId']: item for item in record['gates']}
        require(len(gates) == len(record['gates']), 'gate:duplicate')
        if stage:
            if is_v2_graph:
                req_set = set(stage['requiredGates'])
                skip_set = set(stage.get('skippableFastGates') or []) if lock['execution'].get('rigor') == 'fast' else set()
                require(set(gates.keys()) == (req_set - skip_set), 'gate:required-exact')
            else:
                require(set(stage['requiredGates']).issubset(gates), 'gate:required')
        for gate in gates.values():
            require(gate['status'] == 'pass', 'gate:not-pass')
            require(gate['inputSha256'] == record['inputSha256'], 'gate:input')
            require(gate['outputManifestSha256'] == core_io.digest(record['outputs']), 'gate:output')
            files_valid([gate['evidence']], prefix)
    event_by_sequence = {event['sequence']: event for event in bundle['events']}

    def state_valid(state):
        require(state['runId'] == run_id, 'state:run-id')
        require(state['lockSha256'] == lock_hash, 'hash:lock')
        event = event_by_sequence.get(state['lastEventSequence'])
        require(event is not None, 'state:missing-event')
        if event:
            require(event['eventSha256'] == state['lastEventSha256'] and event['newRevision'] == state['stateRevision'] and (event['status'] == state['status']), 'state:event-link')
        (done, known_outputs) = (set(), [])
        seen_pairs = set()
        max_attempt = {}
        for complete in state['completed']:
            completion_valid(complete, known_outputs)
            sid = complete['stageId']
            att = complete['attempt']
            stage = stages.get(sid)
            if is_v2_graph:
                require(stage is not None, 'stage:unknown-completion')
                require((sid, att) not in seen_pairs and att > max_attempt.get(sid, 0), 'stage:non-monotonic-completion')
                seen_pairs.add((sid, att))
                max_attempt[sid] = max(max_attempt.get(sid, 0), att)
            else:
                require(sid not in done, 'stage:duplicate-completion')
            if stage:
                require(set(stage['dependsOn']).issubset(done), 'stage:dependency-not-completed')
            done.add(sid)
            known_outputs.extend(complete['outputs'])
        active_attempt = state['activeAttempt']
        if active_attempt:
            sid = active_attempt['stageId']
            att = active_attempt['attempt']
            stage = stages.get(sid)
            require(stage is not None and stage['action'] == active_attempt['action'], 'attempt:action')
            if is_v2_graph:
                require(stage is not None, 'attempt:unknown-stage')
                require(att > max_attempt.get(sid, 0), 'attempt:non-monotonic-attempt')
            else:
                require(sid not in done, 'attempt:already-completed')
            if stage:
                require(set(stage['dependsOn']).issubset(done), 'attempt:dependency')
            if is_v2_graph:
                require(active_attempt['inputSha256'] == attempt_hash_v2(active_attempt), 'attempt:input')
            else:
                require(active_attempt['inputSha256'] == attempt_hash(active_attempt), 'attempt:input')
            files_valid(active_attempt['artifacts'])
            require(all((item in known_outputs for item in active_attempt['artifacts'])), 'attempt:unproven-artifact')
        if state['status'] == 'succeeded':
            if is_v2_graph:
                require(done.issubset(set(stages)) and len(done) >= 1, 'success:incomplete')
            else:
                require(done == set(stages), 'success:incomplete')
            require(all((item in known_outputs for item in state['finalOutput'])), 'success:unproven-output')
        if state['status'] in {'prepared', 'running', 'waiting-for-input', 'interrupted', 'waiting-children'}:
            require(state['error'] is None, 'state:unexpected-error')
    transitions = {
        'prepared': {'prepared', 'running', 'interrupted', 'blocked', 'failed', 'stopped'},
        'running': {'running', 'waiting-for-input', 'waiting-children', 'interrupted', 'blocked', 'failed', 'succeeded', 'stopped'},
        'waiting-for-input': {'waiting-for-input', 'running', 'blocked', 'failed', 'stopped'},
        'waiting-children': {'waiting-children', 'running', 'interrupted', 'blocked', 'failed', 'stopped'},
        'interrupted': {'interrupted', 'running', 'blocked', 'failed', 'stopped'},
        'blocked': {'blocked', 'stopped'},
        'failed': set(),
        'succeeded': set(),
        'stopped': set(),
    }
    source_whitelist = {
        'superstep-started': {'prepared', 'running'},
        'superstep-completed': {'running'},
        'interrupt-raised': {'prepared', 'running'},
        'interrupt-resumed': {'interrupted'},
        'children-scheduled': {'running'},
        'children-settled': {'waiting-children'},
    }
    ev_counts_exact = {
        'interrupt-raised': 1,
        'interrupt-resumed': 1,
        'children-scheduled': 1,
        'superstep-completed': 1,
        'superstep-started': 0,
    }
    previous = None
    transaction_ids = set()
    started_c = 0
    completed_c = 0
    prefix_counts = {}
    first_ev_ver = bundle['events'][0]['schemaVersion'] if bundle['events'] else None
    if first_ev_ver == 'ai-run-event/v1.3':
        require(lock['schemaVersion'] == 'ai-run-lock/v1.5', 'chain:lock-version')
        transitions = copy.deepcopy(transitions)
        transitions['waiting-for-input'].add('interrupted')
        source_whitelist = copy.deepcopy(source_whitelist)
        source_whitelist['superstep-completed'].add('waiting-for-input')
        source_whitelist['interrupt-raised'].add('waiting-for-input')
    for (index, event) in enumerate(bundle['events'], 1):
        require(event['sequence'] == index, 'event:sequence')
        require(event['runId'] == run_id and event['lockSha256'] == lock_hash, 'event:identity')
        require(event['eventSha256'] == core_io.digest({k: v for (k, v) in event.items() if k != 'eventSha256'}), 'hash:event')
        if first_ev_ver == 'ai-run-event/v1.3':
            require(event['schemaVersion'] == 'ai-run-event/v1.3', 'chain:event-version')
        elif first_ev_ver in ('ai-run-event/v1.1', 'ai-run-event/v1.2'):
            require(event['schemaVersion'] != 'ai-run-event/v1.3', 'chain:event-version')
        fixed_status = {'prepared': 'prepared', 'stage-claimed': 'running', 'prompt-delivered': 'waiting-for-input', 'result-accepted': 'running', 'stage-completed': 'running', 'attempt-failed': 'running', 'blocked': 'blocked', 'failed': 'failed', 'succeeded': 'succeeded', 'stopped': 'stopped', 'unknown-outcome': 'blocked', 'interrupt-raised': 'interrupted', 'interrupt-resumed': 'running', 'superstep-started': 'running', 'superstep-completed': 'running', 'children-scheduled': 'waiting-children', 'children-settled': 'running'}
        if event['type'] in fixed_status:
            require(event['status'] == fixed_status[event['type']], 'event:type-status')
        if event['type'] in ev_counts_exact:
            require(len(event['evidence']) == ev_counts_exact[event['type']], 'event:evidence-count')
        if event['type'] == 'superstep-started':
            started_c += 1
        elif event['type'] == 'superstep-completed':
            completed_c += 1
        require(0 <= (started_c - completed_c) <= 1, 'event:superstep-balance')
        if event['type'] == 'interrupt-raised':
            require(started_c == completed_c, 'event:interrupt-unclosed-step')
        prefix_counts[index] = (started_c, completed_c)
        require(event['transactionId'] not in transaction_ids or previous['transactionId'] == event['transactionId'], 'event:noncontiguous-transaction')
        transaction_ids.add(event['transactionId'])
        if previous:
            if event['type'] in source_whitelist:
                require(previous['status'] in source_whitelist[event['type']], 'event:source-status')
            require(event['previousEventSha256'] == previous['eventSha256'], 'event:chain')
            require(event['previousRevision'] == previous['newRevision'] and event['newRevision'] == previous['newRevision'] + 1, 'event:revision')
            require(event['status'] in transitions[previous['status']], 'event:terminal' if not transitions[previous['status']] else 'event:transition')
        previous = event
    if any(st['schemaVersion'] == 'ai-run-state/v1.3' for st in bundle['states']):
        require(first_ev_ver == 'ai-run-event/v1.3', 'chain:state-version')
    for state in bundle['states']:
        state_valid(state)
        if first_ev_ver == 'ai-run-event/v1.3':
            require(state['schemaVersion'] == 'ai-run-state/v1.3', 'chain:state-version')
        elif first_ev_ver in ('ai-run-event/v1.1', 'ai-run-event/v1.2'):
            require(state['schemaVersion'] != 'ai-run-state/v1.3', 'chain:state-version')
        if state['status'] == 'interrupted' and state['lastEventSequence'] in prefix_counts:
            sc, cc = prefix_counts[state['lastEventSequence']]
            require(sc == cc, 'state:interrupt-unclosed-step')
    require(len(bundle['messages']) % 2 == 0, 'protocol:unpaired')
    for (request, response) in zip(bundle['messages'][::2], bundle['messages'][1::2]):
        require(request['kind'] == 'request' and response['kind'] == 'response', 'protocol:order')
        require(all((request[key] == response[key] for key in ('requestId', 'operation', 'runId'))), 'protocol:correlation')
        require(request['runId'] == run_id, 'protocol:run-id')
        if not response['ok']:
            continue
        result = response['result']
        state = result['state']
        state_valid(state)
        if first_ev_ver == 'ai-run-event/v1.3':
            require(state['schemaVersion'] == 'ai-run-state/v1.3', 'chain:state-version')
        require(result['lockSha256'] == lock_hash, 'hash:lock')
        operation = request['operation']
        if operation == 'prepare':
            target = request['payload']['target']
            resource = resources.get(selection[target['mode']], {})
            require(resource.get('id') == target['id'], 'prepare:target')
            require(state['status'] == 'prepared', 'prepare:status')
            require(request['payload']['parameters'] == inputs['parameters'], 'prepare:parameters')
            require(sorted((item['snapshotPath'] for item in request['payload']['inputSources'])) == [item['path'] for item in inputs['files']], 'prepare:snapshots')
        if operation == 'next':
            task = result['task']
            require((task is not None) == (result['reason'] == 'claimed'), 'next:reason')
            if task:
                require(not state['stopRequested'], 'next:stop-requested')
                active_attempt = state['activeAttempt'] or {}
                require(all((task[key] == active_attempt.get(key) for key in ('stageId', 'attempt', 'action', 'inputSha256', 'artifacts'))), 'next:attempt')
                if is_v2_graph:
                    require(task['initialInputSha256'] == inputs['snapshotSha256'] and task['inputSha256'] == attempt_hash_v2(task, channels_override=active_attempt.get('inputChannels'), mem_override=active_attempt.get('inputMemoryRecall'), has_mem_override=('inputMemoryRecall' in active_attempt)), 'next:input')
                else:
                    require(task['initialInputSha256'] == inputs['snapshotSha256'] and task['inputSha256'] == attempt_hash(task), 'next:input')
                if task['action'] == 'script':
                    require(task['script']['resourceKey'] in resources, 'next:script-resource')
            else:
                conditions = {'waiting': state['status'] in {'waiting-for-input', 'interrupted', 'waiting-children'}, 'blocked': state['status'] == 'blocked', 'terminal': state['status'] in {'failed', 'succeeded', 'stopped'}, 'stop-requested': state['stopRequested']}
                require(conditions.get(result['reason'], False), 'next:reason-state')
        if operation == 'resume':
            before = next((item for item in bundle['states'] if item['stateRevision'] == request['expectedStateRevision']), None)
            require(before is not None and before['status'] == 'interrupted' and before['activeAttempt'] is None, 'resume:before')
            require(state['status'] == 'running' and state['activeAttempt'] is None and state['schemaVersion'] == 'ai-run-state/v1.3', 'resume:state')
            tx_evs = [ev for ev in bundle['events'] if ev['transactionId'] == request['requestId']]
            if not tx_evs:
                tx_match = next((t for t in bundle['transactions'] if t['request']['requestId'] == request['requestId']), None)
                if tx_match:
                    tx_evs = [event_by_sequence[s] for s in tx_match['eventSequences'] if s in event_by_sequence]
            resumed_evs = [ev for ev in tx_evs if ev['type'] == 'interrupt-resumed' and ev['status'] == 'running' and len(ev['evidence']) == 1]
            require(len(resumed_evs) == 1, 'resume:event')
        if operation == 'submit':
            payload = request['payload']
            before = next((item for item in bundle['states'] if item['stateRevision'] == request['expectedStateRevision']), None)
            require(before is not None, 'submit:revision')
            if before:
                active_attempt = before['activeAttempt'] or {}
                require(before['status'] in {'running', 'waiting-for-input'} and (not before['stopRequested']), 'submit:state')
                require(payload['stageId'] == active_attempt.get('stageId') and payload['attempt'] == active_attempt.get('attempt'), 'submit:attempt')
                require(payload['inputSha256'] == active_attempt.get('inputSha256') and payload['artifacts'] == active_attempt.get('artifacts'), 'submit:input')
            if request['schemaVersion'] == 'ai-run-protocol/v1.5':
                tx_evs = [ev for ev in bundle['events'] if ev['transactionId'] == request['requestId']]
                if not tx_evs:
                    tx_match = next((t for t in bundle['transactions'] if t['request']['requestId'] == request['requestId']), None)
                    if tx_match:
                        tx_evs = [event_by_sequence[s] for s in tx_match['eventSequences'] if s in event_by_sequence]
                accepted = result.get('accepted')
                if accepted is True:
                    require(set(result.keys()) == {'lockSha256', 'state', 'accepted'}, 'submit:result-keys')
                    require(state['status'] in {'running', 'succeeded'}, 'submit:status')
                    require(payload in state['completed'], 'submit:uncommitted')
                elif accepted is False and result.get('reason') == 'repair':
                    require(payload not in state['completed'], 'submit:repair-committed')
                    if is_v2_graph:
                        require(set(result.keys()) == {'lockSha256', 'state', 'accepted', 'reason'}, 'submit:result-keys')
                        require(state['status'] == 'running' and state['error'] is None, 'submit:repair-status')
                        require(len(tx_evs) == 1 and tx_evs[0]['type'] == 'attempt-failed' and tx_evs[0]['status'] == 'running', 'submit:repair-event')
                        active_after = state['activeAttempt'] or {}
                        require(active_after.get('attempt') == payload['attempt'] + 1, 'submit:repair-attempt')
                        require(active_after.get('inputSha256') == attempt_hash_v2(active_after), 'submit:repair-input')
                    else:
                        if state['status'] == 'running':
                            require(state['error'] is None, 'submit:repair-error')
                            require(len(tx_evs) == 1 and tx_evs[0]['type'] == 'attempt-failed' and tx_evs[0]['status'] == 'running', 'submit:repair-event')
                            active_after = state['activeAttempt'] or {}
                            require(active_after.get('stageId') == payload['stageId'] and active_after.get('attempt') == payload['attempt'] + 1, 'submit:repair-attempt')
                            require(active_after.get('inputSha256') == attempt_hash(active_after), 'submit:repair-input')
                            got_task = result.get('task')
                            require(isinstance(got_task, dict) and all(got_task.get(k) == active_after.get(k) for k in ('stageId', 'attempt', 'action', 'inputSha256', 'artifacts')), 'submit:repair-task')
                        elif state['status'] == 'failed':
                            require(state['activeAttempt'] is None, 'submit:repair-active')
                            require(isinstance(state.get('error'), dict) and state['error'].get('code') == 'GATE_FAILED', 'submit:repair-error')
                            require(len(tx_evs) == 1 and tx_evs[0]['type'] == 'failed' and tx_evs[0]['status'] == 'failed', 'submit:repair-event')
                            require('task' in result and result['task'] is None, 'submit:repair-task')
                        else:
                            require(False, 'submit:repair-status')
                elif accepted is False and 'reason' not in result:
                    require(set(result.keys()) == {'lockSha256', 'state', 'accepted'}, 'submit:result-keys')
                    require(state['status'] in {'interrupted', 'failed'}, 'submit:status')
                    require(payload not in state['completed'], 'submit:uncommitted-expected')
                else:
                    require(False, 'submit:result-shape')
            else:
                require(payload in state['completed'], 'submit:uncommitted')
        if operation == 'stop':
            require(state['stopRequested'], 'stop:flag')
    receipts = {}
    for receipt in bundle['transactions']:
        request = receipt['request']
        require(receipt['runId'] == run_id and receipt['platform'] == lock['platform'], 'transaction:identity')
        require(receipt['idempotencyKey'] == request['idempotencyKey'], 'transaction:key')
        require(receipt['requestSha256'] == core_io.digest({k: v for (k, v) in request.items() if k != 'requestId'}), 'transaction:hash')
        key = (receipt['platform'], receipt['runId'], receipt['idempotencyKey'])
        if key in receipts:
            require(receipts[key]['requestSha256'] == receipt['requestSha256'] and receipts[key]['response'] == receipt['response'], 'transaction:idempotency')
        receipts[key] = receipt
        if receipt['phase'] == 'committed':
            require(all((request[field] == receipt['response'][field] for field in ('requestId', 'operation', 'runId'))), 'transaction:correlation')
            sequences = receipt['eventSequences']
            require(sequences == sorted(sequences), 'transaction:event-order')
            require(sequences == [event['sequence'] for event in bundle['events'] if event['transactionId'] == receipt['transactionId']], 'transaction:event-link')
            if receipt['response']['ok']:
                response_result = receipt['response']['result']
                if sequences:
                    require(response_result['state']['lastEventSequence'] == sequences[-1], 'transaction:response-state')
                else:
                    require(request['operation'] == 'next' and response_result.get('task') is None, 'transaction:missing-event')
            else:
                require(not sequences, 'transaction:rejected-mutation')
    return errors

def mutate(bundle, case):
    result = copy.deepcopy(bundle)
    operation = case.get('operation')
    if operation == 'append-after-terminal':
        event = copy.deepcopy(result['events'][-1])
        event.update({'sequence': event['sequence'] + 1, 'previousRevision': event['newRevision'], 'newRevision': event['newRevision'] + 1, 'previousEventSha256': event['eventSha256'], 'transactionId': 'late-tx', 'type': 'stage-claimed', 'status': 'running'})
        event['eventSha256'] = core_io.digest({k: v for (k, v) in event.items() if k != 'eventSha256'})
        result['events'].append(event)
    elif operation == 'conflicting-receipt':
        receipt = copy.deepcopy(result['transactions'][0])
        receipt['request']['payload']['parameters']['seed'] = 999
        receipt['requestSha256'] = core_io.digest({k: v for (k, v) in receipt['request'].items() if k != 'requestId'})
        result['transactions'].append(receipt)
    elif operation == 'agent-without-tool-lock':
        agent = {'kind': 'agent', 'id': 'example-agent', 'sha256': 'd' * 64}
        result['lock']['resources'].append(agent)
        result['lock']['selection']['agent'] = 'agent:' + agent['id']
    else:
        target = result
        for key in case['path'][:-1]:
            target = target[key]
        key = case['path'][-1]
        if case.get('delete'):
            del target[key]
        else:
            target[key] = case['value']
    return result
