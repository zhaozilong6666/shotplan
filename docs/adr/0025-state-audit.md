# ADR 0025 · 多写者改同一版 plan：五字段让丢写可判，CAS 让它不发生

- 状态：已采纳
- 日期：2026-12-17
- 相关：[state-audit.md](../state-audit.md)、[experiments.md](../experiments.md)（E58）、[adr/0022-constraint-graph.md](0022-constraint-graph.md)

## 背景

shotplan 一直假设单一决策者：一份 `PlanRequest` 从 brief 到方案只被一条会话链修改。
一旦两个会话或调度员**基于同一版 plan 各改一处、再整份写回**，就出现经典的
lost update：两方都读到 v1，A 改预算写回 v2，B 基于 v1 改时长也写回 v2，
A 的预算改动被静默覆盖，没有任何报错。

问题不只是「会不会发生」，而是「发生后能不能被看出来」。没有写者身份、
没有写集、没有版本链，事后连「丢过一次写」都无法证明——这正是有状态系统
难以问责的那一类缺口。

## 决策

在 `followup` / `execution` 改 `PlanRequest` 的边界加一层审计账本
`src/shotplan/state_audit.py::StateLedger`，每条写记录带五个字段，缺一不可：

| 字段 | 作用 |
| --- | --- |
| `writer_id` | 谁写的（会话 / agent / 调度器 id） |
| `version` | 这条写落库后的版本号；被 CAS 拒的为 `None` |
| `parent_version` | 这条写基于哪个版本 |
| `write_set` | 声明改了哪些字段 |
| `read_version` | 写者读取时看到的版本 |

两条不变量**分开测**，因为它们是两件事：

1. **字段决定「能不能判」**：`write_set` 或 `writer_id` 退化时，任何 verdict
   都带 `vacuous`，不会被误读成「测过且干净」；
2. **CAS 决定「发不发生」**：关掉 CAS，两个写者基于同一版本写会静默丢更新，
   但 detector 靠五字段仍能抓到；打开 CAS，同样的 stale write 被拒，状态保持正确。

不改 `followup` / `execution` 的核心逻辑，不碰已经全绿的 travel / meeting 规则。
这个模块只在写边界上观察与裁决。

## 为什么不直接上锁 / 不重写 followup

上锁能把 stale write 挡在门外，但挡不住「挡住之后两方意图是否都还在」这个问题，
也不留下可供事后审计的记录。重写 `followup` 让它感知并发则风险更大：那套规则
和 80 个主集 + 320 盲测用例耦合，动一处就要重跑整条质量链。

审计账本是可旁路的：它默认跟写，但在 `cas=False` 下能复现「无 CAS 的静默丢写」
供对照，这让「字段是否够用」和「CAS 是否有效」可以各自独立证伪。

## 这个决策靠什么维持

- `tests/test_state_audit.py`：9 个单测覆盖无 CAS 丢写检出、CAS 拒绝 + retry、
  disjoint 写者非 fork、字段退化报 vacuous、`from_dict` 容忍缺失、字段数 = 5。
- `evals/state_audit_lab.py`（`make gates` 第 55 道）：对 `budget_cny` / `hours` /
  `city` / `styles` 四字段（覆盖数值、枚举、列表三种形状）在三种条件下实跑，
  `--check` 比对报告 `docs/state-audit.md`：丢写 4/4 检出、退化 4/4 报 vacuous、
  CAS 下 4/4 拒绝且保住两方意图。

## 什么情况下要重读这个决定

- 写者从「整份 `PlanRequest` 写回」改成字段级 patch，此时 `write_set` 无法表达冲突
- 出现跨框架调度器共享存储的必要性证据（当前只证充分性，未证必要性）
- 字段齐全的情况下仍出现两方意图都没保住的案例
