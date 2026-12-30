"""Architecture 3.0 (proposal v2, section 6.2): the software-call gate chain.

One place holds the order, so the order is machine-judgeable instead of folklore:

    declared -> snapshot -> profile -> boundary -> consent -> arguments -> idempotency -> dispatch

Every gate appends to the trail before it raises, and the caller persists the trail in a
finally-block, so a refusal leaves the same auditable shape as a pass. Nothing in here knows
a platform's name, a path layout or an interpreter: facts are handed in by the engine, and the
first dispatching action is the only thing allowed to touch the gateway.
"""
import json
import re
from runtime_core import Rejected

CHAIN = ('declared', 'snapshot', 'profile', 'boundary', 'consent', 'arguments', 'idempotency')

# An unbounded boundary declaration is not a boundary. Rejected at the schema layer too
# (section 7.3); kept here because the schema cannot see what the *request* supplied.
UNBOUNDED = ('*', 'any', 'all', '0.0.0.0/0', '::/0', '')

CONSENT_STRENGTH = {'auto': 0, 'confirm-stage': 1, 'confirm-call': 2}

PERMISSION_AXES = ('filesystem', 'network', 'credentials', 'process', 'sideEffects')
PROFILE_REQUIRED_AXES = PERMISSION_AXES
PROFILE_OPTIONAL_KEYS = ('hosts', 'pathRoots', 'ports')
PROFILE_ALLOWED_KEYS = frozenset(PROFILE_REQUIRED_AXES + ('consent',) + PROFILE_OPTIONAL_KEYS)

PROFILE_NAME_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z')
AXIS_PATTERNS = {
    'filesystem': re.compile(r'^(none|read|workspace|system|paths:.+)\Z'),
    'network': re.compile(r'^(none|loopback|scoped|public|scoped:.+)\Z'),
    'credentials': re.compile(r'^(none|reference:[A-Za-z0-9._-]+)\Z'),
    'process': re.compile(r'^(none|self|children)\Z'),
    'sideEffects': re.compile(r'^(none|local-write|external)\Z'),
}


class Trail(list):
    """The ordered record of what the chain actually asked, in the order it asked."""

    def step(self, gate, result, code=None, named=None):
        self.append({'gate': gate, 'result': result, 'code': code, 'named': named or {}})


def _brief(named):
    return '; '.join(k + '=' + json.dumps(v, sort_keys=True, ensure_ascii=False)
                     for k, v in sorted(named.items()))


def _refuse(trail, gate, code, message, named):
    if trail is not None:
        trail.step(gate, 'refused', code, named)
    # The envelope carries code + message only, so what the gate looked at goes into the text.
    raise Rejected(code, 'software gate ' + gate + ': ' + message + ' [' + _brief(named) + ']')


def _pass(trail, gate, named=None):
    trail.step(gate, 'passed', None, named)


def _canonical_value(value):
    """Canonical form ignoring dict key order and scalar list element order."""
    if isinstance(value, dict):
        return {k: _canonical_value(value[k]) for k in sorted(value)}
    if isinstance(value, list):
        items = [_canonical_value(v) for v in value]
        if all(not isinstance(v, (dict, list)) for v in items):
            return sorted(items, key=lambda x: (type(x).__name__, json.dumps(x, sort_keys=True, ensure_ascii=False)))
        return items
    return value


def _validate_bounded_str_list(trail, profile_name, key, values):
    if not isinstance(values, list) or not values:
        _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                key + ' must be a non-empty array of bounded strings',
                {'configKey': 'softwareProfiles', 'profile': profile_name, 'invalidKeys': [key]})
    seen = set()
    for item in values:
        if not isinstance(item, str) or item in UNBOUNDED or item in seen:
            _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                    key + ' contains an invalid, unbounded, or duplicate value',
                    {'configKey': 'softwareProfiles', 'profile': profile_name, 'invalidKeys': [key]})
        seen.add(item)


def validate_profiles(profiles, trail=None):
    """Validate ALL declared softwareProfiles entries; return {name: effectiveConsent}.

    Enforces #140 Q1/Q4/Q6:
    - Top-level must be a dict; every entry must be a dict with only known keys.
    - Required axes must be non-empty unique string lists matching anchored patterns.
    - Legacy exemption ONLY when 'consent' is absent AND filesystem lacks 'system' AND
      sideEffects lacks 'local-write'/'external' (effective consent = 'auto').
    - consent: null / "" / unknown string always rejected.
    - Floors: system or external -> confirm-call; local-write -> >= confirm-stage.
    """
    if not isinstance(profiles, dict):
        _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                'softwareProfiles must be a mapping object',
                {'configKey': 'softwareProfiles'})
    effective = {}
    for name, entry in sorted(profiles.items()):
        if not isinstance(name, str) or not PROFILE_NAME_RE.fullmatch(name):
            _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                    'software profile name is invalid',
                    {'configKey': 'softwareProfiles', 'profile': name})
        if not isinstance(entry, dict):
            _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                    'software profile entry must be an object',
                    {'configKey': 'softwareProfiles', 'profile': name})
        unknown = sorted(set(entry.keys()) - PROFILE_ALLOWED_KEYS)
        if unknown:
            _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                    'software profile contains disallowed keys',
                    {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': unknown})
        for axis in PROFILE_REQUIRED_AXES:
            vals = entry.get(axis)
            if not isinstance(vals, list) or not vals:
                _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                        'software profile axis ' + axis + ' must be a non-empty array',
                        {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': [axis]})
            seen = set()
            pat = AXIS_PATTERNS[axis]
            for item in vals:
                if not isinstance(item, str) or not pat.fullmatch(item) or '\n' in item or '\r' in item or item in seen:
                    _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                            'software profile axis ' + axis + ' contains an invalid or duplicate value',
                            {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': [axis]})
                seen.add(item)
        for key in ('hosts', 'pathRoots'):
            if key in entry:
                _validate_bounded_str_list(trail, name, key, entry[key])
        if 'ports' in entry:
            ports = entry['ports']
            if not isinstance(ports, list) or not ports:
                _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                        'ports must be a non-empty array of integers 1..65535',
                        {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['ports']})
            seen_ports = set()
            for port in ports:
                if isinstance(port, bool) or not isinstance(port, int) or port < 1 or port > 65535 or port in seen_ports:
                    _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                            'ports contains an invalid or duplicate port',
                            {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['ports']})
                seen_ports.add(port)
        fs_set = set(entry['filesystem'])
        se_set = set(entry['sideEffects'])
        requires_call = ('system' in fs_set) or ('external' in se_set)
        requires_stage = ('local-write' in se_set) and ('external' not in se_set)
        if 'consent' not in entry:
            if requires_call or requires_stage:
                _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                        'consent is required for profiles granting system, local-write, or external',
                        {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
            effective[name] = 'auto'
        else:
            cval = entry['consent']
            if not isinstance(cval, str) or cval not in CONSENT_STRENGTH:
                _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                        'consent must be one of auto, confirm-stage, confirm-call',
                        {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
            if requires_call and cval != 'confirm-call':
                _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                        'profiles granting system filesystem or external sideEffects require consent=confirm-call',
                        {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
            if requires_stage and CONSENT_STRENGTH[cval] < CONSENT_STRENGTH['confirm-stage']:
                _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                        'profiles granting local-write sideEffects require consent>=confirm-stage',
                        {'configKey': 'softwareProfiles', 'profile': name, 'invalidKeys': ['consent']})
            effective[name] = cval
    return effective


def _strictly_narrower(left_entry, right_entry):
    """Partial order P < Q across the 5 permission axes by set inclusion."""
    strict = False
    for axis in PERMISSION_AXES:
        ls = set(left_entry[axis])
        rs = set(right_entry[axis])
        if not (ls <= rs):
            return False
        if ls < rs:
            strict = True
    return strict


def _is_valid_boundary(boundary):
    if not isinstance(boundary, dict) or not boundary:
        return False
    for key, values in boundary.items():
        if not isinstance(values, list) or not values:
            return False
        if key == 'ports':
            if any(not isinstance(v, int) or isinstance(v, bool) or not (1 <= v <= 65535) for v in values):
                return False
        elif any(not isinstance(v, str) or not v or v in UNBOUNDED for v in values):
            return False
    return True


def request_digest(hasher, call):
    """The exact bytes of this call, canonically. A confirmation authorises this and nothing else."""
    return hasher({'softwareId': call['softwareId'], 'softwareVersion': call['softwareVersion'],
                   'capability': call['capability'], 'arguments': call['arguments'],
                   'stageId': call['stageId'], 'attempt': call['attempt']})


def identity_digest(hasher, call):
    """The call *site*: stable when the same attempt is replayed, even if the recipe is later
    re-resolved. Compared against request_digest to tell a replay from a conflicting reuse."""
    return hasher({'stageId': call['stageId'], 'attempt': call['attempt'],
                   'inputSha256': call.get('inputSha256'), 'softwareId': call['softwareId'],
                   'capability': call['capability']})


def evaluate(facts, hasher, trail):
    """Run the chain for one software-call.

    facts keys: stage (the compiled plan binding), dependencies (the workflow manifest's
    dependencies.software map), platform (the software declarations the config carries), inventory (the
    gateway's answer to an inventory message), capability (the manifest capability record),
    argumentSchema, consent (token or None), priorCalls (the run's software-call ledger).

    Returns {'idempotencyKey': ..., 'replay': record or None}; raises Rejected otherwise.
    """
    stage = facts['stage']
    call = dict(stage, stageId=stage['stageId'], attempt=stage.get('attempt', 1))
    software_id = call['softwareId']
    capability_name = call['capability']

    # 1. declared: the workflow pinned this software, and the platform gave the engine a
    #    gateway and a recipe root to resolve it through.
    pinned = (facts.get('dependencies') or {}).get(software_id)
    if not pinned:
        _refuse(trail, 'declared', 'INVALID_REQUEST',
                'the workflow manifest does not list this software in dependencies.software',
                {'softwareId': software_id, 'manifestKey': 'dependencies.software'})
    platform = facts.get('platform') or {}
    for key in ('softwareRoot', 'softwareGateway'):
        if not platform.get(key):
            _refuse(trail, 'declared', 'CAPABILITY_UNAVAILABLE',
                    'the platform declares no ' + key + ', so no software can be resolved here',
                    {'configKey': key, 'softwareId': software_id})
    inventory = facts.get('inventory') or {}
    version = inventory.get('installedVersion')
    if version != pinned:
        _refuse(trail, 'declared', 'VERSION_CONFLICT',
                'the manifest pins ' + str(pinned) + ' but the release resolves as ' + str(version),
                {'softwareId': software_id, 'pinned': pinned, 'resolved': version})
    call['softwareVersion'] = version
    _pass(trail, 'declared', {'softwareId': software_id, 'softwareVersion': version})

    # 2. capability in the frozen snapshot (section 4.4 / C-4).
    if not inventory.get('frozen'):
        _refuse(trail, 'snapshot', 'CAPABILITY_UNAVAILABLE',
                'the capability snapshot is not frozen, so membership cannot be judged; this is '
                'not reported as drift because there is no baseline to drift from',
                {'softwareId': software_id, 'field': 'capabilities.snapshot.json#frozen'})
    names = sorted(c['name'] for c in inventory['capabilities'])
    if capability_name not in names:
        _refuse(trail, 'snapshot', 'CAPABILITY_UNAVAILABLE',
                'the frozen capability snapshot does not contain this capability',
                {'softwareId': software_id, 'capability': capability_name, 'frozen': names})
    capability = facts.get('capability')
    if not capability:
        # The frozen snapshot lists the capability but the release manifest does not describe it:
        # the recipe's own two texts disagree, which is drift, not a missing install.
        _refuse(trail, 'snapshot', 'SOFTWARE_DRIFT',
                'the snapshot lists this capability but the release manifest does not describe it',
                {'softwareId': software_id, 'capability': capability_name,
                 'field': 'manifest.json#capabilities'})
    _pass(trail, 'snapshot', {'capability': capability_name, 'snapshotSha256': facts['snapshotSha256']})

    # 3. Validate all declared profiles, check dual-source residue, then pick partial-order minimal.
    allowed = platform.get('softwareProfiles')
    if platform.get('legacySoftwareProfilesPresent'):
        legacy = platform.get('legacySoftwareProfiles')
        if not isinstance(legacy, dict) or not isinstance(allowed, dict) or _canonical_value(legacy) != _canonical_value(allowed):
            _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                    'main config carries a residual softwareProfiles key that differs from softwareGatewayConfig.softwareProfiles',
                    {'configKey': 'softwareProfiles', 'softwareId': software_id})
    effective_consents = validate_profiles(allowed, trail=trail)
    requests = dict(capability.get('permissionRequests') or {})
    requests['sideEffects'] = capability.get('sideEffects')
    perm_candidates = [
        name for name in sorted(allowed)
        if all(_honours(allowed[name].get(dimension), value) for dimension, value in requests.items())
    ]
    if not perm_candidates:
        _refuse(trail, 'profile', 'PROFILE_NOT_DECLARED',
                'no declared software profile covers this capability request',
                {'softwareId': software_id, 'capability': capability_name,
                 'requested': requests, 'declaredProfiles': sorted(allowed)})

    needs_boundary = requests.get('network') not in (None, 'none') or \
        requests.get('filesystem') not in (None, 'none') or requests['sideEffects'] == 'external'
    boundary = facts.get('boundary')
    candidates = perm_candidates
    if needs_boundary and _is_valid_boundary(boundary):
        boundary_candidates = []
        missing_keys = set()
        for name in perm_candidates:
            grants = allowed[name]
            covered = True
            for dimension, values in sorted(boundary.items()):
                if dimension not in grants or not (set(values) <= set(grants[dimension])):
                    covered = False
                    missing_keys.add(dimension)
            if covered:
                boundary_candidates.append(name)
        if not boundary_candidates:
            _refuse(trail, 'boundary', 'EGRESS_DENIED',
                    'no covering software profile satisfies the declared externalBoundary',
                    {'missingBoundaryKeys': sorted(missing_keys), 'candidates': sorted(perm_candidates),
                     'declared': boundary})
        candidates = boundary_candidates

    minimals = [
        name for name in candidates
        if not any(_strictly_narrower(allowed[other], allowed[name]) for other in candidates if other != name)
    ]
    minimals.sort(key=lambda n: (-CONSENT_STRENGTH[effective_consents[n]], n))
    profile_name = minimals[0]
    _pass(trail, 'profile', {
        'profile': profile_name,
        'requested': requests,
        'candidates': sorted(candidates),
        'tiedProfiles': sorted(minimals),
    })

    # 4. external interaction boundary (section 7.3): needed whenever the capability leaves
    #    the machine or writes, unbounded values never count as a boundary.
    if needs_boundary:
        if not boundary:
            _refuse(trail, 'boundary', 'EGRESS_DENIED',
                    'the capability asks for ' + repr(sorted(requests.items())) + ' and the request '
                    'declared no external boundary',
                    {'softwareId': software_id, 'capability': capability_name})
        grants = allowed[profile_name] or {}
        for dimension, values in sorted(boundary.items()):
            if not values or any(v in UNBOUNDED for v in values):
                _refuse(trail, 'boundary', 'EGRESS_DENIED',
                        'an unbounded value is not a boundary declaration',
                        {'dimension': dimension, 'declared': values})
            if dimension not in grants:
                _refuse(trail, 'boundary', 'PROFILE_NOT_DECLARED',
                        'the profile says nothing about ' + dimension + ', so it cannot grant it',
                        {'profile': profile_name, 'dimension': dimension})
            extra = sorted(set(values) - set(grants[dimension]), key=repr)
            if extra:
                _refuse(trail, 'boundary', 'EGRESS_DENIED',
                        'the request asks for targets the platform profile does not grant',
                        {'dimension': dimension, 'notGranted': extra})
    _pass(trail, 'boundary', {'declared': boundary or 'not-required'})

    # 5. consent gate: the stricter of what the recipe suggests and what the profile insists on.
    raw_suggested = capability.get('consent', 'auto')
    suggested = CONSENT_STRENGTH.get(raw_suggested, 2) if isinstance(raw_suggested, str) else 2
    insisted = CONSENT_STRENGTH[effective_consents[profile_name]]
    required_consent = 'auto' if suggested == 0 and insisted == 0 else \
        ('confirm-call' if max(suggested, insisted) == 2 else 'confirm-stage')
    request_sha = request_digest(hasher, call)
    if required_consent != 'auto':
        token = facts.get('consent') or {}
        if token.get('requestSha256') != request_sha:
            _refuse(trail, 'consent', 'CONSENT_REQUIRED',
                    'this call needs confirmation for exactly this request digest; approving one '
                    'request never authorises another',
                    {'softwareId': software_id, 'capability': capability_name,
                     'consent': required_consent, 'expectedRequestSha256': request_sha,
                     'gotRequestSha256': token.get('requestSha256')})
        if token.get('expiresAt') and token['expiresAt'] < facts.get('now', ''):
            _refuse(trail, 'consent', 'CONSENT_REQUIRED',
                    'the confirmation has expired', {'expiresAt': token['expiresAt']})
    _pass(trail, 'consent', {'consent': required_consent})

    # 6. argument schema.
    from jsonschema import Draft202012Validator
    errors = sorted(Draft202012Validator(facts['argumentSchema']).iter_errors(call['arguments']),
                    key=lambda e: list(e.path))
    if errors:
        _refuse(trail, 'arguments', 'INVALID_REQUEST',
                'the mapped arguments violate the capability input schema: ' + errors[0].message,
                {'softwareId': software_id, 'capability': capability_name,
                 'path': '/'.join(str(p) for p in errors[0].path)})
    _pass(trail, 'arguments', {'count': len(call['arguments'])})

    # 7. idempotency: the same call site with the same bytes is a replay, never a second
    #    dispatch; the same site with different bytes is a conflict, not a retry.
    key = identity_digest(hasher, call)
    for prior in facts.get('priorCalls') or []:
        if prior.get('idempotencyKey') == key:
            if prior.get('requestSha256') != request_sha:
                _refuse(trail, 'idempotency', 'IDEMPOTENCY_CONFLICT',
                        'this call site already dispatched different bytes',
                        {'softwareId': software_id, 'idempotencyKey': key,
                         'priorRequestSha256': prior.get('requestSha256'),
                         'requestSha256': request_sha})
            _pass(trail, 'idempotency', {'replay': prior.get('sequence')})
            return {
                'idempotencyKey': key,
                'requestSha256': request_sha,
                'replay': prior,
                'profile': profile_name,
                'requiredConsent': required_consent,
            }
    _pass(trail, 'idempotency', {'replay': None})
    return {
        'idempotencyKey': key,
        'requestSha256': request_sha,
        'replay': None,
        'profile': profile_name,
        'requiredConsent': required_consent,
    }


def _honours(granted, value):
    """A profile grants a dimension by listing the values it can honour; '*' is never a grant."""
    if value in (None, 'none'):
        return True
    if isinstance(value, list):
        return all(_honours(granted, item) for item in value)
    if granted is None:
        return False
    return value in (granted if isinstance(granted, list) else [granted])
