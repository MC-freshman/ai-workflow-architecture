# -*- coding: utf-8 -*-

import copy
import datetime as _datetime_mod
import hashlib
import hmac
import json
import os
from pathlib import Path
import software_gate
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

CONSENT_ASSERTION_SCHEME = 'hmac-sha256/v1'


def _canonical_json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def sign_consent_assertion(mode, key_id, secret, payload, expires_at):
    """Build HMAC-SHA256 consentAssertion aligned byte-for-byte with software/_connector/connector.py (S-15b)."""
    req_sha = hashlib.sha256(_canonical_json_bytes(payload)).hexdigest()
    if mode == 'call':
        signing_input = '\n'.join([
            CONSENT_ASSERTION_SCHEME, 'call', key_id,
            str(payload['softwareId']), str(payload['capability']), str(payload['profile']),
            req_sha, expires_at,
        ]).encode('utf-8')
    else:
        signing_input = '\n'.join([
            CONSENT_ASSERTION_SCHEME, 'session', key_id,
            str(payload['operation']), str(payload['sessionKey']), str(payload['softwareId']), str(payload['profile']),
            req_sha, expires_at,
        ]).encode('utf-8')
    mac = hmac.new(secret.encode('utf-8'), signing_input, hashlib.sha256).hexdigest()
    return {
        'scheme': CONSENT_ASSERTION_SCHEME,
        'keyId': key_id,
        'expiresAt': expires_at,
        'requestSha256': req_sha,
        'mac': mac,
    }

class _EngineSoftwareMixin:

    SOFTWARE_CALLS_ROOT = 'evidence/software-calls'

    def _software_paths(self):
        for key in ('softwareRoot', 'softwareGateway', 'softwareGatewayConfig'):
            if not self.config.get(key):
                raise Rejected('CAPABILITY_UNAVAILABLE', 'a software-call needs the platform to declare config.' + key)
        gateway = unlinked(self.config['softwareGateway'])
        if not gateway.is_file():
            raise Rejected('CAPABILITY_UNAVAILABLE', 'config.softwareGateway names no program: ' + str(gateway))
        return (unlinked(self.config['softwareRoot']), gateway)

    def _gateway_argv(self, store):
        """The gateway is a separate program, so a wrong capability claim cannot hide inside the
        engine. Its evidence root is pointed at this run; its lock root stays platform-wide,
        because that is the only way two runs of one platform can collide."""
        (root, gateway) = self._software_paths()
        interpreter = (self.config.get('interpreters') or {}).get(gateway.suffix.lower())
        if not interpreter:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'the platform config declares no interpreter for the gateway program (config.interpreters.' + gateway.suffix.lower() + '); the runner will not guess one')
        from cli import _repo_root
        repo = _repo_root()

        def _relative(value):
            try:
                return Path(value).resolve().relative_to(repo).as_posix()
            except ValueError:
                return str(value)
        config = dict(self.c.read(self.config['softwareGatewayConfig']))
        config['softwareRoot'] = _relative(root)
        config['evidenceRoot'] = _relative(store.root / self.SOFTWARE_CALLS_ROOT)
        path = store.root / 'software-gateway.json'
        write_bytes(path, json.dumps(config, ensure_ascii=False, indent=1).encode('utf-8') + b'\n')
        return [str(interpreter), '-B', str(gateway), '--config', str(path)]

    def _gateway_message(self, store, message):
        import subprocess
        process = subprocess.run(self._gateway_argv(store), input=json.dumps(message, ensure_ascii=False).encode('utf-8'), capture_output=True, timeout=180, env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'))
        lines = [line for line in process.stdout.decode('utf-8', 'replace').splitlines() if line.startswith('{')]
        if not lines:
            raise Rejected('SOFTWARE_CALL_FAILED', 'the software gateway answered without a protocol document: ' + (process.stdout + process.stderr).decode('utf-8', 'replace')[-400:])
        return json.loads(lines[-1])

    def _gateway_refusal(self, action, software_id, answer):
        error = answer.get('error') or {}
        raise Rejected(error.get('code', 'SOFTWARE_CALL_FAILED'), 'the software gateway refused to ' + action + ' ' + software_id + ': ' + str(error.get('message')) + ' ' + json.dumps(error.get('named') or {}, sort_keys=True, ensure_ascii=False))

    def _software_resolution(self, store, plan, stage, attempt=None, ledger=None):
        """Ask the gateway what this recipe is, then read what it promises, then run the chain.

        The inventory round trip is pure file resolution on the gateway side: no body is started
        here, so prepare can judge a software plan without touching any of the software at all.
        """
        (root, _) = self._software_paths()
        call = dict(stage['softwareCall'], stageId=stage['id'])
        call['attempt'] = (attempt or {}).get('attempt', 1)
        call['inputSha256'] = (attempt or {}).get('inputSha256')
        pinned = ((plan['manifest'].get('dependencies') or {}).get('software') or {}).get(call['softwareId'])
        answer = self._gateway_message(store, {'schema': 'ai-software-inventory/v1', 'softwareId': call['softwareId'], 'softwareVersion': pinned})
        if not answer.get('ok'):
            self._gateway_refusal('inventory', call['softwareId'], answer)
        version = answer['installedVersion']
        call['softwareVersion'] = version
        directory = root / call['softwareId']
        manifest = self.c.read(directory / 'manifest.json')
        capability = next((item for item in manifest['capabilities'] if item['name'] == call['capability']), None)
        grants = [grant for grant in self.config.get('softwareConsentGrants') or [] if grant.get('softwareId') == call['softwareId'] and grant.get('capability') == call['capability']]
        token = grants[-1] if grants else None
        gw_cfg = self.c.read(self.config['softwareGatewayConfig'])
        gw_profiles = gw_cfg.get('softwareProfiles') if isinstance(gw_cfg, dict) else None
        platform = {
            'softwareRoot': str(root),
            'softwareGateway': str(self.config['softwareGateway']),
            'softwareProfiles': gw_profiles,
            'legacySoftwareProfilesPresent': 'softwareProfiles' in self.config,
            'legacySoftwareProfiles': self.config.get('softwareProfiles'),
        }
        facts = {'stage': call, 'dependencies': {call['softwareId']: pinned} if pinned else {}, 'platform': platform, 'inventory': {'installedVersion': version, 'frozen': bool(answer['frozen']), 'capabilities': answer['capabilities']}, 'capability': capability, 'argumentSchema': self.c.read(relative_path(directory, capability['inputSchemaRef'])) if capability and capability.get('inputSchemaRef') else {}, 'snapshotSha256': file_hash(directory / manifest['snapshot']), 'boundary': call.get('externalBoundary'), 'consent': token, 'priorCalls': ledger or [], 'now': now()}
        return {'call': call, 'facts': facts, 'version': version, 'manifest': manifest, 'capability': capability, 'directory': directory}

    def _software_gate(self, store, resolution, label):
        """Run the chain and always keep the trail, including the step that refused."""
        trail = software_gate.Trail()
        try:
            verdict = software_gate.evaluate(resolution['facts'], self.c.hash, trail)
        finally:
            store.write('evidence/gate-chain/' + label + '.json', {'schema': 'ai-software-gate-trail/v1', 'gates': list(trail), 'chain': list(software_gate.CHAIN)})
        return (verdict, trail)

    def _execute_software(self, store, before, lock, plan, stage, active):
        """Dispatch one software-call, or say why it will not be dispatched.

        Order matters and is the same order the gate chain records: claim the call site first with
        an exclusive intent, because after that point an unclear outcome must be diagnosed, never
        retried. The gateway writes the replay anchor; the ledger is what makes a second identical
        execute answer "replayed" instead of calling the software twice.
        """
        ledger = self._software_ledger(store)
        resolution = self._software_resolution(store, plan, stage, active, ledger)
        (verdict, _) = self._software_gate(store, resolution, active['stageId'] + '-' + str(active['attempt']))
        intent = 'software-intents/' + active['stageId'] + '-' + str(active['attempt']) + '.json'
        after_refusal = False
        if (store.root / intent).exists():
            prior = store.read(intent)
            if prior.get('completed') and prior.get('requestSha256') == verdict['requestSha256']:
                return {'ok': True, 'stageId': active['stageId'], 'attempt': active['attempt'], 'replayed': True, 'sequence': prior.get('sequence'), 'evidencePath': prior.get('evidencePath'), 'result': prior.get('result')}
            if prior.get('dispatchState') == 'not-dispatched' and prior.get('requestSha256') == verdict['requestSha256']:
                after_refusal = True
            else:
                raise Rejected('UNKNOWN_OUTCOME', 'A dispatched software call is never replayed: the intent for ' + active['stageId'] + ' attempt ' + str(active['attempt']) + ' exists without a completed result, so inspect it and stop before a new run')
        if verdict['replay']:
            prior = verdict['replay']
            return {'ok': True, 'stageId': active['stageId'], 'attempt': active['attempt'], 'replayed': True, 'sequence': prior.get('sequence'), 'evidencePath': prior.get('evidencePath'), 'result': prior.get('result')}
        anchor = {'schema': 'ai-software-intent/v1', 'stageId': active['stageId'], 'attempt': active['attempt'], 'idempotencyKey': verdict['idempotencyKey'], 'requestSha256': verdict['requestSha256'], 'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'completed': False, 'dispatchState': 'dispatched-uncertain', 'at': now()}
        if after_refusal:
            store.write(intent, dict(anchor, retriedAfterRefusal=prior.get('refused') or {}), exclusive=False)
        else:
            store.write(intent, anchor, exclusive=True)
        call_msg = {'schema': 'ai-software-call/v1', 'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'arguments': resolution['call']['arguments'], 'runId': lock['runId'], 'holder': lock['runId'], 'profile': verdict['profile'], 'consented': True, 'idempotencyKey': verdict['idempotencyKey'], 'timeoutSeconds': resolution['call']['timeoutSeconds']}
        # S-15b: attach HMAC-SHA256 consentAssertion for non-auto calls when signing key is configured (never persisted in intent/evidence).
        if verdict.get('requiredConsent', 'auto') != 'auto':
            gw_cfg = self.c.read(self.config['softwareGatewayConfig'])
            signing = gw_cfg.get('consentAssertionSigning') if isinstance(gw_cfg, dict) else None
            if isinstance(signing, dict):
                key_id = signing.get('keyId')
                secret_env = signing.get('secretEnv')
                secret = os.environ.get(secret_env) if isinstance(secret_env, str) and secret_env else None
                if not secret and isinstance(self.config.get('consentAssertionSecrets'), dict):
                    secret = self.config['consentAssertionSecrets'].get(key_id)
                if isinstance(key_id, str) and key_id and isinstance(secret, str) and secret:
                    ttl = int(signing.get('ttlSeconds', 120))
                    exp_dt = _datetime_mod.datetime.now(_datetime_mod.timezone.utc) + _datetime_mod.timedelta(seconds=max(1, ttl))
                    expires_at = exp_dt.strftime('%Y-%m-%dT%H:%M:%SZ')
                    sig_payload = {
                        'softwareId': call_msg['softwareId'],
                        'softwareVersion': call_msg['softwareVersion'],
                        'capability': call_msg['capability'],
                        'arguments': call_msg['arguments'] if call_msg['arguments'] is not None else {},
                        'idempotencyKey': call_msg['idempotencyKey'],
                        'profile': call_msg['profile'],
                        'runId': call_msg['runId'],
                        'holder': call_msg['holder'],
                    }
                    call_msg['consentAssertion'] = sign_consent_assertion('call', key_id, secret, sig_payload, expires_at)
        answer = self._gateway_message(store, call_msg)
        if not answer.get('ok'):
            store.write(intent, dict(anchor, dispatched=False, completed=False, retriedAfterRefusal=True, dispatchState='not-dispatched', refused=answer.get('error') or {}), exclusive=False)
            self._gateway_refusal('call', resolution['call']['softwareId'], answer)
        result = answer['result']
        entry = {'idempotencyKey': verdict['idempotencyKey'], 'requestSha256': verdict['requestSha256'], 'stageId': active['stageId'], 'attempt': active['attempt'], 'sequence': int(result['evidencePath'].split('/')[2]), 'evidencePath': result['evidencePath'], 'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'result': {key: result[key] for key in ('outputSha256', 'exitCode', 'instanceMode') if key in result}, 'at': now()}
        store.write('reports/software-calls.json', ledger + [entry])
        store.write(intent, dict(anchor, dispatched=True, completed=True, dispatchState='dispatched-completed', sequence=entry['sequence'], evidencePath=entry['evidencePath'], result=entry['result']))
        state = copy.deepcopy(before)
        evidence = [record(store.root, store.root / path) for path in (entry['evidencePath'], entry['evidencePath'].replace('request.json', 'response.json')) if (store.root / path).is_file()]
        event = event_for(self.c, lock, state, before, 'software-' + active['stageId'] + '-' + str(active['attempt']), 'software-called', evidence)
        store.commit(before, state, [event])
        return {'ok': True, 'stageId': active['stageId'], 'attempt': active['attempt'], 'replayed': False, 'sequence': entry['sequence'], 'evidencePath': entry['evidencePath'], 'result': entry['result']}

    def _software_task(self, store, stage, lock, attempt):
        ledger = self._software_ledger(store)
        resolution = self._software_resolution(store, self.plan(store, lock), stage, attempt, ledger)
        (verdict, _) = self._software_gate(store, resolution, stage['id'] + '-' + str(attempt['attempt']) + '-claim')
        return {'softwareId': resolution['call']['softwareId'], 'softwareVersion': resolution['version'], 'capability': resolution['call']['capability'], 'arguments': resolution['call']['arguments'], 'idempotencyKey': verdict['idempotencyKey'], 'evidencePath': self.SOFTWARE_CALLS_ROOT + '/' + str(len(ledger) + 1) + '/request.json', 'timeoutSeconds': resolution['call']['timeoutSeconds'], 'inputSchemaRef': (resolution['capability'] or {}).get('inputSchemaRef'), 'outputSchemaRef': stage['outputs']}

    @staticmethod
    def _software_ledger(store):
        if not (store.root / 'reports' / 'software-calls.json').exists():
            return []
        return store.read('reports/software-calls.json')

    def _software_layer(self, store, plan):
        """Prepare-time resolution: the chain runs for every software stage before any of them can
        be claimed, and only what those answers back up may enter the lock."""
        (root, gateway) = self._software_paths()
        (declared, pins) = ({}, {})
        for stage in plan['stages']:
            if stage['action'] != 'software-call':
                continue
            resolution = self._software_resolution(store, plan, stage)
            self._software_gate(store, resolution, 'prepare-' + stage['id'])
            call = resolution['call']
            declared[call['softwareId']] = {'softwareId': call['softwareId'], 'softwareVersion': resolution['version'], 'snapshotSha256': resolution['facts']['snapshotSha256']}
            concurrency = resolution['manifest']['concurrency']
            pins[stage['id']] = {'softwareId': call['softwareId'], 'softwareVersion': resolution['version'], 'capability': call['capability'], 'instanceMode': concurrency['instanceMode'], 'exclusiveResources': list(concurrency.get('exclusiveResources') or [])}
        return {'block': {'gateway': {'path': str(gateway), 'sha256': file_hash(gateway)}, 'declared': [declared[key] for key in sorted(declared)], 'callsRoot': self.SOFTWARE_CALLS_ROOT}, 'pins': pins}
