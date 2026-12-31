# oracle 自证：Held-Karp 与全子集穷举一致（E81）

ADR 0037 的「何时重访」写着：换 OR-Tools/CP-SAT 时 oracle 的「精确」两个字
要重新论证。在引入新依赖之前，先用零依赖的独立路径自证：**全子集穷举**
与 Held-Karp DP 必须选出同一场景集、同一分数。

## 方法

`tests/test_optimal_gap.py::test_oracle_matches_exhaustive_enumeration`：

- 城市 xian / suzhou，各取前 12 个场景（2^12 = 4096 子集）；
- 可行性平凡化（无 must/avoid、预算高于一切、12h 高于一切），两侧只共享
  目标函数（`shotplan.scoring.combo_score`）与转场时间界——穷举与 DP
  没有共享代码路径；
- 穷举遍历全部基数（0..12）的全部组合，保留可行最高分；
- 断言 DP 的分数与场景集和穷举一致（容差 1e-6）。

## 结果

xian、suzhou 两侧均通过：DP 与穷举选出同一场景集、分数一致。Held-Karp
的状态机（按 (bitmask, last) 递推）与独立穷举（全组合扫描）在两座城市上
收敛到同一最优——oracle 的「精确最优」承诺现在有两条独立代码路径的背书。

## 边界

穷举只覆盖可行性平凡化的 brief（预算/时长宽松）。带 must_include/avoid/
预算紧约束的组合搜索由 DP 承担，其正确性由上述一致性 + gap 实验室的
oracle≥planner 不变量（违反即退出码 1）共同把关。
