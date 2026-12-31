# ADR 0037：精确最优 oracle 与 optimality gap 门禁

- 状态：已采纳（2027-01-01）
- 相关实验：E72（`evals/experiments.jsonl`）
- 证据：`docs/optimal-gap-lab-2027-01-01.md`

## 背景

静态 hard-pass 在 80 例主集上早已饱和（67/69 通过），继续往校验器里堆规则
只能证明「更严格」，不能证明「更好」。文献把这个盲区量得很清楚：

- COMPASS（arXiv:2510.07043）：LLM 旅行规划可行 70-90%，但只有 20-60% 接近
  可行最优——可行性饱和与最优性 gap 是两个不同的轴；
- TRIP-PAL（arXiv:2406.10196）：LLM 自建行程仅 14% 有效，效用差 1.19×；
- Stechly / LLM-Modulo（OpenReview 4O0v4s3IzY）：LLM 自评不可靠，必须配
  确定性验证器。

shotplan 缺的正是第一条轴上的度量：一个方案通过了校验器，但它离「存在过的
最好方案」有多远？

## 决策

1. **目标函数单一来源**：`MockProvider._combo_score` 的实现整体移到
   `src/shotplan/scoring.py::combo_score`，规划器的静态方法变成一行委托。
   oracle 与规划器必须用同一个函数打分——拿两个目标函数比出来的「gap」不是
   gap，是两种意见。
2. **精确最优 oracle**：`src/shotplan/oracle.py::solve_optimal` 用
   Held-Karp 子集 DP（纯标准库）在城市全部外景上求精确最优。硬约束全部进
   DP：预算（妆造 + 转场费 + 场景费 ≤ 预算）、`must_include`、`avoid`、
   预约时长（妆造 + KB 转场 + 每场景最短拍摄块 ≤ 可排窗口）、KB 转场下界。
   `MAX_LOCATIONS = 9`：2^9 × 9^2 状态，纯 Python 亚秒；真实城市 8-9 个外景
   永远到不了这个上界，到上界时报 `too_many_required_locations` 拒绝而
   不是近似。
3. **gap 口径**：`gap = oracle.score − planner.score`，同 brief 同目标。
   只在两侧都真的选了场景时测量——规划器退到纯影棚自拍（其最后手段）与
   oracle 的场景组合不是同一类方案，比了就是范畴错误（`studio_only_no_scene_comparison`）。
4. **门禁**：`evals/optimal_gap_lab.py --check` 进 `make gates` 第 65 道。
   不变量：oracle 分不得低于规划器（数学上必须，违反即 oracle 有 bug）、
   可测例数 ≥ 40、平均 gap ≤ 0.06、最大 gap ≤ 0.30（基线由首次 --write
   实测钉死：主集平均 0.0519 / 最大 0.2183，fuzz 平均 0.0308 / 中位数 0，
   83/300 例规划器已达精确最优）。

## 后果

- 仓库第一次有了「质量」的绝对值：gap=0 意味着规划器在该目标函数下不可
  改进；gap 大意味着存在一个 brief，规划器把时间/预算花在了次优场景组合上。
  实测最大 gap 0.2183（主集）与 0.2018（fuzz）就是改进清单。
- 目标的任何改动（调权重、换选点逻辑）都会让本门禁重新量一遍：gap 变大即
  声称「更差」，需要新证据才能翻绿。
- oracle 只建模硬约束与目标函数；软质量规则（拍摄块下限、光线落位、
  备选方案、溯源）不在其内——它们决定人偏好哪个方案，oracle 决定哪个方案
  在给定目标下最好。实验室两个数都报，防止混用。

## E73 后续：gap 反过来驱动规划器改进

E72 量出的 gap 不是终点，是改进清单：主集平均 0.0519、最大 0.2183。三处根因与修法：

1. **固定 `need = count - len(required)`**：只枚举「恰好 count 个场景」的组合，最优解
   可能更少场景。改为枚举 0..count 全基数、按共享目标排序，调用方取首个可行集；
2. **fits 失败时清空路线**：top-ranked 集装不下时钟就直接退到影棚自拍，扔掉了
   oracle 会选中的更小场景集。改为按 ranked 顺序回落，保住必去地点；
3. **目标函数看不见「场景覆盖」**：4.5 小时 brief 的精确最优是单个寺庙——分数上
   一个免费黄金场景打败任何多场景集，但产品上这是个薄交付。`combo_score` 新增
   `coverage` 项（hours ≥ 4 时权重 0.10 从 style 扣，短 brief 容量 1 不生效），
   两个消费者（规划器与 oracle）同步受益。

结果：主集 gap 0.0519 → 0.0002（64/65 例已达精确最优），fuzz 中位数保持 0。
顺带修了三处依赖旧规划器输出的测试（compare 收敛分支、recovery/execution 的
手搭超订夹具）与三条失效的 transfer 探针（P07-P09 改苏州/ming——原 xian/ming
brief 在新目标下 legit 单场景，单边收紧无从探起）。

## E75：oracle 引导修复提示（LLM+P 落地）

oracle 不只用来度量，还能喂给修复循环：`oracle_repair_hint(req, plan, kb)` 在方案场景集
偏离精确最优时生成一段中文提示，点名最优解组合与当前方案所选（pipeline 修复循环拼在
`build_repair_hint` 之后）。这是 LLM+P（arXiv:2304.11477）模式在 shotplan 的具体化：
求解器给答案、LLM 负责落地。离线规划器已坐在最优上，提示对它静默——确定性路径不受影响；
真实模型路径（修复提示本来就要读）拿到的是「哪个组合分最高」而不是只有校验器抱怨。

## 何时重访

- `MAX_LOCATIONS` 被真实城市触及（某城外景 > 9 或 must_include 堆叠）：
  Held-Karp 不再亚秒，需要换 OR-Tools/CP-SAT 或分层 DP，oracle 的「精确」
  两个字要重新论证。
- 目标函数加入路线相关项（当前 `combo_score` 与顺序无关，顺序只进转场
  可行性）：DP 状态要加顺序维度，复杂度翻倍。
- gap 基线被规划器改进压到 0 附近：把 `BASELINE_MEAN_GAP` 下调到新实测，
  并把「规划器已达精确最优」写成新的不变量。

## E76 真实模型 gap（2027-01-01）

文献（COMPASS：LLM 最优率 20-60%；TRIP-PAL：效用差 1.19×）问的是 LLM 规划器，
`--real` 把同一个问题搬到 shotplan 的真实模型上：`evals/real_model_lab --write`
顺带落盘交付方案（sidecar，不重跑不重付费），`optimal_gap_lab --real <sidecar>`
用同一个 oracle 打分。

实测（docs/real-model-gap.md）：30 例交付方案，19 例可测 gap，平均 0.0321，
最大 0.1011（C03 xian 单场景），7/19（37%）已达精确最优——落在 COMPASS 的
20-60% 区间内。最大改进机会 C03/C06：oracle 0.914/0.961 vs LLM 0.813/0.871，
都是西安——与城市分解里 xian 是规划器弱项一致。

sidecar 提交进仓库，第 66 道门禁 `--real ... --check` 从提交的 sidecar 复检，
真实模型 gap 因此成为可复现的 CI 产物，而不是一次性的花钱快照。

## E77 oracle 提示 A/B（2027-01-01，refuted）

E75 把 oracle 提示接进修复循环，文献（LLM+P）的前提是「求解器给答案、LLM 落地」。
双臂配对检验这个前提在 shotplan 的真实模型上是否成立：同一批 20 例分层用例、
`--repeat 3`（temperature 0.2），有提示/无提示各跑一遍，每例每侧取三次均值，
配对 t 检验跨用例分离提示效应与模型随机性（单次 A/B 的场景集 12/30 发散，
配对重复才是有效对照）。

结果（docs/gap-ab.md）：16 例配对，有提示平均 gap 0.0438，无提示 0.0405，
配对差 +0.0033，t=0.66——**不显著**。oracle 提示不改善真实模型的场景选择：
gap 不是「不知道哪个组合最优」造成的，是模型没有可靠地照做，或 gap 由
场景集之外的因素（逐块时长分配、时间窗）驱动。

对 roadmap 的含义：LLM+P 在 shotplan 上的价值不在「提示里塞最优解」（模型
不听），而在「最优解当门禁」（oracle>=planner 不变量已进 CI）。下一步若再
做 LLM+P，提示要进生成 prompt（不是修复提示），或改成硬约束注入。

## E78 gap 归因（2027-01-01，confirmed）

把真实模型 gap 按「场景集是否与 oracle 精确最优相同」分成两类：
场景相同但仍有 gap → 时长分配/时间窗驱动；场景不同 → 场景选择驱动。

实测（docs/real-model-gap.md）：场景集与最优相同的 6 例 gap 全部 0.0000；
不同的 13 例平均 0.0469、最大 0.1011。**gap 完全由场景选择驱动，
时长分配零贡献**——LLM 一旦选对场景集，分数就等于 oracle。

与 E77 互证：修复提示不改变场景选择（E77 阴性），场景选择是 LLM 的
失效点，gap 的唯一来源。LLM+P 的正确落法是把最优场景集作为硬约束注入
生成 prompt（生成期改选择），而不是修复期提醒——这是下一步的实验方向。
