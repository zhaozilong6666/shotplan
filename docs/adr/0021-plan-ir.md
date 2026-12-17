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

## P3 落地记录（2026-12-17）

会议室作为第二领域接进 IR，结论是**抽象成立**：12 个既有 IR 文件只动了 2 个
（`__init__.py` 导出、`rules.py` 26 行），新增 `meeting.py`（适配器）与
`repair.py`（领域无关的修复循环），改动面 17%，远低于 40% 的回退线。

实际改动：

- `ir/meeting.py`：`Booking` → `PlanIR` 的适配器；`same_room_successors`（只有同房间
  才算后继，不同房间同时间不冲突）；`room_gap`（撤场 + 布置的分钟数）；
- `ir/repair.py`：`repairs_for` 产出四个候选（顺延 / 压缩 / 顺延+压缩 / 放弃），
  `repair_headroom` 对每个动作二分式扫出「冻结半径」与「可修复半径」。
  `verify` 与 `successors` 都是参数，函数本身不含任何领域判断；
- `ir/rules.py`：把 `validate_ir` 的硬码表扩到会议室那 8 个码。

两个真实的失败，都是先跑出来才发现，不是设计时想到的：

1. **放弃算子会留下悬空依赖**。删掉一个动作后，指向它的 `Dependency` 还在，
   `validate()` 直接抛 `IRValidationError`，而修复循环把「抛异常」当成崩溃而不是
   「候选被拒」。旅拍从来没踩到——顺延总是先赢，根本走不到放弃。会议室走到了。
   修法：`_drop` 里把两端只要有一端不存在的依赖一起删掉。
2. **修复半径全部顶到 horizon**。`TRAVEL_HORIZON=60` 时 69 个方案的半径**全是 60.0**，
   数字看着整齐，其实什么都没测。改成 600（旅拍）/ 720（会议室）后才有区分度：
   旅拍 240–415 分，会议室 0–625 分。horizon 是搜索上界，封顶必须记成上界。

还有一个口径问题值得记下来：`RepairPoint.action` 是「扫描到 horizon 为止最后一个
存活的算子」，它会随 horizon 漂移（扫得越长，最后一个存活算子越贵）。所以门禁钉的
不是它，而是「第一次需要修复的那一分钟里第一个存活的算子」——实测在 horizon
400/720/1440/3000 下完全相同。把会漂移的量钉进断言，等于把 horizon 钉进断言。
