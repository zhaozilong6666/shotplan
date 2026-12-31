# 报告治理审计

由 `scripts/audit_reports.py` 生成，勿手改。

先分两类再问问题：脚本生成的报告问「同一实验有几个实例」，人写的报告问「是否互相重复」。混在一起比较会把模板相同误判成内容重复。

## 摘要

| 指标 | 值 |
| --- | --- |
| 扫描报告 | 171 份（883 KB） |
| 脚本生成 | 90 份，来自 55 个生成器 |
| 人写报告 | 81 份 |
| 人写报告冗余对（≥ 0.55） | 9 对 |
| 同名前缀家族（≥ 3 份） | 11 个 |
| 失效引用 | 0 处 |
| 孤儿报告（无入链） | 33 份 |
| 人写报告平均边际信息量 | 0.684 |

## 1. 同源实例：报告为什么会堆积

`evals.real_model_lab` 一个脚本产出 **19 份**，占全部脚本生成报告的 21%。

- `real-model-2026-11-27.md`
- `real-model-full-2026-11-16.md`
- `real-model-full-2026-11-27.md`
- `real-model-gap-20-r3-hint.md`
- `real-model-gap-20-r3-nohint.md`
- `real-model-gap-30-nohint.md`
- `real-model-gap-30.md`
- `real-model-gen-20-r3-offsugg.md`
- `real-model-gen-20-r3-onsugg.md`
- `real-model-gen-80-onsugg.md`
- `real-model-iterate-2026-11-27.md`
- `real-model-repeat3.md`
- `real-model-replication.md`
- `real-model.md`
- `redteam-soft-v3.md`
- `redteam-soft.md`
- `redteam.md`
- `router-holdout-off.md`
- `router-holdout-on.md`

`evals.soak` 一个脚本产出 **16 份**，占全部脚本生成报告的 18%。

- `soak-45m.md`
- `soak-5h.md`
- `soak-batch-120.md`
- `soak-batch-60.md`
- `soak-batch-nokeepalive-30.md`
- `soak-high-120-1w.md`
- `soak-high-120.md`
- `soak-high-60-2w.md`
- `soak-high-60.md`
- `soak-index.md`
- `soak-off-4w-20m.md`
- `soak-restart-30.md`
- `soak-sync-30.md`
- `soak-writer-30.md`
- `soak-writer-nk-20m.md`
- `soak.md`

`scripts/kb.py` 一个脚本产出 **3 份**，占全部脚本生成报告的 3%。

- `HANDOFF.md`
- `kb-health.md`
- `next.md`

这些文件的高相似度是模板的必然结果，**不是冗余**——它们记录了不同的数字。真正的问题是读者无法从文件名判断哪份是当前结论。

**命名即契约**：`X.md` 是默认输出路径，每次覆盖，代表当前结论；`X-<日期>.md` 是一次快照，代表当时的状态。同源实例超过 2 份时，新增的一份要能回答「这次与上次的假设有什么不同」，否则它只是又一个需要归档的文件。

其余 52 个生成器各产出 1 份，属正常。

## 2. 人写报告的冗余对：每一行是一次决定

不聚类。单链接聚类会把 A~B、B~C 连成 A~C，制造出根本不相似的「一簇」；每一对独立呈现，读者可以逐行否决。

| 报告 A | 报告 B | 相似度 | 建议 |
| --- | --- | ---: | --- |
| `real-model-gap.md` | `real-model-gen-80-onsugg-gap.md` | 0.980 | 几乎重复：留一份，另一份首行标注「已被取代」 |
| `gap-ab-repair.md` | `gap-ab.md` | 0.869 | 高度重叠：核对结论是否一致，旧的标注日期与状态 |
| `gap-ab-gen.md` | `gap-ab-repair.md` | 0.748 | 部分重叠：只核对数字是否互相矛盾 |
| `real-model-gap-nohint.md` | `real-model-gap.md` | 0.741 | 部分重叠：只核对数字是否互相矛盾 |
| `real-model-gap-nohint.md` | `real-model-gen-80-onsugg-gap.md` | 0.725 | 部分重叠：只核对数字是否互相矛盾 |
| `real-model-light-fix-2026-11-16.md` | `real-model-smoke-2026-11-16.md` | 0.649 | 部分重叠：只核对数字是否互相矛盾 |
| `real-model-baseline-2026-11-16.md` | `real-model-light-fix-2026-11-16.md` | 0.646 | 部分重叠：只核对数字是否互相矛盾 |
| `gap-ab-gen.md` | `gap-ab.md` | 0.590 | 部分重叠：只核对数字是否互相矛盾 |
| `real-model-baseline-2026-11-16.md` | `real-model-smoke-2026-11-16.md` | 0.568 | 部分重叠：只核对数字是否互相矛盾 |

**不要直接删**：这些文件记录的是「当时为什么那么判断」。保留边际信息量最高的一份作为当前结论，其余在首行加一行`> 已被 <新文件> 取代（<日期>）；本文保留为历史记录`。

## 3. 同主题家族：命名层面的堆积

| 前缀 | 份数 | 文件 |
| --- | ---: | --- |
| real | 23 | `real-model-2026-11-27.md`、`real-model-baseline-2026-11-16.md`、`real-model-comparison.md`、`real-model-full-2026-11-16.md`、`real-model-full-2026-11-27.md`、`real-model-gap-20-r3-hint.md`、`real-model-gap-20-r3-nohint.md`、`real-model-gap-30-nohint.md`、`real-model-gap-30.md`、`real-model-gap-nohint.md`、`real-model-gap.md`、`real-model-gen-20-r3-offsugg.md`、`real-model-gen-20-r3-onsugg.md`、`real-model-gen-80-onsugg-gap.md`、`real-model-gen-80-onsugg.md`、`real-model-iterate-2026-11-27.md`、`real-model-light-fix-2026-11-16.md`、`real-model-repeat3.md`、`real-model-replication.md`、`real-model-smoke-2026-11-16.md`、`real-model.md`、`real-robustness.md`、`real-utterance-probe-2026-12-04.md` |
| soak | 20 | `soak-45m.md`、`soak-5h.md`、`soak-ab.md`、`soak-batch-120.md`、`soak-batch-60.md`、`soak-batch-nokeepalive-30.md`、`soak-high-120-1w.md`、`soak-high-120.md`、`soak-high-60-2w.md`、`soak-high-60.md`、`soak-independent-20m.md`、`soak-index.md`、`soak-off-4w-20m.md`、`soak-partial-4h24.md`、`soak-proxy-30m.md`、`soak-restart-30.md`、`soak-sync-30.md`、`soak-writer-30.md`、`soak-writer-nk-20m.md`、`soak.md` |
| constraint | 9 | `constraint-ab-2026-12-02.md`、`constraint-ab-blind-2026-12-02.md`、`constraint-blind-v4-2026-12-03.md`、`constraint-blind-v5-2026-12-03.md`、`constraint-blind-v6-2026-12-03.md`、`constraint-compiler.md`、`constraint-hybrid-blind-2026-12-02.md`、`constraint-hybrid-v4-2026-12-03.md`、`constraint-patch.md` |
| p1 | 4 | `p1-multi-turn-acceptance.md`、`p1-sealed-60-first-run.md`、`p1-sealed-60-v2-first-run.md`、`p1-sealed-first-run.md` |
| redteam | 4 | `redteam-analysis.md`、`redteam-soft-v3.md`、`redteam-soft.md`、`redteam.md` |
| failure | 3 | `failure-gallery.md`、`failure-minimization.md`、`failure-taxonomy.md` |
| gap | 3 | `gap-ab-gen.md`、`gap-ab-repair.md`、`gap-ab.md` |
| repair | 3 | `repair-attribution.md`、`repair-experiment.md`、`repair-operators.md` |
| robustness | 3 | `robustness-fuzz.md`、`robustness-lift.md`、`robustness.md` |
| router | 3 | `router-holdout-off.md`、`router-holdout-on.md`、`router-validation.md` |
| transfer | 3 | `transfer-budget.md`、`transfer-by-city.md`、`transfer-model.md` |

家族大不一定是坏事（脚本生成的就该成组），但人写的部分若也在膨胀，通常说明同一问题被反复回答。

## 4. 边际信息量排序：人写报告里谁值得先读

`1 - 最近邻相似度`，只在 79 份人写报告内比较（< 120 token 的 2 份只查引用）。接近 1 表示这份讲的东西别处没有；接近 0 表示它是别人的复述。

| 报告 | 边际信息量 | 最近邻 | 相似度 |
| --- | ---: | --- | ---: |
| `multi-turn-attribution.md` | 0.906 | `evaluation.md` | 0.094 |
| `ingest.md` | 0.901 | `knowledge-contract.md` | 0.099 |
| `cross-domain-2026-12-17.md` | 0.889 | `real-robustness.md` | 0.111 |
| `repair-experiment.md` | 0.876 | `evaluation.md` | 0.124 |
| `intelligence-roadmap.md` | 0.871 | `architecture.md` | 0.129 |
| `cost-latency-simulation.md` | 0.870 | `real-model-light-fix-2026-11-16.md` | 0.130 |
| `agent-decider-ab.md` | 0.869 | `real-robustness.md` | 0.131 |
| `city-coverage.md` | 0.868 | `evaluation.md` | 0.132 |
| `baseline-compare.md` | 0.859 | `measurement.md` | 0.141 |
| `knowledge-contract.md` | 0.857 | `problem-and-metrics.md` | 0.143 |

末位（信息量最低）：

- `gap-ab-gen.md` — 0.252，最近邻 `gap-ab-repair.md`（0.748）
- `gap-ab-repair.md` — 0.131，最近邻 `gap-ab.md`（0.869）
- `gap-ab.md` — 0.131，最近邻 `gap-ab-repair.md`（0.869）
- `real-model-gap.md` — 0.020，最近邻 `real-model-gen-80-onsugg-gap.md`（0.980）
- `real-model-gen-80-onsugg-gap.md` — 0.020，最近邻 `real-model-gap.md`（0.980）

## 5. 失效引用：读者点开就是 404

无。

## 6. 孤儿报告：没人链接，等于没人读

**人写但没有入链（15 份，需要处理）**

- `METRICS.md`
- `constraint-ab-2026-12-02.md`
- `constraint-ab-blind-2026-12-02.md`
- `constraint-blind-v4-2026-12-03.md`
- `constraint-blind-v5-2026-12-03.md`
- `constraint-blind-v6-2026-12-03.md`
- `constraint-hybrid-blind-2026-12-02.md`
- `constraint-hybrid-v4-2026-12-03.md`
- `cross-domain-probe-2026-12-04.md`
- `followup-policy.md`
- `gap-ab.md`
- `real-model-gap-nohint.md`
- `real-utterance-probe-2026-12-04.md`
- `shadow-replay-2026-12-04.md`
- `thresholds.md`

处理方式二选一：在 `ROADMAP` 或相关报告里加入**可点击链接**（反引号里的路径不算，读者点不到）；或承认它不是给读者看的，移出 `docs/`。

**脚本生成且无入链（18 份，属正常）**

- `agent-decisions.md`
- `gate-stability.md`
- `pairwise-lab-2026-12-21.md`
- `probe-set.md`
- `real-model-gap-20-r3-hint.md`
- `real-model-gap-20-r3-nohint.md`
- `real-model-gap-30-nohint.md`
- `real-model-gap-30.md`
- `real-model-gen-20-r3-offsugg.md`
- `real-model-gen-20-r3-onsugg.md`
- `real-model-gen-80-onsugg.md`
- `redteam-soft-v3.md`
- `redteam-soft.md`
- `redteam.md`
- `router-holdout-off.md`
- `router-holdout-on.md`
- `soak-writer-30.md`
- `tradeoff-lab-2026-12-15.md`

同一实验的历史实例不需要人工索引，它们的问题在第 1 节的实例数量，不在链接。

## 口径与已知偏差

- **token 化**：中文按字符 bigram，英文按 3 字母以上的整词。不用分词器是为了零依赖，代价是「拍摄/摄影」这类近义词不会被归并，相似度整体偏低（保守，不会误报冗余）。
- **剥离代码块**：比较的是论述而非示例代码。两份文档共享一段代码不算重复。
- **生成器识别**：读前 8 行找 `python -m X --write` 或「由 `X` 生成」。识别失败会把脚本报告误当人写报告，因此识别到的实例一律不参与相似度比较。
- **路径解析**：只检查 `docs/`、`src/`、`scripts/`、`tests/`、`evals/` 开头的显式路径。裸文件名（`rooms.json`）多为假设或叙述，`evals/out/` 是被清理的产物，含 `..` 或 `*` 的写法是简写——这三类报出来只会训练读者忽略本节。可点击的 Markdown 链接由 `tests/test_docs_links.py` 负责，本节查的是正文提到的路径。
- **入链统计**：`README.md` 与 `CHANGELOG.md` 也算链接来源，否则它们提到的报告会全部被误判为孤儿。
- **不纳入 ADR**（`docs/adr/`）：决策记录刻意共用模板，相似度不构成冗余信号。
- **交叉引用会推高相似度**：为了让读者不困惑而补的导航句（「同日还有两份更小的采样」）本身增加了共同词汇——实测中一份报告补完导航后，与另外两份的相似度反而从 0.60 升到 0.64。所以 0.55–0.70 更像「同一批实验的不同切面」，而不是「两篇在讲同一件事」：先核对数字，再决定是否合并。
- **本文件自身不参与**审计，否则每次运行都会把自己报成 100% 重复。
- **提交动作会改变语料**：语料取的是 git 索引，`git add` 一份新文档就会让统计数 +1。新增文档后要**先 add、再 `--write`**，否则本地算的是旧份数，CI 算的是新份数——这个陷阱已经踩过两次（一次是未跟踪的草稿被算进来，一次是刚 add 的新文档没重新生成）。

_语料指纹：`e4ec2594c36fe056`（内容变化时此值必变）_
