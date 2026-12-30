# -*- coding: utf-8 -*-
"""Closed pure-JSON validators & CAS writer for #147 v2 gate/blind/g9 envelopes."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

HEX64_RE = re.compile(r"^[0-9a-f]{64}\Z")
CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
GATE_IDS = frozenset({"G1", "G2", "G3", "G4", "G5", "G6", "G7", "G8", "G9", "G10"})
VERDICT_BY_GATE = {
    "G1": frozenset({"decided", "escalated"}),
    "G2": frozenset({"blocking", "non-blocking"}),
    "G3": frozenset({"pass", "blocking"}),
    "G4": frozenset({"pass", "blocking", "fail"}),
    "G5": frozenset({"blocking", "non-blocking"}),
    "G6": frozenset({"blocking", "non-blocking"}),
    "G7": frozenset({"blocking", "non-blocking"}),
    "G8": frozenset({"pass", "blocking", "fail"}),
    "G10": frozenset({"pass", "blocking", "fail"}),
}


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_hex64(v: Any) -> bool:
    return isinstance(v, str) and bool(HEX64_RE.fullmatch(v))


def validate_gate_input_envelope(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {"schema", "gateId", "nodeId", "inputSha256", "items"}:
        return "gate-input-envelope keys mismatch"
    if doc.get("schema") != "ai-gate-input-envelope/v2":
        return "gate-input-envelope schema mismatch"
    if doc.get("gateId") not in GATE_IDS:
        return "gate-input-envelope gateId invalid"
    if not isinstance(doc.get("nodeId"), str) or not doc["nodeId"]:
        return "gate-input-envelope nodeId invalid"
    if not _is_hex64(doc.get("inputSha256")):
        return "gate-input-envelope inputSha256 invalid"
    if not isinstance(doc.get("items"), (list, dict)):
        return "gate-input-envelope items invalid"
    return None


def validate_gate_envelope(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {"schema", "gateId", "verdict", "inputSha256", "failures"}:
        return "gate-envelope keys mismatch"
    if doc.get("schema") != "ai-gate-envelope/v2":
        return "gate-envelope schema mismatch"
    gid = doc.get("gateId")
    verdict = doc.get("verdict")
    if gid not in VERDICT_BY_GATE:
        return "gate-envelope gateId invalid"
    if verdict not in VERDICT_BY_GATE[gid]:
        return "gate-envelope verdict invalid for gate"
    if not _is_hex64(doc.get("inputSha256")):
        return "gate-envelope inputSha256 invalid"
    failures = doc.get("failures")
    if not isinstance(failures, list):
        return "gate-envelope failures must be list"
    has_blocking = False
    for item in failures:
        if not isinstance(item, dict) or set(item.keys()) != {"code", "evidenceRef", "blocking"}:
            return "gate-envelope failure item keys mismatch"
        if not isinstance(item.get("code"), str) or not CODE_RE.fullmatch(item["code"]):
            return "gate-envelope failure code invalid"
        if not isinstance(item.get("blocking"), bool):
            return "gate-envelope failure blocking must be bool"
        er = item.get("evidenceRef")
        if not isinstance(er, dict) or set(er.keys()) != {"path", "sha256", "size"}:
            return "gate-envelope evidenceRef invalid"
        if not isinstance(er.get("path"), str) or not er["path"] or not _is_hex64(er.get("sha256")) or not _is_int(er.get("size")) or er["size"] < 0:
            return "gate-envelope evidenceRef fields invalid"
        if item["blocking"]:
            has_blocking = True
    if verdict in ("pass", "non-blocking") and has_blocking:
        return "gate-envelope non-blocking verdict forbids blocking failure"
    if verdict in ("blocking", "fail") and not has_blocking:
        return "gate-envelope blocking/fail verdict requires blocking failure"
    return None


def validate_blind_manifest(doc: Any) -> Optional[str]:
    if not isinstance(doc, dict) or set(doc.keys()) != {"schema", "runId", "nodeId", "attempt", "promptSha256", "channels", "memoryRecall"}:
        return "blind-manifest keys mismatch"
    if doc.get("schema") != "ai-blind-manifest/v2":
        return "blind-manifest schema mismatch"
    if not isinstance(doc.get("runId"), str) or not doc["runId"] or not isinstance(doc.get("nodeId"), str) or not doc["nodeId"]:
        return "blind-manifest ids invalid"
    if not _is_int(doc.get("attempt")) or doc["attempt"] < 1 or not _is_hex64(doc.get("promptSha256")):
        return "blind-manifest attempt/hash invalid"
    chs = doc.get("channels")
    if not isinstance(chs, list):
        return "blind-manifest channels invalid"
    names = []
    for ch in chs:
        if not isinstance(ch, dict) or set(ch.keys()) != {"channel", "valueSha256", "size"}:
            return "blind-manifest channel item invalid"
        if not isinstance(ch.get("channel"), str) or not ch["channel"] or ch["channel"] == "memoryRecall":
            return "blind-manifest channel name invalid"
        if not _is_hex64(ch.get("valueSha256")) or not _is_int(ch.get("size")) or ch["size"] < 0:
            return "blind-manifest channel digest/size invalid"
        names.append(ch["channel"])
    if names != sorted(set(names)):
        return "blind-manifest channels must be sorted and unique"
    mr = doc.get("memoryRecall")
    if not isinstance(mr, dict) or "declared" not in mr or not isinstance(mr.get("declared"), bool):
        return "blind-manifest memoryRecall invalid"
    extra = set(mr.keys()) - {"declared"}
    if extra not in (set(), {"blockSha256", "blockSize"}):
        return "blind-manifest memoryRecall keys mismatch"
    if extra and (not _is_hex64(mr.get("blockSha256")) or not _is_int(mr.get("blockSize")) or mr["blockSize"] < 1):
        return "blind-manifest memoryRecall block digest/size invalid"
    return None


def validate_g9_observation(doc: Any) -> Optional[str]:
    required = {"schema", "gateId", "nodeId", "inputSha256", "runStatus", "sourceStatus", "failures", "errorCodes"}
    if not isinstance(doc, dict) or not (required <= set(doc.keys()) <= (required | {"report"})):
        return "g9-observation keys mismatch"
    if doc.get("schema") != "ai-g9-observation/v1" or doc.get("gateId") != "G9":
        return "g9-observation schema/gateId mismatch"
    if not isinstance(doc.get("nodeId"), str) or not doc["nodeId"] or not _is_hex64(doc.get("inputSha256")):
        return "g9-observation nodeId/hash invalid"
    if doc.get("runStatus") not in ("ok", "error"):
        return "g9-observation runStatus invalid"
    if doc.get("sourceStatus") not in ("stage-report", "closure-report", "missing-child-run", "exec-error"):
        return "g9-observation sourceStatus invalid"
    if not isinstance(doc.get("failures"), list) or not all(isinstance(x, str) and x for x in doc["failures"]):
        return "g9-observation failures invalid"
    if not isinstance(doc.get("errorCodes"), list) or not all(isinstance(x, str) and x for x in doc["errorCodes"]):
        return "g9-observation errorCodes invalid"
    if "report" in doc and not isinstance(doc["report"], dict):
        return "g9-observation report invalid"
    return None


def write_gate_cas(run_root: Path, doc: Dict[str, Any]) -> Dict[str, Any]:
    raw = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    rel = f"evidence/g-gates/{digest}.json"
    dest = Path(run_root) / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        if dest.read_bytes() != raw:
            raise ValueError(f"HASH_MISMATCH: CAS collision on {rel}")
    else:
        with dest.open("xb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
    return {"path": rel, "sha256": digest, "size": len(raw)}
