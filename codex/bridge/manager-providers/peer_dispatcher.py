"""A platform-owned peer protocol driver. Missing authored output is never fabricated."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
import time


def _repo_root():
    markers = ('tool', 'agent', 'software')
    env_root = os.environ.get('AI_ROOT')
    if env_root:
        candidate = Path(env_root).expanduser().resolve()
        if all((candidate / marker).is_dir() for marker in markers):
            return candidate
        raise ValueError('ROOT_UNRESOLVED')
    here = Path(__file__).resolve().parent
    for _ in range(7):
        if all((here / marker).is_dir() for marker in markers):
            return here
        if here.parent == here:
            break
        here = here.parent
    raise ValueError('ROOT_UNRESOLVED')


def _anchored(value):
    if (not isinstance(value, str) or not value or value != value.strip()
            or PureWindowsPath(value).drive or value.startswith("~")
            or any(c in value for c in ("\\", "$", "{", "}", "<", ">", "%", ":", "\x00", "\r", "\n"))
            or any(part in ("", ".", "..") for part in value.split("/"))):
        raise ValueError("invalid repository-relative config path")
    candidate = _repo_root() / value
    if candidate.resolve() != candidate:
        raise ValueError("redirected config path")
    return candidate


class Dispatcher:
    def __init__(self, options):
        self.config_path = Path(__file__).with_name('dispatcher-config.json')
        self.config = json.loads(self.config_path.read_text(encoding='utf-8-sig'))
        self.runner_config_path = _anchored(self.config['runnerConfig'])
        bridge = self.config_path.resolve().parents[1]
        if self.runner_config_path.parent != bridge or bridge.name != 'bridge':
            raise ValueError('runner config belongs to another platform')
        self.runner_config = json.loads(self.runner_config_path.read_text(encoding='utf-8-sig'))
        platform = bridge.parent
        if (self.runner_config.get('platform') != platform.name
                or _anchored(self.runner_config['platformRoot']) != platform):
            raise ValueError('platform mismatch')
        if options.get('configPath'):
            alternative = Path(options['configPath']).resolve()
            if alternative != self.runner_config_path and platform / 'runtime' not in alternative.parents:
                raise ValueError('probe config belongs to another platform')
            candidate = json.loads(alternative.read_text(encoding='utf-8-sig'))
            if any(candidate.get(key) != self.runner_config.get(key) for key in ('platform','platformRoot','toolRoot','agentRoot','softwareRoot','runner','contracts','scannerRelease','executionBackend','environmentManifest')):
                raise ValueError('probe config changes execution or release identity')
            self.runner_config_path = alternative; self.runner_config = candidate
        self.calls_log = Path(options['callsLog']).resolve()
        runtime = platform / 'runtime'
        if (runtime.resolve() != runtime or runtime not in self.calls_log.parents
                or runtime not in _anchored(self.runner_config['runsRoot']).parents
                or (self.runner_config.get('peerContentRoot') and
                    runtime not in _anchored(self.runner_config['peerContentRoot']).parents)):
            raise ValueError('peer path outside platform runtime')

    def request(self, body):
        root = _anchored(self.runner_config['platformRoot']) / 'runtime' / 'maintenance' / 'manager-peer'
        root.mkdir(parents=True, exist_ok=True)
        # AUD-D-009: requestId becomes a filename below; anything outside this flat
        # namespace (path separators, dot segments) would write outside manager-peer.
        request_id = body.get('requestId')
        if not isinstance(request_id, str) or not re.fullmatch(r'[A-Za-z0-9._-]{1,180}', request_id):
            raise ValueError('PEER_REQUEST_ID_INVALID')
        request_path = root / (request_id + '.json')
        request_path.write_text(json.dumps(body), encoding='utf-8')
        result = subprocess.run([sys.executable, '-B', str(_anchored(self.runner_config['runner']) / 'cli.py'), '--config', str(self.runner_config_path), '--request', str(request_path)], capture_output=True, timeout=600)
        lines = result.stdout.decode('utf-8', 'replace').strip().splitlines()
        return json.loads(lines[-1])

    def _parameters(self, peer, record):
        # The maintenance peer has a different input schema from the expert pipelines.
        agent = self.runner_config['agentRoot'] + '/' + peer['id'] + '/manifest.json'
        manifest = json.loads(_anchored(agent).read_text(encoding='utf-8-sig'))
        if manifest.get('runnerWorkflow') == 'mastermind-peer-task':
            return {'brief': record['brief'], 'engagementId': 'PEER-' + record['sequence'],
                    'targets': [self.runner_config['agentRoot']]}
        return {'objective': record['brief'], 'brief': record['brief']}

    def _gate_entries(self, child_root, task, outputs):
        """Bind the attempt and output manifest. The runner executes process gates on submit."""
        plan = json.loads((child_root / 'plan.json').read_text(encoding='utf-8'))
        gate_defs = plan.get('gateDefinitions') or {}
        stage = next(row for row in plan['stages'] if row['id'] == task['stageId'])
        stage_gates = stage.get('gates') or []
        if not stage_gates:
            return []
        runner_dir = _anchored(self.runner_config['runner'])
        if str(runner_dir) not in sys.path:
            sys.path.insert(0, str(runner_dir))
        from runtime_core import Contracts
        from gate_exec import EXECUTOR_VERSION
        contracts = Contracts(_anchored(self.runner_config['contracts']),
                              _anchored(self.runner_config['scannerRelease']))
        manifest_sha = contracts.hash(outputs)
        prefix = 'evidence/%s/%s/' % (task['stageId'], task['attempt'])
        entries = []
        for gate_id in stage_gates:
            decl = gate_defs.get(gate_id) or {}
            gtype = decl.get('type')
            if gtype == 'process':
                evidence = {'schema': 'ai-gate-evidence/v1', 'gateId': gate_id, 'type': 'process',
                            'status': 'pass', 'executorVersion': EXECUTOR_VERSION}
                relative = prefix + '_gates/' + gate_id + '.json'
                target = child_root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                data = (json.dumps(evidence, ensure_ascii=False, indent=1) + '\n').encode('utf-8')
                target.write_bytes(data)
                ref = {'path': relative, 'sha256': hashlib.sha256(data).hexdigest(),
                       'size': len(data)}
            elif gtype == 'output-schema':
                ref = outputs[0]
            else:
                raise ValueError('Unsupported peer gate: ' + gate_id)
            entries.append({'gateId': gate_id, 'status': 'pass',
                            'inputSha256': task['inputSha256'],
                            'outputManifestSha256': manifest_sha, 'evidence': ref})
        return entries

    def dispatch(self, record):
        children = []
        probe = record.get('mode') == 'callable-probe'
        for peer in record['peers']:
            child_id = record['sequence'] + '-' + peer['id']
            if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,140}', child_id)
                    or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', peer['id'])):
                raise ValueError('PEER_REQUEST_ID_INVALID')
            child_root = _anchored(self.runner_config['runsRoot']) / child_id
            base = {'peerId': peer['id'], 'peerVersion': peer['version'], 'childRunId': child_id, 'requestSha256': record['requestSha256']}
            request = {
                'schemaVersion': 'ai-run-protocol/v1.2', 'kind': 'request', 'operation': 'prepare',
                'runId': child_id, 'requestId': 'prepare-' + child_id, 'idempotencyKey': 'prepare-' + child_id,
                'payload': {
                    'platform': self.runner_config['platform'], 'parentRunId': record['parentRunId'],
                    'target': {'mode': 'agent', 'id': peer['id'], 'version': peer['version']},
                    'parameters': self._parameters(peer, record), 'inputSources': [],
                    'rigor': record.get('rigor', 'balanced'),
                },
            }
            prepared = self.request(request)
            if not prepared.get('ok'):
                children.append({**base, 'status': 'rejected', 'reason': prepared.get('error', {})}); continue
            if probe:
                state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                stamp = str(time.time_ns())
                request = {'schemaVersion': 'ai-run-protocol/v1.1', 'kind': 'request', 'runId': child_id, 'expectedStateRevision': state['stateRevision'], 'payload': {}}
                answer = self.request({**request, 'operation': 'next', 'requestId': 'next-' + stamp, 'idempotencyKey': 'next-' + stamp})
                task = answer.get('result', {}).get('task') or {}
                state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                stopped = self.request({**request, 'operation': 'stop', 'requestId': 'stop-' + stamp, 'idempotencyKey': 'stop-' + stamp, 'expectedStateRevision': state['stateRevision'], 'payload': {'reason': 'Callable probe ended without business submission'}})
                state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                claimed = answer.get('ok') is True and bool(task.get('stageId'))
                stop_ok = stopped.get('ok') is True and state['status'] in ('stopped', 'cancelled')
                children.append({**base, 'status': 'callable' if claimed and stop_ok else 'failed', 'prepareOk': True, 'claimReached': claimed, 'stopOk': stop_ok, 'stageId': task.get('stageId'), 'businessExecuted': False})
                continue
            claimed = False
            for _ in range(30):
                state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                # A successful protocol response may report terminal failure (e.g. exhausted repair).
                if state['status'] in ('failed', 'stopped', 'cancelled'):
                    children.append({**base, 'status': 'failed', 'claimReached': claimed,
                                     'reason': state.get('error') or 'Child ' + state['status']})
                    break
                if state['status'] == 'succeeded':
                    output = state['finalOutput']
                    if isinstance(output, str):
                        output = json.loads((child_root / output).read_text(encoding='utf-8'))
                    encoded = json.dumps(output, sort_keys=True, ensure_ascii=False).encode()
                    children.append({**base, 'status': 'completed', 'claimReached': claimed,
                                     'resultSha256': hashlib.sha256(encoded).hexdigest()})
                    break
                stamp = str(time.time_ns())
                next_request = {'schemaVersion': 'ai-run-protocol/v1.1', 'kind': 'request', 'operation': 'next', 'runId': child_id, 'requestId': 'next-' + stamp, 'idempotencyKey': 'next-' + stamp, 'expectedStateRevision': state['stateRevision'], 'payload': {}}
                answer = self.request(next_request)
                task = answer.get('result', {}).get('task') or {}
                if answer.get('ok') and task.get('stageId'):
                    claimed = True
                # A scoped parent directory takes precedence over shared authored content.
                content = self.runner_config['peerContentRoot']
                scoped = content + '/' + record['parentRunId']
                if _anchored(scoped).is_dir():
                    content = scoped
                source = _anchored(content + '/' + peer['id'] + '/' + str(task.get('stageId')) + '.json')
                if not answer.get('ok') or not task.get('stageId') or not source.is_file():
                    state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                    stopped = self.request({**next_request, 'operation': 'stop', 'requestId': 'stop-' + stamp, 'idempotencyKey': 'stop-' + stamp, 'expectedStateRevision': state['stateRevision'], 'payload': {'reason': 'Awaiting authored business content; onboarding does not fabricate it'}})
                    pending = answer.get('ok') is True and bool(task.get('stageId')) and stopped.get('ok') is True
                    # Direct onboarding reports pending content. The engine requires a terminal
                    # child status once the child has been stopped.
                    pending_direct = pending and 'agent' not in record
                    failure = {**base, 'status': 'awaiting-input' if pending_direct else 'failed',
                               'reason': 'authored business output required' if pending else
                                         answer.get('error') or 'peer protocol failed',
                               'claimReached': claimed,
                               'stopOk': stopped.get('ok') is True, 'businessExecuted': False}
                    if not failure['stopOk']:
                        failure['stopError'] = stopped.get('error', {})
                    children.append(failure)
                    break
                data = source.read_bytes()
                relative_output = 'evidence/%s/%s/output.json' % (task['stageId'], task['attempt'])
                path = child_root / relative_output; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
                outputs = [{'path': relative_output, 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}]
                gate_entries = self._gate_entries(child_root, task, outputs)
                state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                submitted = self.request({**next_request, 'operation': 'submit', 'requestId': 'submit-' + stamp, 'idempotencyKey': 'submit-' + stamp, 'expectedStateRevision': state['stateRevision'], 'payload': {'stageId': task['stageId'], 'attempt': task['attempt'], 'inputSha256': task['inputSha256'], 'artifacts': task.get('artifacts', []), 'outputs': outputs, 'gates': gate_entries}})
                if not submitted.get('ok'):
                    state = json.loads((child_root / 'state.json').read_text(encoding='utf-8'))
                    failure = {**base, 'status': 'failed', 'claimReached': claimed,
                               'reason': submitted.get('error', {})}
                    if state.get('status') not in ('succeeded', 'failed', 'stopped', 'cancelled'):
                        stopped = self.request({**next_request, 'operation': 'stop', 'requestId': 'stop-' + stamp,
                                      'idempotencyKey': 'stop-' + stamp,
                                      'expectedStateRevision': state['stateRevision'],
                                      'payload': {'reason': 'Peer stage submit rejected: ' + str(task.get('stageId'))}})
                        failure['stopOk'] = stopped.get('ok') is True
                        if not failure['stopOk']:
                            failure['stopError'] = stopped.get('error', {})
                    children.append(failure)
                    break
            else:
                children.append({**base, 'status': 'timeout'})
        result = {'children': children, 'status': ('callable' if probe else 'completed') if children and all(c['status'] == ('callable' if probe else 'completed') for c in children) else 'partial', 'dispatcherVersion': 'architecture-manager-peer/0.5.6', 'proofScope': 'prepare-claim-stop' if probe else 'business-execution', 'businessExecuted': not probe and bool(children) and all(c['status'] == 'completed' for c in children)}
        self.calls_log.parent.mkdir(parents=True, exist_ok=True)
        with self.calls_log.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'parentRunId': record['parentRunId'], 'requestSha256': record['requestSha256'], 'result': result}) + '\n')
        return result


def create(options):
    return Dispatcher(options)
