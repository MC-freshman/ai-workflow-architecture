# -*- coding: utf-8 -*-
"""v2 graph runtime helpers (#147/#149/#151/#155 S-05)."""
from __future__ import annotations

import copy
import hashlib
import json
from typing import Any, Dict, List, Optional, Tuple


def is_v2_graph(lock: Dict[str, Any]) -> bool:
    """Single canonical predicate locked by #155: ONLY graphHashKind == 'ai-expanded-graph/v2'."""
    return isinstance(lock, dict) and ((lock.get("execution") or {}).get("graphHashKind") == "ai-expanded-graph/v2")


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def canonical_digest(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def attempt_input_v2(
    initial_input_sha256: str,
    node_id: str,
    attempt: int,
    artifacts: List[Dict[str, Any]],
    input_channels: List[Dict[str, Any]],
    input_memory_recall: Optional[Dict[str, Any]] = None,
) -> str:
    preimage: Dict[str, Any] = {
        "schema": "ai-attempt-input/v2",
        "initialInputSha256": initial_input_sha256,
        "nodeId": node_id,
        "attempt": attempt,
        "artifacts": artifacts,
        "channels": input_channels,
    }
    if input_memory_recall is not None:
        preimage["memoryRecall"] = input_memory_recall
    return canonical_digest(preimage)


def apply_reducer(reducer: str, current: Any, incoming: Any) -> Any:
    """Apply restricted v2 Channel Reducer (#144 Q4)."""
    if reducer == "last_value":
        return copy.deepcopy(incoming)
    if reducer == "keep_first":
        return copy.deepcopy(incoming) if current is None else copy.deepcopy(current)
    if reducer == "sum_int":
        cur_i = 0 if current is None else current
        if not isinstance(cur_i, int) or isinstance(cur_i, bool) or not isinstance(incoming, int) or isinstance(incoming, bool):
            raise ValueError("sum_int reducer requires integer values")
        return cur_i + incoming
    if reducer == "merge_dict":
        base = {} if current is None else copy.deepcopy(current)
        if not isinstance(base, dict) or not isinstance(incoming, dict):
            raise ValueError("merge_dict reducer requires dict values")
        base.update(copy.deepcopy(incoming))
        return base
    if reducer == "append_unique":
        base = [] if current is None else copy.deepcopy(current)
        if not isinstance(base, list) or not isinstance(incoming, list):
            raise ValueError("append_unique reducer requires list values")
        seen = {canonical_bytes(x) for x in base}
        for item in incoming:
            key = canonical_bytes(item)
            if key not in seen:
                base.append(copy.deepcopy(item))
                seen.add(key)
        return base
    raise ValueError(f"unsupported channel reducer: {reducer}")


def eval_router_count_blocking(router_spec: Dict[str, Any], channel_values: Dict[str, Any]) -> Dict[str, Any]:
    """Evaluate routerSpec.countBlocking deterministically (#147)."""
    updates: Dict[str, Any] = {}
    for rule in router_spec.get("countBlocking") or []:
        src = channel_values.get(rule["sourceChannel"])
        cur = src
        ptr = rule.get("pointer") or ""
        if ptr:
            for seg in ptr.lstrip("/").split("/"):
                if not seg:
                    continue
                seg = seg.replace("~1", "/").replace("~0", "~")
                if isinstance(cur, dict) and seg in cur:
                    cur = cur[seg]
                else:
                    raise ValueError(f"routerSpec pointer unresolved: {rule['sourceChannel']}{ptr}")
        if not isinstance(cur, list):
            raise ValueError(f"routerSpec pointer target is not an array: {rule['sourceChannel']}{ptr}")
        out_obj: Dict[str, int] = {}
        total = 0
        for bucket in rule["buckets"]:
            stages = set(bucket["stages"])
            cnt = sum(1 for item in cur if isinstance(item, dict) and item.get("blocking") is True and item.get("stage") in stages)
            out_obj[bucket["field"]] = cnt
            total += cnt
        if rule.get("totalField"):
            out_obj[rule["totalField"]] = total
        updates[rule["outputChannel"]] = out_obj
    return updates


def format_memory_recall_block(block_text: Optional[str]) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Return (text, inputMemoryRecall_meta_or_None) for v2 prompt node when reads contains memoryRecall."""
    if not isinstance(block_text, str) or not block_text.strip():
        return "", None
    raw = block_text.encode("utf-8")
    return block_text, {"blockSha256": hashlib.sha256(raw).hexdigest(), "blockSize": len(raw)}


def init_g10_ledger() -> Dict[str, Any]:
    """Initialize canonical 7-key ai-g10-ledger/v1 matching team-sw-dev/team-graph.json."""
    return {
        "schema": "ai-g10-ledger/v1",
        "reviewRounds": 0,
        "lastStatus": "none",
        "fingerprints": {},
        "lastTrip": None,
        "grantedExtraSupersteps": 0,
        "gateRefs": [],
    }


def evaluate_g10_breakers(
    ledger: Optional[Dict[str, Any]],
    *,
    superstep: int,
    max_supersteps: int,
    repeat_limit: int,
    node_id: Optional[str] = None,
    fingerprint: Optional[str] = None,
    schema_invalid: bool = False,
    gate_ref: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Evaluate G10 dual breakers (maxSupersteps + repeatLimit) and optional schema-invalid trip.

    Returns (updated_ledger, last_trip_or_None). Matches team-sw-dev g10Ledger 7-key schema.
    """
    nxt = copy.deepcopy(ledger) if isinstance(ledger, dict) else init_g10_ledger()
    if nxt.get("schema") != "ai-g10-ledger/v1":
        raise ValueError("unsupported g10Ledger schema")
    if not isinstance(nxt.get("fingerprints"), dict):
        nxt["fingerprints"] = {}
    if not isinstance(nxt.get("gateRefs"), list):
        nxt["gateRefs"] = []
    if isinstance(gate_ref, dict):
        nxt["gateRefs"].append(copy.deepcopy(gate_ref))
    nxt["lastTrip"] = None
    nxt["reviewRounds"] = int(nxt.get("reviewRounds") or 0) + (1 if node_id else 0)

    if schema_invalid:
        trip = {
            "reason": "schema-invalid",
            "superstep": int(superstep),
            "nodeId": node_id,
        }
        nxt["lastStatus"] = "tripped"
        nxt["lastTrip"] = trip
        return nxt, trip

    fp_count = 0
    if node_id and fingerprint:
        fp_key = f"{node_id}:{fingerprint}"
        fp_count = int(nxt["fingerprints"].get(fp_key) or 0) + 1
        nxt["fingerprints"][fp_key] = fp_count
        if fp_count >= int(repeat_limit):
            trip = {
                "reason": "repeat-limit",
                "superstep": int(superstep),
                "nodeId": node_id,
                "count": fp_count,
                "limit": int(repeat_limit),
            }
            nxt["lastStatus"] = "tripped"
            nxt["lastTrip"] = trip
            return nxt, trip

    effective_cap = int(max_supersteps) + int(nxt.get("grantedExtraSupersteps") or 0)
    if int(superstep) >= effective_cap:
        trip = {
            "reason": "max-supersteps",
            "superstep": int(superstep),
            "nodeId": node_id,
            "limit": effective_cap,
        }
        nxt["lastStatus"] = "tripped"
        nxt["lastTrip"] = trip
        return nxt, trip

    nxt["lastStatus"] = "ok"
    return nxt, None
