# ADR 0035 · 「上午收工」就是中午 12:00 截止：预检、排期、校验共用 finish_by_minutes

- 状态：已采纳
- 日期：2026-12-30
- 相关：[adr/0034-deadline-feasibility.md](0034-deadline-feasibility.md)、[adr/0032-styling-tier.md](0032-styling-tier.md)、[tway-lab-2026-12-24.md](../tway-lab-2026-12-24.md)

## 背景

`wants_morning_finish()` 早就认这些说法——「上午收工 / 上午结束 / 中午前 / 中午之前 /
收工早 / 早点拍完 / 上午拍完 / 早上拍完」——但此前只被两处消费：

- `light.align_light_window` 遇到它直接返回 `None`，不再把方案推进傍晚；
- `validator` 不再对这类方案报 `LIGHT_MISUSE`（黄金窗口空着是正确结果）。

**没有任何代码要求方案真的在中午前结束。** 用单个偏好短语扫 8 城 × 5 风格 ×
hours {2,4,6} × budget {400,800,1500} × 14 个偏好短语（5040 例）时，预检与生成的
一致性没破（可行 ⇔ hard_pass），但把排期打出来看：西安 4 小时 1500 元唐制 +
「上午收工」的 brief 交回 **14:26–18:26** 的排期，而且 `issues` 为空——客户说
「上午收工」，方案排到了日落。

## 决策

1. **把晨间收工类 brief 视为隐式截止 12:00。** `constraints.MORNING_FINISH_MINUTES = 12 * 60`，
   新增 `finish_by_minutes(preferences)`：显式 `HH:MM前结束` 与中午取更早者；只命中
   光线词（「晨光」「上午光线好」）时返回 `None`——`MORNING_FINISH_WORDS` 刻意不含
   裸「上午」「晨光」（既有契约见 `tests/test_light.py::test_morning_light_is_not_a_morning_finish`）。
2. **四个调用点统一改用它：**
   - `feasibility.check_feasibility()`：窗口 = `min(截止/中午, 当地日落) − 09:00`；
     窗口放不下最短可执行形状时报 `TIME_BELOW_DEADLINE`（沿用 ADR 0034 的两种形状：
     影棚自拍 / 去一个外景）。例：西安 6 小时 1500 元唐制 + 中午前，妆造 126 +
     最短拍摄 60 = 186 分钟 > 180 分钟，`shortfall == "还差 6 分钟"`。
   - `agents/mock.MockProvider._good`：`latest_end = min(日落, finish_by_minutes(...))`，
     从中午倒排、最早 09:00 开工；4 小时 + 上午收工排成 09:00–10:24 妆造 /
     10:24–10:44 转场 / 10:44–12:00 拍摄，12:00 整收尾。
   - `agents/validator.validate()` 第 8 节 `END_AFTER_DEADLINE`：没有显式截止时，
     下午或傍晚才结束的上午收工方案现在也硬失败（`expected == "<= 12:00"`）。
     不新增规则码，硬规则仍是 12 条。
   - `robustness.py` 的两处 deadline 预算（扰动上界与 `_shift_limit`）同步，
     避免鲁棒性实验把「可推到 17:00」当成合法余量。
3. **`evals/tway_lab.py` 第八因子 deadline 扩成三值** `{None, "14:00前结束", "上午收工"}`：
   t=3 三元组需求 1861→2114，贪心 136→140 个 case（seed=42），`run_lab()` 0 不一致。

## 为什么不新增规则码

「上午收工」和「赶火车 17:00 前结束」是同一类承诺——一天必须在某个钟点前收尾；
借用同一个 `END_AFTER_DEADLINE` 与 `TIME_BELOW_DEADLINE`，让预检、生成、校验三处
读同一个 `finish_by_minutes()`，比多一条只差措辞的规则更难漂移。`LIGHT_MISUSE`
仍然豁免晨间 brief：黄金窗口空着本来就是正确结果。

## 这个决策靠什么维持

- `tests/test_feasibility.py` +3：4h + 上午收工可行、09:00 开工且真的 ≤12:00 收尾；
  6h + 中午前被拒（还差 6 分钟、message 含 09:00 与 12:00）；`finish_by_minutes`
  取更早者（上午收工+17:00 → 12:00；+10:00 → 10:00；晨光 → None），
  上午收工 + 10:00前结束只有 60 分钟窗口。
- `tests/test_validator.py` +1：`valid_plan`（18:26 结束）+ 上午收工 →
  `END_AFTER_DEADLINE` hard、`expected == "<= 12:00"`、hard_pass False。
- `tests/test_tway_lab.py`：`factors[7]` 三值 + `_request` 承载上午收工。
- 扫描（8 城 × 5 风格 × hours{2,4,6} × budget{400,800,1500} ×
  {上午收工, 中午前, 上午拍完, 上午结束} = 1440 例）：修复前 1440 例全部晚于 12:00
  收工；修复后预检/生成不一致 0、可行方案晚于 12:00 收工 0、预检拒绝 140 例。
- 既有 `tests/test_redteam_soft.py` / `tests/test_router_holdout.py` /
  `tests/test_light.py` 全绿：S01 3h「上午拍完」改成 09:00–12:00 收尾，H01 同样；
  「晨光限定」「只拍上午」这类不在 MORNING_FINISH_WORDS 里的短语不受影响。
