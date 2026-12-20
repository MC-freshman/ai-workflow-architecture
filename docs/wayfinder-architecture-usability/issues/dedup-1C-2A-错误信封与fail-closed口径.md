# 跨票去重 1-C + 2-A：错误信封与 fail-closed 口径收敛

地图 #1 评论镜像 · 2026-12-11 用户裁定 · 不重开已关闭票、不改其正文

## 一、现状事实

**2-A：`reason` 取值域**

- T4 §5：「主码 `CAPABILITY_UNAVAILABLE` + `reason`：`missing_capability` / `resource_unavailable` / `selection_out_of_pool` / `permission_denied` / `binding_missing` / `profile_invalid`。」——封闭枚举 6 项。
- T7 §2：「能力缺失……reason 写缺哪个」「probe 失败……reason 写 probe 失败」；T7 §3：「reason 写渲染失败」。——当自由文本用，且新增两类取值。
- T7 同时声明「不新增错误码」。

**1-C：fail-closed 三处措辞**

- T2 §5：「解不了（资源缺失/硬冲突）→ 只拒这一个 run……不项目级硬拒、不自动改快照、不猜」「只读……永远可用」「在途 run……不打断」。
- T4 §5：「没人回 → 停」「硬停 / 只读划分」「跳过 gate 只能记『未验证/降级』，不能记通过」。
- T7 §2：「只拒该 run，在途 run 不打断（T2 口径）；默认停，可跳过，跳过只记未验证、不记通过（T4 口径）」。
- 三处语义一致、无真矛盾，但「只拒该 run / 硬停 / 默认停」三个词没写死是同一件事；T4 的表按原因分格，T2/T7 按影响面说，新场景（probe 失败、渲染失败）不知进哪格。T2 的「资源缺失/硬冲突」也没接上 T4 的 `resource_unavailable`。

## 二、2-A 裁定：选项 1（扩枚举 + 主码语义扩一句）

1. `reason` 枚举扩到 8 项，新增：
   - `probe_failed`：探测失败（没看清）
   - `render_failed`：渲染失败（产物落不了地）
2. `CAPABILITY_UNAVAILABLE` 主码语义从「能力不可用」扩为「**环境侧不可用**：能力缺失 / 资源不可用 / 探测失败 / 渲染失败」。主码本身不新增。
3. T7 的「reason 写缺哪个」解释为：在四段式的「为什么」段说明具体缺什么（T5 已裁四段式），不改变 `reason` 是枚举字段这一性质。
4. T7 的「不新增错误码」不构成违约：主码未加，只扩了 `reason` 的枚举值。

## 三、1-C 裁定：选项 2（总定义 + T4 待回改一句）

**fail-closed 四不变量（总定义，写入地图）**

| 不变量 | 内容 |
|---|---|
| 影响面 | 默认只拒该 run；不项目级硬拒；在途 run 不打断 |
| 只读 | 永远可用，只提示不拦 |
| 跳过 | 只记未验证 / 降级，不记通过 |
| 不隐式 | 不自动换人 / 换版 / 换端 / 跳 gate |

「硬停」「默认停」「只拒该 run」三个词自此同义，统一指上表第一行。

**新场景归格**

| 场景 | 主码 | reason | 影响面 |
|---|---|---|---|
| 能力缺失 | CAPABILITY_UNAVAILABLE | `missing_capability` | 只拒该 run |
| 资源缺失 / 硬冲突 | CAPABILITY_UNAVAILABLE | `resource_unavailable` | 只拒该 run |
| probe 失败 | CAPABILITY_UNAVAILABLE | `probe_failed` | 只拒该 run；补探试行失败只记 |
| 渲染失败 | CAPABILITY_UNAVAILABLE | `render_failed` | 只拒该 run |

**T4 票面待回改（一句，需用户点头后另做）**

在 T4 §5「硬停 / 只读划分」后加：

> 硬停 = 只拒该 run：不项目级硬拒、在途不打断、只读永远可用。本节与 T2/T7 的「只拒该 run」是同一影响面口径。

T2 / T7 正文不动。

## 四、顺带接上的接口

T2 §5 的「解不了（资源缺失/硬冲突）」接上 T4 的 `resource_unavailable`——只在地图口径里写死，不回改 T2 正文。

## 五、票面处置

**保留不动**：T4 §5 的 6 项枚举与硬停/只读表（表保留，只加一句硬停定义）；T7 §2/§3 的措辞与「不新增错误码」；T2 §5 全段。

**待回改**（标注，不擅自改）：T4 §5 加一句硬停定义。

## 六、边界

- 不重开已关闭票、不改其正文；待回改项由用户点头后另做。
- 不写共享仓、不切 `current`、不改生产配置。
- 不新增主码、不新增 detail 字段。