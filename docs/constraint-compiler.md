# 约束编译器：模型只提案，代码才改图

`src/shotplan/ir/compiler.py` 是模型输出与约束图之间的**信任边界**。

## 模型返回什么

```json
{
  "patches": [
    {"op": "upsert", "field": "budget_cny", "value": 1800,
     "provenance": "user:预算一千八", "confidence": 0.97}
  ],
  "unresolved": ["用户没有说上午还是下午"]
}
```

## 编译器检查什么

- `field` 必须在白名单：city/date/hours/budget/party/styles/must/avoid/preferences；
- `op` 只能是 upsert/remove；
- 值类型必须正确（预算整数、时长数字、列表字段列表）；
- hard 字段置信度 <0.8 → 不执行，转成追问；
- 不允许删除已有硬约束；
- 未解析项原样保留，不猜。

`compile_proposal()` 只校验，不改图；`compile_and_apply()` 才应用已接受的 patch。
被拒绝的 patch 有原因，不静默丢弃。

## 为什么不让模型直接改图

模型可以生成一个看起来合理的 JSON，但它不知道哪些约束是硬的、哪些来源是用户自己说的。
编译器的职责是把“语言里的意图”降级成“可检查的变更”：类型不对、来源不明、置信度不够，
都不进入状态。

## 当前状态

- 离线测试覆盖：合法提案、未知字段、低置信度、删除硬约束、错误类型；
- 还没有接真实模型；下一步是让 provider 返回这个 JSON，再在 API/CLI 中调用编译器；
- 还没有把“模型提案”与旧 `followup.py` 做同批对照，不能宣称模型更好。


## 链路与 A/B

`OpenAICompatibleProvider.propose_constraints()` 只返回提案 JSON；`apply_compiled_turn()`
依次执行 provider → 编译器 → 图 → 物化请求。离线用 `RuleProposalProvider` 代替模型，
`python -m evals.compiler_dual_run --check` 在 60 段上旧路径/编译器路径 **0 漂移**。
这只证明链路安全，不证明模型提案更好；真实模型 A/B 仍未做。
