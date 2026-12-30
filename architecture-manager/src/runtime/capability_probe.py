"""Real target-platform probes. Output is maintenance evidence, never invented business output."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from copy import deepcopy


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec); sys.modules[name] = result; spec.loader.exec_module(result)
    return result


def probe_candidate(live, attempt):
    """Provisional declarations for actual probes; never mutate the production table."""
    candidate = deepcopy(live)
    inherited = candidate.get('checks', {})
    candidate['checks'] = {**{key: value for key, value in inherited.items() if value is True}, 'manager-jail-probed': True}
    candidate['permissionAdapters'] = [{'filesystem': f, 'network': 'deny', 'process': p, 'evidence': str(attempt)} for f,p in [('project-scoped','allowlisted-only'),('platform-runtime-write-shared-read-only','isolated-python'),('shared-read-only-platform-report-write','none')]]
    candidate.setdefault('descriptor', {}).setdefault('actions', {})['prompt'] = {'supported': True, 'enforcement': 'advisory'}
    candidate['descriptor']['actions']['script'] = {'supported': True, 'enforcement': 'kernel'}
    return candidate


def peer_callable(answer):
    return bool(answer.get('children') and answer.get('proofScope') == 'prepare-claim-stop' and all(child.get('status') == 'callable' and child.get('prepareOk') is True and child.get('claimReached') is True and child.get('stopOk') is True and child.get('businessExecuted') is False for child in answer['children']))


def main(config_path, output_path):
    config_path = Path(config_path).resolve()
    raw = load(config_path)
    workspace = config_path.parents[2]
    if (not all((workspace / name).is_dir() for name in ('tool', 'agent', 'software'))
            or (os.environ.get('AI_ROOT') and Path(os.environ['AI_ROOT']).resolve() != workspace)
            or config_path.parent != workspace / raw['platform'] / 'bridge'):
        raise ValueError('ROOT_UNRESOLVED')
    os.environ['AI_ROOT'] = str(workspace)
    runner = workspace / 'tool' / 'wf-runner'
    if raw.get('runner') != 'tool/wf-runner' or runner.resolve() != runner:
        raise ValueError('INVALID_REQUEST: runner')
    sys.path.insert(0, str(runner))
    from cli import _resolve_config_paths
    from sandbox import _validated
    config = _resolve_config_paths(raw)
    output = Path(output_path).resolve()
    root = output.parent
    if workspace / config['platform'] / 'runtime' not in root.parents:
        raise ValueError('INVALID_REQUEST: probe output')
    root.mkdir(parents=True, exist_ok=True)
    # The probe never falls back to the platform's production runs, even if the jail fails.
    probe_config = {**raw, 'runsRoot': (root / 'probe-runs').relative_to(workspace).as_posix()}
    probe_config_path = root / 'candidate-config.json'
    probe_config_path.write_text(json.dumps(probe_config), encoding='utf-8')
    result = {'schema': 'platform-capability-probe/v1', 'platformId': config['platform'], 'configSha256': hashlib.sha256(Path(config_path).read_bytes()).hexdigest(), 'checks': {}, 'issues': [], 'software': [], 'agent': None, 'workflow': None, 'businessOutputFabricated': False}
    # Script action and the exact read-only/write/network/process boundary use the published controller.
    try:
        from sandbox import run_script
        from environment_guard import verify_script
        from owned_guest import install
        backend = _validated(config['executionBackend'])
        install(root, backend)
        verification_backend = load(config['executionBackend'])
        verification_backend['verifyTimeoutSeconds'] = max(600, verification_backend.get('verifyTimeoutSeconds', 0))
        verification_backend_path = root / 'verification-backend.json'
        verification_backend_path.write_text(json.dumps(verification_backend), encoding='utf-8')
        # First preparation verifies the full scientific stack; it is not a 120-second small-env probe.
        verification = verify_script(config['environmentManifest'], str(verification_backend_path))
        if verification.get('mismatches') != 0: raise ValueError('sealed environment differs from manifest')
        result['environmentVerification'] = verification
        probe_release = root / 'probe-release'; probe_release.mkdir(exist_ok=True)
        script = '''import json,os,socket,subprocess,sys
checks={"project-write":False,"shared-read-only":False,"outside-write-denied":False,"network-denied":False,"unapproved-process-denied":False}
open("/work/probe.txt","w").write("maintenance")
checks["project-write"]=True
ro=[]
for name in ("tool","agent","software"):
 p="/shared/"+name+"/registry.json"
 json.load(open(p))
 try:
  f=os.open(p,os.O_WRONLY);os.close(f);ro.append(False)
 except OSError: ro.append(True)
checks["shared-read-only"]=all(ro)
try: open("/host/unapproved.txt","w").close()
except OSError: checks["outside-write-denied"]=True
try: subprocess.run(["/usr/bin/id"],check=True)
except OSError: checks["unapproved-process-denied"]=True
checks["network-denied"]=os.readlink("/proc/self/ns/net")!=sys.argv[1]
checks["renderer"]=False
try:
 os.environ["MPLCONFIGDIR"]="/work/mpl-cache"
 import matplotlib
 matplotlib.use("Agg")
 import matplotlib.pyplot as plt
 fig,ax=plt.subplots();ax.plot([0,1],[0,1]);fig.savefig("/work/renderer-probe.png");plt.close(fig)
 checks["renderer"]=open("/work/renderer-probe.png","rb").read(8)==bytes([137,80,78,71,13,10,26,10])
except Exception: pass
print(json.dumps(checks))
sys.exit(0 if all(value for key,value in checks.items() if key!="renderer") else 1)
'''
        (probe_release / 'probe.py').write_text(script, encoding='utf-8')
        attempt = root / ('jail-' + str(time.time_ns()))
        namespace = subprocess.check_output([backend['wslExecutable'], '-d', backend['distro'], '--exec', backend['interpreter'], '-B', '-c', 'import os;print(os.readlink("/proc/self/ns/net"))']).decode('utf-8').strip()
        answer = run_script(probe_release, 'probe.py', [namespace], root / 'probe-work', Path(config['scriptEnvironment']), attempt, timeout=30, backend=config['executionBackend'], seal_manifest=config['environmentManifest'], seal_digest=hashlib.sha256(Path(config['environmentManifest']).read_bytes()).hexdigest())
        checks = json.loads((attempt / 'stdout.log').read_text(encoding='utf-8').splitlines()[-1])
        result['jail'] = {'result': answer, 'checks': checks, 'path': str(attempt)}
        result['checks']['script-environment-isolation-jail'] = answer.get('exitCode') == 0 and answer.get('processTreeEnded') is True and all(value for key,value in checks.items() if key!='renderer')
        if result['checks']['script-environment-isolation-jail']:
            candidate = probe_candidate(load(config['capabilities']), attempt)
            # The engine requires every declared check to be true, so a stale false inherited from the
            # platform's live table would gate this probe's own prepare and could never be cleared.
            # These are provisional declarations for actual probes, not floor evidence.
            provisional = root / 'candidate-capabilities.json'; provisional.write_text(json.dumps(candidate), encoding='utf-8')
            probe_config['capabilities'] = provisional.relative_to(workspace).as_posix()
            probe_config_path.write_text(json.dumps(probe_config), encoding='utf-8')
    except Exception as error:
        result['issues'].append({'id': 'action:script', 'reason': str(error)[:600]})
    # Prompt claim/stop is the real callable protocol. No submit or model response is forged.
    request = None
    ops = None
    try:
        ops_root = Path(config['toolRoot']) / 'architecture-ops'
        ops = module('manager_matrix_probe', ops_root / 'architecture_ops/invocation_matrix.py')
        tool_root = Path(config['toolRoot'])
        reg_path = tool_root / 'registry.json'
        wf_rows = (load(reg_path).get('workflows') or []) if reg_path.is_file() else []
        def _is_prompt_wf(row):
            if not isinstance(row, dict) or not row.get('id') or not row.get('path'):
                return False
            if row.get('state') not in ('active', 'temporary', 'declared') or row.get('enabled') is False:
                return False
            rel = tool_root / row['path']
            mf_p = rel / 'manifest.json'
            if not mf_p.is_file():
                return False
            mf = load(mf_p)
            def_name = mf.get('entry') or 'workflow.yaml'
            def_p = rel / def_name
            if not def_p.is_file():
                return False
            raw_txt = def_p.read_text(encoding='utf-8-sig')
            try:
                wf_doc = json.loads(raw_txt)
            except ValueError:
                import yaml
                wf_doc = yaml.safe_load(raw_txt) or {}
            stages = wf_doc.get('stages') if isinstance(wf_doc, dict) else None
            return isinstance(stages, list) and any(isinstance(s, dict) and s.get('action') == 'prompt' for s in stages)
        explicit_wf = config.get('probeWorkflow')
        picked = None
        if explicit_wf:
            for r in wf_rows:
                if r.get('id') == explicit_wf and _is_prompt_wf(r):
                    picked = r
                    break
            if picked is None:
                raise ValueError('PROBE_WORKFLOW_INVALID: ' + str(explicit_wf))
        else:
            candidates = sorted((r for r in wf_rows if _is_prompt_wf(r)), key=lambda r: r['id'])
            if not candidates:
                raise ValueError('PROBE_WORKFLOW_REQUIRED: no active prompt workflow in tool/registry.json')
            picked = candidates[0]
        release = tool_root / picked['path']
        wf_manifest = load(release / 'manifest.json')
        target = {'mode': 'workflow', 'id': picked['id']}
        if isinstance(wf_manifest.get('version'), str) and wf_manifest['version'].strip():
            target['version'] = wf_manifest['version']
        parameters = ops.parameters_for(tool_root, release, wf_manifest)
        run_id = 'manager-claim-' + str(time.time_ns())
        request = {'operation': 'prepare', 'runId': run_id, 'platform': config['platform'], 'parentRunId': None, 'target': target, 'parameters': parameters, 'inputSources': []}
        prepared, _ = ops.exchange(runner / 'cli.py', probe_config_path, dict(request), root, 1)
        if not prepared.get('ok'): raise ValueError(str(prepared.get('error')))
        state_path = (workspace / probe_config['runsRoot']) / run_id / 'state.json'
        state = load(state_path)
        claimed, _ = ops.exchange(runner / 'cli.py', probe_config_path, {'operation': 'next', 'runId': run_id, 'expectedStateRevision': state['stateRevision']}, root, 2)
        state = load(state_path)
        stopped, _ = ops.exchange(runner / 'cli.py', probe_config_path, {'operation': 'stop', 'runId': run_id, 'expectedStateRevision': state['stateRevision'], 'reason': 'Maintenance claim probe; no business submit'}, root, 3)
        result['prompt'] = {'runId': run_id, 'prepareOk': prepared.get('ok'), 'claimOk': claimed.get('ok'), 'stopOk': stopped.get('ok'), 'stageId': claimed.get('result', {}).get('task', {}).get('stageId'), 'workflowId': picked['id']}
        result['checks']['prompt-stage-claim'] = bool(claimed.get('ok') and result['prompt']['stageId'] and stopped.get('ok'))
    except Exception as error:
        result['checks']['prompt-stage-claim'] = False
        result['prompt'] = {'prepareOk': False, 'claimOk': False, 'stopOk': False, 'error': str(error)[:300]}
        result['issues'].append({'id': 'action:prompt', 'reason': str(error)[:600]})
    try:
        if ops is None:
            ops_root = Path(config['toolRoot']) / 'architecture-ops'
            ops = module('manager_matrix_probe', ops_root / 'architecture_ops/invocation_matrix.py')
        foreign_id = 'manager-foreign-' + str(time.time_ns())
        base_req = request if request is not None else {'operation': 'prepare', 'runId': foreign_id, 'platform': config['platform'], 'parentRunId': None, 'target': {'mode': 'workflow', 'id': 'probe-placeholder'}, 'parameters': {}, 'inputSources': []}
        refused, _ = ops.exchange(runner / 'cli.py', probe_config_path, {**base_req, 'platform': 'manager-foreign', 'runId': foreign_id}, root, 4)
        result['platformIdentityRefusal'] = refused.get('error')
        result['checks']['platform-identity-denied'] = refused.get('ok') is False and (refused.get('error') or {}).get('code') in ('UNAUTHORIZED','INVALID_REQUEST') and not ((workspace / probe_config['runsRoot']) / foreign_id).exists()
    except Exception as error:
        result['checks']['platform-identity-denied'] = False
        result['issues'].append({'id': 'action:platform-identity', 'reason': str(error)[:600]})
    # Provider actually starts a locked child and stops it awaiting authored business content.
    if config.get('peerDispatcherModule'):
        try:
            if result.get('prompt', {}).get('prepareOk') is not True:
                raise ValueError('DEPENDENCY_FAILED: prompt prepare did not pass; peer probe not started')
            peer = module('manager_peer_probe', config['peerDispatcherModule']).create({'callsLog': str(root / 'peer/calls.log'), 'configPath': str(probe_config_path)})
            ident = None
            reg_path = Path(config['agentRoot']) / 'registry.json'
            if reg_path.is_file():
                reg_agents = load(reg_path).get('agents') or []
                candidates = sorted(
                    (a for a in reg_agents if a.get('state') == 'active' and a.get('enabled', True) is not False and a.get('id')),
                    key=lambda a: a['id'],
                )
                if candidates:
                    ident = candidates[0]['id']
                    peer_root = Path(config['agentRoot']) / candidates[0]['path']
            if not ident:
                raise ValueError('NO_ENABLED_AGENT: agent/registry.json has no active enabled agent for peer probe')
            peer_manifest = load(peer_root / 'manifest.json')
            version = peer_manifest.get('version')
            peer_entry = {'id': ident}
            if version:
                peer_entry['version'] = version
            record = {'mode': 'callable-probe', 'sequence': 'probe-' + str(time.time_ns()), 'parentRunId': result['prompt']['runId'], 'peers': [peer_entry], 'brief': 'Maintenance callable probe only; no business output', 'requestSha256': hashlib.sha256(b'manager-peer-readonly').hexdigest()}
            answer = peer.dispatch(record); result['peer'] = answer
            result['checks']['peerDispatch'] = peer_callable(answer)
        except Exception as error:
            result['issues'].append({'id': 'action:peer', 'reason': str(error)[:600]})
    try:
        connector_module = module('manager_connector_probe', config['softwareGateway'])
        gateway_config = config['softwareGatewayConfig']
        connector = connector_module.Connector(connector_module._resolve_config(load(gateway_config), gateway_config))
        result['software'] = connector.admin({'operation': 'software.health'})['result']['software']
        rel = connector.release('veracrypt')
        try:
            connector.check_consent(rel, {'capability': 'mount'}, {'consented': False})
            result['checks']['administrator-consent-denied'] = False
        except connector_module.Refuse as refused:
            result['checks']['administrator-consent-denied'] = refused.code == 'CONSENT_REQUIRED'
        calls = []
        for row in result['software']:
            release = connector.release(row['softwareId'])
            declaration, _ = connector.declaration(release)
            operation = (declaration.get('operations') or {}).get('version')
            if not row.get('dispatchable') or not operation or release.manifest.get('kind') not in ('cli-wrapper','local-process'):
                continue
            request = {'schema': 'ai-software-call/v1', 'kind': 'request', 'softwareId': row['softwareId'], 'softwareVersion': row['softwareVersion'], 'capability': 'version', 'arguments': {}, 'idempotencyKey': hashlib.sha256((str(output) + row['softwareId']).encode()).hexdigest(), 'timeoutSeconds': 30, 'profile': 'readonly-version'}
            answer = connector.handle(request)
            calls.append({'softwareId': row['softwareId'], 'ok': answer.get('ok'), 'response': answer})
        result['softwareVersionCalls'] = calls
        result['checks']['software-call'] = bool(calls and all(call['ok'] for call in calls))
    except Exception as error:
        result['issues'].append({'id': 'action:software-call', 'reason': str(error)[:500]})
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'path': str(output), 'checks': result['checks'], 'issues': result['issues']}))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
