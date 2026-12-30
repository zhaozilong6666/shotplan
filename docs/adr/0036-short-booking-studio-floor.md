# ADR 0036 · 最短预约 1.5 小时的预检地板——只能影棚自拍，就得付影棚费

- 状态：已采纳
- 日期：2026-12-30
- 相关：[adr/0035-morning-finish-noon.md](0035-morning-finish-noon.md)、[adr/0032-styling-tier.md](0032-styling-tier.md)、[adr/0024-preflight-cost-floor.md](0024-preflight-cost-floor.md)、[tway-lab-2026-12-24.md](../tway-lab-2026-12-24.md)

## 背景

`MIN_FEASIBLE_HOURS = 1.5` 是最短可预约时长。1.5 小时 = 90 分钟：压缩妆造
`styling_minutes_for(...)` 取 `STYLING_FLOOR_MINUTES` 60 分钟，最短拍摄块
`min_shoot_block_minutes(1.5)` = 30 分钟，两者相加正好 90——**一点转场时间都不剩**。
于是规划器只能留在妆造影棚拍（`MockProvider._good` 的 studio 分支）：
妆造 300–400 元 + 影棚 380–420 元 + 50 元 = 730–850 元。

但 `check_feasibility()` 的预算地板一直是 `min_styling + min_location + 50 = 350` 元
（300 妆造 + 0 免费外景 + 50 转场），它默认方案能去外景。把 hours 扩到
{1.5, 2.5, 3, 5, 8, 10, 12}、3 个日期、budget {400, 800, 1500} 扫 2520 例：

- **195 例预检判可行，run_plan 交回 status=ok 但 hard_pass=False**——全是
  `BUDGET_EXCEEDED`（部分带 STYLE_MISMATCH 软问题），全部是 1.5h × budget
  400（120 例）/ 800（75 例），8 个城市都有。例：西安唐制 1.5h/800 → 850 元。
- 同源的另一条：1.5h × must_include 的 360 例组合里 10 例 `PIPELINE_ERROR`。
  杭州 1.5h 唐制 + 必去灵隐寺：预检只算「妆造 60 + 拍摄 30 = 90」就放行
  （`TIME_BELOW_REQUIRED_LOCATIONS` 的 needed 没算 影棚→必去地点 的 40 分钟转场），
  生成端交出 17:52–17:42 的负时长拍摄块（`slot 2 ends before it starts`）。

## 决策

1. **`check_feasibility()` 在预算检查前判断「标准档是否被困在影棚」**：用与生成端
   相同的 `best_style_for(req.styles, req.budget_cny, min_location, premium=False)`
   选风格（选不出——预算连最简妆造都不够——则不进入本分支，交给通用 350 地板）。
   取该风格的压缩妆造分钟与 `min_shoot_block_minutes(req.hours)`；对每个买得起的
   外景（非 indoor、不在 avoid、cost ≤ budget − styling_price − 50）算
   影棚→外景 的 KB 转场 gap。只要存在 `妆造 + gap + 最短拍摄 ≤ hours×60` 的可达外景，
   地板不变；否则方案只能影棚自拍，地板改为 `styling_price + 影棚费 + 50`，
   高于通用地板就覆盖 `min_budget` 并标记 `studio_bound`。`BUDGET_BELOW_MINIMUM`
   的文案点名影棚（「预约 1.5 小时只够在妆造地「室内古风影棚」拍：妆造 300 元 +
   影棚 400 元 + 转场 50 元 = 750 元，高于预算 350 元」），`minimums["min_budget_cny"]`
   跟着变成真实地板（xian/唐制：850）。
2. **必须与生成端用同一个风格选择**：不能改成「requested 风格里最便宜」——那样
   C24（西安 6h / 400 元 tang）会被误拒：400 元买不起 tang 400 + 50，生成端会降级
   到最便宜的 300 元风格、把 50 元留给外景，交回 350 元方案。用
   `best_style_for(budget)` 才能与生成端一致。
3. **`negotiate()` 跟随地板**：1.0h/100 这种 brief `best_style_for` 抛
   `KnowledgeError` → 不进入 studio 分支 → `min_budget` 仍是 350 → 旧的 combined
   候选（1.5h/350）此时 picker 换成 tang、地板 850，仍不可行，只剩 1 个选项。
   候选方案若只剩 `BUDGET_BELOW_MINIMUM` 且改过 `budget_cny`，就把预算提到报告给出的
   `minimums.min_budget_cny` 再验证，最多 3 轮。结果：`一次性按最低条件调整`
   （850 元 / 1.5h）+ `留点余量`（650 元 / 2.5h）两个经验证的选项。
4. **`TIME_BELOW_REQUIRED_LOCATIONS` 的 needed 加上 影棚→第一个必去地点 的 KB 转场**
   （没有可用室内时 0）。杭州 1.5h 灵隐寺：60 + 30 + 40 = 130 > 90 →
   `shortfall == "还差 40 分钟"`。

## 结果

| 扫描 | 规模 | 修复前不一致 | 修复后 |
| --- | ---: | ---: | ---: |
| hours{1.5,2.5,3,5,8,10,12} × 3 日期 × budget{400,800,1500} × 8 城 × 5 风格 | 2520 例 | 195 | 0（195 例改判不可行） |
| 1.5h ×（无 / avoid_free / must_paid）× style × budget，8 城 | 360 例 | 140 | 0（250 例不可行） |

- `evals/tway_lab.py` hours 因子加 1.5（`[1.5, 2, 4, 6]`）：三元组需求 2114→2367，
  贪心 case 140→173（seed=42），0 不一致。
- `tests/test_feasibility.py` +2（1.5h/350 报 `BUDGET_BELOW_MINIMUM`、`shortfall ==
  "还差 400 元"`、`min_budget_cny == 750`；杭州 1.5h 灵隐寺报
  `TIME_BELOW_REQUIRED_LOCATIONS`、`还差 40 分钟`），
  `test_boundary_values_are_still_feasible` 的边界预算 350→850。
- `evals/metamorphic_lab.py`：MR-08 的 1.5h 基准预算改 1500 元、MR-09 基准时长
  1.5→3.0（否则基准本身不可行被跳过，检查点 113→97）；修复后仍是 113。
- 单测 1268→1270；全量测试、make gates 全绿。
