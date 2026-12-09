# 模型决策器：同一张表，提案 vs 守卫

命令：`python -m evals.agent_lab --decider model --write` ｜ 由代码生成，请勿手改

## 这一页要回答什么

`docs/agent-decisions.md` 用规则决策器跑 14 条，全过。但那只能说明规则是对的，
不能说明**换模型会更好**。这里把同一个 `decide` 换成模型：它只负责提案，
守卫（缺关键字段 → ask、不可行 → negotiate、可行却要协商 → plan）负责处置。

## 结果

| 用例 | 模型提案 | 守卫改写 | 最终动作 | 结局 | 期望 | 通过 |
| --- | --- | --- | --- | --- | --- | --- |
| A01 | ask | — | ask | needs_input | ask / needs_input | 是 |
| A02 | ask | — | ask | needs_input | ask / needs_input | 是 |
| A03 | ask | — | ask | needs_input | ask / needs_input | 是 |
| A04 | plan | — | plan → deliver | delivered | plan / deliver / delivered | 是 |
| A05 | plan | — | plan → deliver | delivered | plan / deliver / delivered | 是 |
| A06 | negotiate | — | negotiate | infeasible | negotiate / infeasible | 是 |
| A07 | plan | 不可行（TIME_BELOW_MINIMUM），改为 negotiate | negotiate | infeasible | negotiate / infeasible | 是 |
| A08 | plan | 不可行（BUDGET_BELOW_MINIMUM），改为 negotiate | negotiate | infeasible | negotiate / infeasible | 是 |
| A09 | negotiate | — | negotiate | infeasible | negotiate / infeasible | 是 |
| A10 | negotiate | — | negotiate | infeasible | negotiate / infeasible | 是 |
| A11 | ask | — | ask | needs_input | ask / needs_input | 是 |
| A12 | plan | — | plan → deliver | delivered | plan / deliver / delivered | 是 |
| A13 | plan | — | plan → deliver | delivered | plan / deliver / delivered | 是 |
| A14 | plan | — | plan → deliver | delivered | plan / deliver / delivered | 是 |
| A15 | plan | — | plan → stop | failed | plan / stop / failed | 是 |
| A16 | plan | — | plan → deliver | delivered | plan / deliver / delivered | 是 |
| A17 | negotiate | — | negotiate | infeasible | negotiate / infeasible | 是 |

## 汇总

- 通过：17/17
- 模型提案未被推翻：15 条
- 被守卫推翻：2 条

## 怎么读这张表

- **推翻不是坏消息**：它说明守卫在工作。只有「推翻后仍然错」才是模型的错。
- 若模型在 `ask` 上过度保守（什么都想先问），守卫会把它改回 `plan`，代价是多一次调用。
- 若模型在 `negotiate` 上过度乐观（什么都想做），守卫会改成 `negotiate`，
  避免一次注定失败的生成。

## 判定

**通过**：模型提案 + 守卫在这张表上与期望一致。

## 不说明什么

- 不说明模型比规则好：这张表 17 条仍然太窄，规则本来就能全过；
- 不说明模型稳定：同一张表两次运行的推翻条数不同（A08 一次被推翻、一次自己判对），
  所以守卫是必需项，不是安全网。
- 不说明模型能替代 `check_feasibility`：它没有拿到预算下限与最短时长，
  算术仍由代码做；
- 不说明换模型后延迟可接受：每题多一次模型调用。
