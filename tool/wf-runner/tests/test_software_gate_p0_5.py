# -*- coding: utf-8 -*-
"""Tests for #140 P0 (P0-5): software-profiles-v1 schema, software_gate.py, and engine_software.py."""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

RUNNER_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = RUNNER_ROOT.parents[1]
if str(RUNNER_ROOT) not in sys.path:
    sys.path.insert(0, str(RUNNER_ROOT))

import software_gate  # noqa: E402
from runtime_core import Rejected  # noqa: E402

PROFILES_SCHEMA = json.loads((REPO_ROOT / "tool" / "repo-lint" / "schemas" / "software-profiles-v1.schema.json").read_text(encoding="utf-8"))
ADAPTER_SCHEMA = json.loads((REPO_ROOT / "tool" / "repo-lint" / "schemas" / "software-gateway-adapter-v1.schema.json").read_text(encoding="utf-8"))


def _hash(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _std_readonly(**over):
    p = {
        "filesystem": ["none", "read"],
        "network": ["none"],
        "credentials": ["none"],
        "process": ["none", "self"],
        "sideEffects": ["none"],
        "consent": "auto",
    }
    p.update(over)
    return p


def _std_admin(**over):
    p = {
        "filesystem": ["none", "read", "system"],
        "network": ["none"],
        "credentials": ["none"],
        "process": ["none", "self"],
        "sideEffects": ["none", "local-write", "external"],
        "consent": "confirm-call",
    }
    p.update(over)
    return p


def _facts(profiles, capability=None, boundary=None, consent=None, legacy_present=False, legacy=None):
    cap = capability or {
        "name": "version",
        "permissionRequests": {"filesystem": "none", "network": "none", "process": "self", "credentials": "none"},
        "sideEffects": "none",
        "consent": "auto",
    }
    platform = {
        "softwareRoot": "software",
        "softwareGateway": "software/_connector/connector.py",
        "softwareProfiles": profiles,
    }
    if legacy_present:
        platform["legacySoftwareProfilesPresent"] = True
        platform["legacySoftwareProfiles"] = legacy
    return {
        "stage": {
            "stageId": "S1",
            "attempt": 1,
            "softwareId": "nmap",
            "capability": cap["name"],
            "arguments": {},
            "timeoutSeconds": 30,
        },
        "dependencies": {"nmap": "1.0.0"},
        "platform": platform,
        "inventory": {"installedVersion": "1.0.0", "frozen": True, "capabilities": [{"name": cap["name"]}]},
        "capability": cap,
        "argumentSchema": {"type": "object"},
        "snapshotSha256": "0" * 64,
        "boundary": boundary,
        "consent": consent,
        "priorCalls": [],
        "now": "2026-12-27T00:00:00Z",
    }


def _request_sha_for(facts):
    call = dict(facts["stage"], softwareVersion="1.0.0")
    return software_gate.request_digest(_hash, call)


class SoftwareGateP05Tests(unittest.TestCase):
    def test_schemas_allow_top_level_extras_require_call_profile_and_reject_anchors(self):
        pv = Draft202012Validator(PROFILES_SCHEMA)
        doc = {
            "note": "extra allowed at top level",
            "environmentAllow": [],
            "softwareProfiles": {"readonly-version": _std_readonly(), "administrator": _std_admin()},
        }
        self.assertEqual(list(pv.iter_errors(doc)), [])

        # "notnone" must fail anchored regex
        bad = {"softwareProfiles": {"p": _std_readonly(filesystem=["notnone"])}}
        self.assertTrue(list(pv.iter_errors(bad)))
        # empty credentials [] rejected
        bad_cred = {"softwareProfiles": {"p": _std_readonly(credentials=[])}}
        self.assertTrue(list(pv.iter_errors(bad_cred)))
        # unbounded host rejected
        bad_host = {"softwareProfiles": {"p": _std_readonly(hosts=["*"])}}
        self.assertTrue(list(pv.iter_errors(bad_host)))
        # consentPolicy rejected
        bad_key = {"softwareProfiles": {"p": _std_readonly(consentPolicy="per-call-user-confirmation")}}
        self.assertTrue(list(pv.iter_errors(bad_key)))
        # missing consent rejected by schema (intentional asymmetry vs legacy readonly runtime exemption)
        ro_no_consent = _std_readonly()
        del ro_no_consent["consent"]
        self.assertTrue(list(pv.iter_errors({"softwareProfiles": {"ro": ro_no_consent}})))

        # callRequest requires profile; holder left untouched
        av = Draft202012Validator(ADAPTER_SCHEMA)
        msg_missing = {
            "schema": "ai-software-call/v1", "kind": "request",
            "softwareId": "nmap", "softwareVersion": "1.0.0", "capability": "version",
            "arguments": {}, "idempotencyKey": "a" * 64, "timeoutSeconds": 30,
        }
        self.assertTrue(list(av.iter_errors(msg_missing)))
        msg_ok = dict(msg_missing, profile="readonly-version", consented=True, holder="run-1")
        self.assertEqual(list(av.iter_errors(msg_ok)), [])
        self.assertEqual(ADAPTER_SCHEMA["$defs"]["callRequest"]["properties"]["holder"]["type"], "string")
        self.assertEqual(ADAPTER_SCHEMA["$defs"]["callRequest"]["properties"]["holder"]["$ref"], "#/$defs/id")

    def test_fail_closed_validation_and_legacy_readonly_exemption(self):
        # 1) Legacy readonly missing 'consent' key is exempt and behaves as 'auto'
        ro_legacy = _std_readonly()
        del ro_legacy["consent"]
        trail = software_gate.Trail()
        verdict = software_gate.evaluate(_facts({"readonly-version": ro_legacy}), _hash, trail)
        self.assertEqual(verdict["profile"], "readonly-version")
        self.assertEqual(verdict["requiredConsent"], "auto")

        # 2) Non-canonical keys / bad values / null / non-dict top-level ALL fail at gate=profile
        bad_profiles_list = [
            [],
            None,
            {"p": "not-a-dict"},
            {"p": _std_readonly(consentPolicy="per-call-user-confirmation")},
            {"p": _std_readonly(consent_policy="auto")},
            {"p": _std_readonly(consent=None)},
            {"p": _std_readonly(consent="")},
            {"p": _std_readonly(consent="unknown")},
            {"p": _std_readonly(filesystem=["notnone"])},
            {"p": _std_readonly(network=["public\n"])},
            {"p": _std_readonly(credentials=[])},
            {"p": _std_readonly(hosts=["0.0.0.0/0"])},
            {"p": _std_readonly(ports=[True])},
            {"p": _std_readonly(ports=[70000])},
            # Floors: system / external / local-write
            {"p": _std_admin(consent="confirm-stage")},
            {"p": _std_readonly(filesystem=["system"], consent="auto")},
            {"p": _std_readonly(sideEffects=["external"], consent="confirm-stage")},
            {"p": _std_readonly(sideEffects=["local-write"], consent="auto")},
        ]
        # Missing consent on local-write/external/system must ALSO fail
        for bad_entry in (
            _std_readonly(sideEffects=["local-write"]),
            _std_readonly(sideEffects=["external"]),
            _std_readonly(filesystem=["system"]),
        ):
            e = dict(bad_entry)
            del e["consent"]
            bad_profiles_list.append({"p": e})

        for bp in bad_profiles_list:
            t = software_gate.Trail()
            with self.assertRaises(Rejected) as ctx:
                software_gate.evaluate(_facts(bp), _hash, t)
            self.assertEqual(ctx.exception.code, "PROFILE_NOT_DECLARED", bp)
            self.assertEqual(t[-1]["gate"], "profile", bp)

        # Dual-source conflict: even {} or None in main config rejected
        for legacy in ({}, None, {"readonly-version": _std_admin()}):
            t = software_gate.Trail()
            with self.assertRaises(Rejected) as ctx:
                software_gate.evaluate(
                    _facts({"readonly-version": _std_readonly()}, legacy_present=True, legacy=legacy),
                    _hash, t,
                )
            self.assertEqual(ctx.exception.code, "PROFILE_NOT_DECLARED")
            self.assertEqual(t[-1]["gate"], "profile")

        # Deep-equal legacy ignoring key & scalar array order passes
        reordered = {
            "readonly-version": {
                "consent": "auto",
                "sideEffects": ["none"],
                "process": ["self", "none"],
                "credentials": ["none"],
                "network": ["none"],
                "filesystem": ["read", "none"],
            }
        }
        t = software_gate.Trail()
        v = software_gate.evaluate(
            _facts({"readonly-version": _std_readonly()}, legacy_present=True, legacy=reordered),
            _hash, t,
        )
        self.assertEqual(v["profile"], "readonly-version")

    def test_partial_order_minimal_and_tie_break_and_consent_max(self):
        # administrator sorts before readonly-version lexicographically, MUST NOT preempt it
        profiles = {"administrator": _std_admin(), "readonly-version": _std_readonly()}
        t = software_gate.Trail()
        v = software_gate.evaluate(_facts(profiles), _hash, t)
        self.assertEqual(v["profile"], "readonly-version")
        self.assertEqual(v["requiredConsent"], "auto")
        self.assertEqual(t[2]["named"]["tiedProfiles"], ["readonly-version"])

        # Tie between two minimal identical profiles: stricter consent wins over alpha name
        tie_profiles = {
            "a-auto": _std_readonly(consent="auto"),
            "z-call": _std_readonly(consent="confirm-call"),
        }
        f = _facts(tie_profiles)
        t = software_gate.Trail()
        with self.assertRaises(Rejected) as ctx:
            software_gate.evaluate(f, _hash, t)
        self.assertEqual(ctx.exception.code, "CONSENT_REQUIRED")
        self.assertEqual(t[2]["named"]["profile"], "z-call")
        self.assertEqual(t[2]["named"]["tiedProfiles"], ["a-auto", "z-call"])

        # max(capability.consent, profile.consent) never relaxes
        f2 = _facts({"ro": _std_readonly(consent="confirm-stage")}, capability={
            "name": "scan",
            "permissionRequests": {"filesystem": "none", "network": "none", "process": "self", "credentials": "none"},
            "sideEffects": "none",
            "consent": "auto",
        })
        t2 = software_gate.Trail()
        with self.assertRaises(Rejected) as ctx2:
            software_gate.evaluate(f2, _hash, t2)
        self.assertEqual(ctx2.exception.code, "CONSENT_REQUIRED")
        self.assertEqual(t2[-1]["named"]["consent"], "confirm-stage")

        # Valid consent token lets call pass and returns requiredConsent
        f2["consent"] = {"requestSha256": _request_sha_for(f2)}
        t3 = software_gate.Trail()
        v3 = software_gate.evaluate(f2, _hash, t3)
        self.assertEqual(v3["requiredConsent"], "confirm-stage")

        # Unknown capability.consent fails closed to confirm-call (never auto)
        f3 = _facts({"ro": _std_readonly(consent="auto")}, capability={
            "name": "x",
            "permissionRequests": {"filesystem": "none", "network": "none", "process": "self", "credentials": "none"},
            "sideEffects": "none",
            "consent": "weird-string",
        })
        t4 = software_gate.Trail()
        with self.assertRaises(Rejected) as ctx4:
            software_gate.evaluate(f3, _hash, t4)
        self.assertEqual(ctx4.exception.code, "CONSENT_REQUIRED")
        self.assertEqual(t4[-1]["named"]["consent"], "confirm-call")

        # externalBoundary alignment: pick covering profile, or EGRESS_DENIED if none covers
        fs_cap = {
            "name": "ver",
            "permissionRequests": {"filesystem": "read", "network": "none", "process": "self", "credentials": "none"},
            "sideEffects": "none",
            "consent": "auto",
        }
        p_no_root = _std_readonly()
        p_with_root = _std_readonly(pathRoots=["C:/Tools"])
        f_b_miss = _facts({"ro": p_no_root}, capability=fs_cap, boundary={"pathRoots": ["C:/Tools"]})
        tb = software_gate.Trail()
        with self.assertRaises(Rejected) as ctxb:
            software_gate.evaluate(f_b_miss, _hash, tb)
        self.assertEqual(ctxb.exception.code, "EGRESS_DENIED")
        self.assertEqual(tb[-1]["gate"], "boundary")
        self.assertIn("pathRoots", tb[-1]["named"]["missingBoundaryKeys"])

        f_b_hit = _facts({"ro": p_no_root, "ro-tools": p_with_root}, capability=fs_cap, boundary={"pathRoots": ["C:/Tools"]})
        tb2 = software_gate.Trail()
        vb = software_gate.evaluate(f_b_hit, _hash, tb2)
        self.assertEqual(vb["profile"], "ro-tools")

    def test_engine_software_uses_gateway_ssot_and_sends_profile_and_consented_true(self):
        src_dir = RUNNER_ROOT / "src"
        sys.path.insert(0, str(src_dir))
        try:
            from engine_src.engine_software import _EngineSoftwareMixin

            with tempfile.TemporaryDirectory() as td:
                td_p = Path(td)
                sw_root = td_p / "software"
                gw_path = sw_root / "_connector" / "connector.py"
                gw_path.parent.mkdir(parents=True)
                gw_path.write_text("# stub\n", encoding="utf-8")
                recipe_dir = sw_root / "nmap"
                recipe_dir.mkdir(parents=True)
                (recipe_dir / "input.json").write_text('{"type": "object"}\n', encoding="utf-8")
                (recipe_dir / "snap.json").write_text('{"frozen": true}\n', encoding="utf-8")
                manifest = {
                    "snapshot": "snap.json",
                    "capabilities": [{
                        "name": "version",
                        "permissionRequests": {"filesystem": "none", "network": "none", "process": "self", "credentials": "none"},
                        "sideEffects": "none",
                        "consent": "auto",
                        "inputSchemaRef": "input.json",
                    }],
                }
                (recipe_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
                gw_cfg = td_p / "gw-config.json"
                gw_cfg.write_text(json.dumps({"softwareProfiles": {"readonly-version": _std_readonly(), "administrator": _std_admin()}}), encoding="utf-8")

                class FakeStore:
                    def __init__(self, root):
                        self.root = root
                        self.files = {}

                    def write(self, rel, obj, exclusive=False):
                        self.files[rel] = copy.deepcopy(obj)
                        p = self.root / rel
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(json.dumps(obj), encoding="utf-8")

                    def read(self, rel):
                        return json.loads((self.root / rel).read_text(encoding="utf-8"))

                    def commit(self, before, state, events):
                        pass

                class FakeContracts:
                    def read(self, p):
                        return json.loads(Path(p).read_text(encoding="utf-8"))

                    def hash(self, obj):
                        return _hash(obj)

                sent = []

                class Dummy(_EngineSoftwareMixin):
                    def __init__(self):
                        self.c = FakeContracts()
                        self.config = {
                            "softwareRoot": str(sw_root),
                            "softwareGateway": str(gw_path),
                            "softwareGatewayConfig": str(gw_cfg),
                            "softwareConsentGrants": [],
                        }

                    def _gateway_message(self, store, message):
                        sent.append(message)
                        if message["schema"] == "ai-software-inventory/v1":
                            return {"ok": True, "installedVersion": "1.0.0", "frozen": True, "capabilities": [{"name": "version"}]}
                        return {
                            "ok": True,
                            "result": {
                                "outputSha256": "b" * 64,
                                "exitCode": 0,
                                "evidencePath": "evidence/software-calls/1/request.json",
                            },
                        }

                store_root = td_p / "run"
                store_root.mkdir()
                store = FakeStore(store_root)
                dummy = Dummy()
                plan = {"manifest": {"dependencies": {"software": {"nmap": "1.0.0"}}}}
                stage = {"id": "S1", "softwareCall": {"softwareId": "nmap", "capability": "version", "arguments": {}, "timeoutSeconds": 30}}
                active = {"stageId": "S1", "attempt": 1, "inputSha256": "c" * 64}
                lock = {"runId": "r1", "workflowId": "wf", "workflowVersion": "1.0.0", "execution": {}}
                before = {"status": "running", "sequence": 1, "events": []}
                # Stub event_for inside engine_software to avoid full contract fixture
                import engine_src.engine_software as es_mod
                orig_ef = es_mod.event_for
                es_mod.event_for = lambda *a, **k: {"fake": True}
                try:
                    res = dummy._execute_software(store, before, lock, plan, stage, active)
                finally:
                    es_mod.event_for = orig_ef
                self.assertTrue(res["ok"])
                call_msg = sent[-1]
                self.assertEqual(call_msg["schema"], "ai-software-call/v1")
                self.assertEqual(call_msg["profile"], "readonly-version")
                self.assertIs(call_msg["consented"], True)

                # S-15/S-05 negative: confirm-call capability rejected by software_gate MUST send zero messages
                sent.clear()
                manifest_confirm = {
                    "snapshot": "snap.json",
                    "capabilities": [{
                        "name": "version",
                        "permissionRequests": {"filesystem": "none", "network": "none", "process": "self", "credentials": "none"},
                        "sideEffects": "none",
                        "consent": "confirm-call",
                        "inputSchemaRef": "input.json",
                    }],
                }
                (recipe_dir / "manifest.json").write_text(json.dumps(manifest_confirm), encoding="utf-8")
                with self.assertRaises(Rejected) as ctx:
                    dummy._execute_software(store, before, lock, plan, stage, active)
                self.assertEqual(ctx.exception.code, "CONSENT_REQUIRED")
                self.assertEqual([m for m in sent if m.get("schema") == "ai-software-call/v1"], [])
        finally:
            if str(src_dir) in sys.path:
                sys.path.remove(str(src_dir))


if __name__ == "__main__":
    unittest.main()
