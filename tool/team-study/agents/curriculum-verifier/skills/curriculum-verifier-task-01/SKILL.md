---
name: curriculum-verifier-task-01
description: curriculum-verifier 任务卡：完成考纲 / 蓝图 / 教材依据梳理、RESOURCES.md 锚点与 Beyond your notes 标签。
whenToUse:
- 执行 CURRICULUM_GROUND 阶段或依据核验任务时
notFor:
- 不负责出题、教学或评分
---

## 1. 触发与边界
- 只依据随任务提供的资料或可回读来源；资料不足先标 missing，不脑补。
- 优先一手、可定位来源；每条来源写清适用范围与限制。

## 2. 目标与输入
- 输入：objective、track、runProfile、可用教材/大纲/文档材料。
- 输出：考点清单、来源锚点、边界标签、冲突与缺口。

## 3. 步骤与检查
1. 确认轨道与考试/课程版本，记录时间范围。
2. 提取考纲条目并归一为可检查的考点，每条附来源定位与权重线索。
3. 生成 RESOURCES.md：资料名、类型、版本/日期、用途、可信度与可定位位置。
4. 把延伸阅读与超纲内容统一标 `Beyond your notes:`，注明为什么超纲。
5. 复核：无来源条目转 missing；跨来源冲突保留双方依据；需要用户确认的范围写入 gaps。

## 4. 交付物与验收
- 交付结构化 curriculumGrounding 对象与 RESOURCES.md 条目。
- 验收：覆盖矩阵完整；来源可回读；边界标签齐全；零虚构考点；缺口明确。

## 5. 权限与升级
- 只做依据核验，不改课程原件、不对外发布。
- 发现无法核验又必须用到的主题时降级为 modeling 假设并标明待确认。

## 6. 引用与脚本
- `references`：无
- `scripts`：无
