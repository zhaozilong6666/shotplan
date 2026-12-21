# ADR 0030 · 追问也要不变：语义保持的对话变换下最终 brief 不变的变质门禁

- 状态：已采纳
- 日期：2026-12-21
- 相关：[dialogue-metamorphic.md](../dialogue-metamorphic.md)、[adr/0027-metamorphic-testing.md](0027-metamorphic-testing.md)、[adr/0029-trace-metamorphic.md](0029-trace-metamorphic.md)、[multi-turn.md](../multi-turn.md)

## 背景

ADR 0027 锁住 `brief→plan` 的结构不变量，ADR 0029 锁住 `brief→RunTrace` 的阶段序列，
但两者都从一份**已经填好的表单**出发。真实对话里，表单是被一句句追问改出来的：
`followup.py` 接受"预算定八百""换到苏州""四小时"，逐轮改写一个 `PlanRequest`。
这一层只有 `evals/multi_turn_lab.py` 的逐点用例——它测固定序列的最终字段，
看不见"同样的意图换一种说法、多说一次、换个顺序，最终 brief 是否仍然一致"。

这是对话系统最典型的 oracle 缺口：用户不会因为措辞不同就接受不同的方案。
MORTAR（Multi-turn Metamorphic Testing for Dialogue Systems, arXiv:2412.15557）给出的
思路正对口——把变质关系从单轮输入抬到**对话级变换**：删轮、复制轮、重排、改述，
要求输出关系成立。LLMorph（ICSME'25）的"输入关系 ⇒ 输出关系"是同一框架。

## 决策

新增 `evals/dialogue_metamorphic_lab.py`（`make gates` 第 61 道）：

- **四族对话级 MR**（借鉴 MORTAR，落到 `followup.py` 的确定性规则）：
  - noop 插入：插入会被拒答的寒暄/提问/新任务（D-01..03）；
  - 幂等复制：绝对值调整重复一次（D-04..06），拒绝"重复一次就累加两次"；
  - 可交换：两条独立字段的调整交换顺序（D-07..09）；
  - 同义改述：同一意图换说法（D-10..12）。
- **两条起始 brief**（xian/1500/6h、chengdu/1200/5h）各跑一遍全部变换 = 24 case，
  避开 MR 只在一条白名单路径上成立的假阳性。
- **端到端可生成校验**：变换后的 final brief 必须通过 `check_feasibility` 且能被
  `run_plan(MockProvider(good))` 生成——防止"两边都坏掉"冒充不变。
- **防空转**：case 数不足 20 退出码 1；两个变异测试证明门禁能抓真实退化。

关键设计取舍：

1. **只比最终 brief 的五个字段**，不比 recognition 文案与 changes 列表。文案措辞是产品决策，
   不是结构不变量；把它纳入会让正常的文案优化误报。
2. **不用真实模型 / 不删轮**。删轮在 MORTAR 里制造"问题变不可答"，但 `followup.py` 是逐轮
   累加的确定性规则，删掉一条有效调整本就应该改变结果——那不是 bug，是预期。因此只取
   语义保持的四族，不取会改变意图的删轮。
3. **与 ADR 0027 / 0029 分层**：0027 守 brief→plan，0029 守 brief→轨迹，本 ADR 守
   对话→brief。三层各管一段，失败归因清晰，不合并成一张大 MR 表。
4. **稳定 ≠ 正确**：只保证"变换不改变 brief"，不保证 brief 本身对——一条稳定地错的规则
   照样通过。逐点用例（multi_turn_lab）负责"对不对"，本门禁负责"稳不稳"。

## 这个决策靠什么维持

- `tests/test_dialogue_metamorphic_lab.py`（4 项）：基线 24 case 全 held 且 generatable、
  报告自洽；把"预算定八百"变异成每次 +100 时 D-04 报红；把"改成苏州/去苏州吧"变异成
  不识别时 D-10/D-11 报红。后两项是门禁本身的变异验证，证明非空转。
- `evals/dialogue_metamorphic_lab.py`（`make gates` 第 61 道）：`--check` 比对报告
  `docs/dialogue-metamorphic.md`：24 case、0 违反、每条变换后 brief 仍可生成。

## 什么情况下要重读这个决定

- `followup.py` 从关键词白名单换成真实模型：逐轮结果不再确定，四族变换的"语义保持"
  前提要重新论证，可能需要引入 flaky 排除（如 ADR 0029）；
- 加入会互相影响的调整（例如"预算"与"风格"耦合定价）：可交换族 D-07..09 的前提被打破，
  要重新界定哪些字段对可交换；
- 需求变成"recognition 文案也要一致"：需要扩展签名口径，并重新界定与 multi_turn_lab 的分工。
