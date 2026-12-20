# ADR 0029 · 轨迹也要不变：语义保持变换下 RunTrace 阶段序列不变的变质门禁

- 状态：已采纳
- 日期：2026-12-20
- 相关：[trace-metamorphic.md](../trace-metamorphic.md)、[adr/0027-metamorphic-testing.md](0027-metamorphic-testing.md)、[adr/0028-failure-minimization.md](0028-failure-minimization.md)

## 背景

ADR 0027 的变质测试锁住了 `brief→plan` 的结构性不变量，但它只看两类输出：
`check_feasibility` 报告与 `plan.slots`。管线**怎么走到**那个结果——检索有没有被跳过、
解析器有没有偷偷重试、校验后有没有多跑一轮修复——完全不在检查范围里。

这类"结果对、路径错"是 AI 应用最难发现的一类回归：多一轮修复意味着成本和延迟翻倍，
少一个检索阶段意味着可解释性悄悄失效，而逐点输出校验全绿。ADR 0028 解决了"失败输入
怎么缩到责任字段"，但前提是**先能发现轨迹异常**——目前没有发现机制。

GitHub 上的 [When-the-Trigger-Fails](https://github.com/Wyllgner/When-the-Trigger-Fails)
（tool-calling agent 的变质测试）与 [LLMorph](http://github.com/steven-b-cho/llmorph)（ICSME'25，
191 条 MR 实现 48 条）给出的思路正是：对输入做**表面保持变换**，要求工具调用轨迹之间的
关系成立；先排除基线就 flaky 的任务，用众数行为判违反，否则误报会把门禁拖垮。

## 决策

新增 `evals/trace_metamorphic_lab.py`（`make gates` 第 60 道）：

- **轨迹签名** = `RunTrace.events` 的 `name` 序列，只取阶段名；duration / tokens / cost /
  run_id 是每次都不同的噪声，不进签名。
- **6 类表面保持变换**（大小写、request_id、未知 avoid、avoid 顺序、must_include 顺序、
  clamp 越界等价）× 4 城 = 24 case，要求变换前后签名相等。
- **flaky 排除**：每侧独立跑 3 次，只有 3 次签名全同才算稳定；任一侧抖动则该 case 排除，
  不参与违反判定——基线自己都不确定，不能把锅扣在变换上。
- **众数判定**：稳定侧用众数签名作代表，保留 `N×[签名]` 投票计数写进报告，让"3/3 一致"
  可审查，而不是靠一次采样。
- **防空转**：纳入判定不足 20 个 case 就退出码 1，防止所有 case 都被排除后门禁假装通过。

关键设计取舍：

1. **不复用 ADR 0027 的 MR 表**。那 15 条比的是可行性报告与 slots，签名口径不同；
   在同一个 lab 里塞两种输出关系会让失败归因变模糊。独立 lab、独立报告、独立 ADR。
2. **只比阶段名，不比 detail**。阶段的 `outcome` / `accepted` / `hard_issues` 属于"结果"
   而非"路径"，ADR 0027 与确定性校验器已经在结果层把守；这里只守"走了哪些阶段"。
3. **不调真实模型**。MockProvider 稳定，轨迹可复现；真实 provider 的抖动由 flaky 排除
   处理，但不在 CI 门禁里引入付费与不确定性。
4. **稳定 ≠ 正确**。这条 MR 只保证"变换不改变路径"，不保证路径本身是对的——一个稳定地
   错误的管线照样通过。这是变质测试的固有边界，写进报告。

## 为什么不只看 plan.slots

因为成本、延迟与可解释性是管线的一等输出，而它们由轨迹决定。一个方案最终 hard_pass、
slots 一字不差，但中间多跑了两轮 repair——用户看到的结果一样，账单和响应时间差一倍。
只校验 plan 的质量体系对这类回归是瞎的。

## 这个决策靠什么维持

- `tests/test_trace_metamorphic_lab.py`（5 项）：基线 24 case 0 违反且纳入判定充足；
  变换侧多一个 `repair_1` 阶段时 T-02 报违反；变换侧签名抖动时 T-02 被排除且不进违反
  计数；签名忽略 duration/cost；众数投票可读。前两项是门禁本身的变异验证，证明非空转。
- `evals/trace_metamorphic_lab.py`（`make gates` 第 60 道）：`--check` 比对报告
  `docs/trace-metamorphic.md`：24 case、0 flaky、0 违反、稳定轨迹
  `preflight → retrieve → generate → parse → validate`。

## 什么情况下要重读这个决定

- 管线加入条件阶段（按内容决定是否检索、是否解释），同一 brief 的轨迹本就分叉，
  单一签名不再合适，要先定义等价类；
- 引入真实 provider 进门禁，抖动比例升高到大量 case 被 flaky 排除、纳入判定掉到 20 以下；
- 需求变成"阶段内部决策也要不变"（outcome / accepted / 修复码序列），
  那要扩展签名口径，并重新界定与 ADR 0027 的分工。
