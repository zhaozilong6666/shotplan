# ADR 0021 · Plan IR：领域无关的可执行计划中间表示

- 状态：已采纳（接口；规则迁移按 P1 纵切逐步进行）
- 日期：2026-12-01
- 相关：[FRAMEWORK.md](../FRAMEWORK.md)、[ADR 0020](0020-domain-pack.md)、[plan-ir.md](../plan-ir.md)

## 背景

现有 `Plan` / `TimeSlot` 是旅拍字段：`city`、`styling`、`location_id`。
会议室 pack 只能另写一套判定器，无法证明“同一套流水线换领域还成立”。
如果直接把旅拍字段泛化成万能 JSON，验证器又会失去可检查的语义。

## 决策

引入一个**小而严格**的 `PlanIR`：

- `Action`：id、kind、label、`Interval(start_min,end_min)`、resource_ids、cost、source_refs、notes、attributes；
- `Resource`：id、kind、label、attributes；
- `Dependency`：before、after、kind、min_gap_min；
- `Constraint`：见 ADR 0022；
- `Evidence`：id、kind、ref、detail；
- `metadata`：领域渲染所需的非语义字段（旅拍的 city/date/styling/plan_id 等）。

三条不变量：

1. **进度用分钟，不用 HH:MM**：IR 不绑定展示格式；
2. **动作必须引用已声明资源**，依赖必须引用已声明动作；`validate()` 在序列化前执行；
3. **不支持的 schema 版本直接失败**，不半读。

## 迁移策略

- 旅拍 `Plan` ↔ IR 用适配器，现有 API/CLI 行为不变；
- P1 只把 6 条核心规则迁到 IR 上双跑，不一次性重写 16 条；
- 双跑结果不一致时，以现有验证器为准，先修适配器；
- 第二领域（会议室）只允许通过 IR 接入，不允许再写平行判定器。

## 不做什么

- 不做通用 DSL / 动态 schema / RDF；
- 不把 `metadata` 当垃圾桶：只放渲染字段，不放规则判定所需信息；
- 不为了 IR 改变现有 `Plan` 的 JSON 契约。

## 什么情况下推翻

- 6 条核心规则迁移后，80 例回归 >5%，且 2 周内无法通过适配器修复；
- 第二领域接入需要修改 >40% 的核心 IR/验证代码；
- IR 字段开始按领域分叉（travel_* / room_*），说明抽象失败。
