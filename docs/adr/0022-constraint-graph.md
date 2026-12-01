# ADR 0022 · Constraint Graph：多轮对话改图，不改表单

- 状态：已采纳（接口；编译器在 P2 实现）
- 日期：2026-12-01
- 相关：[ADR 0021](0021-plan-ir.md)、[FRAMEWORK.md](../FRAMEWORK.md)

## 背景

现有 `followup.py` 直接改 `PlanRequest` 字段，能覆盖 12 条开发规则，
但每加一种说法就要加关键词；它无法表达“预算不超过”“必去 A 不去 B”
“先按这个方案，但把某个约束放宽”这类带作用域/硬度的意图。
多轮的价值不是把字段改对，而是让约束在对话中收敛。

## 决策

引入 `ConstraintGraph`：

- 每条约束有 `id / field / op / value / hardness / scope / provenance / confidence`；
- `op` 限于 `eq/neq/lte/gte/in/not_in/contains_all/excludes_all`；
- 多轮 = 对图做 patch：新增、替换、撤销；原始约束保留 provenance；
- 解析不了的输入进入 `unresolved`，触发追问，不猜；
- 约束图 != 表单：简单单轮仍走旧快路径，图只用于复杂约束与多轮。

## 不做什么

- 不做自然语言到任意逻辑表达式的通用编译器；
- 不让模型直接编辑约束图（模型只提案，代码做 patch）；
- 不把 `confidence` 当成“可以忽略硬约束”的借口：hard 永远 hard。

## 什么情况下推翻

- 图让简单单轮变更延迟增加 >20%，且没有质量收益；
- 约束覆盖率提升 <10% 而规则数量翻倍；
- 用户无法理解追问，guard 误读上升。
