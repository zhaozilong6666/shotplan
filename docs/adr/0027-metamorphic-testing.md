# ADR 0027 · 用变质测试锁定 brief→plan 的结构性不变量

- 状态：已采纳
- 日期：2026-12-20
- 相关：[experiments.md](../experiments.md)（E60）、[metamorphic-testing.md](../metamorphic-testing.md)、ADR 0024（成本下限的历史 bug）

## 背景

项目已有确定性校验器作为 oracle，也有主集 / 盲测 / 变异测试 / 反事实场景 /
鲁棒半径。但这一整套都是**逐点**测试：每个 brief 单独跑，判断这一份 plan 对不对。
有一类性质逐点测试看不见——**输入之间做语义保持变换后，输出之间必须满足的关系**：

- 预算从 800 元提到 5000 元，原本硬校验通过的方案不该反而失败；
- `avoid` 里加一个不存在的地点 id，应当是空操作；
- city 写成 `XIAN` 还是 `xian`，可行性判定应当一致。

这些关系里每个点单独看都对，关系错了（比如归一化漂移、成本下限漏算 avoid）
点测试仍全绿。ADR 0024 的 bug 就是活例子：加 `avoid` 不改变成本下限，逐点看
每个 brief 的判定都"自洽"，直到端到端对不上才发现。

这是 Metamorphic Testing（变质测试，Segura et al. 综述）要解决的 oracle problem
的另一面：与其为每个输出标注期望，不如定义输入变换与输出关系，关系被违反即缺陷。
GitHub 上的 [LLMorph](http://github.com/steven-b-cho/llmorph)（ICSME'25，191 条
MT4NLP 关系）、[plumbline](https://github.com/Bhargs24/plumbline)（声明不变量 +
保持语义的输入变换 + 把违反定位到具名步骤）、[When-the-Trigger-Fails](https://github.com/Wyllgner/When-the-Trigger-Fails)
（tool-calling agent 的变质测试）已把它用于 LLM 系统。

## 决策

新增 `evals/metamorphic_lab.py`：15 条变质关系（MR），分三族，跨 8 城 × 多配置共
113 个检查点，全部用 `MockProvider(mode="good")` 离线可复现：

- **不变性（invariance）** MR-01..07：大小写归一化、`request_id` 无关、
  `normalized()` 幂等、未知 `avoid` 空操作、列表顺序无关、越界 clamp 等价。
- **单调性（monotonicity）** MR-08..12：预算 / 时长提高不使可行方案退化、
  增加 `avoid` 不改善可行性、排除全部免费场地抬高成本下限（ADR 0024 的回归关系）、
  必去收费场地不降低成本下限。
- **端到端（end-to-end）** MR-13..15：同样的变换在 `run_plan` 产物上仍成立。

`--check` 比对 `docs/metamorphic-testing.md`（由 `--write` 生成），接入 `make gates`
成为第 58 道门禁。

## 关键取舍

1. **不追求关系数量，追求每条都能抓真 bug**。MR 的价值不在多，在于被测语义被
   破坏时会报红。为此 `tests/test_metamorphic_lab.py` 做变异验证：故意忽略 `avoid`
   → MR-11 报红；故意去掉 city 小写归一化 → MR-01 / MR-14 报红。测试门禁的门禁。
2. **必要性质，不冒充充分条件**。MR 全过只说明已知结构不变量没被破坏，不等于
   方案正确；逐点正确性仍由主集 / 盲测 / 校验器负责。报告里明确写这条边界。
3. **MR-11 绑定历史 bug**。把 ADR 0024 的失效写成一个单调性关系，以后谁改坏
   成本下限计算，这条立即报红，不必等端到端对不上。

## 靠什么维持

- `make gates` 第 58 道：`evals.metamorphic_lab --check`。
- `tests/test_metamorphic_lab.py`：基线无违反 + 两次变异报红 + 三族齐全。

## 什么情况下要重读这个决定

- 变换集需要扩展（如新增风格切换、日期平移的语义保持关系）而 MR 没跟上；
- `check_feasibility` 的 `minimums` 结构变化，MR-11/12 的比较口径要重定；
- 项目引入真实模型在线判定，端到端 MR 不再能用 MockProvider 复现。
