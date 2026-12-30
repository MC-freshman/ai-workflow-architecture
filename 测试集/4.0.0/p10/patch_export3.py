from pathlib import Path

p = Path(r"<workspace-root>\architecture-manager\scripts\export-governance-public.mjs")
t = p.read_text(encoding="utf-8")
OLD = """    if(redactions.slice(1).some(([pattern])=>{pattern.lastIndex=0;return pattern.test(original);})) throw new Error('A frozen release contains a personal home path: '+rel);
    // Historical software installation references are provenance text, not live bindings.
    retainedFrozenPathReferences.push(rel);continue;"""
NEW = """    if(redactions.slice(1).some(([pattern])=>{pattern.lastIndex=0;return pattern.test(original);})) {
      // 2026-12-02 policy: personal-home paths in new frozen releases are redacted at
      // export time (same placeholders as non-frozen files) and recorded, instead of
      // aborting the whole export. Private canonical bytes stay untouched.
      writeFileSync(join(staging,rel),next);redacted.push(rel);frozenRedacted.push(rel);continue;
    }
    // Historical software installation references are provenance text, not live bindings.
    retainedFrozenPathReferences.push(rel);continue;"""
if OLD in t:
    t = t.replace(OLD, NEW, 1)
    p.write_text(t, encoding="utf-8", newline="\n")
ok = all(x in t for x in ("frozenRedacted.push", "frozenRedactedFiles", "frozenRedactedNote"))
print("all pieces present:", ok)
