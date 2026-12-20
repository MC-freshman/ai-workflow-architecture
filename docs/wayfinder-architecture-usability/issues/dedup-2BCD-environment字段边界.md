# 跨票去重 2-B + 2-C + 2-D：environment 小节字段边界收敛

地图 #1 评论镜像 · 2026-12-11 用户裁定 · 不重开已关闭票、不改其正文

## 一、现状事实

**2-B model**

- T2 §3 字段表含 `model`（类别/要求，不钉具体模型）；收口句「直选 pins + profileRef + contract + model + previous」。
- T4 §4「§1 的 `model` 字段从本期字段集移除」「不引入模型相关字段」；收口「不存模型」。
- T7 §4「`environment` 小节保持 T2 五项不变（直选 pins + profileRef + contract + model + previous）」。
- 地图 #1 术语「环境快照：项目钉定的一组资源版本 + 环境档案 + 模型类别/要求」。

**2-C requires**

- T4 §1「档案 = 点菜，资源 = 菜谱，平台 config = 厨房；不复制 prompt、依赖、权限、gate 定义、运行时需求」。
- T7 §4「`domainProfile` 增一个薄的 `requires`（需要哪些原生技能 / 解释器 / MCP）……属 T4 字段新增，不回改 T4 结论」。

**2-D 字段清单**

- T2 §3 列 8 项：`schema` / `mode` / `profileRef` / `pins` / `contract` / `model` / `previous` / `updatedAt`·`rev`。
- T4 §2「`domainProfile` 内联在 `state.json` 的 `environment`」。
- T7 §4「`environment` 小节保持 T2 五项不变」。

## 二、裁定

### 2-B：`model` 保留（选项 2）

- T4 的「不存模型」限 `domainProfile`（档案）；`environment.model` 保留。
- 值由用户填；环不推导、不解析。T2 已裁「不钉具体模型」。
- 不改 T2 / T4 / T7 正文；靠本条写死适用范围。

### 2-C：`requires` 保留（选项 1）

- `domainProfile.requires` 存**项目对环境的要求**（需要哪些原生技能 / 解释器 / MCP），不是资源内部依赖的副本；资源依赖仍只在 tool-lock。
- T4「不存运行时需求」指不复制后者。
- T4 §1 可加一句分界（待回改，需点头）。

### 2-D：以 T2 §3 为唯一字段清单源

- T7 的「五项」改写为：内容五项（pins / profileRef / contract / model / previous）+ 元数据（schema / mode / updatedAt·rev）+ 内联 `domainProfile`。
- 不再单独列举第二份清单。

## 三、合并后的 environment 字段表

| 字段 | 来源 | 状态 |
|---|---|---|
| `schema` / `mode` / `updatedAt` / `rev` | T2 §3 | 保留 |
| `pins` | T2 §3 | 保留（直选资源） |
| `profileRef` | T2 §3 | 保留，指向内联 `domainProfile` |
| `contract` | T2 §3 | 保留 |
| `model` | T2 §3 | 保留；T4「不存模型」限档案；用户填，环不推导 |
| `previous` | T2 §3 | 保留（回滚点） |
| `domainProfile` | T4 §2 | 保留（内联对象） |
| `domainProfile.requires` | T7 §4 | 保留；只存项目环境声明，不复制资源依赖 |

## 四、票面处置

- **保留不动**：T2 §3 字段表（唯一清单源）、T4 §2 内联结论、T7 §4 `requires` 字段。
- **待回改（标注，不擅自改）**：T7 §4「五项」按上表改写；T4 §1 加 `requires` 分界一句（可选）。
- **不需要改**：T2 的 `model`、T4 的「不存模型」——由本条写死适用范围。

## 五、工作方式（本条起）

- 重复内容合并为一条，不逐条发。
- 本地镜像为唯一源；GitHub 评论与 map.md 导航由它生成并校验一致。
- 可由模板 / 渲染器生成的产物（字段表、清单、摘要）用代码生成，不用 AI 手写——与 T5「渲染器从信封生成四段」、T6「字段清单单一源随渲染器」同向。

## 六、边界

- 不重开已关闭票、不改其正文；待回改项由用户点头后另做。
- 不写共享仓、不切 `current`、不改生产配置。
- 不新增字段、不新增主码。