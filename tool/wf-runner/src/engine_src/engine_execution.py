# -*- coding: utf-8 -*-

import copy
import json
import os
from pathlib import Path
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

from . import helpers_plan

class _EngineExecutionMixin:

    def execute_claimed(self, run_id, tool=None, review=None):
        store = self.store(run_id)
        with store.lease(name='.executor.lock', recover=False) as fence:
            return self._execute_claimed(run_id, tool, review, executor_fence=fence)

    @staticmethod
    def pid_alive(pid):
        """Is this host pid still running? Read-only probe, never a kill.

        Windows has no signal 0: `os.kill(pid, 0)` there goes through TerminateProcess, so the
        probe must not use it. Answer None when the platform offers no safe probe at all, so a
        caller can never read "unknown" as "dead".
        """
        if pid is None:
            return None
        try:
            pid = int(pid)
        except (TypeError, ValueError):
            return None
        if os.name == 'nt':
            try:
                import ctypes
                kernel32 = ctypes.windll.kernel32
                handle = kernel32.OpenProcess(4096, False, pid)
                if not handle:
                    return False
                code = ctypes.c_ulong()
                ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
                kernel32.CloseHandle(handle)
                return bool(ok) and code.value == 259
            except Exception:
                return None
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def dispatch_alive(self, store, state):
        """Liveness of the dispatch this run is holding, from its own records."""
        pids = [m.get('pid') for m in state.get('managedProcesses') or []]
        for intent in self.unobserved_processes(store):
            record = relative_path(store.root, str(intent.get('controlRoot', '')) + '/process.json')
            if record.is_file():
                try:
                    pids.append(self.c.read(record).get('pid'))
                except (Rejected, ValueError, OSError):
                    pass
        pids = [x for x in pids if x]
        if not pids:
            return None
        return any((self.pid_alive(pid) for pid in pids))

    def unobserved_processes(self, store):
        parsed = store.read_events()
        observed = {ev['transactionId'] for ev in parsed if ev.get('type') == 'process-exited'}
        return [store.c.read(p) for p in sorted((store.root / 'process-intents').glob('*.json')) if 'exit-' + p.stem not in observed]

    def reconcile_processes(self, store):
        pending = self.unobserved_processes(store)
        if not pending:
            return
        try:
            fence = store.acquire_executor_lease()
        except Rejected:
            return
        try:
            before = store.read('state.json')
            if before['status'] in helpers_plan.TERMINAL:
                return
            state = copy.deepcopy(before)
            ended = True
            for intent in pending:
                root = relative_path(store.root, intent['controlRoot'])
                write_bytes(root / 'cancel.flag', b'orphaned dispatch\n')
                result = store.c.read(root / 'result.json') if (root / 'result.json').exists() else {}
                ended = ended and result.get('processTreeEnded') is True
            if ended:
                state['managedProcesses'] = []
            state.update(status='stopped' if ended and state['stopRequested'] else 'blocked', outcome='unknown-outcome', error={'code': 'UNKNOWN_OUTCOME', 'message': 'Interrupted script dispatch; cancellation requested, no replay permitted', 'retryable': False})
            if state['status'] == 'stopped':
                state['activeAttempt'] = None
            if state == before:
                return
            event = event_for(self.c, store.read('run-lock.json'), state, before, 'recover-process-' + str(before['stateRevision']), 'stopped' if state['status'] == 'stopped' else 'unknown-outcome')
            store.commit(before, state, [event], executor_fence=fence)
            self.close_run_handoff(store, store.read('run-lock.json'), state)
        finally:
            store.release_executor_lease(fence)

    def _execute_claimed(self, run_id, tool=None, review=None, executor_fence=None):
        from sandbox import start_script, wait_script
        store = self.store(run_id)
        process = None
        with store.lease():
            before = store.read('state.json')
            lock = store.read('run-lock.json')
            self.verify(store, before, lock)
            active = before['activeAttempt']
            if not active or before['status'] not in {'running', 'waiting-for-input'} or before['stopRequested']:
                raise Rejected('UNAUTHORIZED', 'No script is claimed')
            plan = self.plan(store, lock)
            stage = next((s for s in plan['stages'] if s['id'] == active['stageId']))
            lock_stage = next((ls for ls in lock['execution']['stages'] if ls.get('id') == stage['id']), None)
            if lock_stage is not None:
                acl_obj = lock_stage.get('acl') if 'acl' in lock_stage else lock_stage.get('x-acl')
                if acl_obj is not None:
                    import acl_guard
                    try:
                        acl_guard.validate_lock_acl_record(acl_obj)
                    except acl_guard.AclDenyError as exc:
                        raise Rejected('UNAUTHORIZED', str(exc), retryable=False) from exc
            if active['action'] == 'software-call':
                if tool:
                    raise Rejected('UNAUTHORIZED', 'Figure tools require a claimed math FIGURES prompt')
                return self._execute_software(store, before, lock, plan, stage, active)
            label = tool or 'stage'
            if label not in {'stage', 'render-figure', 'record-visual-review'}:
                raise Rejected('UNAUTHORIZED', 'Unknown stage tool')
            process_relative = 'processes/' + active['stageId'] + '/' + label
            process_root = relative_path(store.root, process_relative)
            intent = 'process-intents/' + active['stageId'] + '-' + label + '.json'
            if (store.root / intent).exists():
                raise Rejected('UNKNOWN_OUTCOME', 'A dispatched script is never replayed')
            release = Path(plan['workflowRoot'])
            verifier = self.c.lint.Scanner(self.config['toolRoot'], self.config['agentRoot'])
            verifier.integrity(release, plan['manifest'], ('workflow', plan['manifest']['id'], str(plan['manifest'].get('version') or '')))
            if verifier.findings:
                raise Rejected('HASH_MISMATCH', 'Script release changed since prepare')
            arguments = stage.get('arguments', {})
            entry = stage.get('script') if active['attempt'] == 1 else stage.get('repairScript')
            argv = arguments.get('argv', [])
            if tool:
                raise Rejected('UNAUTHORIZED', 'Domain-specific hardcoded figure tools were removed (declare stage scripts generically)')
            if not entry:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'No locked script entry for this prompt')
            rung = next((r for r in self.config.get('scriptEnvironmentRungs') or [] if r.get('execPath') == lock['execution'].get('execPath')), None)
            if not rung:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'This run is pinned to execPath ' + str(lock['execution'].get('execPath')) + ', which the platform ladder does not currently offer (sealed script environment declared: ' + str(bool(self.config.get('environmentManifest'))) + '; the host rung needs consent carried by this run itself)')
            backend = rung['executionBackend']
            sealed_rung = bool(rung.get('requiresSealedEnvironment'))
            script_environment = rung.get('scriptEnvironment') or self.config['scriptEnvironment']
            if not Path(str(script_environment)).is_dir():
                raise Rejected('INVALID_REQUEST', 'The pinned script environment root does not exist: ' + str(script_environment) + ' (declared by scriptEnvironmentRungs[].scriptEnvironment for execPath=' + str(rung['execPath']) + '; executionBackend=' + str(backend) + ')')
            verification = None
            if sealed_rung:
                from environment_guard import verify_script
                if Path(str(backend)).is_file() and json.loads(Path(str(backend)).read_text(encoding='utf-8-sig')).get('kind') != 'wsl2':
                    raise Rejected('CAPABILITY_UNAVAILABLE', 'A sealed rung verifies its environment through a jail backend; this rung document declares kind=' + str(backend))
                environment = self.c.read(self.config['environmentManifest'])
                if not environment.get('files'):
                    raise Rejected('CAPABILITY_UNAVAILABLE', 'Actual script environment inventory is required')
                from sandbox import linux
                if linux(script_environment, backend) != environment['environment']:
                    raise Rejected('HASH_MISMATCH', 'Script interpreter root differs from pinned snapshot')
                if self.config.get('hostEnvironmentManifest'):
                    capabilities = self.c.read(self.config['capabilities'])
                    if capabilities.get('controllerSha256') != file_hash(Path(__file__).with_name('sandbox_linux.py')):
                        raise Rejected('CAPABILITY_UNAVAILABLE', 'Isolation controller differs from accepted implementation')
                verification = verify_script(self.config['environmentManifest'], backend, store_root=None if lock['execution'].get('rigor') == 'full' else store.root)
            store.write(intent, {'stageId': active['stageId'], 'attempt': active['attempt'], 'inputSha256': active['inputSha256'], 'boundary': 'dispatch-intent', 'entry': entry, 'argv': argv, 'controlRoot': process_relative, 'at': now(), 'execPath': rung['execPath'], 'rungBackend': str(backend), 'rungBackendSha256': file_hash(Path(str(backend))), 'scriptEnvironment': str(script_environment), 'environmentSealed': sealed_rung, 'environmentVerification': verification}, exclusive=True)
            if self.fault:
                self.fault('before-script-launch')
            seal_manifest = self.config['environmentManifest'] if sealed_rung else str(backend)
            process = start_script(release, entry, argv, store.root / 'work/project', Path(script_environment), process_root, arguments.get('timeoutSeconds', 30), gated=True, backend=backend, seal_manifest=seal_manifest, seal_digest=file_hash(Path(str(seal_manifest))))
            store.write('managed-script.json', {'root': process_relative})
            state = copy.deepcopy(before)
            state['status'] = 'running'
            state['managedProcesses'] = [{'pid': process.pid, 'startedAt': now(), 'identitySha256': file_hash(process_root / 'config.json')}]
            event = event_for(self.c, lock, state, before, 'process-' + active['stageId'] + '-' + label, 'stage-claimed')
            try:
                store.commit(before, state, [event], executor_fence=executor_fence)
                if self.fault:
                    self.fault('before-authorize-flag')
                write_bytes(process_root / 'authorize.flag', b'committed\n', exclusive=True)
            except BaseException:
                write_bytes(process_root / 'cancel.flag', b'commit failure\n')
                wait_script(process, process_root)
                raise
        try:
            result = wait_script(process, process_root)
        except Rejected:
            self.block_uncertain(run_id)
            raise
        with store.lease(wait_seconds=10):
            before = store.read('state.json')
            state = copy.deepcopy(before)
            state['managedProcesses'] = []
            state['status'] = 'waiting-for-input' if active['action'] == 'prompt' else 'running'
            events = [event_for(self.c, lock, state, before, 'exit-' + active['stageId'] + '-' + label, 'process-exited')]
            prior = copy.deepcopy(state)
            if state['stopRequested']:
                state.update(status='stopped', activeAttempt=None)
                events.append(event_for(self.c, lock, state, prior, 'exit-' + active['stageId'] + '-' + label, 'stopped'))
            elif result['reason'] == 'timeout' or result['exitCode'] != 0:
                state.update(status='failed', activeAttempt=None, error={'code': 'TIMEOUT' if result['reason'] == 'timeout' else 'EXECUTION_FAILED', 'message': 'Managed script ended without success', 'retryable': False})
                events.append(event_for(self.c, lock, state, prior, 'exit-' + active['stageId'] + '-' + label, 'failed'))
            store.commit(before, state, events, executor_fence=executor_fence)
            self.close_run_handoff(store, lock, state)
        return result

    def block_uncertain(self, run_id):
        """Explicit diagnosis never dispatches or replays uncertain side effects."""
        store = self.store(run_id)
        with store.lease():
            before = store.read('state.json')
            if before['status'] in helpers_plan.TERMINAL:
                return before
            state = copy.deepcopy(before)
            state.update(status='blocked', outcome='unknown-outcome', error={'code': 'UNKNOWN_OUTCOME', 'message': 'Process side effects cannot be reconstructed; inspect and stop before a new run', 'retryable': False})
            event = event_for(self.c, store.read('run-lock.json'), state, before, 'diagnose-unknown', 'unknown-outcome')
            store.commit(before, state, [event])
            return state
