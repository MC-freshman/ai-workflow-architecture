"""Flat resource-root closure, authorization and source provenance.

Map 3 / 1A: a resource is one root (``manifest.json`` + ``SHA256SUMS`` + content). The platform
selects it by ``(kind, id)``; ``manifest.version`` is a label carried inside the closure and is no
longer a path segment or an identity. Nothing here reads ``current.json``, a ``versions/<v>``
directory or a ``defaults.*Versions`` table.
"""
import json
from pathlib import Path
import re

from packaging.requirements import Requirement

from runtime_core import Rejected, file_hash, relative_path, unlinked


def source(kind, path):
    return {"kind": kind, "path": str(Path(path).absolute()), "sha256": file_hash(path)}

def _repo_root_from(tool_root):
    return Path(tool_root).resolve().parent


def _lookup_table_entry(tool_root, agent_root, kind, ident):
    """Map 78 #94/#95/#98/#101: lookup resource strictly via the four management tables."""
    from datetime import datetime
    t_root = Path(tool_root).resolve()
    a_root = Path(agent_root).resolve()
    if kind == "agent":
        reg_path = a_root / "registry.json"
        if not reg_path.is_file():
            return None, None
        reg = json.loads(reg_path.read_text(encoding="utf-8-sig"))
        row = next((r for r in (reg.get("agents") or []) if r.get("id") == ident), None)
        return (a_root / row["path"], row) if row else (None, None)
    if kind == "workflow":
        team_reg_path = t_root / "team-group" / "registry.json"
        if team_reg_path.is_file():
            treg = json.loads(team_reg_path.read_text(encoding="utf-8-sig"))
            trow = next((r for r in (treg.get("teams") or []) if r.get("id") == ident), None)
            if trow is not None:
                return t_root / trow["path"], trow
        reg_path = t_root / "registry.json"
        if reg_path.is_file():
            reg = json.loads(reg_path.read_text(encoding="utf-8-sig"))
            for sec in ("workflows", "governance", "contracts", "tools"):
                row = next((r for r in (reg.get(sec) or []) if r.get("id") == ident), None)
                if row is not None:
                    return t_root / row["path"], row
        return None, None
    reg_path = t_root / "registry.json"
    if not reg_path.is_file():
        return None, None
    reg = json.loads(reg_path.read_text(encoding="utf-8-sig"))
    sec = "skills" if kind == "skill" else ("packs" if kind == "pack" else None)
    if sec is None:
        return None, None
    row = next((r for r in (reg.get(sec) or []) if r.get("id") == ident), None)
    return (t_root / row["path"], row) if row else (None, None)


def _check_entry_usable(kind, ident, row):
    from datetime import datetime
    if row is None:
        raise Rejected("UNAUTHORIZED", "Resource is not registered in the four management tables: " + kind + ":" + ident)
    state = row.get("state")
    if state not in {"active", "temporary", "declared"}:
        raise Rejected("UNAUTHORIZED", "Resource has invalid registry state: " + kind + ":" + ident + "=" + str(state))
    if kind != "skill" and row.get("enabled", True) is False:
        raise Rejected("UNAUTHORIZED", "Resource root is not enabled by this repository: " + kind + ":" + ident)
    if state == "temporary" and row.get("expiresAt"):
        exp_dt = datetime.fromisoformat(str(row["expiresAt"]).replace("Z", "+00:00"))
        now_dt = datetime.now(exp_dt.tzinfo)
        if now_dt > exp_dt:
            label = "Temporary team access expired: " if kind == "workflow" else "Temporary access expired: "
            raise Rejected("UNAUTHORIZED", label + ident)



def _resolve_embedded_agent_root(tool_root, agent_root, agent_ident, embedded_parent, isolated_parent_root=None):
    """Resolve an embedded team member package strictly via isolated parent store (when given) or table entry + peer-lock v2."""
    if not isinstance(embedded_parent, dict) or embedded_parent.get("kind") != "workflow" or not isinstance(embedded_parent.get("id"), str) or not embedded_parent.get("id"):
        raise Rejected("INVALID_REQUEST", "x-embeddedParent must be {kind: 'workflow', id: '<parent-id>'}")
    parent_id = embedded_parent["id"]
    if isolated_parent_root is not None:
        parent_root = unlinked(Path(isolated_parent_root))
    else:
        parent_root, parent_row = _lookup_table_entry(tool_root, agent_root, "workflow", parent_id)
        _check_entry_usable("workflow", parent_id, parent_row)
        parent_root = unlinked(Path(parent_root))
    pm_path = parent_root / "manifest.json"
    if not pm_path.is_file():
        raise Rejected("UNAUTHORIZED", "Embedded parent manifest missing: " + parent_id)
    parent_manifest = json.loads(pm_path.read_text(encoding="utf-8-sig"))
    peer_lock_rel = parent_manifest.get("peerLock")
    if not peer_lock_rel:
        raise Rejected("UNAUTHORIZED", "Embedded parent declares no peerLock: " + parent_id)
    peer_lock_path = relative_path(parent_root, peer_lock_rel)
    if not peer_lock_path.is_file():
        raise Rejected("HASH_MISMATCH", "Embedded parent peerLock missing: " + parent_id)
    peer_lock = json.loads(peer_lock_path.read_text(encoding="utf-8-sig"))
    peers = peer_lock.get("peers") if isinstance(peer_lock, dict) else None
    if not isinstance(peer_lock, dict) or peer_lock.get("schema") != "ai-peer-lock/v2" or not isinstance(peers, list) or agent_ident not in peers:
        raise Rejected("UNAUTHORIZED", "Peer is not locked by embedded parent: " + parent_id + " -> " + agent_ident)
    peer_root = unlinked(parent_root / "agents" / agent_ident)
    if not (peer_root / "manifest.json").is_file() or not (peer_root / "SHA256SUMS").is_file():
        raise Rejected("UNAUTHORIZED", "Embedded member package missing or incomplete: " + parent_id + "/agents/" + agent_ident)
    return peer_root, parent_root, peer_lock_path


class Resolver:
    def __init__(self, contracts, tool_root, agent_root, bridge, runner, environment, capabilities=None):
        self.c = contracts
        self.scanner = contracts.lint.Scanner(tool_root, agent_root)
        self.bridge = Path(bridge)
        self.runner = Path(runner)
        self.environment = Path(environment) if environment else None
        # ①: optional platform capability document; it carries the declared profile table.
        self.capabilities = Path(capabilities) if capabilities else None

    def root(self, kind, ident):
        """Resolve flat resource root via the four management tables first, then scanner fallback."""
        table_root, row = _lookup_table_entry(self.scanner.tool, self.scanner.agent, kind, ident)
        if row is not None and table_root is not None:
            _check_entry_usable(kind, ident, row)
            return Path(table_root)
        raise Rejected("UNAUTHORIZED", "Resource is not registered in the four management tables: " + kind + ":" + ident)

    def choose(self, kind, ident, version=None, embedded_parent=None):
        """Pick a resource by (kind, id) only.

        Map 3 / 1A: the requested version and the platform ``defaults.*Versions`` table are
        ignored, no ``current.json`` or ``versions/<v>`` is read and the registry is not
        consulted -- the resource root itself (``manifest.json`` naming this exact id) is the
        whole selection. The third tuple member is the root manifest's version *label*; it is
        internal closure bookkeeping and never a path or an identity.
        """
        lint = self.c.lint
        config = lint.read_json(self.bridge)
        if not isinstance(config.get("platform"), str) or not config["platform"] or not config.get("shared", {}).get("readOnly"):
            raise Rejected("UNAUTHORIZED", "Untrusted platform configuration")
        try:
            if kind == "agent" and embedded_parent is not None:
                root, _, _ = _resolve_embedded_agent_root(self.scanner.tool, self.scanner.agent, ident, embedded_parent)
            else:
                root = unlinked(self.root(kind, ident))
        except Rejected:
            raise
        except (OSError, ValueError) as error:
            raise Rejected("INVALID_REQUEST",
                           "Resource id cannot name a resource root: " + str(ident)) from error
        manifest_path = root / "manifest.json"
        if not manifest_path.is_file():
            raise Rejected("UNAUTHORIZED", "Resource root carries no manifest: " + kind + ":" + ident)
        manifest = lint.read_json(manifest_path)
        if not isinstance(manifest, dict) or manifest.get("id") != ident:
            raise Rejected("UNAUTHORIZED", "Resource root does not identify this resource: "
                           + kind + ":" + ident)
        # Map 78 #81: manifest.version is an optional display label; never blocks selection.
        label = manifest.get("version")
        if label is None:
            label = ""
        elif not isinstance(label, str):
            raise Rejected("UNSUPPORTED_SCHEMA", "Resource root manifest.version label must be string: "
                           + kind + ":" + ident)
        if not (root / "SHA256SUMS").is_file():
            raise Rejected("HASH_MISMATCH", "Resource root carries no SHA256SUMS: " + kind + ":" + ident)
        return (kind, ident, label), source("resource-root", root / "SHA256SUMS")

    def resolve(self, selected, selected_from, embedded_parent=None):
        scanner = self.scanner
        lint = self.c.lint
        if selected[0] == "agent" and embedded_parent is not None:
            emb_root, _, _ = _resolve_embedded_agent_root(scanner.tool, scanner.agent, selected[1], embedded_parent)
            emb_manifest = lint.read_json(emb_root / "manifest.json")
            scanner.resources[selected] = {
                "kind": selected[0], "id": selected[1], "version": selected[2],
                "path": str(emb_root), "manifestSchema": emb_manifest.get("schema"),
            }
            scanner.integrity(emb_root, emb_manifest, selected)
        else:
            scanner.release(*selected)
        if not str(scanner.resources.get(selected, {}).get("path") or ""):
            raise Rejected("UNAUTHORIZED", "Resource root is not enabled by this repository: "
                           + selected[0] + ":" + selected[1])
        agent_lock = None
        allowed = {}
        target = selected
        if selected[0] == "agent":
            # Map 78 #94/#81: self-contained agent root carries its own workflow/ and skills/.
            # tool-lock.json (ai-tool-lock/v3) is optional and authorizes ONLY temporary cross-repo refs.
            root = Path(scanner.resources[selected]["path"])
            manifest = lint.read_json(root / "manifest.json")
            if manifest.get("schema") != "ai-agent/v2":
                raise Rejected("UNSUPPORTED_SCHEMA", "Agent manifest must be ai-agent/v2: " + selected[1])
            tl_rel = manifest.get("toolLock") or "tool-lock.json"
            lock_path = relative_path(root, tl_rel) if (root / tl_rel).is_file() else None
            if lock_path is not None:
                agent_lock = lint.read_json(lock_path)
                if not isinstance(agent_lock, dict) or agent_lock.get("schema") != "ai-tool-lock/v3":
                    raise Rejected("UNSUPPORTED_SCHEMA", "Agent tool-lock must be ai-tool-lock/v3: " + selected[1])
                for section, kind in (("workflows", "workflow"), ("skills", "skill"), ("packs", "pack"), ("agents", "agent")):
                    vals = agent_lock.get(section) or []
                    if not isinstance(vals, list) or not all(isinstance(v, str) and v for v in vals):
                        raise Rejected("UNSUPPORTED_SCHEMA", "ai-tool-lock/v3 section must be id array: " + section)
                    for ident in vals:
                        tbl_root, tbl_row = _lookup_table_entry(scanner.tool, scanner.agent, kind, ident)
                        _check_entry_usable(kind, ident, tbl_row)
                        allowed[(kind, ident)] = ""
            main = manifest.get("runnerWorkflow")
            if not main:
                raise Rejected("UNAUTHORIZED", "Agent declares no runnerWorkflow")
            # Bundled main workflow inside agent root takes precedence over repo workflow.
            if (root / "workflow" / "manifest.json").is_file():
                target = ("workflow", main, "")
                scanner.resources.setdefault(target, {"path": str(root / "workflow"), "manifest": lint.read_json(root / "workflow" / "manifest.json")})
            elif ("workflow", main) in allowed:
                target = ("workflow", main, allowed[("workflow", main)])
            else:
                raise Rejected("UNAUTHORIZED", "Agent main workflow is neither bundled nor authorized in ai-tool-lock/v3: " + str(main))
        for key in list(scanner.closure(selected)):
            data = scanner.resources.get(key, {})
            if key[0] == "pack":
                for ident in data.get("selectorIds", []):
                    existing = [k[2] for k in scanner.closure(selected) if k[:2] == ("skill", ident)]
                    if len(set(existing)) > 1:
                        raise Rejected('UNAUTHORIZED', 'Strict dependency closure blocked: version-conflict')
                    version = allowed.get(("skill", ident)) or (existing[0] if len(set(existing)) == 1 else None)
                    if version is None:
                        raise Rejected("UNAUTHORIZED", "Unversioned pack member lacks an exact consuming lock")
                    scanner.dependency(key, "skill", ident, version)
        scanner.check_closures()
        closure = scanner.closure(selected)
        blockers = [f for f in scanner.findings if f["severity"] == "error" and (f["kind"] == "repository" or (f["kind"], f["id"], f["version"]) in closure or (not f["version"] and any(k[:2] == (f["kind"], f["id"]) for k in closure)))]
        if blockers:
            raise Rejected("UNAUTHORIZED", "Strict dependency closure blocked: " + ", ".join(sorted({f["code"] for f in blockers})))
        # 2.1.0 P6 (D-27 semantic half): an unsealed platform has no snapshot to read. The
        # resolution then names no environment, and any workflow that needs one is refused
        # by the requirement check below with a machine-readable code.
        environment = self.c.read(self.environment) if self.environment \
            else {"packages": {}, "pythonVersion": None}
        versions = environment["packages"]
        profiles = agent_lock.get("profiles", {}) if agent_lock else {}
        # ① Declarative profiles: the engine knows no profile literal. The platform declares
        # which profiles it can satisfy (name -> {adapters, requires}); an undeclared or
        # non-matching profile blocks execution exactly as the resolution contract states.
        declared_profiles = {}
        if self.capabilities is not None and self.capabilities.is_file():
            declared_profiles = self.c.read(self.capabilities).get("profiles") or {}
        for profile_name, requirement in sorted(profiles.items()):
            profile = declared_profiles.get(profile_name)
            if not isinstance(profile, dict):
                raise Rejected("CAPABILITY_UNAVAILABLE", "Unsupported required profile: " + str(profile_name))
            if requirement not in (profile.get("adapters") or []):
                raise Rejected("CAPABILITY_UNAVAILABLE", "Unsupported required profile: " + profile_name + "=" + str(requirement))
            for package in profile.get("requires", []):
                if package not in versions:
                    raise Rejected("CAPABILITY_UNAVAILABLE", "Profile " + profile_name + " has no pinned implementation: " + str(package))
        resources = []
        peer_locks = {}
        for key in sorted(closure):
            root = Path(scanner.resources[key]["path"])
            manifest = lint.read_json(root / "manifest.json")
            if manifest.get("peerLock"):
                pl_path = relative_path(root, manifest["peerLock"])
                peer_lock = lint.read_json(pl_path)
                peers_list = peer_lock.get("peers")
                if peer_lock.get("schema") != "ai-peer-lock/v2" or not isinstance(peers_list, list) or not peers_list or not all(isinstance(x, str) and x for x in peers_list):
                    raise Rejected("UNAUTHORIZED", "Peer lock schema is invalid (requires ai-peer-lock/v2 id array): " + str(root))
                if selected[1] in peers_list:
                    raise Rejected("UNAUTHORIZED", "Peer closure cycle: " + selected[1] + " locks itself")
                peer_source = source("peer-lock", pl_path)
                for peer_ident in sorted(set(peers_list)):
                    # Map 78 #94: embedded team members live under <parent_root>/agents/<peer_ident>/
                    embedded_root = root / "agents" / peer_ident
                    if not (embedded_root / "manifest.json").is_file() or not (embedded_root / "SHA256SUMS").is_file():
                        raise Rejected("UNAUTHORIZED", "Embedded team member package missing or incomplete: " + peer_ident)
                    peer_locks.setdefault(("agent", peer_ident, ""), peer_source)
            if key[0] == "skill" and isinstance(manifest.get("requires"), dict):
                raise Rejected("UNSUPPORTED_SCHEMA", "Unknown Skill requirement format")
            requirements = manifest.get("requires", []) if key[0] == "skill" else manifest.get("dependencies", [])
            if isinstance(requirements, list):
                for requirement in requirements:
                    if not isinstance(requirement, str) or "@" in requirement:
                        continue
                    try:
                        wanted = Requirement(requirement)
                    except Exception as exc:
                        raise Rejected("CAPABILITY_UNAVAILABLE", "External requirement has no supported interpretation") from exc
                    if self.environment is None:
                        raise Rejected("CAPABILITY_UNAVAILABLE", "The platform declares no sealed script environment (config.environmentManifest), so the requirement " + wanted.name + " cannot be satisfied")
                    name = wanted.name.lower().replace("_", "-")
                    actual = environment["pythonVersion"] if name == "python" else next((v for n, v in versions.items() if n.lower().replace("_", "-") == name), None)
                    if actual is None or actual not in wanted.specifier:
                        raise Rejected("CAPABILITY_UNAVAILABLE", "Pinned environment does not satisfy " + wanted.name)
            origin_path = (relative_path(root, manifest["toolLock"])
                           if (key[0] == "agent" and manifest.get("toolLock") and (root / manifest["toolLock"]).is_file())
                           else root / "manifest.json")
            origin_kind = "tool-lock" if (key[0] == "agent" and origin_path.name != "manifest.json") else ("agent-manifest" if key[0] == "agent" else "dependency-lock")
            edges = [{"key": child[0] + ":" + child[1], "version": child[2], "source": source(origin_kind, origin_path)} for child in sorted(scanner.edges.get(key, []))]
            resolved_from = selected_from if key == selected else source("dependency-lock", origin_path)
            if key in peer_locks:
                resolved_from = peer_locks[key]
            if key != selected:
                for parent in sorted(closure):
                    if key in scanner.edges.get(parent, []):
                        parent_root = Path(scanner.resources[parent]["path"])
                        parent_manifest = lint.read_json(parent_root / "manifest.json")
                        parent_is_bundled = (
                            parent[0] == "agent" and key[0] == "workflow"
                            and (parent_root / "workflow" / "manifest.json").is_file()
                            and Path(scanner.resources[key]["path"]).resolve() == (parent_root / "workflow").resolve()
                        )
                        if parent_is_bundled:
                            resolved_from = source("resource-root", parent_root / "workflow" / "SHA256SUMS")
                        else:
                            has_tl = (parent[0] == "agent" and parent_manifest.get("toolLock")
                                      and (parent_root / parent_manifest["toolLock"]).is_file())
                            parent_path = relative_path(parent_root, parent_manifest["toolLock"]) if has_tl else parent_root / "manifest.json"
                            resolved_from = source("tool-lock" if has_tl else "dependency-lock", parent_path)
                        break
            resources.append({"key": key[0] + ":" + key[1], "kind": key[0], "id": key[1], "version": key[2], "path": str(root), "manifestSha256": file_hash(root / "manifest.json"), "contentManifestSha256": file_hash(root / "SHA256SUMS"), "resolvedFrom": resolved_from, "dependencies": edges})
        if selected[0] == "agent" and target[0] == "workflow" and target not in closure:
            troot = Path(scanner.resources[target]["path"])
            if (troot / "manifest.json").is_file() and (troot / "SHA256SUMS").is_file():
                tman = lint.read_json(troot / "manifest.json")
                resources.append({
                    "key": "workflow:" + target[1], "kind": "workflow", "id": target[1],
                    "version": str(tman.get("version") or ""), "path": str(troot),
                    "manifestSha256": file_hash(troot / "manifest.json"),
                    "contentManifestSha256": file_hash(troot / "SHA256SUMS"),
                    "resolvedFrom": source("resource-root", troot / "SHA256SUMS"),
                    "dependencies": [],
                })
        runner_manifest = lint.read_json(self.runner / "manifest.json")
        check = lint.Scanner(scanner.tool, scanner.agent)
        check.integrity(self.runner, runner_manifest, ("workflow", "wf-runner", runner_manifest["version"]))
        if check.findings:
            raise Rejected("HASH_MISMATCH", "Runner source package is incomplete")
        resources.append({"key": "runner:wf-runner", "kind": "runner", "id": "wf-runner", "version": runner_manifest["version"], "path": str(self.runner), "manifestSha256": file_hash(self.runner / "manifest.json"), "contentManifestSha256": file_hash(self.runner / "SHA256SUMS"), "resolvedFrom": source("explicit", self.runner / "manifest.json"), "dependencies": []})
        contract_key = 'workflow:repo-lint'
        # The contract dependency records the release this platform actually pins,
        # not a build-time constant (F1: platform overrides must stay self-consistent).
        # G-B: under a standalone contracts package the resource SCANNER is the repo-lint
        # release declared separately; in the legacy layout c.scanner IS c.release (identical).
        contract_version = lint.read_json(self.c.scanner / 'manifest.json')['version']
        resources[-1]['dependencies'].append({'key': contract_key, 'version': contract_version, 'source': source('dependency-lock', self.runner / 'manifest.json')})
        # ⑥ The platform pin is authoritative for the contract key (F1). A build-time
        # declaration in any manifest -- including this runner's own -- is a record, not an
        # override, so an existing closure entry for the contract key is replaced by the
        # pinned release instead of conflicting with it (engine self-resolve case).
        contract_record = {'key': contract_key, 'kind': 'workflow', 'id': 'repo-lint', 'version': contract_version, 'path': str(self.c.scanner), 'manifestSha256': file_hash(self.c.scanner / 'manifest.json'), 'contentManifestSha256': file_hash(self.c.scanner / 'SHA256SUMS'), 'resolvedFrom': source('dependency-lock', self.runner / 'manifest.json'), 'dependencies': []}
        # D-97: record the contracts generation this run is prepared under, so a resume can
        # refuse (instead of silently switching) when the platform config now resolves a
        # different generation. The row is written once here; engine.plan() re-validates it.
        contracts_version = lint.read_json(self.c.release / 'manifest.json')['version']
        resources.append({'key': 'contracts:runtime-contracts', 'kind': 'contracts', 'id': 'runtime-contracts', 'version': contracts_version, 'path': str(self.c.release), 'manifestSha256': file_hash(self.c.release / 'manifest.json'), 'contentManifestSha256': file_hash(self.c.release / 'SHA256SUMS'), 'resolvedFrom': source('explicit', self.c.release / 'manifest.json'), 'dependencies': []})
        if selected[0] == 'workflow' and selected[1] == 'repo-lint' and selected[2] != contract_version:
            # F2 / defect ③: the entry selection is authoritative. Replacing the caller's
            # explicit repo-lint version with the pinned scanner release broke "resolve
            # once, then freeze" (invariant 2), hid the platform default from provenance,
            # and did it after prepare had already answered ok:true. Fail closed with the
            # code the error envelope already sanctions; nothing is written yet, so no run
            # can be left wedged in `prepared` by a later claim/stop revalidation.
            raise Rejected("VERSION_CONFLICT", "Selected workflow:repo-lint@" + selected[2]
                           + " conflicts with this platform's scannerRelease repo-lint@" + contract_version
                           + "; align the pin or request " + contract_version)
        if selected == ('workflow', 'repo-lint', contract_version):
            # F2b: the version was already aligned above, so this record describes the very
            # resource the caller selected. Its resolvedFrom must stay the selection origin
            # (explicit / shared-current / platform-default), not the runner's own manifest.
            contract_record['resolvedFrom'] = selected_from
        contract_index = next((index for index, row in enumerate(resources) if row['key'] == contract_key), None)
        if contract_index is None:
            resources.append(contract_record)
        else:
            resources[contract_index] = contract_record
        environment_edges = []
        for name, actual in (sorted(versions.items()) if self.environment else []):
            ident = name.lower().replace('_', '-')
            kind = 'renderer' if ident == 'matplotlib' else 'library'
            version = re.sub(r'\.post(\d+)$', r'-post\1', actual)
            if re.fullmatch(r'\d+\.\d+', version):
                version += '.0+pep440.' + actual
            if not lint.valid_version(version):
                raise Rejected('CAPABILITY_UNAVAILABLE', 'Environment version lacks an exact contract representation')
            environment_edges.append({'key': kind + ':' + ident, 'version': version, 'source': source('environment-snapshot', self.environment)})
            resources.append({'key': kind + ':' + ident, 'kind': kind, 'id': ident, 'version': version, 'path': str(self.environment), 'manifestSha256': file_hash(self.environment), 'contentManifestSha256': file_hash(self.environment), 'resolvedFrom': source('environment-snapshot', self.environment), 'dependencies': []})
        for label, kind, version in ([("python", "interpreter", environment["pythonVersion"])] if self.environment else []):
            resources.append({"key": kind + ":" + label, "kind": kind, "id": label, "version": version, "path": str(self.environment), "manifestSha256": file_hash(self.environment), "contentManifestSha256": file_hash(self.environment), "resolvedFrom": source("environment-snapshot", self.environment), "dependencies": environment_edges})
        # The environment manifest pins every installed distribution and native
        # runtime file; it is one interpreter-root snapshot, not guessed versions.
        selection_obj = {
            "agent": selected[0] + ":" + selected[1] if selected[0] == "agent" else None,
            "workflow": target[0] + ":" + target[1],
            "runner": "runner:wf-runner",
            "environment": (["interpreter:python"] if self.environment else []),
        }
        if selected[0] == "agent" and embedded_parent is not None:
            ep_obj = {"kind": "workflow", "id": embedded_parent["id"]}
            if isinstance(embedded_parent.get("sha256"), str) and embedded_parent["sha256"]:
                ep_obj["sha256"] = embedded_parent["sha256"]
            selection_obj["x-embeddedParent"] = ep_obj
        return {"selection": selection_obj, "resources": resources, "target": Path(scanner.resources[target]["path"]), "findings": scanner.findings, "environment": environment}
