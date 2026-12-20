# 跨票去重回填：T4 口径补充（2026-12-11）

来源：地图 #1 [1-C + 2-A](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610149045) 与 [2-B + 2-C + 2-D](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610209041)。只作补充说明，不改本票正文；票的关闭状态不变。

## 1. `reason` 枚举扩至 8 项（§5）

在现有 6 项基础上新增：

- `probe_failed`：探测失败（没看清）
- `render_failed`：渲染失败（产物落不了地）

`CAPABILITY_UNAVAILABLE` 主码语义从「能力不可用」扩为「环境侧不可用：能力缺失 / 资源不可用 / 探测失败 / 渲染失败」。主码不新增；「不新增错误码」不因此改变。

## 2. 硬停定义（§5）

在「硬停 / 只读划分」后补一句：

> 硬停 = 只拒该 run：不项目级硬拒、在途不打断、只读永远可用。本节与 T2/T7 的「只拒该 run」是同一影响面口径。

## 3. `requires` 分界（§1）

在「不复制 prompt、依赖、权限、gate 定义、运行时需求」后补一句：

> `domainProfile.requires` 存项目对环境的要求（需要哪些原生技能 / 解释器 / MCP），不是资源内部依赖的副本；资源的依赖仍只在 tool-lock。本节的「不存运行时需求」指不复制后者。

## 4. `environment.model` 归属（跨票说明）

T2 §3 的 `environment.model` 保留；本票「不存模型」限 `domainProfile`。值由用户填，环不推导、不解析。