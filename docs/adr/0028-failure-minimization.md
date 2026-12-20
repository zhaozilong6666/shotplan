# ADR 0028 · 失败输入要能缩到责任字段：delta debugging 的 1-minimal 归约

- 状态：已采纳
- 日期：2026-12-20
- 相关：[failure-minimization.md](../failure-minimization.md)、[adr/0027-metamorphic-testing.md](0027-metamorphic-testing.md)、[fuzz-report.md](../fuzz-report.md)

## 背景

`evals/fuzz.py` 证明「任何输入都不会让规划器崩」：300 个变异 brief 全部返回结构化结果。
但这条保证有个运维盲区——**一旦某天真的抓到崩溃**，拿到的输入往往 9 个字段全是垃圾：
非法的城市、NaN 预算、emoji 洪泛、反向约束混在一起。工程师面对这样一份 brief，
无法一眼判断哪个字段才是真凶，复现和修复都被噪音拖慢。

项目已有「鲁棒半径」（最小致命扰动）变质测试（ADR 0027）和预检-生成一致性门禁
（ADR 0024），但它们都不回答这个问题：前者量的是单个合法输入的扰动边界，后者查的是
预检与生成是否一致。缺的是**把一份失败输入归约到最小责任集**的能力。

## 决策

引入 Zeller 的 delta debugging，做成纯函数模块 `src/shotplan/failure_minimize.py`：

- `ddmin(components, test)`：把输入看成组件集合，从 n=2 起反复试「去掉哪一半仍失败」
  和「只留哪一半仍失败」，收敛到 **1-minimal**——再删任一个组件都不再失败。
- `minimize_brief(failing, baseline, fails)`：brief 特化，保留字段取失败值、其余回基线，
  把「字段取基线值」和「字段不存在」区分开（后者是 fuzz 的另一种变异）。
- `is_one_minimal(...)`：独立复验，不依赖归约自身的 probe，让门禁有不走同一路径的判定。

关键设计取舍：

1. **纯 stdlib、零 pipeline 依赖**。归约算法不 import `pipeline`/provider/知识库，
   可以在无 provider 环境下单测，也能被任何「失败判定」复用。
2. **1-minimal ≠ 全局最小**。只保证「再删一个就失败」，不声称是所有最小失败集里最小的。
   这是 delta debugging 的标准语义，写进报告边界，不做过度承诺。
3. **失败定义交给调用方**。`fails` 谓词决定什么叫失败（crash / 不可序列化 / 特定拒绝码），
   归约模块不判断失败本身，避免把领域语义焊死进通用算法。
4. **受控故障作为夹具，如实标注**。当前 fuzz 全绿，没有真实崩溃可归约。实验在 pipeline
   边界注入一个确定性故障（非法日期到达 planner 就抛异常）来得到可复现的失败样例；
   报告明确写「测试夹具，不是产品缺陷」。真实崩溃出现时走同一条归约路径。

## 为什么不复用现有的鲁棒/变质设施

鲁棒半径从**一个合法 brief** 出发找**最小的连续扰动**（δ 到 δ+1 之间翻转），输入空间是
一维的、语义是「放宽到什么程度会坏」。delta debugging 从**一个失败 brief** 出发找
**最小的责任字段集**，输入空间是字段的子集格、语义是「哪个字段是真凶」。两者方向相反、
判定对象不同，强行合并会让任一方都变复杂。分开实现、共同组成「可诊断性」 toolkit。

## 这个决策靠什么维持

- `tests/test_failure_minimize.py`（9 项）：单责任字段收敛、双必需字段、非失败输入返回
  未收敛、空输入、顺序稳定、归约历史、1-minimal 判定、brief 特化、缺字段报错。
- `tests/test_shrink_lab.py`（2 项）：门禁变异验证——把归约换成「原样返回」时
  `single_culprit`/`one_minimal` 必须报红、负对照仍绿；真实归约下全绿。
- `evals/shrink_lab.py`（`make gates` 第 59 道）：受控故障下 9→1 字段、6 次验证调用、
  6/6 检查通过，`--check` 比对 `docs/failure-minimization.md`。

## 什么情况下要重读这个决定

- fuzz 抓到真实崩溃且失败不是「单字段取值触发」型（例如字段组合、字段缺失、并发），
  需要重新定义 `fails` 谓词与组件划分；
- provider 换成真实模型、同一 brief 输出不再确定，`test` 的纯函数前提被破坏，
  ddmin 的收敛性失去意义；
- 出现「1-minimal 集合仍太大、需要真正的最小命中集（MUS）」的需求，那要用不同的
  算法（如 MARCO / 穷举），本决策的 1-minimal 语义不够。
