# wfat 安全审计专家团

本目录是编译后的专家团工作流；中文角色名用于展示，agent ID保持稳定。

| 角色 | agent ID | 可写 | 职责 |
|---|---|---|---|
| 产品经理 | `product-manager` | 否 | 定义授权范围、风险门槛与发布边界。 |
| 安全研究员 | `mastermind-bug-bounty` | 否 | 只读审计并给出可复现证据。 |
| 架构师 | `software-architect` | 否 | 审安全边界、信任面与契约。 |
| 修复工程师 | `software-engineer` | 是 | 只修点名缺陷并自跑回归。 |
| 复验员 | `qa-engineer` | 否 | 独立复验修复与残留风险。 |
