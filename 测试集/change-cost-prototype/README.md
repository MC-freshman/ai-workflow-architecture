# 小改动小重算 — 可运行原型

> 目的：用一个 6 文件的假资源版本，直观看到“现行全量哈希”和“语义/分发分层 + 增量缓存 + 影响面收窄”的差别。
> 位置：`测试集/change-cost-prototype/`。只读写系统临时目录，不碰 `<workspace-root>` 的生产版本目录。

## 一分钟版本

把“版本身份”拆成两把锁：

- **semanticHash**：锁“这次 run 的执行语义”——workflow、脚本、`SKILL.md`、`prompt.md`、`tool-lock`、manifest 的依赖字段。变了，旧 run 必须拒绝。
- **distributionHash**：锁“这份发布是否完整”——README、`SOURCE.json`、示例、注释、校验清单都算。变了，只影响发布校验，不影响旧 run。

现在只有一把锁，而且是把整个版本目录都锁进去；所以改一个 `SOURCE.json` 标签，也会让钉旧版本的 run-lock 全部失效。分层后，**改文档只动第二把锁；改行为才动第一把锁**。

## 具体例子

假设一个资源版本有 6 个文件：

```text
demo-skill-1.0.0/
├─ SKILL.md            ← 语义（影响模型行为）
├─ scripts/run.py      ← 语义（影响执行）
├─ tool-lock.json      ← 语义（影响依赖闭包）
├─ SOURCE.json         ← 非语义（来源标签）
├─ README.md           ← 非语义（说明）
└─ manifest.json       ← 混合：id/version/toolLock/workflows 语义，displayName/source 非语义
```

### 场景 A：只改 `SOURCE.json` 的 snapshot 标签

**现在**：

1. `SOURCE.json` 的文件 sha 变；
2. 整个版本的 `SHA256SUMS` 重算（6/6 文件）；
3. `contentManifestSha256` 变；
4. 钉旧版本的 run-lock 全部 `MISMATCH`；
5. 要发新版本，相关平台可能要重新验证。

**提议**：

1. 增量缓存只重算 `SOURCE.json` 这 1 个文件；
2. `distributionHash` 变（发布完整性仍可校验）；
3. `semanticHash` **不变**；
4. 旧 run-lock 继续有效；0 个平台需要重新验证。

### 场景 B：只改 `SKILL.md` 的一行

**现在**：同样 6/6 全量重算、run-lock 全部失效。

**提议**：

1. 只重算 `SKILL.md` 这 1 个文件；
2. `semanticHash` 变；
3. 旧 run-lock **显式拒绝**——这是对的，行为变了；
4. 只有依赖 `SKILL.md` 的 `platform-A` 需要重新验证，`platform-B` 不受影响。

## 原型实际输出

运行：`python demo.py`

```text
Demo resource: demo-skill@1.0.0
  files: 6 (3 semantic + 2 non-semantic + manifest projection)
  current contentManifestSha256 : 26f06893baaf6420…
  proposed semanticHash         : ca78765448115a92…
  proposed distributionHash     : 26f06893baaf6420… (same algorithm as current)
  run-lock: current pins contentManifestSha256; proposed pins semanticHash.

| 改动 | 类别 | 现行: 重算文件 | 现行: run-lock | 提议: 重算文件 | 提议: 语义文件重算 | 语义哈希 | 提议: run-lock | 受影响平台 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SOURCE.json snapshot label | non-semantic file | 6/6 | MISMATCH | 1/6 | 0/3 | unchanged | OK | none |
| README typo | non-semantic file | 6/6 | MISMATCH | 1/6 | 0/3 | unchanged | OK | none |
| manifest.displayName | non-semantic field | 6/6 | MISMATCH | 1/6 | 0/3 | unchanged | OK | none |
| SKILL.md one line | semantic file | 6/6 | MISMATCH | 1/6 | 1/3 | CHANGED | MISMATCH (correct) | platform-A |
| manifest.workflows | semantic field | 6/6 | MISMATCH | 1/6 | 0/3 | CHANGED | MISMATCH (correct) | platform-A, platform-B |
```

读法：

- **非语义改动**（前三行）：现行 6/6 全量重算且旧 run 全部失效；提议只重算 1 个文件，语义哈希不变，旧 run 继续，0 个平台需要重新验证。
- **语义改动**（后两行）：现行同样 6/6；提议只重算 1 个文件，语义哈希变化，旧 run 显式拒绝（正确），只有依赖它的平台需要重新验证。
- `manifest.workflows` 这一行说明：`manifest.json` 文件本身变了 1 次，但语义文件重算 0 次；语义哈希由 manifest 的**语义投影**变化触发。这就是“manifest 不再整文件哈希”的效果。

## 流程图

```mermaid
flowchart TD
  A[你改了一个文件/字段] --> B{它影响执行语义吗?}
  B -- 否 --> C[distributionHash 变]
  C --> D[semanticHash 不变]
  D --> E[旧 run-lock 继续有效<br/>0 个平台需要重新验证]
  B -- 是 --> F[semanticHash 变]
  F --> G[旧 run-lock 显式拒绝]
  G --> H[只有依赖它的平台/检查需要重新验证]
```

## 为什么这能解决“改一点就全量重算”

| 现状 | 原型提议 |
| --- | --- |
| 所有文件进同一个 `SHA256SUMS`，一个标签改动也改变版本身份 | 语义 / 分发两套哈希，标签改动只动分发哈希 |
| 每个版本全量重算 | 增量缓存只算变化文件；Merkle 化后只算根路径 |
| 发布后所有平台都可能要重新验证 | 按“资源 → 依赖 → 平台”图只跑受影响项 |
| manifest 整文件哈希，展示字段也影响 run | 只哈希 manifest 的语义投影 |
| 入口壳 28 份、宿主硬编码 | 壳只留稳定协议，宿主/路径进 config（另一张票） |

## 边界与不变项

- **不取消一致性红线**：语义变了一定拒绝旧 run；本原型优化的是非语义改动和重算范围。
- **不改已发布字节**：旧版本继续按旧语义；新版本 opt-in 新清单。
- **不新增共享仓**：实现落在 `tool` 的版本/治理工具里。
- **不做全仓合并**：合并会把单文件改动变成 bundle 改动，反而更难增量。

## 原型没证明什么

- 缓存键用的是 `size + mtime_ns`，只是演示；生产实现应以 **git blob 或内容哈希** 为缓存键，避免“改了但大小/时间没变”的漏判。
- 原型只模拟 `contentManifestSha256` 这一层；实际 run-lock 还钉 `manifestSha256`、`dependencies[].source.sha256` 等字段，方向相同，但实现要覆盖全部字段。
- 影响面图是手写的 2 个平台；生产实现要从 `manifest.json` / `tool-lock` / workflow 依赖自动生成，未知依赖默认全量检查。
- 没有模拟 Merkle 树、版本目录 overlay、管理台计数契约；这些是后续实现项，不是本原型的前提。
- 本原型不是生产实现，也没有修改 `<workspace-root>` 的任何生产版本、指针或配置。