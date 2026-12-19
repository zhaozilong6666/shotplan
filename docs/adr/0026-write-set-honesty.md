# ADR 0026 · 写集本身也要可验：自报 write_set 与真实改动不符时报 mismatch

- 状态：已采纳
- 日期：2026-12-19
- 相关：[state-audit.md](../state-audit.md)、[adr/0025-state-audit.md](0025-state-audit.md)、[experiments.md](../experiments.md)（E59）

## 背景

ADR 0025 让多写者改同一版 plan 时的丢写「可判、可防」，靠的是每条写记录带
`writer_id / version / parent_version / write_set / read_version` 五字段。
其中 `write_set`（声明改了哪些字段）是 fork 判据和「意图是否保住」判据的输入。

但 ADR 0025 的 `breaks_if` 有一条一直没证伪：**字段齐全的情况下仍出问题**。
具体形状是：`StateLedger.commit()` 完全信任写者传入的 `write_set`。写者实际改了
`city`，却声明改了 `budget_cny`——五字段齐全、`complete=True`，旧 detector 判为
「测过且干净」。写集是假的时候，建立在它之上的 fork / stale 判据都可能被骗过。

这不是假想：2026-12-19 的探针实证了——谎报写集的记录 `complete=True`，
`detect_conflicts` 返回空列表。

## 决策

账本手里本来就有两份客观状态：写者读到的 `snapshot.request` 和它整份写回的
`new_request`。因此写集不需要信任写者自报，可以自己算：

- 新增 `changed_fields(before, after)`：比较所有内容字段（排除身份字段
  `request_id`），返回实际改动字段名集合。
- `commit()` 在落库时算 `actual = changed_fields(...)`，与自报 `write_set` 比对；
  不一致时把差异编码进已有的 `reason` 字段（`undeclared=` 漏报 / `phantom=` 虚报），
  格式 `WRITE_SET_MISMATCH:...`。
- `detect_conflicts()` 看到 `reason` 含 `WRITE_SET_MISMATCH` 就报新冲突类型
  `write_set_mismatch`。

关键设计取舍：

1. **不往五字段里加第六个字段**。`AUDIT_FIELDS` 长度有硬测试锁死为 5，
   写集内容的可信度是「这条记录的元信息」，用 `reason` 承载即可，不破坏 schema。
2. **fail-visible 而非 fail-closed**。写集不可信时只让 detector 报出来，不在
   `commit()` 层直接拒绝——沿用 ADR 0025「让异常可判」的哲学，处理动作（重放、
   拒绝、人工介入）留给调用方。CAS 拒绝的写同样校验写集，`STALE_WRITE` 与
   mismatch 两个 reason 都留痕。
3. **`request_id` 不算内容**。写者整份写回时若更换请求 id，不应被误判成改了计划。

## 为什么不信任写者自报

写者是审计对象，不是可信输入。让被审计方自己声明「我改了什么」而不校验，等于
让被审计方写自己的结论。账本有客观状态却不用来交叉验证，是浪费了唯一能证伪的
证据来源。交叉验证的代价只是逐个字段比较，没有额外存储或 IO。

## 这个决策靠什么维持

- `tests/test_state_audit.py`：新增 5 个单测覆盖谎报、漏报、诚实负对照、
  `changed_fields` 的字段形状与 `request_id` 排除、stale 写保留双重 reason。
- `evals/write_set_honesty_lab.py`（`make gates` 第 56 道）：对数值 / 枚举 / 列表
  三种字段形状各谎报一次、双字段漏报一次、诚实写者一次，`--check` 比对报告
  `docs/write-set-honesty.md`：4 个不诚实写全报 mismatch，诚实写者干净。

## 什么情况下要重读这个决定

- 写者改成字段级 patch 而非整份写回，`snapshot.request` 与 `new_request` 的
  全字段 diff 不再等于「这次写改了什么」（会掺入并发的其他写）；
- 出现「写集不可信但 `commit()` 必须 fail-closed 直接拒绝」的需求；
- 有字段是引用类型且原地可变，两份状态共享同一对象导致 diff 失真。
