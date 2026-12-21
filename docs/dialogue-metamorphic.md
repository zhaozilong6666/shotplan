# 多轮对话变质测试：语义保持变换下最终 brief 不变

由 `python -m evals.dialogue_metamorphic_lab --write` 生成；`--check` 比对本文与实测。
方法借鉴 MORTAR（arXiv:2412.15557）的对话级变换族，落在 `followup.py` 的确定性规则上：
输入关系（语义保持的追问变换）⇒ 输出关系（最终 brief 不变）。
每条变换在两条起始 brief（xian/1500 与 chengdu/1200）上各跑一次，
且变换后的 brief 必须通过 `check_feasibility` 并被 `MockProvider(good)` 生成，
防止「两边都坏」冒充不变。不调真实模型，完全可复现。

共 24 个 case；违反 0 个。

## 判定明细

| 关系 | 族 | case | brief 不变 | 变换后可生成 | 说明 |
| --- | --- | --- | --- | --- | --- |
| D-01 | noop | 首插寒暄/xian | 是 | 是 | 寒暄被拒答，不改变 brief |
| D-02 | noop | 尾插提问/xian | 是 | 是 | 提问被拒答，不改变 brief |
| D-03 | noop | 中插新任务/xian | 是 | 是 | 新任务被拒答，夹在中间也不污染下一轮 |
| D-04 | idempotent | 绝对预算重复/xian | 是 | 是 | 绝对值设两次仍是一次 |
| D-05 | idempotent | 绝对时长重复/xian | 是 | 是 | 绝对值设两次不累加 |
| D-06 | idempotent | 城市切换重复/xian | 是 | 是 | 同一城市切两次不变 |
| D-07 | commutative | 预算×城市/xian | 是 | 是 | 两个独立字段交换顺序 |
| D-08 | commutative | 时长×城市/xian | 是 | 是 | 两个独立字段交换顺序 |
| D-09 | commutative | 预算×时长/xian | 是 | 是 | 两个独立字段交换顺序 |
| D-10 | paraphrase | 城市/改成/xian | 是 | 是 | 同一城市意图换动词 |
| D-11 | paraphrase | 城市/去/xian | 是 | 是 | 同一城市意图换句式 |
| D-12 | paraphrase | 时长/省略/xian | 是 | 是 | 同一时长意图省略量词 |
| D-01 | noop | 首插寒暄/chengdu | 是 | 是 | 寒暄被拒答，不改变 brief |
| D-02 | noop | 尾插提问/chengdu | 是 | 是 | 提问被拒答，不改变 brief |
| D-03 | noop | 中插新任务/chengdu | 是 | 是 | 新任务被拒答，夹在中间也不污染下一轮 |
| D-04 | idempotent | 绝对预算重复/chengdu | 是 | 是 | 绝对值设两次仍是一次 |
| D-05 | idempotent | 绝对时长重复/chengdu | 是 | 是 | 绝对值设两次不累加 |
| D-06 | idempotent | 城市切换重复/chengdu | 是 | 是 | 同一城市切两次不变 |
| D-07 | commutative | 预算×城市/chengdu | 是 | 是 | 两个独立字段交换顺序 |
| D-08 | commutative | 时长×城市/chengdu | 是 | 是 | 两个独立字段交换顺序 |
| D-09 | commutative | 预算×时长/chengdu | 是 | 是 | 两个独立字段交换顺序 |
| D-10 | paraphrase | 城市/改成/chengdu | 是 | 是 | 同一城市意图换动词 |
| D-11 | paraphrase | 城市/去/chengdu | 是 | 是 | 同一城市意图换句式 |
| D-12 | paraphrase | 时长/省略/chengdu | 是 | 是 | 同一时长意图省略量词 |

## 一个 case 长什么样

- D-01 首插寒暄/xian：寒暄被拒答，不改变 brief
  - 源：预算定两千 → 预算 1500 → 2000 元
  - 变换：今天天气不错 → 未识别 | 预算定两千 → 预算 1500 → 2000 元
  - 最终 brief：city=xian hours=6.0 budget=2000 styles=['tang'] prefs=[]

## 边界与不声称的事

- 四族变换覆盖 noop 插入 / 幂等复制 / 可交换 / 同义改述，不等于任意对话变换都测过。
- 只比对最终 brief 的 city/hours/budget/styles/preferences，不比对 recognition 文案。
- 起始 brief 固定两条；跨更多城市/预算属于后续扩展，不在本实验范围。
- 门禁要求纳入判定 ≥ 20 个 case，防止空转。
