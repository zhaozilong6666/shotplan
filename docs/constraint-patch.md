# P2 起点：约束图 patch

`src/shotplan/followup_graph.py` 把现有 `apply_followup()` 的结果转成
`ConstraintPatch`，再 apply 到 `ConstraintGraph`。

## 为什么要多这一层

旧 `followup.py` 直接改 `PlanRequest`，简单、快、可测；但它没有保留“为什么改”：

- 预算是用户说的，还是默认值？
- 新加的城市约束是否覆盖旧值？
- 这一轮没改的约束，下一轮还知不知道自己从哪来？

Patch 层补的是 provenance，不改变单轮行为。

## 语义

- `upsert`：同 field 的旧约束保留 id/op/hardness，只换 value 与 provenance；
- `remove`：删除该 field 的所有约束；
- 每次 patch 让 graph version +1；
- guard（未识别）不产生 patch，图保持原样；
- 旧快路径仍由 `apply_followup()` 返回 `PlanRequest`，API 行为不变。

## 已验证

`tests/test_constraint_patch.py`：

- 预算变更变成 graph patch，而不是新请求；
- 未触碰的约束保留 `user` provenance；
- guard 零 patch；
- remove 与 version 递增；
- 风格替换更新 `styles` 约束。

## 还没做

- 还没把 API/CLI 的多轮调用切到 graph；当前是库级桥接；
- 还没做“约束冲突检测”（例如预算降低与必去收费点冲突）；
- 还没做自然语言直接生成 patch；仍然复用旧规则解析结果。

下一步才是把调用方切到 graph，并用 60 段封存集做双跑。


## 60 段路径双跑

`python -m evals.graph_dual_run --check` 把 60 段封存对话分别走旧快路径与约束图路径：
**60/60 无路径漂移**（忽略每次新建的 `request_id`）。期望命中数不作为新的封存成绩——
这份封存集已经被用于开发修复，重跑只能证明路径等价，不能证明泛化。


## API 已切换（兼容旧键）

`POST /api/followup` 现在：

- 无 `graph` 入参：用 `apply_followup_with_graph()` 建图并返回；
- 有 `graph` 入参：用 `apply_turn()` 在该图上累积 patch；
- 响应保留 `request / recognized / changes / message`，新增 `graph / patches / conflicts`；
- 旧客户端忽略新增字段即可，不破坏契约。

冲突检测在生成方案前执行：同字段多值、必去与避开重叠、预算/时长/人数非法、风格为空。


## 领域冲突

`src/shotplan/ir/travel_conflicts.py` 把约束图物化成 `PlanRequest`，调用现有
`check_feasibility()`，所以“预算 100 元”“1 小时”这类领域不可行会在生成前就被标出，
而不是等生成后才发现。API 的 `conflicts` 现在同时包含通用字段冲突与领域冲突。
