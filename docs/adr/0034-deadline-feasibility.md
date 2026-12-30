# ADR 0034 · 截止时间是硬约束，预检也要算时间窗

- 状态：已采纳
- 日期：2026-12-30
- 相关：[adr/0033-tier-axis-in-t-way.md](0033-tier-axis-in-t-way.md)、[adr/0024-preflight-cost-floor.md](0024-preflight-cost-floor.md)、[tway-lab-2026-12-24.md](../tway-lab-2026-12-24.md)、[eval-report.md](../eval-report.md)

## 背景

`preferences` 里的截止偏好（`17:00前结束`，由追问解析器写入）在 12-01 之后是
**硬规则** `END_AFTER_DEADLINE`：方案不得晚于承诺的时刻结束。生成端也读它——
`MockProvider._good` 把 `latest_end` 取成 `min(日落, 截止)`，再从它倒排、
但不早于 09:00 开工（`EARLIEST_START_MINUTES`）。

唯独 `check_feasibility()` 从来不读截止时间。把 deadline 也当扫描因子以后，两件事
同时暴露：

| 扫描 | 规模 | 修复前不一致 | 修复后 |
| --- | ---: | ---: | ---: |
| deadline × hours × tier × city × style × budget（3/4/6/8h，400/1500 元） | 1920 例 | 501 | 0 |
| 扩到 2/3/4/6/8h × 400/800/1500 元 × 五档截止（10:00/12:00/14:00/16:00/17:00） | 6000 例 | — | 0 |
| 八因子 t=3 覆盖数组（新增 deadline 因子） | 136 case / 1861 需求 | （deadline=14:00 × 6h 的 case 会命中） | 0 |

501 处的表现都是同一句：预检判可行，`run_plan(max_repairs=0)` 返回
`PIPELINE_ERROR: 规划流水线失败：slot N ends before it starts`。根因两条：

1. **预检不读截止**：09:00 到 min(日落, 截止) 的窗口装不下"预约 + 截止"时也照批可行。
2. **生成端按「预约时长」而不是「实际窗口」排**：截止把 `end_limit` 压短后，
   `remaining = total_minutes − makeup_minutes`、`count`、`fits()` 仍按预约的
   `hours × 60` 算，尾部拍摄块被 `min(cursor + duration, end_limit)` 截到
   `end < start`，Plan 模型直接拒绝。

同一条根因也解释了 12 小时上限的 5 个 edge 用例为什么长期带软扣分（C27/C47/C59/
C68/C78）：预约 12 小时而 10 月白天只有 ~9 小时，生成端却按 12 小时铺排、
尾部再被日落截断。修复后这 5 例得分抬到 1.0，主集均分 0.9749→0.9766、
差值 0.6775→0.6792。

## 决策

1. **生成端按实际窗口排**：`span_minutes = end_limit − cursor`（≤ 预约时长；
   无截止时等于预约时长，不受影响）。`remaining`、`count`、`fits()` 全部改用
   `span_minutes`——截止/日落比预约短时，方案在窗口内正常收尾，不再产出负时长块。
2. **预检新增 `TIME_BELOW_DEADLINE`**（`check_feasibility`）：窗口 =
   `min(截止, 日落) − 09:00`。窗口里至少得放下一种可执行形状：
   - **影棚自拍**：妆造 + 最短拍摄块，且影棚费在预算内（`妆造 + 影棚 + 50 ≤ 预算`）；
   - **去外景**：妆造 + 影棚到该外景的 KB 转场 + 最短拍摄块，且该外景在
     `预算 − 妆造 − 50` 内买得起。
   妆造分钟取规划器会选的风格（`best_style_for`）：升级档取完整档，标准档取
   `styling_minutes_for`。两种形状都装不下窗口 → 报 `TIME_BELOW_DEADLINE`，
   `shortfall` 给出差多少分钟，`suggestion` 给出最晚该把截止推到几点 /
   预约缩到几小时。
3. **窗口够长但短于预约时长时仍判可行**——例如西安 6 小时 + 14:00 前结束
   （窗口 300 分钟，方案在 300 内排完）；10 小时 + 17:00 前结束同理。这是
   `test_pipeline.py::test_a_long_session_with_a_deadline_still_fits_the_deadline`
   钉住的既有契约：截止是硬约束，预约时长是上限不是下限。
4. **`ir/travel_conflicts.py` 的 `FIELD_BY_CODE`** 把 `TIME_BELOW_DEADLINE`
   归到 `preferences` 字段。
5. **tway_lab 加第八个因子** `deadline ∈ {None, "14:00前结束"}`：三元组需求
   1355→1861、贪心 138→136 个 case（seed=42）。它覆盖 `deadline 14:00 × 6h`
   这对组合：修复前该组合必不一致，修复后 0 不一致。

## 为什么不只靠「缩短预约就好」的文案

不拒绝时，12 小时 × 1000 元 × 12:00 前结束的 brief 会得到「可行、但被截成 3 小时」
的方案，客户看到的预约和交付的时长对不上。预检的职责是把这种结构性冲突在生成前
说清楚，并给出可执行的替代（推迟截止或缩短预约）。

## 这个决策靠什么维持

- `tests/test_feasibility.py` 新增 5 项：西安 6h/1500 唐制 `10:00前结束` 被拒
  且 `shortfall == "还差 126 分钟"`；4h + `14:00前结束` 可行且方案真在 14:00 前
  结束；6h + `14:00前结束` 可行、09:00 开工、14:00 前收尾且无 TIME_OVERLAP
  （证明按窗口重排而不是被截断）；开封宋制 6h/400 + `12:00前结束` 被拒
  （只有 28 分钟外的免费外景去得起，100+28+60=188 > 180，`还差 8 分钟`）；
  `08:00前结束` 早于最早开工时间被拒。
- `tests/test_tway_lab.py` 现在断言 8 个因子、`factors[7] == [None, "14:00前结束"]`、
  `preferences` 同时承载档位与截止；`run_lab()["mismatches"] == []`。
- `evals/tway_lab.py --check`：136 case、1861 三元组需求、0 不一致
  （[tway-lab-2026-12-24.md](../tway-lab-2026-12-24.md) 由 `--write` 重生成）。
- 实验台账 E67：1920 例里 501 → 0；主集均分随 12h 用例抬到 0.9766。

## 什么情况下要重读这个决定

- 最早开工时间改成按城市/季节/夜景时段动态（`EARLIEST_START_MINUTES` 不再恒定）；
- 截止偏好的语法扩展（例如「14 点前」「中午前」映射成多种写法、多个截止）；
- 生成端引入「夜景拍摄 / 跨夜」时段，窗口可以越过日落；
- 预算模型改成按城市或按时段定价，形状成本要重算。

## 2026-12-30 补充：avoid 掉影棚时的形状

deadline 预检原来只在 `studio is not None` 时计算 `shapes`——当用户把室内影棚排除
（avoid）后 `search_locations(indoor=True, exclude=req.avoid)` 为空、`shapes` 空，
`if shapes:` 整段被跳过，`TIME_BELOW_DEADLINE` 从不触发。随机 fuzz（1500 例，
seed 20261230）在这一形状上抓到 5 例：北京 6h + `10:00前结束` + avoid
`indoor_studio_bj` → 预检可行，生成端交出 09:00–10:45 妆造 + 10:45–10:00 拍摄
（`PIPELINE_ERROR`）。

补充形状：`studio is None` 时，规划器在首个买得起的可用户外点妆造并原地拍
（无转场），所以 `shapes` 加入 `makeup_minutes + shoot_floor`（每个可用、
非 indoor、`cost ≤ budget − styling_price − 50` 的点）。修复后 fuzz 种子
20261230 与 7 各 1500 例均 0 不一致；`tests/test_feasibility.py` +1（单测
1270→1271）。


### 2026-12-30 再补充：必去地点是截止形状的一部分

截止窗口的 `shapes` 原来只算「影棚自拍 / 去一个外景」两种单点形状。`must_include`
有两个以上地点时，最短可执行方案是那条强制路线：妆造 + 影棚→第一个必去地点 的
转场 + 必去地点之间转场 + 每个地点一段最短拍摄。扩展随机 fuzz（2000 例，seed 31）
抓到 19 例：西安 7h + 上午收工 + 必去书院门/大唐芙蓉园 预检可行（窗口 180 分钟），
生成端交出 09:00–10:55 妆造、11:25–11:55 书院门拍摄、12:30–12:00 大唐芙蓉园拍摄
（`PIPELINE_ERROR`）；19 例全是「两个必去地点 + 截止（多数是晨间收工）」。
修复：`required_places` 非空时 `required_shape = makeup_minutes + Σ KB 转场
（影棚→必去1→必去2…）+ shoot_floor × len(required_places)`，`shapes = [required_shape]`。
修复后 seed 31/32/33 各 2000 例均 0 不一致；`tests/test_feasibility.py` +1
（单测 1271→1272）；实验 E71。
