# 轨迹变质测试：语义保持变换下调用轨迹不变

由 `python -m evals.trace_metamorphic_lab --write` 生成；`--check` 比对本文与实测。
轨迹签名 = `RunTrace.events` 的 `name` 序列，忽略 duration/tokens/cost/run_id。
方法借鉴 When-the-Trigger-Fails 与 LLMorph 的变质关系：输入关系（语义保持变换）
⇒ 输出关系（轨迹签名相等）。每侧独立跑 3 次：全同才稳定，抖动的 case 排除，
稳定侧取众数签名并保留投票计数。MockProvider 离线复现，不调真实模型。

共 24 个 case；排除 flaky 0 个；纳入判定 24 个；轨迹违反 0 个。

## 判定明细

| 关系 | 族 | case | 基线稳定 | 排除 | 轨迹不变 |
| --- | --- | --- | --- | --- | --- |
| T-01 | surface | xian/大小写 | 是 | 否 | 是 |
| T-02 | surface | xian/request_id | 是 | 否 | 是 |
| T-03 | surface | xian/未知 avoid | 是 | 否 | 是 |
| T-04 | surface | xian/avoid 顺序 | 是 | 否 | 是 |
| T-05 | surface | xian/must_include 顺序 | 是 | 否 | 是 |
| T-06 | boundary | xian/clamp 等价 | 是 | 否 | 是 |
| T-01 | surface | chengdu/大小写 | 是 | 否 | 是 |
| T-02 | surface | chengdu/request_id | 是 | 否 | 是 |
| T-03 | surface | chengdu/未知 avoid | 是 | 否 | 是 |
| T-04 | surface | chengdu/avoid 顺序 | 是 | 否 | 是 |
| T-05 | surface | chengdu/must_include 顺序 | 是 | 否 | 是 |
| T-06 | boundary | chengdu/clamp 等价 | 是 | 否 | 是 |
| T-01 | surface | beijing/大小写 | 是 | 否 | 是 |
| T-02 | surface | beijing/request_id | 是 | 否 | 是 |
| T-03 | surface | beijing/未知 avoid | 是 | 否 | 是 |
| T-04 | surface | beijing/avoid 顺序 | 是 | 否 | 是 |
| T-05 | surface | beijing/must_include 顺序 | 是 | 否 | 是 |
| T-06 | boundary | beijing/clamp 等价 | 是 | 否 | 是 |
| T-01 | surface | hangzhou/大小写 | 是 | 否 | 是 |
| T-02 | surface | hangzhou/request_id | 是 | 否 | 是 |
| T-03 | surface | hangzhou/未知 avoid | 是 | 否 | 是 |
| T-04 | surface | hangzhou/avoid 顺序 | 是 | 否 | 是 |
| T-05 | surface | hangzhou/must_include 顺序 | 是 | 否 | 是 |
| T-06 | boundary | hangzhou/clamp 等价 | 是 | 否 | 是 |

## 轨迹长什么样（一个稳定样本）

- 源：preflight → retrieve → generate → parse → validate
- 投票：3×[preflight → retrieve → generate → parse → validate]

## 边界与不声称的事

- 只覆盖 4 城 × 6 类表面变换；不等于任意语义保持变换都测过。
- 签名只含阶段名，不检验阶段内部的 detail/outcome；同阶段不同决策不在本实验范围。
- flaky 排除意味着基线不稳定的 case 不进违反计数——它报告不确定性，不假装判过。
- 门禁要求纳入判定 ≥ 20 个，防止全被排除造成空转。
