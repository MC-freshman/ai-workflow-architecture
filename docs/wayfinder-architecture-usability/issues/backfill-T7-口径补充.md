# 跨票去重回填：T7 口径补充（2026-12-11）

来源：地图 #1 [2-B + 2-C + 2-D](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610209041) 与 [1-E + 3-A + 3-F](https://github.com/MC-freshman/ai-architecture-usability-map/issues/1#issuecomment-7610352825)。只作补充说明，不改本票正文；票的关闭状态不变。

## 1. 「五项」改写（§4）

原文「`environment` 小节保持 T2 五项不变（直选 pins + profileRef + contract + model + previous）」改写为：

> `environment` 小节以 T2 §3 为唯一字段清单源：内容五项（pins / profileRef / contract / model / previous）+ 元数据（schema / mode / updatedAt·rev）+ 内联 `domainProfile`。不加 harness 能力字段。

## 2. 「沿用升级提示」改引「环境变化通知」（§3）

原文「提示一次沿用 T5『升级提示一版本一次、『以后再说』静默』」改写为：

> 提示一次走试行清单的「环境变化通知」：同一变化一次，不刷屏，单行 ≤80 字。它不是四段式摘要，也不需要用户拍板。

## 3. `model` 与 `requires` 的适用范围（§4）

- `environment.model` 保留；T4「不存模型」限 `domainProfile`；值由用户填，环不推导。
- `domainProfile.requires` 保留，只存项目环境声明，不复制资源依赖（资源依赖仍只在 tool-lock）。