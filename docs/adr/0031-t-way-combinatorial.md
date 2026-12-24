# ADR 0031 · 组合强度 3：三因子交互也要守住预检-生成契约

- 状态：已采纳
- 日期：2026-12-24
- 相关：[tway-lab-2026-12-24.md](../tway-lab-2026-12-24.md)、[pairwise-lab-2026-12-21.md](../pairwise-lab-2026-12-21.md)、[adr/0024-preflight-cost-floor.md](0024-preflight-cost-floor.md)、[adr/0027-metamorphic-testing.md](0027-metamorphic-testing.md)

## 背景

ADR 0024 让 `verified` 从「预检说可行」变成端到端承诺，靠的是 `preflight_gen_lab`
（协商层派生的 58 个选项）与 `pairwise_lab`（六因子两两组合，42 个 case）。
后者 2026-12-21 抓到 `kaifeng / song / 6h / 400`：预检下界 350，生成 467 元
BUDGET_EXCEEDED，`max_repairs` 0/1/2 都兜不住。

但 pairwise 的依据是 Kuhn 的经验结论「多数缺陷由 ≤2 因子交互触发」——**多数**
不是**全部**。三个因子同时顶到边界（两小时 × 低预算 × 排除免费点）时，两两
组合看起来都成立，叠在一起未必。

## 决策

新增 `evals/tway_lab.py`（`make gates` 第 63 道），把组合强度从 2 抬到 3：

- **同一组六因子**（city × style × hours × budget × avoid × must_include）生成
  941 个三元组需求，确定性贪心（seed=42，与 pairwise 同策略）压到 **130 个 case**；
- 每个 case 比对 `check_feasibility().feasible` 与
  `run_plan(MockProvider(good), max_repairs=0)` 的 `status == "ok" &&`
  `validation.hard_pass && plan.slots`，不一致退出码 1；
- `--write` / `--check` 维护报告 [tway-lab-2026-12-24.md](../tway-lab-2026-12-24.md)。

落地当天抓到 **3 处**只有 t=3 才出现的两小时 brief（pairwise 的 42 个 case 里
一个都没有）：

| brief | 预检下界 | 实际生成 | 失败码 |
| --- | ---: | ---: | --- |
| kaifeng / song / 2h / 400 / avoid_free | 379 | 780 | BUDGET_EXCEEDED |
| chengdu / weijin / 2h / 800 / avoid_free | 350 | 1130 | BUDGET_EXCEEDED |
| luoyang / song / 2h / 800 | 350 | 1100 | BUDGET_EXCEEDED |

四处根因都在 `MockProvider._good`：

1. **风格挑选不为场地留钱**：`best_style_for` 只扣必去地点的费用，没扣「总得
   有个地方拍」的最便宜可用场地（开封排除免费街后剩 29 元城门），song 350 在
   400 元 brief 里把场地预算吃成 0；预检却按「最便宜风格 + 最便宜场地」算出 379。
2. **无点兜底硬塞买不起的外景**：`free[:1] or [outdoor[0]]` 在免费点被排除时
   直接抓第一个外景，不顾 `location_budget`。
3. **`fits()` 用固定 60 分钟**：短预约的拍摄块是 30 分钟（`min_shoot_block_minutes`），
   按 60 算把本可容纳的近处场景判成「装不下」。
4. **室内棚兜底不计影棚费**：退到「在妆造地拍」分支时只计摄影费，380/400 元的
   影棚费进了总价却不进预算判断。

修复后补一条**最短转场单点重试**：打分最高的组合过了预算却过不了时钟时，
按 `route_gap` 升序试单点，再退到妆造地拍摄——成都 2 小时 800 元的 brief 因此
不再落进 400 元影棚。t=1/2/3 复跑全部 0 不一致，xian/kaifeng/beijing 各
`distinct_plan_signatures=1`（确定性未被破坏）。

关键设计取舍：

1. **t=3 而不是 t=4+**：941 个三元组需求压到 130 个 case，离线几秒跑完；t=4 的
   需求数会再涨一个量级，而本轮三处缺陷已全部由 t=3 暴露，没有证据支持再加一档。
2. **不复用 pairwise 的 case 集**：贪心独立生成，130 个 case 里包含 pairwise 的
   多数组合，但漏掉的那三处恰是 pairwise 结构上不可能覆盖的。
3. **与既有门禁分层**：`preflight_gen_lab` 守协商层派生选项，`pairwise_lab` 守
   两两交互，本 ADR 守三因子交互；三者都用 `max_repairs=0`，失败归因清晰。
4. **确定性优先于覆盖面**：seed 固定的贪心可能不是最小覆盖集，但可复现、可比对
   报告，符合 ADR 0006 的评分确定性口径。

## 这个决策靠什么维持

- `tests/test_tway_lab.py`（3 项）：三处两小时 brief 逐个断言「预检可行 ⇒
  生成可交付且不超预算」；生成的 case 必须覆盖全部三元组需求；`run_lab()`
  的 `mismatches` 必须为空。
- `evals/tway_lab.py`（`make gates` 第 63 道）：`--check` 比对报告
  `docs/tway-lab-2026-12-24.md`：130 case、941 三元组需求、0 不一致。
- `tests/test_constant_checklist.py` / `tests/test_repair_operator_lab.py` 守的是
  被本轮改动影响的派生报告（常量清单、修复算子统计），报告过期会被现有门禁拦住。

## 什么情况下要重读这个决定

- 因子集扩张（加入风格切换、日期、人数、偏好截止时间）：941 个需求会涨到
  数千，1500 次采样的贪心压不住，需要换成 IPOG 之类的构造式算法；
- provider 换成真实模型或引入随机性：同一 case 结果不再确定，一致性判定要
  引入重复采样与 flaky 排除（如 ADR 0029）；
- 需求从「有没有解」变成「解的质量」：只比 `feasible` 与 `hard_pass` 的口径
  不够，需要把得分或成本差距纳入关系。
