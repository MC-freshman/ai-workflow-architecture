"""导出策略调整 + README 模板更新。"""
import re
from pathlib import Path

enc = "utf-8"
sp = Path(r"<workspace-root>\architecture-manager\scripts\export-governance-public.mjs")
t = sp.read_text(encoding=enc)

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
assert OLD in t, "export anchor 1"
t = t.replace(OLD, NEW, 1)
t = t.replace("const redacted=[],retainedFrozenPathReferences=[];",
              "const redacted=[],retainedFrozenPathReferences=[],frozenRedacted=[];", 1)
OLD_M = "'redactedFiles:redacted,retainedFrozenPathReferences,"
NEW_M = "'redactedFiles:redacted,frozenRedactedFiles:frozenRedacted,retainedFrozenPathReferences,"
assert OLD_M in t, "export anchor 2"
t = t.replace(OLD_M, NEW_M, 1)
OLD_P = "'note:'Earlier public exports"
NEW_P = t  # provenance 附加 frozenRedacted 说明
t = t.replace("'note:'Earlier public exports redacted some frozen software recipes.",
              "'frozenRedactedNote':'New frozen releases that contained personal-home paths were redacted at export time; private canonical bytes differ from public export for these files.',"
              "\n  'note':'Earlier public exports redacted some frozen software recipes.", 1)
sp.write_text(t, encoding=enc, newline="\n")
print("export script policy updated")

rm = sp.parent / "export-readme.md"
rt = rm.read_text(encoding=enc)
marker = "## 这是什么"
add = """## 4.0 统一内核（2026-11-30 起）

4.0 把**选版、项目状态、执行派发、阶段提交、门禁验收、恢复判定**收敛进统一内核 `tool/wf-kernel`（当前 `1.0.2`），六个客户端 + qoder-cn/trae 通过**统一委托入口**（wf/wfa/wfat 三入口）共用一个宿主 runtime，一条命令完成"选版 → 执行 → 门禁 → 状态"。

### 当前组件版本

| 组件 | 版本 |
| --- | --- |
| wf-kernel（统一内核） | 1.0.2 |
| wf-runner（引擎） | 0.13.4（校验失败透出具体字段） |
| runtime-contracts | 1.6.0 |
| repo-lint | 0.8.1（含 bytecode/entry-skill 两个独立检查） |
| team-group（专家团驱动） | 1.1.1（REVIEW 死锁修复 + fanout 全分支守卫） |
| _gateway（软件调用网关） | 1.0.4（mcp 传输异常收敛为结构化拒绝） |

### 六端统一委托

任何客户端里 `/wf`、`/wfa`、`/wfat` 三个入口语义不变，但 run 统一落在宿主 runtime（platform=workbuddy），客户端身份以 `[client:<端名>]` 标记进台账。先例：qoder-cn→qoder、codebuddy→workbuddy，2026-11-30 起推广到全部端。

"""
if "4.0 统一内核" not in rt:
    rt = rt.replace(marker, add + "\n" + marker, 1)
rm.write_text(rt, encoding=enc, newline="\n")
print("export README template updated")
