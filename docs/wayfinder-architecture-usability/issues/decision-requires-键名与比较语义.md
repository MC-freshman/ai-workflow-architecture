# 未裁项裁定：`requires` 的键名与版本比较语义

地图 #1 评论镜像 · 2026-12-11 用户裁定 · 接 P 表 P8b 阻塞项

## 裁定

- **键名（最小形态）**：`domainProfile.requires = { native: [id@version], interpreters: [id@version], mcp: [id@version] }`，三类按 T7 已裁的「原生技能 / 解释器 / MCP」。具体 schema 由 P1 起草时定稿。
- **版本比较**：先按**精确 `id@version` 匹配**。
- **差异分级**：版本差异只记 `notice`，不记 `blocking`；能力缺失仍按 `blocking`。
- **范围语法**（如 `node>=24`）：不走；以后有真实需要再加。

## 影响

- P8b 的阻塞解除；模型道按精确匹配比对预期与实际。
- 小版本升级会产生 `notice` 级差异，不阻断 run。

## 边界

- 不重开已关闭票；本条为地图 #1 评论。
- 不新增比较器、不新增扫描点。