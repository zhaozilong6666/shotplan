# 写集诚实性：自报写集不符时，冲突可判

由 `python -m evals.write_set_honesty_lab --write` 生成；`--check` 比对本文与实测。
账本从 `snapshot.request` 与 `new_request` 算出实际改动（见
`src/shotplan/state_audit.py::changed_fields`），与写者自报写集比对。
这是 ADR 0025 失效边界「字段齐全仍出问题」的回归实验。

| 方案 | 期望 | 报 write_set_mismatch | 判为干净 | 结果 |
| --- | --- | --- | --- | --- |
| 数值字段谎报 | 应报 mismatch | 是 | 否 | 通过 |
| 枚举字段谎报 | 应报 mismatch | 是 | 否 | 通过 |
| 列表字段谎报 | 应报 mismatch | 是 | 否 | 通过 |
| 双字段漏报 | 应报 mismatch | 是 | 否 | 通过 |
| 诚实写者（负对照） | 应干净 | 否 | 是 | 通过 |

5/5 方案符合预期：谎报与漏报都报 `write_set_mismatch`，诚实写者保持干净。

## 边界与不声称的事

- 覆盖数值 / 枚举 / 列表三种字段形状与双字段漏报，不等于任意字段组合都测过。
- `request_id` 是身份字段，不算计划内容；只换 id 不触发 mismatch（见单测）。
- 本实验只证明**可判性**（假写集被抓），不证明写者不会谎报；
  抓到之后怎么处理（重放、拒绝、人工介入）不在本模块职责内。
