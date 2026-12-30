# -*- coding: utf-8 -*-

from . import core
from . import sqlite_store

ENVIRONMENT_SCHEMA = 'environmentSnapshot/v1'

def environment(pid):
    """T2: the project environment section (environmentSnapshot/v1) or None."""
    return sqlite_store.db_read_project(pid, core.ROOT).get('environment')

def ensure_environment(pid, pins, contract, actor, mode='pinned', model=None):
    """T2: auto-pin the environment on first open; no-op when already present."""

    def apply(state):
        current = state.get('environment')
        if isinstance(current, dict) and current.get('schema') == ENVIRONMENT_SCHEMA:
            return (current, False)
        env = {'schema': ENVIRONMENT_SCHEMA, 'mode': mode if mode in ('pinned', 'follow-current') else 'pinned', 'pins': [{'id': item['id'], 'version': item['version']} for item in pins], 'profileRef': None, 'contract': contract, 'model': model, 'previous': None, 'domainProfile': None, 'updatedAt': core._now(), 'rev': 1}
        state['environment'] = env
        state['rev'] = int(state.get('rev', 0)) + 1
        return (env, True)
    return sqlite_store.db_mutate_project(pid, actor, apply, op='ensure_environment', state_root=core.ROOT)

def upgrade_environment(pid, pins, contract, actor, model=None):
    """T2: replace the environment; the prior snapshot becomes `previous` (at most 2)."""

    def apply(state):
        old = state.get('environment') if isinstance(state.get('environment'), dict) else None
        env = {'schema': ENVIRONMENT_SCHEMA, 'mode': 'pinned', 'pins': [{'id': item['id'], 'version': item['version']} for item in pins], 'profileRef': old.get('profileRef') if old else None, 'contract': contract, 'model': model if model is not None else old.get('model') if old else None, 'previous': old, 'domainProfile': old.get('domainProfile') if old else None, 'updatedAt': core._now(), 'rev': (int(old.get('rev', 0)) if old else 0) + 1}
        if isinstance(old, dict):
            old.pop('previous', None)
        state['environment'] = env
        state['rev'] = int(state.get('rev', 0)) + 1
        return env
    return sqlite_store.db_mutate_project(pid, actor, apply, op='upgrade_environment', state_root=core.ROOT)

def rollback_environment(pid, actor):
    """T2: swap current and previous (at most 2 total)."""

    def apply(state):
        env = state.get('environment')
        if not isinstance(env, dict) or not isinstance(env.get('previous'), dict):
            raise core.Reject('NO_ROLLBACK', 'no previous environment snapshot')
        prev = env['previous']
        current = {key: value for (key, value) in env.items() if key != 'previous'}
        prev['previous'] = current
        prev['rev'] = int(env.get('rev', 0)) + 1
        prev['updatedAt'] = core._now()
        state['environment'] = prev
        state['rev'] = int(state.get('rev', 0)) + 1
        return prev
    return sqlite_store.db_mutate_project(pid, actor, apply, op='rollback_environment', state_root=core.ROOT)

def set_profile(pid, profile, allowed, actor, allowed_teams=None):
    """T4/P16: write the thin domainProfile inline; pool membership is enforced."""

    def apply(state):
        if not isinstance(profile, dict):
            raise core.Reject('PROFILE_INVALID', 'profile must be an object')
        domain = profile.get('domain')
        if not isinstance(domain, dict) or not domain.get('id'):
            raise core.Reject('PROFILE_INVALID', 'profile.domain.id is required')
        pools = {'teams': allowed if allowed_teams is None else allowed_teams, 'experts': allowed}
        for field in ('teams', 'experts'):
            for item in profile.get(field) or []:
                if item not in pools[field]:
                    raise core.Reject('SELECTION_OUT_OF_POOL', field + ' contains id outside the menu: ' + str(item))
        env = state.get('environment')
        if not isinstance(env, dict):
            raise core.Reject('NO_ENVIRONMENT', 'environment snapshot is not initialised')
        env['domainProfile'] = profile
        env['profileRef'] = 'inline'
        env['rev'] = int(env.get('rev', 0)) + 1
        env['updatedAt'] = core._now()
        state['rev'] = int(state.get('rev', 0)) + 1
        return env
    return sqlite_store.db_mutate_project(pid, actor, apply, op='set_profile', state_root=core.ROOT)
