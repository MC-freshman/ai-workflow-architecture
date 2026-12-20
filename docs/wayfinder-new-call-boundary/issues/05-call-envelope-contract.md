# 调用信封契约

GitHub: #6
Resolution: 2026-12-10 批量解票（用户授权）；完整决策见该 issue 的 resolution comment。

Type: grilling
Status: resolved
Blocked by: 01, 02

## Question

新边界的请求与响应长什么样？需要一份最小、可机判、可扩展的 `ai-call/v1` 契约。

需要裁定的字段族：

1. **身份**：`caller.platform`（六端 / 委托端 / 管理台）、`caller.client`、会话标识；是否需要一个机器可验的令牌，还是先接受“平台名 + 本端 config”自证。
2. **意图**：`kind` = `workflow` | `expert` | `team`（`software` 留给另一张票）、`target`（workflow-id / agent-id / team-id）、`objective` / `input`。
3. **选版**：`selection.mode` = `explicit` | `project-policy` | `anchor` | `current`，显式版本字段；是否允许调用方直接传版本（当前规则是“显式 > 本平台覆盖 > 共享 current”）。
4. **项目**：`project.id`、`expectedRev`；是否允许无项目的单次调用。
5. **档位**：`rigor` 的枚举与默认值（未写 = 草稿）；`gated` / `frozen` 是否进入信封。
6. **幂等**：`idempotencyKey` 由谁生成、重放时返回什么。
7. **响应**：`callId`、`runId`、`platform`、选中的版本与来源、`lockSha256`、`stateRev`、状态、证据引用、结构化错误。
8. **错误分类**：配置缺失、版本冲突、能力不可用、状态陈旧、锁忙、未授权、输入不合法，各自的可重试性与 HTTP/exit code 映射。

➡️ 推荐最小形状：

```json
{
  "schema": "ai-call/v1",
  "caller": { "platform": "codex", "client": "codex-cli" },
  "kind": "workflow",
  "target": "se-pipeline",
  "selection": { "mode": "current" },
  "project": { "id": "p-example", "expectedRev": 7 },
  "rigor": "draft",
  "input": {},
  "idempotencyKey": "caller-generated-uuid"
}
```

响应固定带 `callId` / `runId` / `versions + source` / `lockSha256` / `stateRev` / `status` / `evidence[]` / `error{code,message,retryable,details}`。第一版不把 runner 内部阶段参数暴露给调用方；`input` 只放业务参数，选版与宿主由 kernel 解释。身份先走“平台名 + 本端 config”自证，令牌化留给后续版本。

## Comments

（待议）
