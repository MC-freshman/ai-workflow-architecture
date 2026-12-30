from pathlib import Path

p = Path(r"<workspace-root>\architecture-manager\scripts\export-governance-public.mjs")
t = p.read_text(encoding="utf-8")
t = t.replace("const redacted=[],retainedFrozenPathReferences=[];",
              "const redacted=[],retainedFrozenPathReferences=[],frozenRedacted=[];", 1)
t = t.replace("redactedFiles:redacted,retainedFrozenPathReferences,",
              "redactedFiles:redacted,frozenRedactedFiles:frozenRedacted,retainedFrozenPathReferences,", 1)
old_note = "schema:'public-release-provenance/v1',note:'"
new_note = ("schema:'public-release-provenance/v1',"
            "frozenRedactedNote:'New frozen releases that contained personal-home paths were "
            "redacted at export time; private canonical bytes differ from public export for these files.',"
            "note:'")
assert old_note in t
t = t.replace(old_note, new_note, 1)
p.write_text(t, encoding="utf-8", newline="\n")
print("patched:", all(x in t for x in ("frozenRedactedFiles", "frozenRedactedNote", "frozenRedacted.push")))
