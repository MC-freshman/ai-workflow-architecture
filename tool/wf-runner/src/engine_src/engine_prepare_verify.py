# -*- coding: utf-8 -*-

import time
import json
from pathlib import Path
import re
import shutil
import hashlib
from resolution import Resolver, _resolve_embedded_agent_root, source
from runtime_core import Contracts, Rejected, Store, event_for, file_hash, load_module, now, record, relative_path, unlinked, verify_files, write_bytes

from . import helpers_context
from . import helpers_plan

class _EnginePrepareVerifyMixin:

    def prepare(self, request, entry=None):
        if entry is None:
            (request, entry) = self._entry_resolution(request)
        self.c.validate('protocol', request)
        payload = request['payload']
        if payload['platform'] != self.platform or payload['parentRunId'] == request['runId']:
            raise Rejected('UNAUTHORIZED', 'Platform or parent run is invalid')
        store = self.store(request['runId'])
        if store.root.exists():
            with store.lease():
                replay = self.replay(store, request)
                if replay:
                    return replay
            raise Rejected('UNAUTHORIZED', 'Run directory already exists')
        resolver = entry[2] if entry is not None else self._resolver()
        target = payload['target']
        if entry is not None:
            (selected, origin) = entry[:2]
        else:
            (selected, origin) = resolver.choose(target['mode'], target['id'], target['version'], embedded_parent=target.get('x-embeddedParent'))
        handoff_request = payload.get('x-handoff') or {}
        arbitration_key = payload.get('x-arbitration-key') or handoff_request.get('arbitrationKey')
        handoff_layer = None
        if handoff_request or arbitration_key:
            root = self.config.get('handoffRoot')
            if not root:
                raise Rejected('CAPABILITY_UNAVAILABLE', 'config.handoffRoot is not declared by this platform: a handoff bundle or an exclusive arbitration key has nowhere neutral to live (2.1.0 §3.6 / BP-4 §4.5 - the location itself needs its own authorisation)')
            from handoff import Handoff
            handoff_layer = Handoff(root)
        if arbitration_key and handoff_layer:

            def _terminal(other):
                if not other:
                    return True
                candidate_state = self.runs / other / 'state.json'
                if not candidate_state.is_file():
                    return True
                try:
                    return json.loads(candidate_state.read_text(encoding='utf-8')).get('status') in ('succeeded', 'stopped', 'failed')
                except ValueError:
                    return False
            if handoff_layer.claim(arbitration_key, request['runId'], _terminal) is None:
                raise Rejected('RESOURCE_BUSY', 'Another live run holds the exclusive key ' + str(arbitration_key))
        store.root.mkdir(parents=True, exist_ok=False)
        store.write('prepare-request.json', request, exclusive=True)
        resolved = resolver.resolve(selected, origin or source('explicit', store.root / 'prepare-request.json'), embedded_parent=payload['target'].get('x-embeddedParent'))
        imported = None
        if handoff_layer and handoff_request.get('bundle'):
            try:
                (bundle, bundle_dir) = handoff_layer.read(handoff_request['bundle'], self.c)
            except FileNotFoundError:
                raise Rejected('INVALID_REQUEST', 'Handoff bundle not found: ' + str(handoff_request['bundle']))
            except ValueError as exc:
                code = str(exc).split(':')[0] or 'HANDOFF_INTEGRITY'
                raise Rejected(code if code.isupper() else 'HANDOFF_MANIFEST_MISMATCH', 'Handoff bundle failed its own integrity check: ' + str(exc))
            (problems, environment_delta) = handoff_layer.check_versions(bundle, handoff_layer.version_view(resolved['selection'], resolved['resources']))
            if problems:
                raise Rejected('HANDOFF_VERSION_MISMATCH', 'This run resolves different versions than the bundle was exported from; refuse to continue rather than switch versions mid-project: ' + ' | '.join(problems[:6]))
            imported = {'bundle': bundle, 'directory': bundle_dir, 'environmentDelta': environment_delta}
        if self.config.get('hostEnvironmentManifest'):
            host_path = Path(self.config['hostEnvironmentManifest'])
            host = self.c.read(host_path)
            resolved['resources'].append({'key': 'interpreter:runner-python', 'kind': 'interpreter', 'id': 'runner-python', 'version': host['pythonVersion'], 'path': str(host_path), 'manifestSha256': file_hash(host_path), 'contentManifestSha256': file_hash(host_path), 'resolvedFrom': source('environment-snapshot', host_path), 'dependencies': []})
            resolved['selection']['environment'].append('interpreter:runner-python')
        import resource_store
        ep = payload['target'].get('x-embeddedParent')
        parent_root = None
        parent_sha = None
        if ep is not None:
            (_, parent_root, _) = _resolve_embedded_agent_root(self.config['toolRoot'], self.config['agentRoot'], selected[1], ep)
            parent_sums = parent_root / 'SHA256SUMS'
            if not parent_sums.is_file():
                raise Rejected('HASH_MISMATCH', 'Embedded parent SHA256SUMS missing')
            parent_sha = file_hash(parent_sums)
            if 'sha256' in ep:
                if not isinstance(ep['sha256'], str) or not resource_store.HEX64_RE.fullmatch(ep['sha256']):
                    raise Rejected('HASH_MISMATCH', 'x-embeddedParent.sha256 must be a 64-hex digest')
                if ep['sha256'] != parent_sha:
                    raise Rejected('HASH_MISMATCH', 'x-embeddedParent.sha256 does not match parent release')
            if payload.get('parentRunId'):
                p_lock_path = self.runs / payload['parentRunId'] / 'run-lock.json'
                if p_lock_path.is_file():
                    try:
                        p_lock = self.c.read(p_lock_path)
                        p_iso = resource_store.validate_isolation_meta(p_lock)
                    except ValueError as exc:
                        raise Rejected('HASH_MISMATCH', 'Parent run lock isolation metadata invalid: ' + str(exc)) from exc
                    p_row = None
                    if p_iso:
                        p_row = next((r for r in p_iso['rootResources'] if r['kind'] == ep['kind'] and r['id'] == ep['id']), None)
                    if p_row is None:
                        p_row = next((r for r in p_lock.get('resources') or [] if r.get('kind') == ep['kind'] and r.get('id') == ep['id']), None)
                    if p_row is not None and p_row.get('sha256') != parent_sha:
                        raise Rejected('HASH_MISMATCH', 'x-embeddedParent.sha256 differs from parent run lock')
            if isinstance(resolved['selection'].get('x-embeddedParent'), dict):
                resolved['selection']['x-embeddedParent']['sha256'] = parent_sha
        try:
            store_root = resource_store.store_root_for_runs_root(self.runs, unlinked(self.config['platformRoot']))
            root_resources = []
            mat_map = {}
            if parent_root is not None and ep is not None:
                (p_store_dir, p_sha) = resource_store.materialize_tree(store_root, ep['kind'], ep['id'], parent_root, expected_sha256=parent_sha)
                root_resources.append({'kind': ep['kind'], 'id': ep['id'], 'sha256': p_sha})
                mat_map[parent_root.resolve()] = p_store_dir
            for row in sorted(resolved['resources'], key=lambda r: (0 if r['kind'] == 'agent' else 1, r['kind'], r['id'])):
                (rkind, rident) = (row['kind'], row['id'])
                if rkind not in resource_store.ISOLATED_KINDS or (rkind == 'workflow' and rident == 'repo-lint'):
                    continue
                src_p = Path(row['path']).resolve()
                if any((src_p == base or base in src_p.parents for base in mat_map)):
                    continue
                if any((r['kind'] == rkind and r['id'] == rident for r in root_resources)):
                    continue
                (item_dir, item_sha) = resource_store.materialize_tree(store_root, rkind, rident, src_p, expected_sha256=row.get('contentManifestSha256'))
                root_resources.append({'kind': rkind, 'id': rident, 'sha256': item_sha})
                mat_map[src_p] = item_dir
        except (OSError, ValueError) as exc:
            raise Rejected('HASH_MISMATCH', str(exc)) from exc

        def _to_store_path(live_path):
            lp = Path(live_path).resolve()
            for (live_base, store_base) in mat_map.items():
                if lp == live_base:
                    return store_base
                if live_base in lp.parents:
                    return store_base / lp.relative_to(live_base)
            return live_path
        compile_target = _to_store_path(resolved['target'])
        isolation_meta = {'schema': resource_store.ISOLATION_SCHEMA, 'mode': resource_store.ISOLATION_MODE, 'hashAlgo': resource_store.HASH_ALGO, 'rootResources': sorted(root_resources, key=lambda r: (r['kind'], r['id']))} if root_resources else None
        plan = helpers_plan.compile_plan(self.c, compile_target, payload['parameters'], scenario=payload.get('scenario'))
        permissions = plan['manifest'].get('permissions', {})
        capabilities = self.c.read(self.config['capabilities'])
        _gap = helpers_plan.plan_capability_gap(plan['stages'], plan['manifest'], capabilities.get('descriptor'))
        if _gap:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Plan requires capabilities the platform does not declare supported: ' + ','.join(_gap))
        adapters = [{key: value for (key, value) in adapter.items() if key != 'evidence'} for adapter in capabilities.get('permissionAdapters') or [] if isinstance(adapter, dict)]
        if permissions not in adapters:
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Required permission policy has no verified adapter')
        if not capabilities.get('checks') or not all(capabilities['checks'].values()):
            raise Rejected('CAPABILITY_UNAVAILABLE', 'Isolation acceptance has not passed')
        (files, aliases) = ([], set())
        project_locks = self._acquire_project_locks(payload['inputSources'])
        try:
            for item in payload['inputSources']:
                name = item['snapshotPath']
                if not name.startswith('inputs/') or name.startswith('inputs/_runner/'):
                    raise Rejected('UNAUTHORIZED', 'Input must use an unreserved inputs/ path')
                alias = name.casefold()
                if alias in aliases:
                    raise Rejected('UNAUTHORIZED', 'Input paths alias')
                aliases.add(alias)
                original = unlinked(item['sourcePath'])
                if not any((original.is_relative_to(unlinked(root)) for root in self.config['inputRoots'])):
                    raise Rejected('UNAUTHORIZED', 'Input source was not authorized by the platform')
                data = original.read_bytes()
                dest = relative_path(store.root, name)
                write_bytes(dest, data, exclusive=True)
                if original.read_bytes() != data:
                    raise Rejected('INPUT_MISMATCH', 'Input changed while copying')
                files.append(record(store.root, dest))
        finally:
            for lock in project_locks:
                lock.release()
        store.write('plan.json', plan, exclusive=True)
        files.sort(key=lambda row: row['path'])
        inp = {'parameters': payload['parameters'], 'parametersSha256': self.c.hash(payload['parameters']), 'files': files, 'manifestSha256': self.c.hash(files)}
        inp['snapshotSha256'] = self.c.hash({k: inp[k] for k in ('parametersSha256', 'manifestSha256')})
        rigor = payload.get('rigor') or self.config.get('defaultRigor') or 'balanced'
        if rigor not in ('fast', 'balanced', 'full'):
            raise Rejected('INVALID_REQUEST', 'Unknown rigor tier: ' + str(rigor))
        consent = payload.get('consent')
        tier_execution = {'rigor': rigor, 'gated': rigor != 'fast', 'frozen': False, 'rigorSource': 'declared' if payload.get('rigor') else 'default'}
        if consent:
            tier_execution['hostConsent'] = {'agreementSha256': hashlib.sha256(consent['agreement'].encode('utf-8')).hexdigest()}
            tier_execution['execPath'] = 'host-controlled'
        rung = self._select_rung(consent)
        if rung is None or not rung.get('requiresSealedEnvironment'):
            resolved['selection']['environment'] = []
        tier_execution['environmentSealed'] = bool(resolved['selection']['environment'])
        if rung:
            tier_execution['execPath'] = rung['execPath']
        else:
            tier_execution.pop('execPath', None)
        software_layer = self._software_layer(store, plan) if any((stage['action'] == 'software-call' for stage in plan['stages'])) else None
        stage_items = []
        for stage in plan['stages']:
            item = {'id': stage['id'], 'action': stage['action'], 'dependsOn': stage.get('dependsOn', []), 'requiredGates': stage.get('gates', [])}
            if stage['action'] == 'software-call':
                item['software'] = software_layer['pins'][stage['id']]
            stage_items.append(item)
        bundled_skills = helpers_plan._bundled_skills_map(compile_target)
        declared_skills = sorted(set((plan['manifest'].get('dependencies') or {}).get('skills') or []) | set(bundled_skills))
        raw_sd = payload.get('x-skillDelivery')
        skill_delivery_trace = None
        if raw_sd is not None:
            if not isinstance(raw_sd, dict) or raw_sd.get('mode') != 'strict':
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery must be an object with mode="strict"', retryable=False)
            sd_node = raw_sd.get('nodeId')
            if not isinstance(sd_node, str) or not sd_node.strip():
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery.nodeId must be a non-empty string', retryable=False)
            sd_req = raw_sd.get('required')
            sd_opt = raw_sd.get('optional', [])
            if not isinstance(sd_req, list) or not all(isinstance(s, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', s) for s in sd_req):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery.required must be an array of bare skill ids', retryable=False)
            if not isinstance(sd_opt, list) or not all(isinstance(s, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', s) for s in sd_opt):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery.optional must be an array of bare skill ids', retryable=False)
            if len(set(sd_req)) != len(sd_req) or len(set(sd_opt)) != len(sd_opt):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery lists must not contain duplicates', retryable=False)
            if set(sd_req) & set(sd_opt):
                raise Rejected('INVALID_REQUEST', 'x-skillDelivery required and optional must be disjoint', retryable=False)
            req_sorted = sorted(sd_req)
            opt_sorted = sorted(sd_opt)
            context_skills = sorted(set(req_sorted) | set(opt_sorted))
            missing_sd = [sid for sid in context_skills if sid not in bundled_skills]
            if missing_sd:
                raise Rejected('CONTEXT_UNRESOLVED', 'Strict x-skillDelivery references non-bundled/unauthorized skill(s): ' + ','.join(missing_sd), retryable=False)
            for sid in context_skills:
                sroot = compile_target.parent / 'skills' / sid
                try:
                    sm = self.c.lint.read_json(sroot / 'manifest.json')
                    entry_txt = (sroot / (sm.get('entry') or 'SKILL.md')).read_text(encoding='utf-8-sig')
                except (OSError, ValueError, UnicodeError) as exc:
                    raise Rejected('CONTEXT_UNRESOLVED', 'Strict x-skillDelivery skill unreadable: ' + sid, retryable=False) from exc
                fm = helpers_context._parse_frontmatter(entry_txt)
                if isinstance(fm, dict) and fm.get('disable-model-invocation') is True:
                    raise Rejected('INVALID_REQUEST', 'disable-model-invocation skill forbidden in strict contextSkills: ' + sid, retryable=False)
            skill_delivery_trace = {
                'mode': 'strict',
                'nodeId': sd_node,
                'requestedRequired': req_sorted,
                'requestedOptional': opt_sorted,
                'appliedPlan': 'R0',
                'demotedOptionalSkills': [],
            }
            if raw_sd.get('graphAnchor') is not None:
                ga = raw_sd['graphAnchor']
                if not isinstance(ga, dict) or set(ga.keys()) != {'path', 'sha256', 'graphSha256'}:
                    raise Rejected('INVALID_REQUEST', 'x-skillDelivery.graphAnchor must contain exactly path/sha256/graphSha256', retryable=False)
                skill_delivery_trace['graphAnchor'] = dict(ga)
        raw_opt_out = payload.get('x-skillOptOut')
        if raw_opt_out is not None:
            if skill_delivery_trace is None:
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut requires strict x-skillDelivery', retryable=False)
            if not isinstance(raw_opt_out, dict) or set(raw_opt_out.keys()) != {'profile', 'skills'}:
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut must be an object with exact keys profile/skills', retryable=False)
            oo_profile = raw_opt_out.get('profile')
            if not isinstance(oo_profile, str) or not re.fullmatch(r'[a-z][a-z0-9-]{0,31}', oo_profile):
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut.profile must match ^[a-z][a-z0-9-]{0,31}$', retryable=False)
            oo_skills = raw_opt_out.get('skills')
            if not isinstance(oo_skills, list) or len(oo_skills) == 0:
                raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills must be a non-empty array', retryable=False)
            oo_seen = set()
            oo_entries = []
            for entry in oo_skills:
                if not isinstance(entry, dict) or set(entry.keys()) != {'skillId', 'reason'}:
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills[] must contain exact keys skillId/reason', retryable=False)
                sid = entry.get('skillId')
                reason = entry.get('reason')
                if not isinstance(sid, str) or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,127}', sid):
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills[].skillId must be a valid bare lowercase skill id', retryable=False)
                if sid in oo_seen:
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills contains duplicate skillId: ' + sid, retryable=False)
                if not isinstance(reason, str) or not reason.strip() or re.search(r'\b(tbd|todo)\b', reason, re.IGNORECASE) or '待定' in reason or '占位' in reason:
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut.skills[].reason must be a non-empty non-placeholder string', retryable=False)
                if sid in set(context_skills):
                    raise Rejected('INVALID_REQUEST', 'x-skillOptOut overlaps delivered x-skillDelivery skill: ' + sid, retryable=False)
                if sid not in bundled_skills:
                    raise Rejected('CONTEXT_UNRESOLVED', 'x-skillOptOut references non-bundled skill: ' + sid, retryable=False)
                oo_seen.add(sid)
                oo_entries.append({'skillId': sid, 'reason': reason.strip()})
            skill_delivery_trace['optOut'] = {
                'profile': oo_profile,
                'skills': sorted(oo_entries, key=lambda r: r['skillId']),
            }
        else:
            if skill_delivery_trace is None:
                context_skills = sorted(set(plan['scenarioSkills'])) if plan['scenarioSkills'] else declared_skills
        existing_skill_ids = {r['id'] for r in resolved['resources'] if r.get('kind') == 'skill'}
        for sid in context_skills:
            if sid in existing_skill_ids or sid not in bundled_skills:
                continue
            sroot = compile_target.parent / 'skills' / sid
            sm = self.c.lint.read_json(sroot / 'manifest.json')
            resolved['resources'].append({'key': 'skill:' + sid, 'kind': 'skill', 'id': sid, 'version': str(sm.get('version') or ''), 'path': str(sroot), 'manifestSha256': file_hash(sroot / 'manifest.json'), 'contentManifestSha256': file_hash(sroot / 'SHA256SUMS'), 'resolvedFrom': source('resource-root', sroot / 'SHA256SUMS'), 'dependencies': []})
            existing_skill_ids.add(sid)
        tier_execution['scenario'] = plan['scenario']
        tier_execution['expandedGraphSha256'] = plan['expandedGraphSha256']
        tier_execution['contextSkills'] = context_skills
        if skill_delivery_trace is not None:
            tier_execution['x-skillDeliveryTrace'] = skill_delivery_trace
        is_v14_req = (request.get('schemaVersion') == 'ai-run-protocol/v1.4')
        if is_v14_req:
            tier_execution['graphHashKind'] = plan.get('graphHashKind') or 'ai-expanded-graph/v1'
            if isolation_meta is not None:
                tier_execution['resourceIsolation'] = isolation_meta
            sel_ep = resolved['selection'].pop('x-embeddedParent', None)
            if sel_ep is not None:
                resolved['selection']['embeddedParent'] = sel_ep
        else:
            if isolation_meta is not None:
                tier_execution['x-resourceIsolation'] = isolation_meta
        project_ref = payload.get('x-project') or {}
        environment_snapshot = None
        if project_ref.get('statePath'):
            try:
                project_state = json.loads(Path(project_ref['statePath']).read_text(encoding='utf-8'))
                env = project_state.get('environment')
                if isinstance(env, dict) and env.get('schema'):
                    environment_snapshot = {'ref': str(project_ref['statePath']) + '#/environment', 'snapshotRev': int(env.get('rev', 0))}
            except (OSError, ValueError):
                environment_snapshot = None
        lock_version = 'ai-run-lock/v1.5' if is_v14_req else 'ai-run-lock/v1.4' if project_ref else 'ai-run-lock/v1.3' if software_layer else 'ai-run-lock/v1.2'
        lock = {'schemaVersion': lock_version, 'recordType': 'execution', 'runId': request['runId'], 'parentRunId': payload['parentRunId'], 'platform': self.platform, 'createdAt': now(), 'runRoot': str(store.root), 'canonicalization': 'sha256-cjson-safe-v1', 'selection': resolved['selection'], 'resources': helpers_plan.lock_resources(resolved['resources']), 'input': inp, 'execution': dict({'maxParallel': 1, 'resume': False, 'stages': stage_items, **({'software': software_layer['block']} if software_layer else {})}, **tier_execution)}
        if skill_delivery_trace is None:
            lock['execution']['contextSkills'] = sorted(set(lock['execution'].get('contextSkills') or []) | set(helpers_context.declared_context(lock, self, store=store)['skills']))
        helpers_context.verify_context(lock, self, store=store)
        menu_res = helpers_context.build_menu_snapshot(self, lock, store=store)
        menu_xml = ''
        if menu_res is not None:
            store.write('catalog/menu-snapshot.json', menu_res['snapshot'], exclusive=True)
            lock['execution']['catalogSha256'] = file_hash(store.root / 'catalog' / 'menu-snapshot.json')
            if menu_res['skipped']:
                store.write('diagnostics/menu-skip.json', {'schema': 'ai-skill-menu-skip/v1', 'skippedNonEntry': menu_res['skipped']}, exclusive=True)
            menu_xml = helpers_context.render_available_skills_xml(menu_res['snapshot'], self, lock, store=store)
        lock['execution']['contextBudget'] = helpers_context.locked_budget(lock, plan['stages'], self.config.get('contextWindowTokens'), self, menu_xml=menu_xml, store=store)
        # Pre-dispatch ACL validation if stage carries acl / x-acl declaration (#148 Q1)
        if stage_items:
            import acl_guard
            for s_item in stage_items:
                acl_obj = s_item.get('acl') if 'acl' in s_item else s_item.get('x-acl')
                if acl_obj is not None:
                    try:
                        acl_guard.validate_lock_acl_record(acl_obj)
                    except acl_guard.AclDenyError as exc:
                        raise Rejected('UNAUTHORIZED', str(exc), retryable=False) from exc
        if lock_version == 'ai-run-lock/v1.5' and project_ref:
            lock['environmentSnapshot'] = environment_snapshot
        elif project_ref:
            lock['environmentSnapshot'] = environment_snapshot
        if 'graphHashKind' in (lock.get('execution') or {}):
            ghk = lock['execution']['graphHashKind']
            if ghk not in ('ai-expanded-graph/v1', 'ai-expanded-graph/v2'):
                raise Rejected('VERSION_CONFLICT', 'Unsupported graphHashKind: ' + str(ghk), retryable=False)
        self.c.validate('run-lock', lock)
        store.write('run-lock.json', lock, exclusive=True)
        for item in files:
            if item['path'].startswith('inputs/project/'):
                dest = relative_path(store.root, 'work/project/' + item['path'][len('inputs/project/'):])
                write_bytes(dest, relative_path(store.root, item['path']).read_bytes(), exclusive=True)
        capabilities_sha256 = file_hash(self.config['capabilities'])
        environment = helpers_context.environment_summary(lock, plan, capabilities, capabilities_sha256, self.config)
        store.write('reports/prepare-diagnostics.json', {'findings': resolved['findings'], 'permissions': permissions, 'capabilitiesSha256': capabilities_sha256}, exclusive=True)
        handoff = self._handoff_in(store, request, lock, plan, selected[2], environment=environment)
        if 'run-handoff.schema.json' in self.c.validators:
            self.c.validate('run-handoff', handoff)
        store.write('run-handoff.json', handoff, exclusive=True)
        state = {'schemaVersion': 'ai-run-state/v1.3' if lock_version == 'ai-run-lock/v1.5' else 'ai-run-state/v1.1', 'runId': request['runId'], 'lockSha256': self.c.hash(lock), 'stateRevision': 0, 'lastEventSequence': 1, 'lastEventSha256': '0' * 64, 'status': 'prepared', 'outcome': 'known', 'stopRequested': False, 'activeAttempt': None, 'completed': [], 'managedProcesses': [], 'finalOutput': [], 'error': None, 'updatedAt': now()}
        if imported:
            state['completed'] = handoff_layer.seed(imported['bundle'], imported['directory'], store.root)
            state['x-handoff'] = {'fromRun': imported['bundle']['runId'], 'exportedLockSha256': imported['bundle']['lockSha256'], 'manifestSha256': imported['bundle']['integrity']['manifestSha256'], 'stages': [s['stageId'] for s in imported['bundle']['stages']], 'environmentDelta': imported['environmentDelta']}
            store.write('reports/handoff-import.json', {'schema': 'ai-handoff-import/v1', 'sourceRun': imported['bundle']['runId'], 'sourcePlatform': imported['bundle']['platform'], 'bundleManifestSha256': imported['bundle']['integrity']['manifestSha256'], 'exportedLockSha256': imported['bundle']['lockSha256'], 'versionsCheckedEqual': True, 'environmentDelta': imported['environmentDelta'], 'stages': [s['stageId'] for s in imported['bundle']['stages']]}, exclusive=True)
        if arbitration_key:
            state['x-arbitration'] = {'key': str(arbitration_key)}
        event = event_for(self.c, lock, state, None, request['requestId'], 'prepared')
        response = self.response(request, state, **{'x-environment': environment})
        with store.lease():
            store.commit(None, state, [event], self.receipt(request, response, [event]), self.receipt_path(request))
        if rigor == 'fast' and request.get('schemaVersion') == 'ai-run-protocol/v1.3':
            claim = {'schemaVersion': 'ai-run-protocol/v1.3', 'kind': 'request', 'requestId': request['requestId'] + '-claim', 'operation': 'next', 'runId': request['runId'], 'idempotencyKey': request['idempotencyKey'] + '-claim', 'expectedStateRevision': state['stateRevision'], 'payload': {}}
            try:
                claimed = self.dispatch(claim)
            except Exception:
                claimed = None
            if claimed and claimed.get('ok') and (claimed.get('result') or {}).get('task'):
                response = self.response(request, claimed['result']['state'], task=claimed['result']['task'], reason=claimed['result'].get('reason', 'claimed'), **{'x-environment': environment})
                with store.lease():
                    store.write_receipt_upsert(self.receipt_path(request), self.receipt(request, response, [event]))
        return response

    def verify(self, store, state, lock):
        if 'graphHashKind' in (lock.get('execution') or {}):
            ghk = lock['execution']['graphHashKind']
            if ghk not in ('ai-expanded-graph/v1', 'ai-expanded-graph/v2'):
                raise Rejected('VERSION_CONFLICT', 'Unsupported graphHashKind: ' + str(ghk), retryable=False)
        self.c.validate('run-lock', lock)
        self.c.validate('state', state)
        if self.c.hash(lock) != state['lockSha256']:
            raise Rejected('HASH_MISMATCH', 'Immutable execution lock changed')
        runner = next((row for row in lock['resources'] if row.get('kind') == 'runner'), None)
        scanner = next((row for row in lock['resources'] if row.get('kind') == 'workflow' and row.get('id') == 'repo-lint'), None)
        if runner is None or self.resource_root('runner', runner['id']) != Path(__file__).resolve().parent or unlinked(self.config['runner']) != self.resource_root('runner', runner['id']):
            raise Rejected('VERSION_CONFLICT', 'Resume must use the runner implementation pinned by this run')
        if scanner is None or self.resource_root('workflow', 'repo-lint') != unlinked(self.c.scanner):
            raise Rejected('VERSION_CONFLICT', 'Resume must use the scanner release pinned by this run')
        verify_files(store.root, lock['input']['files'])
        for completed in state['completed']:
            verify_files(store.root, completed['outputs'] + [g['evidence'] for g in completed['gates']])
        import resource_store
        iso_meta = helpers_plan._isolation_meta(lock)
        for resource in lock['resources']:
            (kind, ident) = (resource['kind'], resource['id'])
            root = helpers_plan._lock_resource_root(self, lock, kind, ident, store=store)
            if kind in {'workflow', 'agent', 'skill', 'pack', 'runner', 'contracts'}:
                if iso_meta is not None and kind in resource_store.ISOLATED_KINDS and (not (kind == 'workflow' and ident == 'repo-lint')):
                    try:
                        resource_store.verify_tree_strict(root, expected_sums_sha256=resource['sha256'], verify_subroots=True)
                    except (OSError, ValueError) as exc:
                        raise Rejected('HASH_MISMATCH', 'Locked release content changed: ' + kind + ':' + ident + ' (' + str(exc) + ')') from exc
                else:
                    if file_hash(root / 'SHA256SUMS') != resource['sha256']:
                        raise Rejected('HASH_MISMATCH', 'Locked release identity changed: ' + kind + ':' + ident)
                    manifest = self.c.lint.read_json(root / 'manifest.json')
                    scanner = self.c.lint.Scanner(self.config['toolRoot'], self.config['agentRoot'])
                    scanner.integrity(root, manifest, (kind, ident, str(manifest.get('version'))))
                    if scanner.findings:
                        raise Rejected('HASH_MISMATCH', 'Locked release content changed: ' + kind + ':' + ident)
            elif file_hash(root) != resource['sha256']:
                raise Rejected('HASH_MISMATCH', 'Environment snapshot changed: ' + kind + ':' + ident)
        if self.config.get('hostEnvironmentManifest'):
            runner = next((r for r in lock['resources'] if r.get('kind') == 'runner'))
            if Path(__file__).resolve().parent != self.resource_root('runner', runner['id']):
                raise Rejected('HASH_MISMATCH', 'Consumer loaded a different runner implementation')

    def discard_uncommitted_run_dir(self, request):
        """F2: a prepare that never committed must not leave its run directory behind.

        The directory is removed only when it belongs to this request (its
        prepare-request.json carries this requestId) and no run-lock was
        committed, so a concurrent prepare for the same id is never disturbed.
        """
        run_id = request.get('runId')
        if not isinstance(run_id, str):
            return
        try:
            store = self.store(run_id)
        except Rejected:
            return
        root = store.root
        if not root.exists() or (root / 'run-lock.json').exists():
            return
        record_path = root / 'prepare-request.json'
        if not record_path.is_file():
            return
        try:
            prior = self.c.read(record_path)
        except Exception:
            return
        if prior.get('requestId') != request.get('requestId'):
            return
        try:
            rejected_root = Path(self.config['runsRoot']).parent / 'logs' / 'wf-runner' / 'rejected'
            rejected_root.mkdir(parents=True, exist_ok=True)
            target = rejected_root / ('%s-%d' % (run_id, int(time.time())))
            shutil.move(str(root), str(target))
            (target / 'DISCARDED.txt').write_text('uncommitted run directory preserved by D-45; discarded at %s' % now(), encoding='utf-8')
            return
        except Exception:
            shutil.rmtree(root, ignore_errors=True)

    def seal(self, run_id, output_paths, gate_paths):
        store = self.store(run_id)
        with store.lease():
            state = store.read('state.json')
            active = state['activeAttempt']
            if not active or state['stopRequested'] or state['status'] in helpers_plan.TERMINAL | {'blocked'}:
                raise Rejected('TERMINAL_RUN', 'No active attempt accepts evidence')
            work = relative_path(store.root, 'work/project')
            prefix = f"evidence/{active['stageId']}/{active['attempt']}/"
            outputs = []
            aliases = set()

            def snapshot(relative, target):
                src = relative_path(work, relative)
                data = src.read_bytes()
                dest = relative_path(store.root, prefix + target)
                if dest.exists():
                    if dest.read_bytes() != data:
                        raise Rejected('HASH_MISMATCH', 'Immutable attempt evidence already exists')
                else:
                    write_bytes(dest, data, exclusive=True)
                if src.read_bytes() != data:
                    raise Rejected('INPUT_MISMATCH', 'Output changed while sealing evidence')
                return record(store.root, dest)
            for path in sorted(output_paths):
                if path.casefold() in aliases:
                    raise Rejected('UNAUTHORIZED', 'Duplicate output alias')
                aliases.add(path.casefold())
                outputs.append(snapshot(path, path))
            gates = []
            for (gate_id, path) in sorted(gate_paths.items()):
                if not re.fullmatch('[A-Za-z0-9_-]+', gate_id):
                    raise Rejected('UNAUTHORIZED', 'Invalid gate identity')
                evidence = snapshot(path, '_gates/' + gate_id + '.json')
                gates.append({'gateId': gate_id, 'status': 'pass', 'inputSha256': active['inputSha256'], 'outputManifestSha256': self.c.hash(outputs), 'evidence': evidence})
            return {k: active[k] for k in ('stageId', 'attempt', 'inputSha256', 'artifacts')} | {'outputs': outputs, 'gates': gates}
