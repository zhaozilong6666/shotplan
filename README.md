# shotplan

> 把一句模糊的「想去西安拍汉服」，变成一份**能执行、能核对、能追溯**的小时级方案。
> 这是一个可评测的 Agent 系统，不是又一个聊天框。

**最新真实模型实测（2026-11-27）**：80 例主集，**67/69 硬通过（97.1%）**，首轮可用 63/69，均分 **0.9158**，总成本 **¥5.89**（[完整报告](docs/real-model-full-2026-11-27.md)）。

[English README](README.en.md) · [20 周框架](docs/FRAMEWORK.md) · [在线展示](https://zhaozilong6666.github.io/shotplan/) · [在线 Demo](https://shotplan-demo-lydp.onrender.com) · [质量边界与复核](docs/quality-assurance.md) · ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![CI](https://github.com/zhaozilong6666/shotplan/actions/workflows/ci.yml/badge.svg) ![coverage](https://img.shields.io/badge/coverage-93%25-brightgreen)

---

## 为什么做这个

大模型很擅长生成「看起来很美」的方案：一天排五个外景、妆造排在拍摄之后、景点名字是编的、预算超一倍。这类输出在 demo 里令人惊艳，在真实业务里完全不可用。

这个项目主张一件很朴素的事：**AI 应用的质量必须能被测量，而不是靠感觉。** 所以它没有把「生成」当作终点，而是在生成之前先判断需求是否可满足、在生成之后加一层不依赖模型的硬约束校验器，把「可执行」写成可测试的规则；再用一套带**对照组**的评测集，证明这套测量确实能区分好方案和坏方案。

场景选的是汉服旅拍，因为约束足够真实：光线有时段、景点之间要转场、妆造必须先于拍摄、预算是硬上限、天气要有备选。而且这个领域的好坏，人是能判断的——这是定义「什么算好结果」的前提。

**但内核不是旅拍。** 真正可迁移的是「预判可行性 → 独立校验 → 受控修复 → 盲测证明」这套骨架：
`pipeline.py` 734 行里只有 10 处提到旅拍，18 条规则中有 **17 条的逻辑**可直接用于排班、会议室排期、
物流调度等任何约束规划域——**文案层面却只有 6/18 不含领域词**，差别说明换领域的工作量主要在
改名和换数据，不在重写推理（实测：`python -m evals.domain_portability`）。
旅拍只是载体：它约束最密、对错最好判定。详见 [docs/generality.md](docs/generality.md)。

## 和常见 AI Demo 的区别

| | 常见做法 | 本项目 |
| --- | --- | --- |
| 输出 | 自由文本 | 结构化 `Plan`，带时间块、成本、引用 |
| 质量保证 | 换 prompt 碰运气 | 18 条确定性规则 + 分项打分 |
| 需求不可行 | 硬凑一份方案 | 生成前判定，返回原因、缺口、修改建议与理论下限 |
| 出错处理 | 重新生成一次 | 校验报告转成修复提示，且**拒绝接受更差的结果** |
| 可验证性 | 截图 | 80 个回归用例 + 320 个盲测 brief + 真实 HTTP 压测 + 持久化三组对照实验 + 64 道 CI 门禁（重门禁单版本执行） |
| 门禁本身 | 「CI 全绿」即视为有效 | 20 处受控变异注入，要求真实门禁全部拦截 |
| 没见过的题 | 只有一套手写用例 | 失败案例库聚类出 320 个盲测 brief，独立存放不污染基线 |
| 溯源 | 无 | 每个时间块引用知识库条目，编造地点会被拦截 |
| 为什么这样排 | 模型自述或没有 | 从知识库回读风格标签、黄金窗口、人流与天气风险，逐块给出可核对理由 |
| 继续调整 | 每次重填表单 | 记住最近一次 brief，支持「预算多一点」「再松一点」「换到杭州」，并列出实际改动 |
| 运行记录 | 无 | 每次运行保存完整 trace、耗时、token 与估算成本 |
| 运行门槛 | 需要 API key | 核心零依赖，`git clone` 后直接可跑 |

## 快速开始（不需要账号、网络或 API key）

```bash
git clone https://github.com/zhaozilong6666/shotplan.git
cd shotplan
python -m shotplan.cli plan          # 生成一份完整方案 + 校验报告 + 追踪
python -m evals.run_eval --write-report   # 跑评测集并生成 docs/eval-report.md
python -m evals.mutation_lab --check   # 验证质量门禁本身有效
python -m evals.case_miner --check     # 盲测挑战集：检验没见过的组合
python -m evals.http_load --check       # 真实 uvicorn 服务的 HTTP 压测
python -m evals.worker_lab --check      # 对照实验：验证瓶颈归因
```

如果没安装包，`python -m shotplan.cli` 需要 `PYTHONPATH=src`，或者执行 `python -m pip install -e ".[api,dev]"`（推荐，会同时装好 Web 与测试依赖）。

**如果这台机器上配过 `.env`**（`SHOTPLAN_PROVIDER=openai_compatible`），第一条命令会走真实模型并产生费用——
它读的是**包所在目录**的 `.env`，不是当前目录，所以克隆一份仓库并不隔离配置。纯离线演示加
`--mock-mode good`，或设 `SHOTPLAN_SKIP_DOTENV=1`；CLI 在发起真实调用前也会打印一行提醒。

示例输出（`--mock-mode good` 的一次真实运行，节选）：

<!-- sample:begin -->
```
方案 plan_a1b2...  |  xian  2026-10-04  |  provider=mock
------------------------------------------------------------------------------
  12:26-14:32  makeup  唐制妆造               indoor_studio              400 元
  14:32-14:52  travel  转场至青龙寺             qinglong_temple             50 元
  14:52-16:26  shoot   青龙寺拍摄              qinglong_temple              0 元
  16:26-16:51  travel  转场至广仁寺             guangren_temple              0 元
  16:51-18:26  shoot   广仁寺拍摄              guangren_temple            300 元
------------------------------------------------------------------------------
  总花费 750 元 / 预算 1500 元
  得分 0.969  硬约束 通过
```
<!-- sample:end -->

这一段由 `scripts/render_readme_sample.py` 生成，`make gates` 会校验它与实际输出一致——
手抄的示例必然会过期，而这段代码块的口径是「跑一次就是它」。地点与时长随知识库变化，
脚本会把变化同步进来；真正稳定的是结构：妆造 → 转场 → 拍摄 → 转场 → 拍摄，每步带成本与来源。

## 一次运行发生了什么

```mermaid
flowchart LR
    A[模糊 brief] --> Z[可行性判定<br/>不经过模型]
    Z -->|不可行| Z2[结构化拒绝<br/>原因 / 缺口 / 建议]
    Z -->|可行| B[结构化检索<br/>地点 / 风格 / 光线]
    B --> C[Provider 生成<br/>mock 或真实模型]
    C --> D[解析为 Plan<br/>信任边界]
    D --> E[硬约束校验<br/>不经过模型]
    E -->|失败| F[修复提示]
    F --> C
    E -->|通过| G[方案 + 校验报告 + trace]
    G --> H[SQLite 留痕]
```

关键点：**可行性判定与校验器都在模型之外**。模型可以换、prompt 可以改，但「什么算可执行」的定义不变，因此质量可以跨版本比较。详见 [ADR 0002](docs/adr/0002-validator-outside-model.md) 与 [ADR 0007](docs/adr/0007-feasibility-before-generation.md)。

## 硬约束校验器

规则集中定义在 `src/shotplan/domain/constraints.py`，校验器、评测打分器、文档和 `/api/rules` 共用同一份定义。

| 类别 | 规则 | 级别 |
| --- | --- | --- |
| 时间 | 时间块不重叠、总时长不超限 | 硬 |
| 流程 | 必须含妆造与拍摄，且妆造在拍摄之前 | 硬 |
| 空间 | 跨地点拍摄间至少 20 分钟转场 | 硬 |
| 预算 | 总花费不超过预算（取声明值与时间块求和的较大者） | 硬 |
| 溯源 | 地点 id 与 `source_refs` 必须存在于知识库，拦截编造地点与伪造引用 | 硬 |
| 需求 | `must_include` 的地点必须出现在拍摄块中，`avoid` 的地点不得出现 | 硬 |
| 质量 | 拍摄块时长、黄金光线利用、备选方案、引用数量、风格匹配 | 软 |

完整规则表：`python -m shotplan.cli rules` 或见 [problem-and-metrics.md](docs/problem-and-metrics.md)。

改规则里的数字之前，先看 [constant-checklist.md](docs/constant-checklist.md)：它从代码里列出每个常量的按名绑定、卡边界的探针组和变异覆盖，并写明漏改一处会由哪道门禁抓到。

## 生成前：需求不可满足时明确拒绝

有些 brief 在数学上不可能满足：预算低于最低可执行成本、时长短于「妆造 → 转场 → 拍摄」最短闭环、城市不在知识库、必去与排除互相矛盾。这类请求**不会调用模型**，直接返回结构化说明：

```bash
python -m shotplan.cli plan --budget 100
# [BUDGET_BELOW_MINIMUM] 预算 100 元低于最低可执行方案成本 350 元
#   缺口：还差 250 元
#   建议：把预算提高到至少 350 元，或改用最简妆造套餐与免费场景
```

CLI 退出码 `3`；API/JSON 返回 `status: "infeasible"` 与 `feasibility` 字段；Web 界面渲染专门的不可行视图。理论下限（350 元 / 1.5 小时）从知识库动态计算，详见 [ADR 0007](docs/adr/0007-feasibility-before-generation.md)。

## 评测：一个带控制组的实验

只对自己写的 planner 跑评测，很容易写出一套永远给满分的评分器。所以评测集会在**完全相同的 80 个用例**上跑两个 provider：

| 指标 | 规则 Agent (`good`) | 对照基线 (`naive`) |
| --- | ---: | ---: |
| 硬约束通过率 | **100%** | 13.8% |
| 平均得分 | **0.9766** | 0.2974 |
| 用例通过 | **80 / 80** | 11 / 80 |

差值 **0.6792** 分说明校验器和打分器确实在测量真实差异。`naive` 会故意忽略时间、转场、预算、溯源并编造地点。门禁不止比两个均分：它要求对照组**每条已知缺陷都仍被报出来**（规则级覆盖下限），另加差值下限与对照组上限。否则悄悄删掉一条硬规则是看不出来的——对照组方案坏得很彻底，`constraints` 维度早已被 clamp 到 0，少一条问题均分几乎不动。这条教训来自实测：最初 8 处受控变异，旧门禁只拦住 4 处；补到 9 处之后，旧门禁仍漏 4 处，见 [ADR 0009](docs/adr/0009-gate-sensitivity.md) 与 [变异测试报告](docs/mutation-report.md)。唯一门禁实现在 `evals/scorers.py`。

80 个用例分四组：`normal` 30、`conflict` 23、`edge` 16、`infeasible` 11。最后一组描述的是**数学上不可满足**的 brief，正确行为是结构化拒绝而非硬凑方案；因为可行性判定在生成之前且不确定于 provider，两组在这 11 个用例上同分，区分度由其余 69 个用例提供。

```bash
python -m evals.run_eval --write-report                            # 生成本次报告
python -m evals.run_eval --compare evals/baselines/v6-naive.json  # 与当前基线对比
python -m evals.run_eval --prompt-version planner-v1              # 记录 prompt 版本
python -m evals.run_eval --min-score 0.85                         # 提高回归门槛
```

报告由代码生成并随仓库提交（[docs/eval-report.md](docs/eval-report.md)），包含分组结果、逐用例明细、不可满足需求识别、成本/延迟（P50/P95、token）、对照组规则覆盖，以及一处可复核的「改动 → 分数下降 → 门禁拦截 → 回滚复原」实例——招聘方不用跑代码就能看到结论。方法论见 [docs/evaluation.md](docs/evaluation.md)；统计与样本量规则（区间、配对、可检测下限）见 [docs/measurement.md](docs/measurement.md)；成本结构与降本杠杆见 [docs/cost.md](docs/cost.md)。

## 十六份可核查的材料

光有评测分数还不够，这个仓库另外提供十五块可核查的证据：

1. **[修复循环实验](docs/repair-experiment.md)** —— 三种刻意构造的 provider 跑同一批 69 个可满足 brief：`repairable` 一次修复把硬约束通过率从 0% 拉到 100%（69/69）；忽略修复提示的 `naive` 有 69 次候选被拒绝；「越修越差」的 `regressing` 69 次全被单调保护拦下，均分不降。每次接受/拒绝都读 trace 里的 `accepted` 字段，不靠推断。
2. **[失败案例库](docs/failure-gallery.md)** —— 527 条结构化记录、6 类硬约束违规，每条包含输入 brief、观察到的输出片段、期望规则与修复建议。新增规则之前先在这里找证据；接真实模型后按同样格式追加新错误。
3. **[运行统计面板](docs/observability.md)** —— `python -m shotplan.cli stats`、`GET /api/stats` 与 Web「运行统计」标签页，按 provider / prompt 版本聚合通过率、均分、P50/P95 延迟、成本、修复轮次与不可行数量。数据直接来自 SQLite 里每次运行的完整 payload，不维护第二份指标表。
4. **[输入模糊测试](docs/fuzz-report.md)** —— 1000 个由真实 brief 变异出来的垃圾输入（错类型、NaN、`1e400`、emoji 洪水、NULL 字段、不存在的日期），断言 **0 个未捕获异常**。请求从 JSON 直接进入领域模型，没有 schema 层，所以「不能崩」必须是可测试的契约而不是承诺。
5. **[性能基准](docs/benchmark.md)** —— 单 brief p50 **≈0.2ms** / p95 **0.4–0.6ms**、单核 **数千次/秒**、Python 堆峰值 **0.02MB**；CI 设 p95 < 50ms、吞吐 > 50/s、堆 < 64MB 的绝对上限，用来抓「意外的 O(n²)」而不是卡抖动。延迟与内存分两轮测量，避免把 `tracemalloc` 的开销算成延迟。
6. **[并发负载测试](docs/loadtest.md)** —— 并发 1 / 4 / 8 各 100 次请求：**0 错误、600/600 写入不丢**。第一版在并发 8 下 p95 高达 180–230ms、吞吐比单线程还低，踩到两个真问题：Rollback journal 的 fsync 让写者互斥、API 每请求重建 `RunStore` 导致建表与 WAL 初始化互相抢锁（偶发 422）。改为 WAL + 进程级初始化/写锁 + 有限重试后，p95 降到约 27ms、吞吐约 310/s。
7. **[真实输出示例](docs/examples.md)** —— 四份实际跑出来的方案（正常 / 带排除约束 / 时长上限 / **不可满足**），含时间轴、花费、备选方案、假设与校验结论。由代码生成、`--check` 比对，任何人不用装环境就能先看输出。
8. **[线程 vs 进程扩展性](docs/scaling.md)** —— 同一 workload 两种并行方式：线程最好 **1.04×**、进程最好 **1.72×**（本机 18 逻辑核）。结论很直接：瓶颈是 GIL，不是代码结构；要提吞吐应当加 worker 进程而不是加线程。
9. **[门禁有效性：变异测试](docs/mutation-report.md)** —— 80/80 全绿不能证明检查本身有效。在进程内注入 **20 处受控故障**（3 处改生成端、1 处关掉可行性下限、16 处改校验端，含 7 处假阳性注入），跑同一套用例并要求真实门禁拒绝，再逐字段验证回滚。旧门禁只拦住 **12/20**，补齐对照组规则覆盖后 **20/20** 全部拦截、0 处存活，且每条规则码都有变异覆盖；`--check` 是 CI 第 11 道门禁。比一路绿灯更有说服力的是一次「故意改坏 → 被拦下 → 复原」的记录。

10. **[盲测挑战集](docs/case-mining.md)** —— 「80/80 全绿」也可能只是对着 80 道题调规则。从 527 条失败记录与知识库交叉出 **360 个候选 brief**，挖掘器**不读取任何用例的期望输出**；筛掉 40 个「同一地点既指定又排除」的负向对照后，纳入 **320 个 main set 从未见过的组合**，把城市 × 风格覆盖从 19/40 补到 **40/40**。good 硬约束通过率 100%、naive 0%，最小得分差 0.7625。挑战集独立存放在 `evals/challenge/`，不并入主集，因此 v1–v6 基线仍可比；`--check` 是 CI 第 12 道门禁。理由见 [ADR 0010](docs/adr/0010-holdout-challenge-set.md)。

11. **[真实 HTTP 服务压测](docs/http-load.md)** —— 之前的吞吐都是直接调 Python 函数；这里启动真正的 `uvicorn`（1 / 2 / 4 worker），用 httpx 走 loopback 发 `POST /api/plan`，把 HTTP 解析、JSON 序列化、网络栈与**多进程同时写同一个 SQLite** 一起算进来。单 worker 并发 8 约 **38/s**、P95 **240ms**，1000 次真实请求 **0 错误、0 丢写**。加 worker 仍低于线性（4 worker **2.99×**，不是 4×），但 v0.8.0 记录的 **0.52× 回落**在当前提交上不再复现（3.12 复测 2.61×）；吞吐强依赖代码版本与机器。吞吐 / P95 只进报告不进门禁（沿用 ADR 0008），`--check` 是 CI 第 13 道门禁。2026-11-20 双解释器复测见 [复测记录](docs/write-lock-retest.md)。

12. **[对照实验：瓶颈归因不是推断出来的](docs/worker-bottleneck.md)** —— 给同一份产品代码加 `SHOTPLAN_PERSIST_RUNS` 开关，只改变「要不要同步写运行历史」，在同一批内交替跑 1/2/4 worker × 开/关共 12 组场景取中位数。关掉写库后 1 worker 吞吐提升 **2.48×**、2 worker **3.59×**；有写入组 4w/1w 逐轮为 **0.86 / 0.92**，关掉后变成 **1.59×**，本批数据支持写锁归因。但另一批独立运行里回落现象本身没稳定复现，所以判定逻辑允许输出「不确定」，报告措辞随判定动态生成，绝不写死结论（[ADR 0011](docs/adr/0011-controlled-experiment-over-inference.md)）。`--check` 只验证开关语义（开 = 全落库、关 = 0 落库），是 CI 第 14 道门禁。

13. **[写入异步化：把建议实现出来并量它](docs/persistence.md)** —— 上一节的结论是「异步化，而不是删掉历史」，但没实现也没验证。这里加 `SHOTPLAN_PERSIST_MODE=off|sync|async`，off/sync/async 三组在同一批内交替跑：异步相对同步 1 worker **2.96×**、4 worker **1.95×**，拿回约 **47%** 的写库开销，P95 从 186ms 降到 93ms，**三组 0 丢写**（另一批独立运行是 5.5× / 45%：**比例稳定，绝对倍数随机器负载变化**）。代价写清楚：默认仍是 `sync`（「每个被接受的请求都已落库」是既有承诺），`async` 的持久性边界是硬杀时队列里的行会丢——这个窗口用子进程 `os._exit` **真杀**量过，不靠推断。队列满时退化为同步写而不是丢行，批次失败重试后计数，`/api/config` 暴露 `pending / failed / sync_fallbacks`。`--check` 只验证三组落库契约，是 CI 第 15 道门禁（[ADR 0012](docs/adr/0012-write-behind-persistence.md)）。2026-11-21 又加了 `batch`：每个请求仍等到 commit，但并发请求共享一次提交；并发 8 实测 1 worker **3.24×**、4 worker **1.34×** sync，P95 分别 139→54ms、138→69ms，**0 丢写**（E27，[batch-write.md](docs/batch-write.md)）。单请求没有可合并对象，默认仍 `sync`。硬杀 3 轮 × 20 请求，已返回行 60/60 都在（[batch-kill.md](docs/batch-kill.md)）。

14. **[流水线契约：状态表、墙钟预算与信任边界](docs/pipeline-contract.md)** —— 流程图原来只存在于文档里，改代码不改图没人发现；修复循环也只有次数上限，没有时间上限，最坏墙钟可达 **183s**（2 次生成 × 3 次 HTTP 尝试 × 30s 超时 + 退避）。这一版把 6 个节点写成 `STAGES` 表，图与每节点输入/输出**由代码生成**，`--check` 比对漂移；测试断言运行时 trace 里的每个事件名都来自这张表；并加 `SHOTPLAN_PIPELINE_BUDGET_S` 墙钟预算，超预算时**带着当前最优草稿降级返回**并记 `REPAIR_BUDGET_EXCEEDED`，而不是丢掉已算出的结果。同时记录为什么**不做**通用 Tool Registry / FSM 框架（见 [ADR 0013](docs/adr/0013-explicit-stage-table-and-budget.md)）。

15. **[无人值守长跑：把「能跑」变成可核对的时间线](docs/soak-index.md)** —— 真实 `uvicorn` + `batch` 跑 120 分钟：134042 请求、0 丢写；同负载 4 worker 有 20 个 `ReadTimeout`（0.015%），1 worker 0 个。为了不把两次单跑当因果，新增交替 A/B（E29）：10 分钟 × 2 轮 × 1/4 worker，4 worker 两轮**都**出现 30s 级停顿（11 个超时、31 次 >5s，最大 30.0s），1 worker 两轮 0 次、最大 0.84s；因此 `deploy` 建议 `batch` 用 1 worker。长跑报告新增 P99.9 / 最大 / >1s / >5s，[docs/soak-index.md](docs/soak-index.md) 负责区分「当前结论」与「历史快照」。

16. **[鲁棒性：一份方案还能扛多久，以及要花钱还是花时间买](docs/robustness.md)** —— 校验器说「能执行」，不等于「延误十分钟也能执行」。这一块反解规则求**最小致命扰动**，每个 δ 必须带一个能让真校验器失败的见证（δ 通过、δ+1 必须失败），复现不了就标未复核、CLI 退出码 4。**这个结论在真实模型上也成立**：deepseek-v4.1-flash-1017 跑 20 例（¥1.97），硬通过 20/20、半径中位 **0**、零容错 **100%**、见证复核 20/20——「排满一天」不是 mock 的怪癖，是这类任务的性质（[real-robustness.md](docs/real-robustness.md)，E52 的预测被推翻）。五城实测：离线方案不重排的半径中位 **0 分钟**、结构上限 **15 分钟**，**零容错衔接 4/4**——规划器按构造没有余量。然后把它变成可购买：砍拍摄能买到 13 分钟（少拍 50 分钟，得分 0.943），多订 1 小时也能买到 13 分钟（同分 0.9425），**两种付法价格一样，选哪种该由客户决定**。离散维度另算：逐个关掉方案依赖的地点，西安的妆造棚是唯一的室内场地，闭馆即无解——「雨天备选」和主方案依赖同一个单点（[E35–E41](docs/experiments.md)）。69 例对照证明这个指标能动：100% 能买到 ≥5 分钟，得分中位只掉 0.0125（[robustness-lift.md](docs/robustness-lift.md)，第 41 道门禁）。

17. **[反事实场景树：十个事件下的稳健性 R](docs/counterfactual.md)** —— 界回答「最坏能扛多久」，蒙特卡洛回答「大概率能不能交付」，这里补上「具体哪个事件让它崩、修复器能不能在崩掉的世界里救回来」。转场延误、天气闭馆、排队、房间超时与设备故障共十个可复现场景，连续与离散通道分开；`R` 的原样值与修复后值、以及最脆弱假设都由 [evals/counterfactual_lab.py](evals/counterfactual_lab.py) 生成，`--check` 已接进门禁。

修错记录（症状/根因/修复/验证/防复发）统一放在 [docs/lessons.md](docs/lessons.md)；每次纠错当次补一条，不靠事后回忆。

## 架构与目录

```
shotplan/
├── src/shotplan/
│   ├── domain/        # 纯数据结构、规则与生成前可行性判定（零 I/O、零框架）
│   ├── knowledge/     # 人工整理的地点 / 风格知识库 + 检索工具
│   ├── agents/        # provider、版本化 prompt v1/v2、解析器、校验器
│   ├── pipeline.py    # 编排：可行性 → 检索 → 生成 → 解析 → 校验 → 修复
│   ├── tracing.py     # 耗时 / token / 成本 / 事件
│   ├── storage.py     # SQLite 运行历史（同步写 / 写后置队列两种策略）
│   ├── observability.py # 按 provider / prompt 版本聚合运行质量
│   ├── api.py         # 可选 FastAPI 层
│   ├── web/           # 无构建步骤的原生单页界面（随包发布）
│   └── cli.py         # 命令行入口
├── evals/             # 80 用例 + 320 盲测 brief、变异/挖掘/HTTP/对照实验、基准、基线
├── tests/             # 单元测试（数量用 pytest --collect-only 查，不在文档里写死）
└── docs/              # 架构、指标、35 份 ADR、运维；个人材料在 docs/portfolio/
```

核心引擎只用 Python 标准库；FastAPI / pytest / ruff 都是可选层。这个分层让「没有 key 也能完整跑通」成为设计，而不是妥协。

逐模块的职责与调用关系见 [architecture.md](docs/architecture.md)；线上出问题时的排查顺序见 [runbook.md](docs/runbook.md)；新增城市的抓取流程见 [ingest.md](docs/ingest.md)。

## 技术取舍（ADR）

| 编号 | 决策 | 一句话理由 |
| --- | --- | --- |
| [0001](docs/adr/0001-core-zero-dependency.md) | 核心域不依赖 pydantic / 任何框架 | 保证零门槛可运行，框架校验放在 API 边界 |
| [0002](docs/adr/0002-validator-outside-model.md) | 校验器不经过模型 | 质量定义必须稳定，才能跨模型、跨 prompt 比较 |
| [0003](docs/adr/0003-exact-retrieval-over-vectors.md) | 精确检索而非向量库 | 知识库小、约束需精确匹配、每条都要可引用 |
| [0004](docs/adr/0004-versioned-prompts.md) | prompt 视为代码，带版本与变更记录 | 质量退化要能归因到具体改动 |
| [0005](docs/adr/0005-no-frontend-framework.md) | 前端不用 React / 无构建步骤 | 把复杂度预算留给 Agent 逻辑 |
| [0006](docs/adr/0006-scoring-determinism.md) | 评分固定精度 + 精确求和 | 同一输入在 3.10–3.13 上必须逐位一致 |
| [0007](docs/adr/0007-feasibility-before-generation.md) | 可行性判定在生成之前 | 「能不能做」是算术问题，不该交给模型 |
| [0008](docs/adr/0008-fuzz-and-benchmark-gates.md) | 模糊测试与性能基准作为门禁 | 「不崩」和「不慢」必须是可判定的，不能靠人工 review |
| [0009](docs/adr/0009-gate-sensitivity.md) | 用变异测试验证门禁本身 | CI 全绿不等于检查有效；实测旧门禁漏掉 4/8 处校验端削弱 |
| [0010](docs/adr/0010-holdout-challenge-set.md) | 盲测挑战集独立存放 | 主集要能跨版本比较，泛化检验不该污染回归基线 |
| [0011](docs/adr/0011-controlled-experiment-over-inference.md) | 对照实验优先于归因推断 | 机制解释听起来合理，不等于做过干预；要能被证伪 |
| [0012](docs/adr/0012-write-behind-persistence.md) | 运行历史改为写后置队列 | 同步写库是最大开销，但「更快」不能以悄悄丢写为代价 |
| [0013](docs/adr/0013-explicit-stage-table-and-budget.md) | 用状态表描述流水线并加墙钟预算 | 图会漂移，次数上限不约束延迟 |
| [0014](docs/adr/0014-request-constraints-are-hard-rules.md) | `must_include` / `avoid` 进入硬规则 | 只当检索提示，模型可以绕过用户明确提出的条件 |
| [0015](docs/adr/0015-reproducible-run-trace.md) | trace 记录知识库与规则指纹 | 改了数据或规则后，历史分数必须仍能解释 |
| [0016](docs/adr/0016-source-refs-must-resolve.md) | 引用必须指向真实知识库条目 | 伪造溯源比没有溯源更糟 |
| [0017](docs/adr/0017-one-settings-object-per-run.md) | 一个请求只有一个 Settings 对象 | 两个配置对象会让 trace 解释不了实际发出的请求，评测结论无法迁移 |
| [0018](docs/adr/0018-derived-explanations.md) | 排期理由由知识库推导，不由模型自述 | 模型自述不可核对、增加 token，还会让同一方案的解释随采样漂移 |

ADR 只记「决定了什么」，[decisions.jsonl](docs/decisions.jsonl) 另外记「什么情况下该推翻它」。
这套记录本身的检查口径、豁免规则和已知盲区见 [kb.md](docs/kb.md)；换人接手先读 [HANDOFF.md](docs/HANDOFF.md)。

## 可选：接真实模型、启动界面、部署

```bash
cp .env.example .env
# 编辑 .env：SHOTPLAN_PROVIDER=openai_compatible 并填入 API key
python -m pip install -e ".[api,dev]"
python -m shotplan.cli serve          # 打开 http://127.0.0.1:8000
```

任何 OpenAI 兼容端点都可用（OpenAI、DeepSeek、本地 Ollama / vLLM）。不填 key 时全部功能仍可在 `mock` 模式下运行。

Docker：

```bash
docker compose up --build          # http://127.0.0.1:8000
```

容器以非 root 用户运行，运行历史保存在命名卷 `shotplan-data` 中。公开部署时至少设置 `SHOTPLAN_API_KEY` 与 `SHOTPLAN_RATE_LIMIT_PER_MINUTE`；`/api/plan` 与 `/api/runs*` 会受 key 保护，统计/配置接口保持公开以便 Web 面板继续可用。请求体默认上限 1MB（`SHOTPLAN_MAX_BODY_BYTES`）。

每个响应都带 `X-Request-ID`（客户端可传，非法值会被替换），日志里按 `request_id=... method=... path=... status=... duration_ms=...` 输出一行，429 / 503 的 JSON 与 `/api/plan` 的 `trace.config` 也带同一个 id。运行历史默认永久保留；设置 `SHOTPLAN_RETENTION_DAYS=N` 可在启动时清理超过 N 天的记录。CORS 默认关闭：自带界面与 API 同源，通配符只会扩大暴露面，独立前端需要显式白名单。

界面内置「规则 Agent / 对照基线」切换，可以直观看到同一份需求下，不可执行的方案被逐条标红；把预算改到 100 元则能看到结构化拒绝视图。

## 长期路线图

项目按数周到两个月的周期持续打磨，分五个阶段，每阶段都有可验证的产出。完整清单见 [docs/ROADMAP.md](docs/ROADMAP.md)：

- [x] 阶段 1：领域模型、知识库、校验器、离线 provider、CLI
- [x] 阶段 2：pipeline、trace、SQLite、API、Web 界面
- [x] 阶段 3：评测集、对照基线、自动报告、盲测挑战集、门禁有效性、真实 HTTP 压测、持久化对照实验与异步化、64 道 CI 门禁（快测试矩阵 + 重门禁单版本）
- [x] 阶段 4：真实模型已接 wujie-api；2026-11-27 完整 80 例一轮硬通过 **67/69（97.1%）**、均分 **0.9158**、首轮可用 63/69（91.3%）、总成本 **¥5.89**（[报告](docs/real-model-full-2026-11-27.md)）
- [ ] 阶段 5：可观测面板与英文 README 已完成；待在线 Demo 部署、简历与面试材料定稿

## 已知限制（写在前面，不藏）

- 知识库是人工整理的小样本，不是实时商家/票价数据；`docs/adr/0003` 解释了为什么这样选。
- 可行性下限（350 元 / 1.5 小时）来自静态知识库的理论计算，不含实时票价、闭馆、天气与档期。
- 离线 `good` provider 是**按规则写的确定性实现**，它代表当前规则下的上限参考。评测体系真正的压力测试，发生在接入真实模型（阶段 4）之后；现阶段 `naive` 对照组负责给出下限。
- 报告里的成本/延迟维度在离线模式下估算成本恒为 0，只验证可观测链路；真实模型已有 2026-11-16 全量 80 例与 2026-11-27 的 80 例/30 例样本；最新全量 67/69 硬通过、均分 0.9158、¥5.89，见 [80 例报告](docs/real-model-full-2026-11-27.md)。
- 支持可选的 API key、进程内限流与请求体大小限制（默认关闭）；没有用户系统、真实预约/支付，也没有多租户隔离。知识库目前覆盖 8 座城市（西安 / 洛阳 / 杭州 / 苏州 / 南京 / 北京 / 成都 / 开封），新增城市要同时补数据、用例与基线。
- 性能与并发数字都来自单机测量（并发 1/4/8、线程 vs 进程），不是生产环境 QPS；流水线本身是同步计算，API 通过线程池把它移出事件循环。
- 模糊测试证明「任意输入都不崩」，不证明「任意输入都有好方案」——质量仍由评测集负责。
- 20 处变异是人为挑选的，证明这几类回归会被发现，不等于「门禁万无一失」。
- 320 个盲测 brief 来自固定网格（组合多样性），不是真实客户 brief 分布；它们只证明判定链在未见组合上一致，同样不代表真实模型效果。
- 真实 HTTP 压测是单机 loopback、无 TLS / 反向代理 / 真实模型延迟的小样本；同一台机器两次运行 4 worker 的吞吐能差近一倍，所以这些数字只作量级参考，不是生产 QPS。
- 对照实验稳定复现的只有「同步写库是最大单项开销」；「写锁导致 4 worker 回落」依赖负载条件，另一批运行里该现象本身没复现，因此只作有条件的定性结论，不是普适规律。
- 异步写的收益是在**离线 mock provider** 下测的：服务本身很快，写库占比被放大；接真实模型后网络延迟会稀释这个比例。同机不同批次，关掉写库的加速比在 2.48×–11× 之间波动，所以只做同批相对比较。
- `async` 模式的持久性边界是「进程被 SIGKILL / 断电」：队列里未提交的行会丢。优雅退出会先排空；窗口有界且可测，但不是零。默认 `sync` 就是为了不悄悄改变这条承诺。
- 墙钟预算只能在节点之间检查。已经发出的 HTTP 请求不能被中断，仍受 `llm_timeout` 约束——硬中断需要 provider 层取消机制，当前没有。
- token 成本是估算值，只用于运行追踪，不是账单。

## 面试怎么讲

> 「我做了一个旅拍方案 Agent。核心不是调模型，而是先把『一份能执行的方案』写成 18 条可测试的规则（12 条硬约束 + 6 项软评分），再在生成之前判断需求到底可不可满足；生成之后用不经过模型的校验器打分，把报告反馈给模型做修复，并且拒绝接受更差的结果。为了让质量可比较，我建了 80 个用例、覆盖八座城市的主评测集（另加 12 条三城补盲），和一个故意犯错的对照 provider。更有意思的是我没有停在『80/80 全绿』：我给门禁本身做了变异测试，注入 20 处受控故障，发现旧门禁漏掉了 8 处『悄悄删掉一条校验规则』的改动——因为对照组方案太烂，少一条问题均分也不动。补上规则级覆盖后 20/20 全部拦截。我又从失败案例库聚类出 320 个主集没见过的组合做盲测，独立存放以免污染 v1–v6 基线。最后把服务真正跑起来压测，发现多 worker 反而变慢；我没有停在「听起来合理的解释」，而是加了个开关做开/关对照，验证写库是不是主因，并且允许实验给出「不确定」。另外用模糊测试保证任何垃圾输入都不会让服务崩。」

深挖问答（为什么不把判定交给模型、怎么处理幻觉、怎么定义指标、修复循环如何避免回归）见 [docs/portfolio/interview-notes.md](docs/portfolio/interview-notes.md)；现场可用的一页版在 [docs/portfolio/interview-onepager.md](docs/portfolio/interview-onepager.md)。

## 需要你本人动手的事

GitHub 建仓与推送已用本机已登录凭证完成；现在只剩**简历表述**（以及可选的 API key、部署账号）。分步手册见 [docs/portfolio/USER_TASKS.md](docs/portfolio/USER_TASKS.md)。

## License

MIT
