"""Machine-readable envelopes shaped after runtime-contracts 1.7.0 ``ai-run-error/v2.1``.

The environment loop reuses the T4 main code ``CAPABILITY_UNAVAILABLE`` and only adds
``reason`` values (``probe_failed`` / ``missing_capability`` / ``render_failed``); no new
main code is introduced. ``operation`` stays inside the contract enum (``status``) because
these envelopes describe the environment-side check, not an engine run operation.
"""

import hashlib

CAPABILITY_REASONS = (
    "missing_capability",
    "resource_unavailable",
    "selection_out_of_pool",
    "permission_denied",
    "binding_missing",
    "profile_invalid",
    "probe_failed",
    "render_failed",
)

MAIN_CODES = ("CAPABILITY_UNAVAILABLE", "INVALID_REQUEST")


def make_request_id(*parts):
    digest = hashlib.sha256("\x1f".join(str(part) for part in parts).encode("utf-8")).hexdigest()
    return "environment-probe-" + digest[:16]


def error_envelope(code, message, reason=None, request_id=None):
    """One ai-run-error/v2.1 envelope; ``reason`` is only legal on CAPABILITY_UNAVAILABLE."""
    if code not in MAIN_CODES:
        raise ValueError("unsupported main code: %r" % (code,))
    if not message:
        raise ValueError("message must not be empty")
    if reason is not None and (code != "CAPABILITY_UNAVAILABLE" or reason not in CAPABILITY_REASONS):
        raise ValueError("reason %r is not legal for code %r" % (reason, code))
    envelope = {
        "schemaVersion": "ai-run-error/v2.1",
        "requestId": request_id or make_request_id(code, reason or "", message),
        "runId": None,
        "operation": "status",
        "phase": "capability",
        "code": code,
        "message": message,
        "retryable": False,
        "outcome": "known",
    }
    if reason is not None:
        envelope["reason"] = reason
    return envelope


def capability_unavailable(reason, message, request_id=None):
    return error_envelope("CAPABILITY_UNAVAILABLE", message, reason=reason, request_id=request_id)