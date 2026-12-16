# ADR 0024 · 预检的成本下界只算「这份 brief 用得到的地点」

- 状态：已采纳
- 日期：2026-12-16
- 相关：[preflight-gen-lab-2026-12-16.md](../preflight-gen-lab-2026-12-16.md)、[experiments.md](../experiments.md)（E57）、[adr/0022-constraint-graph.md](0022-constraint-graph.md)

## 背景

`check_feasibility()` 是「先说不」的那一层：它在生成前判定 brief 能不能被执行。
其中一条是预算下界 `min_budget = min_styling + min_location + MIN_TRANSFER_COST_CNY`，
`min_location` 取的是**该城所有地点**里最便宜的一个。

这个取法隐含一个假设：客户能用到那个最便宜的地点。但 `req.avoid` 可以把它排除掉。
西安 8 个地点里 5 个免费，把免费的全 avoid 掉后只剩城墙（120 元），
真实最低成本是 300 + 120 + 50 = 470 元；旧代码仍按「有免费地点」算出 350 元。

后果不是误差，是**错误承诺**。`negotiation.tradeoffs()` 用 `check_feasibility()`
给每个选项打 `verified`，于是「外景只保留西安城墙 + 时长 3 小时」在 400 元预算下
被标成已验证并呈现给客户，生成阶段在 470 元处 `BUDGET_EXCEEDED` 失败。
客户先被告知方案成立，再被告知不成立——比不给选项更糟。

同一个漏洞在 `must_include` 上反向存在：客户点名要城墙（120 元）时，
下界仍按免费的算，导致 350 元的承诺也无法兑现。

## 决策

`min_location` 只在**这份 brief 实际可用的地点**上取：

1. 先从该城地点里去掉 `req.avoid` 中的 id，得到 `usable`；
2. 若 `req.must_include` 非空，这些地点是强制的，下界就是它们的价格之和
   （它们同时充当拍摄场地，所以不再额外加一份）；
3. 否则取 `usable` 里的最低价，`usable` 为空时退化为 0——
   那种情况由 `ALL_LOCATIONS_EXCLUDED` 单独拒绝，不需要下界再报一次。

## 为什么不「先跑一遍生成再判断」

生成成本高两个数量级（一次规划器实跑 vs 一次纯函数算术），而协商层要给
**每个**选项复核。用生成做判定等于把交互延迟乘上选项数。

## 这个决策靠什么维持

`evals/preflight_gen_lab.py`（`make gates` 里的一道）把 8 城 × 两种预算水位下
`headroom()` 与 `tradeoffs()` 的**全部** 58 个选项逐个实跑，比对
`check_feasibility().feasible` 与 `run_plan().validation.hard_pass`。
不一致即失败。

还原本次修复后该门禁报 4 处不一致（西安 / 北京 / 开封，全部是「只保留一个外景」
类选项），修复后 0 处。此前的抽样只有 32 个选项，漏掉了北京与开封。

## 什么情况下要重读这个决定

- 地点数据里出现「同一地点多种价格」（分时段票价、团体价），`cost_cny` 单值模型不再成立
- 转场成本 `MIN_TRANSFER_COST_CNY` 改成按城市或按距离计算
- 协商层开始生成 `must_include` 类选项（当前只生成 `avoid` 类），
  那样第 2 条分支会被高频走到，需要重新验证它的乐观程度
