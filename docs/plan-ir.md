# 旅拍字段 → Plan IR 映射（P1 起点）

只映射**语义字段**；`metadata` 只放渲染信息，不放规则判定所需内容。

| 现有字段 | IR 落点 | 说明 |
| --- | --- | --- |
| `Plan.plan_id/request_id` | `metadata` | 渲染/追踪，不参与规则 |
| `Plan.city/date` | `metadata` | 领域渲染；约束在 ConstraintGraph |
| `Plan.styling` | `metadata` | 展示用；风格约束在 `c_styles` |
| `Plan.total_cost_cny` | `metadata` + Action.cost 汇总 | 双写，回渲染时以 metadata 为准 |
| `Plan.assumptions` | `PlanIR.assumptions` | 直接保留 |
| `Plan.source_refs` | `Evidence(kind=source_ref)` | 去重；Action 保留原始 refs |
| `TimeSlot.start/end` | `Action.interval.start_min/end_min` | 分钟，不用 HH:MM |
| `TimeSlot.activity` | `Action.kind` | 领域活动枚举由 pack 解释 |
| `TimeSlot.location_id` | `Action.resource_ids` + `Resource(kind=location)` | 资源必须声明 |
| `TimeSlot.label/notes` | `Action.label/notes` | 直接保留 |
| `TimeSlot.cost_cny` | `Action.cost_cny` | 直接保留 |
| `TimeSlot.source_refs` | `Action.source_refs` + `Evidence` | 双写 |
| `PlanRequest.city/date/hours/budget/party/styles/must/avoid` | `Constraint` | 见 `constraints_from_request()` |

## P1 要迁的 6 条核心规则

1. 时间不重叠；
2. 妆造先于拍摄；
3. 跨景点转场 ≥20 分钟；
4. 预算不超；
5. 必去地点出现；
6. 引用可解析。

其余规则在 P1 保持原验证器，双跑一致后再迁。


## P1 首轮双跑

六条核心规则已在 IR 上实现：`src/shotplan/ir/rules.py`。
`python -m evals.ir_dual_run --check` 在 80 例离线集上跑出 **69 个可生成方案、0 个硬码不一致**。
这是“适配器没改变行为”的证据，不是“IR 已经替代旧验证器”的声明；旧验证器仍是裁判。
