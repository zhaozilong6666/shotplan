# 调度状态审计：五字段能判，CAS 能防

由 `python -m evals.state_audit_lab --write` 生成；`--check` 比对本文与实测。
接入点是 `followup.apply_followup` 改 `PlanRequest` 的边界：两个会话/调度员
基于同一版 plan 各改一处，整份写回。核心模块 `src/shotplan/state_audit.py`。

## 不变量 1：字段决定能不能判

| 字段 | 静默丢写 | detector 抓到 | 抹掉 write_set 后 vacuous |
| --- | --- | --- | --- |
| `budget_cny` | 是 | 是 | 是 |
| `hours` | 是 | 是 | 是 |
| `city` | 是 | 是 | 是 |
| `styles` | 是 | 是 | 是 |

丢写 4/4，detector 抓到 4/4，抹掉字段后报不可判 4/4。
前两个数字相等说明五字段让丢写**可判**；第三个数字满值说明字段退化时
verdict 会显式标成 `vacuous`，不会被当成「测过且干净」。

## 不变量 2：CAS 决定发不发生

| 字段 | stale 被拒 + 两方意图都保住 |
| --- | --- |
| `budget_cny` | 是 |
| `hours` | 是 |
| `city` | 是 |
| `styles` | 是 |

CAS 下 4/4 场景拒绝陈旧写并保持两份意图。

## 边界与不声称的事

- 字段对只覆盖 ``budget_cny`` / ``hours`` / ``city`` / ``styles`` 四种，
  证明对数值、枚举、列表三种形状成立，不等于证明对任意字段成立。
- 这里证明的是**充分性**：字段齐备 → 可判，CAS → 不发生。
  跨调度器（别的框架、别的存储）的必要性没有测，不声称。
- `disjoint` 写者（各改不同字段）不是丢写；见 `tests/test_state_audit.py`。
