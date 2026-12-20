# 变质测试：brief→plan 的语义保持变换不变量

由 `python -m evals.metamorphic_lab --write` 生成；`--check` 比对本文与实测。

## 为什么是变质测试

变质测试（Metamorphic Testing）缓解 oracle problem：不判断单个输出「对不对」，
而是对输入做语义保持变换，要求输出之间满足必然关系。关系被违反即发现缺陷，
无需逐点标注期望输出。shotplan 已有确定性校验器（oracle），但
`check_feasibility` 与 `run_plan` 的**结构性性质**（单调性、不变性）逐点测试
覆盖不到：每个点单独都对，关系错了却看不见。这里把这类性质写成 15 条 MR。

来源：[Segura et al. 综述](https://eprints.whiterose.ac.uk/id/eprint/110335/1/segura16-tse.pdf)、
[MT4NLP 关系目录](https://mt4nlp.github.io/)、
[LLMorph (ICSME'25)](http://github.com/steven-b-cho/llmorph)、
[plumbline](https://github.com/Bhargs24/plumbline)、
[When-the-Trigger-Fails](https://github.com/Wyllgner/When-the-Trigger-Fails)。

## MR 清单与实测

| MR | 族 | 关系 | 检查点 | 通过 | 状态 |
| --- | --- | --- | --- | --- | --- |
| MR-01 | invariance | city/styles 大小写不影响可行性判定 | 8 | 8 | 通过 |
| MR-02 | invariance | request_id 不影响可行性判定 | 1 | 1 | 通过 |
| MR-03 | invariance | normalized 幂等 | 1 | 1 | 通过 |
| MR-04 | invariance | avoid 未知地点是空操作 | 8 | 8 | 通过 |
| MR-05 | invariance | avoid 列表顺序不影响判定 | 8 | 8 | 通过 |
| MR-06 | invariance | must_include 列表顺序不影响判定 | 8 | 8 | 通过 |
| MR-07 | invariance | 越界字段 clamp 到边界等价 | 3 | 3 | 通过 |
| MR-08 | monotonicity | 预算提高不使可行方案变不可行 | 24 | 24 | 通过 |
| MR-09 | monotonicity | 时长延长不使可行 brief 变不可行 | 16 | 16 | 通过 |
| MR-10 | monotonicity | 增加 avoid 不改善可行性 | 8 | 8 | 通过 |
| MR-11 | monotonicity | 排除全部免费场地抬高成本下限（ADR 0024） | 8 | 8 | 通过 |
| MR-12 | monotonicity | 必去收费场地不降低成本下限 | 8 | 8 | 通过 |
| MR-13 | end-to-end | 预算提高不使硬校验退化 | 4 | 4 | 通过 |
| MR-14 | end-to-end | 大小写变换不改变生成的方案 | 4 | 4 | 通过 |
| MR-15 | end-to-end | avoid 未知地点不改变生成的方案 | 4 | 4 | 通过 |

合计 **113** 个检查点，违反 **0** 个。

## 与历史缺陷的对应

- **MR-11** 对应 ADR 0024：`check_feasibility` 曾按全城最低价算成本下限，
  忽略 `avoid`，导致排除了全部免费场地后 400 元预算仍被判可行、生成却 BUDGET_EXCEEDED。
  MR-11 要求「排除全部免费场地后下限必须严格上升」，旧实现会违反，新实现通过。
- **MR-01 / MR-14** 对应 `PlanRequest.normalized()` 的大小写归一化；若归一化漂移，两条立即报红。
- **MR-04 / MR-15** 锁定「未知 id 是空操作」，防止将来把 `avoid` 的未知 id 当成硬错误。

## 边界与不声称的事

- 这些 MR 是**必要性质**，不是充分条件：全部通过不等于方案正确，只等于已知的
  结构不变量没被破坏。逐点正确性仍由主集、盲测与校验器负责。
- 端到端 MR 用 `MockProvider(mode="good")`，测的是管线结构，不是真实模型输出。
- 变换集是有限的：新增加语义保持变换时需补 MR，否则该维度仍是盲区。
