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

## JSON schema

`docs/plan-ir.schema.json` 是 `PlanIR` 的 draft 2020-12 描述，**从 dataclasses 生成**，
不手写：`src/shotplan/ir/schema.py` 为每个类维护一份字段片段，`_object_schema()`
双向核对——字段没有片段就报错，片段多出字段也报错。所以加字段却忘了写 schema
会在生成时直接炸，而不是悄悄漏校验。

```bash
.venv/Scripts/python.exe scripts/build_ir_schema.py --write   # 重新生成
.venv/Scripts/python.exe scripts/build_ir_schema.py --check   # CI 第 52 道门禁
```

`--check` 做两件事：比对提交的文件是否与 dataclasses 一致（不一致报 `STALE`），
并用 `jsonschema` 校验离线套件里每个可生成方案翻出来的 IR。当前输出：

```
ir schema: 6 definitions, 69 real plan(s) validated, 0 schema violation(s)
```

`jsonschema` 只列在 `[project.optional-dependencies].dev`，运行时依赖仍为空；
缺这个包时门禁**失败**而不是跳过自己，避免在没校验的环境里亮绿灯。

schema 与 `from_dict` 的分工要分清：schema 只管**结构**（未知键、类型、枚举、
区间边界、`schema_version` 常量），关系约束仍由 `PlanIR.from_dict` 兜——
重复 action id、指向不存在资源的引用都能通过 schema，但会被 `from_dict` 拒掉。
`tests/test_ir_schema.py` 里两条测试专门钉住这个分工，防止有人误以为有 schema
就不用跑关系校验。
