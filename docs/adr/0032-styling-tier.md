# ADR 0032 · 妆造档位：区间上界要能真的买到

- 状态：已采纳
- 日期：2026-12-28
- 相关：[styling-lab-2026-12-28.md](../styling-lab-2026-12-28.md)、[tradeoff-lab-2026-12-15.md](../tradeoff-lab-2026-12-15.md)、[adr/0024-preflight-cost-floor.md](0024-preflight-cost-floor.md)、[adr/0031-t-way-combinatorial.md](0031-t-way-combinatorial.md)

## 背景

`styles.json` 的 `price_cny` 一直是 `[min, max]` 区间（唐制 400–900），但管线
只消费 `price_cny[0]`：`MockProvider` 按 400 元计价，再按 35% 时长上限把 130
分钟的妆造压到 126。区间上界没有任何可购买的入口。

2026-12-15 的 `tradeoff_lab` 把这件事量了出来：给预算 +300 元，五座城的妆造
分钟数**一个都没变**（恒 126）。协商层的两条轴（`headroom` 买余量、
`tradeoffs` 改内容结构）都表达不了「多花钱买完整妆造」，客户加预算买不到
任何东西。同时 `validator` 的 BUDGET_EXCEEDED 建议已经在写「降低妆造套餐
档位」——文案承诺了一个不存在的概念。

## 决策

把档位做成**请求级开关**，用 `preferences` 里的 `PREMIUM_STYLING`（"妆造升级"）
承载：

- `PlanRequest.preferences` 已在 `ir/compiler.py` 的 `FIELDS` 里、不在
  `HARD_FIELDS` 里，编译器、CLI、Web 零改动；
- `constraints.wants_premium_styling()` 只做子串匹配，`brief.understand()` 只从
  原文识别档位词（妆造升级 / 升级妆造 / 完整妆造 / 精妆 / 高定妆造），**绝不推断**
  —— 花这笔钱是客户的决定；
- `KnowledgeTools.style_price(style, premium)` 取区间上界，
  `best_style_for(..., premium=)` 用档位价做预算比较；
- `check_feasibility()` 按档位算 `min_styling` 与地板价，`minimums` 增
  `styling_tier`；升级档另报 `TIME_BELOW_PREMIUM_STYLING`（完整妆造 130 分钟
  + 最短拍摄块装不进预约时长时）；
- `MockProvider._good` 升级档不压缩妆造（完整 130 分钟）、按上界计价，方案里
  写 `styling.tier`，assumptions 标注「按完整档计价 X 元（基础档 Y 元）」；
- `negotiation.styling_upgrades()` 报价：只在标准档且 brief 可行时给一项
  `verified` 选项，价格用规划器**实际会选的风格**，不用全局地板价；
- `negotiation._variants()` 对已升级 brief 给「妆造改回压缩档」修复项，保证
  两小时等装不下的 brief 有已验证的降档出路。

## 为什么用 preferences 而不是加字段

`AUDIT_FIELDS` 锁死五字段、PlanIR 不加第六字段是既有决定（ADR 0010 系列）。
档位本质是偏好而非硬约束，塞进 `preferences` 不动 schema、不动审计、不动
IR round-trip，代价是它和光线/安静偏好共用一个列表——可接受，因为
`PREMIUM_STYLING` 是固定 token，不会被解析成自然语言。

## 这个决策靠什么维持

- `evals/styling_lab.py`（`make gates` 第 64 道）：8 城 6h/1500/唐制，逐城断言
  升级档妆造分钟 > 标准档、成本 > 标准档、`tier` 标记正确、地板价 350→700；
  两小时升级断言预检报 `TIME_BELOW_PREMIUM_STYLING`、协商给降档选项且降档后
  可生成。报告 [styling-lab-2026-12-28.md](../styling-lab-2026-12-28.md) 由
  `--write` 生成、`--check` 比对。
- `tests/test_styling_tier.py`（11 项）：地板价 350/700 锚点、升级买到分钟而非
  标签、两小时拒绝并给出路、报价用规划器实选风格、档位只从原文读不推断，以及
  档位诚实规则的五个分支（正常升级放行、标签翻转、分钟被压缩、缺风格证据、
  未购买却自报升级）。
- `tests/test_feasibility.py` 守标准档 350 不漂移；`tests/test_brief.py` 的
  `test_every_verified_option_can_actually_be_generated` 守协商选项端到端可生成。

## 什么情况下要重读这个决定

- 加入第三档（基础 / 标准 / 高定）：`price_cny` 两元素区间不够，要改成档位表，
  `style_price()` 与本 ADR 的 `premium: bool` 口径全部要重写；
- 妆造升级需要按风格拆分定价（唐制上界与宋制上界差价不同步）：报价逻辑要从
  「取区间上界」改成逐风格查表；
- provider 换成真实模型：模型可能不遵守 `styling.tier`，需要在校验器里加
  档位一致性检查，否则「升级了却按压缩排」会静默通过。

## 状态（2026-12-29）

- 上面最后一个重读条件已落地：`validate()` 第 4b 节新增硬规则 `STYLING_TIER_MISMATCH`——
  购买「妆造升级」时，档位标记必须是升级档，且妆造块实际分钟不少于知识库完整档。
- `tests/test_styling_tier.py` 覆盖「标签翻转」与「分钟被压缩」两种偷工写法；
  变异实验室第 20 个受控故障（诚实假阳性注入）证明该规则由真实门禁接住。
- 同日补上两个漏网方向：升级 brief 下方案不写 `style_id`（或写了知识库没有的
  风格）时完整档分钟无从核对，缺证据本身记为症状；未购买升级却自报
  `tier=妆造升级` 同样硬失败，并按方向给不同建议。测试从 8 项扩到 11 项。
