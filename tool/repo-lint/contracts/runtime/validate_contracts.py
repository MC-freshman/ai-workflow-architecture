'Static contract checks only. No execution, runtime persistence or recovery.'

# GENERATED from tool/runtime-contracts/src/ DO NOT EDIT

from __future__ import annotations

import hashlib

import json

import re

from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parent

SAFE_INTEGER = 9007199254740991

def canonical_bytes(value):

    def check(item):
        if item is None or isinstance(item, bool):
            return
        if isinstance(item, int):
            if abs(item) > SAFE_INTEGER:
                raise ValueError('integer outside portable range')
        elif isinstance(item, str):
            item.encode('utf-8', errors='strict')
        elif isinstance(item, list):
            for child in item:
                check(child)
        elif isinstance(item, dict):
            for (key, child) in item.items():
                if not isinstance(key, str):
                    raise ValueError('object key is not a string')
                check(key)
                check(child)
        else:
            raise ValueError('floats and non-JSON values are forbidden')
    check(value)
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')

def digest(value):
    return hashlib.sha256(canonical_bytes(value)).hexdigest()

STRICT_NUMBER = re.compile('-?(?:0|[1-9][0-9]*)(?:[0-9a-zA-Z+._-]*[0-9a-zA-Z._-])?', re.ASCII)

BAD_CONSTANT = re.compile('NaN|Infinity')

def _pointer(text, index):
    """JSON-ish path of the value at `index`, found by walking the raw text once."""
    (frames, i, n) = ([], 0, len(text))
    while i < index:
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < n:
                if text[j] == chr(92):
                    j += 2
                    continue
                if text[j] == '"':
                    break
                j += 1
            k = j + 1
            while k < n and text[k] in ' ' + chr(9) + chr(13) + chr(10):
                k += 1
            if frames and frames[-1][0] == 'o' and (k < n) and (text[k] == ':'):
                frames[-1][1] = text[i + 1:j]
            i = j + 1
            continue
        if ch == '{':
            frames.append(['o', None])
        elif ch == '[':
            frames.append(['a', 0])
        elif ch in '}]':
            if frames:
                frames.pop()
        elif ch == ',':
            if frames and frames[-1][0] == 'a':
                frames[-1][1] += 1
            elif frames and frames[-1][0] == 'o':
                frames[-1][1] = None
        i += 1
    parts = [str(f[1]) if f[0] == 'a' else f[1] or '' for f in frames]
    return '/' + '/'.join((x for x in parts if x))

def _violation(text, name, match, kind):
    raise ValueError(kind + ' JSON number/constant at ' + _pointer_of(text, name, match.start()))

def _pointer_of(text, name, index):
    line = text.count('\n', 0, index) + 1
    column = index - (text.rfind('\n', 0, index) + 1) + 1
    return name + ' at line ' + str(line) + ', column ' + str(column) + ' (offset ' + str(index) + '), json path ' + _pointer(text, index) + ', value ' + repr(text[index:index + 24].split(',')[0].split('}')[0].split(']')[0].strip())

def strict_loads(text, name='<in-memory>'):
    scan = json.JSONDecoder()
    depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            try:
                (_, end) = scan.raw_decode(text, i)
            except ValueError:
                end = i + 1
            i = max(end, i + 1)
            continue
        if ch in '{[':
            depth += 1
        elif ch in '}]':
            depth = max(0, depth - 1)
        elif ch.isdigit() or (ch == '-' and i + 1 < n and text[i + 1].isdigit()) or BAD_CONSTANT.match(text, i):
            if BAD_CONSTANT.match(text, i):
                token = BAD_CONSTANT.match(text, i)
                _violation(text, name, token, 'non-finite')
            number = STRICT_NUMBER.match(text, i)
            literal = number.group() if number else ''
            if '.' in literal or 'e' in literal.lower():
                _violation(text, name, number, 'non-integer')
            i += max(1, len(literal))
            continue
        i += 1
    return _strict_parse(text)

def _strict_parse(text):

    def pairs(items):
        result = {}
        for (key, value) in items:
            if key in result:
                raise ValueError('duplicate JSON property: ' + key)
            result[key] = value
        return result

    def forbidden(value):
        raise ValueError('non-integer JSON number: ' + value)
    return json.loads(text, object_pairs_hook=pairs, parse_float=forbidden, parse_constant=forbidden)

def strict_load(path):
    return strict_loads(path.read_text(encoding='utf-8'), name=str(path))

def file_record(path, content):
    raw = content.encode('utf-8')
    return {'path': path, 'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw)}

from datetime import datetime

from jsonschema import Draft202012Validator, FormatChecker

from referencing import Registry, Resource

def history_classification(record):
    version = record.get('schemaVersion', record.get('schema', record.get('Schema')))
    if version == 'ai-maintenance-run-lock/v1' or record.get('recordType') == 'maintenance' or record.get('purpose') == 'maintenance':
        return 'maintenance-not-executable'
    if version == 'ai-run-lock/v1':
        return 'historical-v1-read-only-information-insufficient'
    if version in ('ai-run-lock/v1.1', 'ai-run-lock/v1.2', 'ai-run-lock/v1.3', 'ai-run-lock/v1.4', 'ai-run-lock/v1.5'):
        return 'new-contract-requires-validation'
    return 'unsupported-read-only'

def validators():
    schemas = [strict_load(path) for path in sorted(ROOT.glob('*.schema.json'))]
    for schema in schemas:
        Draft202012Validator.check_schema(schema)
    registry = Registry().with_resources(((schema['$id'], Resource.from_contents(schema)) for schema in schemas))
    checker = FormatChecker()

    @checker.checks('date-time', raises=ValueError)
    def timestamp(value):
        if not isinstance(value, str):
            return True
        if not re.fullmatch('\\d{4}-\\d{2}-\\d{2}[Tt]\\d{2}:\\d{2}:\\d{2}(?:\\.\\d+)?(?:[Zz]|[+-]\\d{2}:\\d{2})', value):
            return False
        datetime.fromisoformat(value.replace('Z', '+00:00').replace('z', '+00:00'))
        return True
    return {schema['$id'].rsplit('/', 1)[1]: Draft202012Validator(schema, registry=registry, format_checker=checker) for schema in schemas}

import copy

def example_bundle(stopped=False, graph_lock=False):
    seed = strict_load(ROOT / 'examples' / 'valid-scenario.json')
    source = {'kind': 'explicit', 'path': 'C:/contract-fixture/codex/fixtures/request.json', 'sha256': 'a' * 64}

    def resource(ident, kind):
        return {'kind': kind, 'id': ident, 'sha256': 'c' * 64}
    initial_file = file_record(seed['input']['path'], seed['input']['content'])
    inputs = {'parameters': seed['parameters'], 'parametersSha256': digest(seed['parameters']), 'files': [initial_file], 'manifestSha256': digest([initial_file])}
    inputs['snapshotSha256'] = digest({key: inputs[key] for key in ('parametersSha256', 'manifestSha256')})
    lock = {'schemaVersion': 'ai-run-lock/v1.3' if graph_lock else 'ai-run-lock/v1.2', 'recordType': 'execution', 'runId': seed['runId'], 'parentRunId': None, 'platform': 'codex', 'createdAt': seed['createdAt'], 'runRoot': 'C:/contract-fixture/codex/runtime/runs/' + seed['runId'], 'canonicalization': 'sha256-cjson-safe-v1', 'selection': {'agent': None, 'workflow': 'workflow:example-workflow', 'runner': 'runner:wf-runner', 'environment': ['interpreter:python']}, 'resources': [resource('example-workflow', 'workflow'), resource('wf-runner', 'runner'), resource('python', 'interpreter')], 'input': inputs, 'execution': {'maxParallel': 1, 'resume': False, 'rigor': 'full', 'gated': True, 'frozen': True, 'environmentSealed': True, 'execPath': 'kernel-sandbox', 'stages': [{'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'requiredGates': ['output-check']}]}}
    if graph_lock:
        graph = {'kind': 'ai-expanded-graph/v1', 'workflow': 'example-workflow@1.0.0', 'scenario': None, 'requiredStages': ['draft'], 'skills': [], 'roles': [], 'stages': [{'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'promptRef': 'prompts/draft.md', 'gates': ['output-check']}], 'gateDefinitions': {'output-check': {'type': 'output-check', 'schema': 'schemas/output.schema.json'}}}
        lock['execution']['scenario'] = None
        lock['execution']['expandedGraphSha256'] = digest(graph)
    locked_hash = digest(lock)
    attempt_hash = digest({'initialInputSha256': inputs['snapshotSha256'], 'artifacts': []})
    attempt = {'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'inputSha256': attempt_hash, 'artifacts': []}
    output = file_record(seed['output']['path'], seed['output']['content'])
    evidence = file_record(seed['gateEvidence']['path'], seed['gateEvidence']['content'])
    completion = {'stageId': 'draft', 'attempt': 1, 'inputSha256': attempt_hash, 'artifacts': [], 'outputs': [output], 'gates': [{'gateId': 'output-check', 'status': 'pass', 'inputSha256': attempt_hash, 'outputManifestSha256': digest([output]), 'evidence': evidence}]}
    (events, states) = ([], [])

    def append(event_type, status, active=None, completed=None, stop=False, transaction_id=None):
        index = len(events)
        event = {'schemaVersion': 'ai-run-event/v1.1', 'runId': seed['runId'], 'lockSha256': locked_hash, 'sequence': index + 1, 'transactionId': transaction_id or 'tx-' + str(index), 'previousRevision': index - 1 if index else None, 'newRevision': index, 'previousEventSha256': events[-1]['eventSha256'] if index else None, 'type': event_type, 'status': status, 'at': seed['createdAt'], 'evidence': []}
        event['eventSha256'] = digest(event)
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
            transactions.append({'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': transaction_id, 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': request['idempotencyKey'], 'requestSha256': digest({k: v for (k, v) in request.items() if k != 'requestId'}), 'request': copy.deepcopy(request), 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [event['sequence'] for event in events if event['transactionId'] == transaction_id] if error is None else [], 'response': copy.deepcopy(response)})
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
        canonical_bytes(bundle)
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
    lock_hash = digest(lock)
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
    require(digest(inputs['parameters']) == inputs['parametersSha256'], 'hash:parameters')
    require(digest(inputs['files']) == inputs['manifestSha256'], 'hash:input-manifest')
    require(digest({key: inputs[key] for key in ('parametersSha256', 'manifestSha256')}) == inputs['snapshotSha256'], 'hash:snapshot')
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
        return digest({'initialInputSha256': inputs['snapshotSha256'], 'artifacts': record['artifacts']})

    def attempt_hash_v2(record, channels_override=None, mem_override=None, has_mem_override=False):
        ch = channels_override if channels_override is not None else record.get('inputChannels')
        require(isinstance(ch, list), 'attempt:missing-input-channels')
        ch_names = [item.get('channel') for item in ch if isinstance(item, dict)] if isinstance(ch, list) else []
        require(len(ch_names) == (len(ch) if isinstance(ch, list) else -1) and ch_names == sorted(ch_names) and (len(ch_names) == len(set(ch_names))), 'attempt:input-channels-order')
        preimage = {'schema': 'ai-attempt-input/v2', 'initialInputSha256': inputs['snapshotSha256'], 'nodeId': record['stageId'], 'attempt': record['attempt'], 'artifacts': record['artifacts'], 'channels': ch if isinstance(ch, list) else []}
        if has_mem_override:
            if mem_override is not None:
                preimage['memoryRecall'] = mem_override
        elif 'inputMemoryRecall' in record:
            preimage['memoryRecall'] = record['inputMemoryRecall']
        return digest(preimage)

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
                require(set(gates.keys()) == req_set - skip_set, 'gate:required-exact')
            else:
                require(set(stage['requiredGates']).issubset(gates), 'gate:required')
        for gate in gates.values():
            require(gate['status'] == 'pass', 'gate:not-pass')
            require(gate['inputSha256'] == record['inputSha256'], 'gate:input')
            require(gate['outputManifestSha256'] == digest(record['outputs']), 'gate:output')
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
    transitions = {'prepared': {'prepared', 'running', 'interrupted', 'blocked', 'failed', 'stopped'}, 'running': {'running', 'waiting-for-input', 'waiting-children', 'interrupted', 'blocked', 'failed', 'succeeded', 'stopped'}, 'waiting-for-input': {'waiting-for-input', 'running', 'blocked', 'failed', 'stopped'}, 'waiting-children': {'waiting-children', 'running', 'interrupted', 'blocked', 'failed', 'stopped'}, 'interrupted': {'interrupted', 'running', 'blocked', 'failed', 'stopped'}, 'blocked': {'blocked', 'stopped'}, 'failed': set(), 'succeeded': set(), 'stopped': set()}
    source_whitelist = {'superstep-started': {'prepared', 'running'}, 'superstep-completed': {'running'}, 'interrupt-raised': {'prepared', 'running'}, 'interrupt-resumed': {'interrupted'}, 'children-scheduled': {'running'}, 'children-settled': {'waiting-children'}}
    ev_counts_exact = {'interrupt-raised': 1, 'interrupt-resumed': 1, 'children-scheduled': 1, 'superstep-completed': 1, 'superstep-started': 0}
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
        require(event['eventSha256'] == digest({k: v for (k, v) in event.items() if k != 'eventSha256'}), 'hash:event')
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
        require(0 <= started_c - completed_c <= 1, 'event:superstep-balance')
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
    if any((st['schemaVersion'] == 'ai-run-state/v1.3' for st in bundle['states'])):
        require(first_ev_ver == 'ai-run-event/v1.3', 'chain:state-version')
    for state in bundle['states']:
        state_valid(state)
        if first_ev_ver == 'ai-run-event/v1.3':
            require(state['schemaVersion'] == 'ai-run-state/v1.3', 'chain:state-version')
        elif first_ev_ver in ('ai-run-event/v1.1', 'ai-run-event/v1.2'):
            require(state['schemaVersion'] != 'ai-run-state/v1.3', 'chain:state-version')
        if state['status'] == 'interrupted' and state['lastEventSequence'] in prefix_counts:
            (sc, cc) = prefix_counts[state['lastEventSequence']]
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
                    require(task['initialInputSha256'] == inputs['snapshotSha256'] and task['inputSha256'] == attempt_hash_v2(task, channels_override=active_attempt.get('inputChannels'), mem_override=active_attempt.get('inputMemoryRecall'), has_mem_override='inputMemoryRecall' in active_attempt), 'next:input')
                else:
                    require(task['initialInputSha256'] == inputs['snapshotSha256'] and task['inputSha256'] == attempt_hash(task), 'next:input')
                if task['action'] == 'script':
                    require(task['script']['resourceKey'] in resources, 'next:script-resource')
            else:
                conditions = {'waiting': state['status'] in {'waiting-for-input', 'interrupted', 'waiting-children'}, 'blocked': state['status'] == 'blocked', 'terminal': state['status'] in {'failed', 'succeeded', 'stopped'}, 'stop-requested': state['stopRequested']}
                require(conditions.get(result['reason'], False), 'next:reason-state')
        if operation == 'resume':
            before = next((item for item in bundle['states'] if item['stateRevision'] == request['expectedStateRevision']), None)
            require(before is not None and before['status'] == 'interrupted' and (before['activeAttempt'] is None), 'resume:before')
            require(state['status'] == 'running' and state['activeAttempt'] is None and (state['schemaVersion'] == 'ai-run-state/v1.3'), 'resume:state')
            tx_evs = [ev for ev in bundle['events'] if ev['transactionId'] == request['requestId']]
            if not tx_evs:
                tx_match = next((t for t in bundle['transactions'] if t['request']['requestId'] == request['requestId']), None)
                if tx_match:
                    tx_evs = [event_by_sequence[s] for s in tx_match['eventSequences'] if s in event_by_sequence]
            resumed_evs = [ev for ev in tx_evs if ev['type'] == 'interrupt-resumed' and ev['status'] == 'running' and (len(ev['evidence']) == 1)]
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
                        require(len(tx_evs) == 1 and tx_evs[0]['type'] == 'attempt-failed' and (tx_evs[0]['status'] == 'running'), 'submit:repair-event')
                        active_after = state['activeAttempt'] or {}
                        require(active_after.get('attempt') == payload['attempt'] + 1, 'submit:repair-attempt')
                        require(active_after.get('inputSha256') == attempt_hash_v2(active_after), 'submit:repair-input')
                    elif state['status'] == 'running':
                        require(state['error'] is None, 'submit:repair-error')
                        require(len(tx_evs) == 1 and tx_evs[0]['type'] == 'attempt-failed' and (tx_evs[0]['status'] == 'running'), 'submit:repair-event')
                        active_after = state['activeAttempt'] or {}
                        require(active_after.get('stageId') == payload['stageId'] and active_after.get('attempt') == payload['attempt'] + 1, 'submit:repair-attempt')
                        require(active_after.get('inputSha256') == attempt_hash(active_after), 'submit:repair-input')
                        got_task = result.get('task')
                        require(isinstance(got_task, dict) and all((got_task.get(k) == active_after.get(k) for k in ('stageId', 'attempt', 'action', 'inputSha256', 'artifacts'))), 'submit:repair-task')
                    elif state['status'] == 'failed':
                        require(state['activeAttempt'] is None, 'submit:repair-active')
                        require(isinstance(state.get('error'), dict) and state['error'].get('code') == 'GATE_FAILED', 'submit:repair-error')
                        require(len(tx_evs) == 1 and tx_evs[0]['type'] == 'failed' and (tx_evs[0]['status'] == 'failed'), 'submit:repair-event')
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
        require(receipt['requestSha256'] == digest({k: v for (k, v) in request.items() if k != 'requestId'}), 'transaction:hash')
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
        event['eventSha256'] = digest({k: v for (k, v) in event.items() if k != 'eventSha256'})
        result['events'].append(event)
    elif operation == 'conflicting-receipt':
        receipt = copy.deepcopy(result['transactions'][0])
        receipt['request']['payload']['parameters']['seed'] = 999
        receipt['requestSha256'] = digest({k: v for (k, v) in receipt['request'].items() if k != 'requestId'})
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

import argparse

import sys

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
    cases.extend([('S34', 'state.schema.json', dict(state('v1.3'), status='interrupted'), True), ('S35', 'state.schema.json', dict(state('v1.3'), status='waiting-children'), True), ('S36', 'state.schema.json', dict(state('v1.2'), status='interrupted'), False), ('S37', 'state.schema.json', dict(state('v1.1'), status='waiting-children'), False), ('S38', 'event.schema.json', dict(event('v1.3', 'interrupt-raised'), status='interrupted'), True), ('S39', 'event.schema.json', dict(event('v1.3', 'interrupt-raised'), status='running'), False), ('S40', 'event.schema.json', dict(event('v1.2', 'superstep-started'), status='running'), False), ('S41', 'event.schema.json', dict(event('v1.3', 'children-scheduled'), status='waiting-children'), True), ('S42', 'event.schema.json', dict(event('v1.1', 'children-settled'), status='running'), False), ('S43', 'protocol.schema.json', resume_req('v1.4'), True), ('S44', 'protocol.schema.json', resume_req('v1.3'), False), ('S45', 'protocol.schema.json', resume_req('v1.4', payload={'interruptId': 'int-1', 'actor': 'human-1'}), False), ('S46', 'protocol.schema.json', resume_req('v1.4', payload={'interruptId': 'int-1', 'decision': {}, 'actor': 'human-1', 'to': 'X'}), False), ('S47', 'protocol.schema.json', resume_req('v1.4', rev='bad'), False), ('S48', 'protocol.schema.json', resume_resp(), True), ('S49', 'protocol.schema.json', resume_resp(extra_result={'reason': 'claimed'}), False), ('S50', 'protocol.schema.json', resume_resp(st_status='prepared'), False), ('S51', 'protocol.schema.json', status_bad_task, False), ('S52', 'protocol.schema.json', stop_bad_reason, False), ('S53', 'protocol.schema.json', unknown_op, False), ('S54', 'run-lock.schema.json', base_lock('v1.5', sel_extra={'embeddedParent': ep_formal}, exec_extra={'resourceIsolation': iso_formal, 'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}, stage_extra={'acl': acl_formal}), True), ('S55', 'run-lock.schema.json', base_lock('v1.5', sel_extra={'x-embeddedParent': ep_formal}, exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}), False), ('S56', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'resourceIsolation': iso_formal, 'x-resourceIsolation': iso_formal, 'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}), False), ('S57', 'run-lock.schema.json', base_lock('v1.5', sel_extra={'embeddedParent': {'kind': 'workflow', 'id': 'p'}}, exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}), False), ('S58', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'graphHashKind': 'ai-expanded-graph/unknown', 'expandedGraphSha256': lock_hash}), False), ('S59', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': None}), False), ('S60', 'run-lock.schema.json', base_lock('v1.4', sel_extra={'embeddedParent': ep_formal}), False), ('S61', 'run-lock.schema.json', base_lock('v1.4', exec_extra={'graphHashKind': 'ai-expanded-graph/v1'}), False), ('S62', 'run-lock.schema.json', base_lock('v1.2', stage_extra={'acl': acl_formal}), False), ('S63', 'protocol.schema.json', next_ok_with_task(dict(task_base, roleTools=['repo-read'])), True), ('S64', 'protocol.schema.json', next_ok_with_task(dict(task_base, roleTools=['repo-read'], **{'x-roleTools': ['repo-read']})), False), ('S65', 'platform-descriptor.schema.json', {'schema': 'ai-platform-descriptor/v2', 'platformId': 'codex', 'protocols': ['ai-run-protocol/v1.3', 'ai-run-protocol/v1.4', 'ai-run-protocol/v2'], 'operations': ['prepare', 'resume'], 'actions': {'prompt': {'supported': True}}}, True), ('S66', 'platform-descriptor.schema.json', {'schema': 'ai-platform-descriptor/v2', 'platformId': 'codex', 'protocols': ['ai-run-protocol/v9.9'], 'operations': ['prepare'], 'actions': {'prompt': {'supported': True}}}, False), ('S67', 'error-envelope.schema.json', {'schemaVersion': 'ai-run-error/v2.1', 'requestId': 'req-1', 'runId': None, 'operation': 'resume', 'phase': 'request', 'code': 'INVALID_REQUEST', 'message': 'bad', 'retryable': False, 'outcome': 'known'}, True), ('S68', 'error-envelope.schema.json', {'schemaVersion': 'ai-run-error/v2.1', 'requestId': 'req-1', 'runId': None, 'operation': 'bogus-op', 'phase': 'request', 'code': 'INVALID_REQUEST', 'message': 'bad', 'retryable': False, 'outcome': 'known'}, False)])
    results = []
    for (identifier, kind, document, expected) in cases:
        errors = [error.message for error in checks[kind].iter_errors(document)]
        results.append({'id': identifier, 'kind': 'extension-and-version-1.2-boundary', 'expectedValid': expected, 'passed': (not errors) == expected, 'errors': errors[:4]})
    for (idx, ver) in enumerate(('ai-run-lock/v1.3', 'ai-run-lock/v1.4', 'ai-run-lock/v1.5'), start=69):
        rec = {'schemaVersion': ver}
        got = history_classification(rec)
        results.append({'id': f'S{idx}', 'kind': 'historical-read-only-classification', 'expectedValid': True, 'passed': got == 'new-contract-requires-validation', 'errors': [] if got == 'new-contract-requires-validation' else [got]})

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
    s02_cases = [('S72', 'state.schema.json', dict(state('v1.3'), status='running', activeAttempt=s72_attempt), True), ('S73', 'run-lock.schema.json', base_lock('v1.5', exec_extra={'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_hash}, stage_extra={'skippableFastGates': ['output-check']}), True), ('S74', 'run-lock.schema.json', base_lock('v1.4', stage_extra={'skippableFastGates': ['output-check']}), False), ('S75', 'protocol.schema.json', dict(prepare_entry(version='1.0.0'), schemaVersion='ai-run-protocol/v1.5', payload=dict(prepare_entry(version='1.0.0')['payload'], graphHashKind='ai-expanded-graph/v2')), True), ('S76', 'protocol.schema.json', dict(prepare_entry(version='1.0.0'), schemaVersion='ai-run-protocol/v1.3', payload=dict(prepare_entry(version='1.0.0')['payload'], graphHashKind='ai-expanded-graph/v2')), False), ('S77', 'protocol.schema.json', submit_v15(True, st_status='running'), True), ('S78', 'protocol.schema.json', submit_v15(True, st_status='running', extra={'x-extra': 1}), False), ('S79', 'protocol.schema.json', dict(envelope('v1.4', 'response', 'submit'), ok=True, result={'lockSha256': lock_hash, 'state': dict(state('v1.3'), status='running'), 'accepted': True, 'x-extra': 1}), True), ('S80', 'protocol.schema.json', submit_v15(False, st_status='running', reason='repair', task_val=s80_task), True), ('S81', 'protocol.schema.json', submit_v15(False, st_status='failed', reason='repair', task_val=None, err_val=gate_err), True), ('S82', 'protocol.schema.json', submit_v15(False, st_status='failed', err_val=gate_err), True), ('S83', 'platform-descriptor.schema.json', {'schema': 'ai-platform-descriptor/v2', 'platformId': 'codex', 'protocols': ['ai-run-protocol/v1.5'], 'operations': ['prepare'], 'actions': {'prompt': {'supported': True}}}, True)]
    for (identifier, kind, document, expected) in s02_cases:
        errs = [error.message for error in checks[kind].iter_errors(document)]
        results.append({'id': identifier, 'kind': 's02-v15-and-optional-fields', 'expectedValid': expected, 'passed': (not errs) == expected, 'errors': errs[:4]})

    def _build_repair_bundle(exhausted=False):
        b = example_bundle()
        seed = strict_load(ROOT / 'examples' / 'valid-scenario.json')
        lock = b['lock']
        lock['schemaVersion'] = 'ai-run-lock/v1.5'
        lock['execution']['graphHashKind'] = 'ai-expanded-graph/v1'
        lock['execution']['expandedGraphSha256'] = digest({'kind': 'ai-expanded-graph/v1'})
        lock_hash_r = digest(lock)
        snap = lock['input']['snapshotSha256']
        ah = digest({'initialInputSha256': snap, 'artifacts': []})
        att1 = {'stageId': 'draft', 'attempt': 1, 'action': 'prompt', 'inputSha256': ah, 'artifacts': []}
        att2 = {'stageId': 'draft', 'attempt': 2, 'action': 'prompt', 'inputSha256': ah, 'artifacts': []}
        out1 = file_record(seed['output']['path'], seed['output']['content'])
        ev1 = file_record(seed['gateEvidence']['path'], seed['gateEvidence']['content'])
        out2 = file_record('evidence/draft/2/output.json', seed['output']['content'])
        ev2 = file_record('evidence/draft/2/gate.json', seed['gateEvidence']['content'])
        sub1 = {'stageId': 'draft', 'attempt': 1, 'inputSha256': ah, 'artifacts': [], 'outputs': [out1], 'gates': [{'gateId': 'output-check', 'status': 'pass', 'inputSha256': ah, 'outputManifestSha256': digest([out1]), 'evidence': ev1}]}
        sub2 = {'stageId': 'draft', 'attempt': 2, 'inputSha256': ah, 'artifacts': [], 'outputs': [out2], 'gates': [{'gateId': 'output-check', 'status': 'pass', 'inputSha256': ah, 'outputManifestSha256': digest([out2]), 'evidence': ev2}]}
        (evs, sts) = ([], [])

        def app(ev_t, st_s, active=None, completed=None, err=None, tx='tx-0'):
            idx = len(evs)
            ev = {'schemaVersion': 'ai-run-event/v1.3', 'runId': seed['runId'], 'lockSha256': lock_hash_r, 'sequence': idx + 1, 'transactionId': tx, 'previousRevision': idx - 1 if idx else None, 'newRevision': idx, 'previousEventSha256': evs[-1]['eventSha256'] if idx else None, 'type': ev_t, 'status': st_s, 'at': seed['createdAt'], 'evidence': []}
            ev['eventSha256'] = digest(ev)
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
        (msgs, txs) = ([], [])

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
                txs.append({'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': tid, 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': req['idempotencyKey'], 'requestSha256': digest({k: v for (k, v) in req.items() if k != 'requestId'}), 'request': copy.deepcopy(req), 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [e['sequence'] for e in evs if e['transactionId'] == tid], 'response': copy.deepcopy(resp)})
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
        errs = validate_bundle(_build_repair_bundle(exhausted=exh), checks)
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
    checks = validators()
    results = []
    bundles = [example_bundle(), example_bundle(stopped=True, graph_lock=True)]
    for (index, bundle) in enumerate(bundles):
        errors = validate_bundle(bundle, checks)
        results.append({'id': 'P0' + str(index + 1), 'kind': 'static-positive', 'passed': not errors, 'errors': errors})
    for case in strict_load(ROOT / 'examples' / 'negative-cases.json'):
        errors = validate_bundle(mutate(bundles[0], case), checks)
        results.append({'id': case['id'], 'description': case['description'], 'kind': 'static-negative', 'passed': any((error.startswith(case['expect']) for error in errors)), 'expectedPrefix': case['expect'], 'errors': errors})
    vectors = [({'z': 1, 'a': [True, None, 'x']}, b'{"a":[true,null,"x"],"z":1}'), ({'é': '中', 'a': -0}, '{"a":0,"é":"中"}'.encode('utf-8')), ({'x': '\n\t"\\'}, b'{"x":"\\n\\t\\"\\\\"}')]
    for (index, (value, expected)) in enumerate(vectors):
        results.append({'id': 'H0' + str(index + 1), 'kind': 'canonical-vector', 'passed': canonical_bytes(value) == expected})
    for (index, value) in enumerate([1.5, float('nan'), '\ud800', SAFE_INTEGER + 1]):
        rejected = False
        try:
            canonical_bytes(value)
        except (ValueError, UnicodeError):
            rejected = True
        results.append({'id': 'H1' + str(index), 'kind': 'canonical-rejection', 'passed': rejected})
    for (index, value) in enumerate(['{"x":1,"x":2}', '{"x":1e2}', '{"x":NaN}', '\ufeff{"x":1}']):
        rejected = False
        try:
            strict_loads(value)
        except ValueError:
            rejected = True
        results.append({'id': 'J0' + str(index), 'kind': 'strict-json-rejection', 'passed': rejected})
    replay = copy.deepcopy(bundles[0])
    replay['transactions'].append(copy.deepcopy(replay['transactions'][0]))
    replay_errors = validate_bundle(replay, checks)
    results.append({'id': 'P03', 'kind': 'static-identical-receipt-replay', 'passed': not replay_errors, 'errors': replay_errors})
    history = [({'schemaVersion': 'ai-run-lock/v1', 'status': 'prepared'}, 'historical-v1-read-only-information-insufficient'), ({'schemaVersion': 'ai-run-lock/v1.2'}, 'new-contract-requires-validation'), ({'schema': 'ai-run-lock/v1', 'recordType': 'maintenance'}, 'maintenance-not-executable'), ({'schemaVersion': 'unrecognized'}, 'unsupported-read-only'), ({'Schema': 'ai-maintenance-run-lock/v1', 'Agent': None, 'Workflow': None, 'WorkflowExecutionStarted': False}, 'maintenance-not-executable')]
    for (index, (record, expected)) in enumerate(history):
        before = copy.deepcopy(record)
        results.append({'id': 'V0' + str(index), 'kind': 'historical-read-only-classification', 'passed': history_classification(record) == expected and record == before})
    results.extend(contract_extension_cases(checks))

    def _extra_bundle_interrupt():
        seed = strict_load(ROOT / 'examples' / 'valid-scenario.json')
        lock_sha = 'd' * 64
        ini_f = file_record(seed['input']['path'], seed['input']['content'])
        inputs = {'parameters': seed['parameters'], 'parametersSha256': digest(seed['parameters']), 'files': [ini_f], 'manifestSha256': digest([ini_f])}
        inputs['snapshotSha256'] = digest({k: inputs[k] for k in ('parametersSha256', 'manifestSha256')})
        lock = {'schemaVersion': 'ai-run-lock/v1.5', 'recordType': 'execution', 'runId': seed['runId'], 'parentRunId': None, 'platform': 'codex', 'createdAt': seed['createdAt'], 'runRoot': 'C:/contract-fixture/codex/runtime/runs/' + seed['runId'], 'canonicalization': 'sha256-cjson-safe-v1', 'selection': {'agent': None, 'workflow': 'workflow:example-workflow', 'runner': 'runner:wf-runner', 'environment': []}, 'resources': [{'kind': 'workflow', 'id': 'example-workflow', 'sha256': 'c' * 64}, {'kind': 'runner', 'id': 'wf-runner', 'sha256': 'c' * 64}, {'kind': 'contracts', 'id': 'runtime-contracts', 'sha256': 'c' * 64}], 'input': inputs, 'execution': {'maxParallel': 1, 'resume': False, 'graphHashKind': 'ai-expanded-graph/v2', 'expandedGraphSha256': lock_sha, 'stages': [{'id': 'draft', 'action': 'prompt', 'dependsOn': [], 'requiredGates': []}]}}
        lh = digest(lock)
        ev_file = file_record('evidence/interrupts/' + 'e' * 64 + '.json', canonical_bytes({'schema': 'ai-run-interrupt-raised/v1'}).decode('utf-8'))
        dec_file = file_record('evidence/interrupts/' + 'f' * 64 + '.json', canonical_bytes({'schema': 'ai-run-interrupt-decision/v1'}).decode('utf-8'))
        (evs, sts) = ([], [])

        def app(etype, status, txid, evs_ref=None):
            idx = len(evs)
            ev = {'schemaVersion': 'ai-run-event/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'sequence': idx + 1, 'transactionId': txid, 'previousRevision': idx - 1 if idx else None, 'newRevision': idx, 'previousEventSha256': evs[-1]['eventSha256'] if idx else None, 'type': etype, 'status': status, 'at': seed['createdAt'], 'evidence': evs_ref or []}
            ev['eventSha256'] = digest(ev)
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
        txs = [{'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-0', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kp-0', 'requestSha256': digest({k: v for (k, v) in r_prep.items() if k != 'requestId'}), 'request': r_prep, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [1], 'response': p_resp}, {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-2', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kr-2', 'requestSha256': digest({k: v for (k, v) in r_res.items() if k != 'requestId'}), 'request': r_res, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [3], 'response': res_resp}, {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-3', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kn-3', 'requestSha256': digest({k: v for (k, v) in r_nxt.items() if k != 'requestId'}), 'request': r_nxt, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [], 'response': nxt_resp}]
        txs.append(copy.deepcopy(txs[1]))
        return {'lock': lock, 'events': evs, 'states': sts, 'messages': [r_prep, p_resp, r_nxt, nxt_resp, r_res, res_resp], 'transactions': txs}

    def _extra_bundle_children():
        b = _extra_bundle_interrupt()
        lh = b['states'][0]['lockSha256']
        seed = strict_load(ROOT / 'examples' / 'valid-scenario.json')
        cf = file_record('evidence/children/' + '1' * 64 + '.json', canonical_bytes({'schema': 'ai-run-children-scheduled/v1'}).decode('utf-8'))
        sf = file_record('evidence/channels/' + '2' * 64 + '.json', canonical_bytes({'schema': 'ai-run-channel-snapshot/v1'}).decode('utf-8'))
        (evs, sts) = ([b['events'][0]], [b['states'][0]])

        def app(etype, status, txid, evs_ref=None):
            idx = len(evs)
            ev = {'schemaVersion': 'ai-run-event/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'sequence': idx + 1, 'transactionId': txid, 'previousRevision': idx - 1 if idx else None, 'newRevision': idx, 'previousEventSha256': evs[-1]['eventSha256'] if idx else None, 'type': etype, 'status': status, 'at': seed['createdAt'], 'evidence': evs_ref or []}
            ev['eventSha256'] = digest(ev)
            evs.append(ev)
            sts.append({'schemaVersion': 'ai-run-state/v1.3', 'runId': seed['runId'], 'lockSha256': lh, 'stateRevision': idx, 'lastEventSequence': idx + 1, 'lastEventSha256': ev['eventSha256'], 'status': status, 'outcome': 'known', 'stopRequested': False, 'activeAttempt': None, 'completed': [], 'managedProcesses': [], 'finalOutput': [], 'error': None, 'updatedAt': seed['createdAt']})
        app('superstep-started', 'running', 'tx-1', [])
        app('children-scheduled', 'waiting-children', 'tx-1', [cf])
        app('children-settled', 'running', 'tx-2', [])
        app('superstep-completed', 'running', 'tx-2', [sf])
        (r_prep, p_resp) = (b['messages'][0], b['messages'][1])
        r_nxt = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'request', 'requestId': 'tx-1', 'operation': 'next', 'runId': seed['runId'], 'idempotencyKey': 'kn-1', 'expectedStateRevision': 0, 'payload': {}}
        nxt_resp = {'schemaVersion': 'ai-run-protocol/v1.4', 'kind': 'response', 'requestId': 'tx-1', 'operation': 'next', 'runId': seed['runId'], 'ok': True, 'result': {'lockSha256': lh, 'state': copy.deepcopy(sts[2]), 'task': None, 'reason': 'waiting'}}
        txs = [b['transactions'][0], {'schemaVersion': 'ai-run-transaction/v1.1', 'transactionId': 'tx-1', 'platform': 'codex', 'runId': seed['runId'], 'idempotencyKey': 'kn-1', 'requestSha256': digest({k: v for (k, v) in r_nxt.items() if k != 'requestId'}), 'request': r_nxt, 'phase': 'committed', 'effectBoundaryCrossed': False, 'eventSequences': [2, 3], 'response': nxt_resp}]
        return {'lock': b['lock'], 'events': evs, 'states': sts, 'messages': [r_prep, p_resp, r_nxt, nxt_resp], 'transactions': txs}
    extra_bundles = [_extra_bundle_interrupt(), _extra_bundle_children()]
    for (idx, eb) in enumerate(extra_bundles, start=1):
        eb_errs = validate_bundle(eb, checks)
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
