# 失败输入最小化（Delta Debugging）

> 由 `python -m evals.shrink_lab --write` 生成；`--check` 比对本文与实测。

模糊测试证明「任何输入都不会让系统崩」。但一旦真抓到崩溃，
原始 brief 往往 9 个字段全是垃圾；工程师需要知道哪个字段才是真凶。
本实验把 Zeller 的 delta debugging 接进来：把 brief 看成字段集合，
反复试「去掉哪一半仍失败」，收敛到 1-minimal。

## 失败来源（如实标注）

当前 fuzz 全绿，没有真实崩溃可归约。为得到确定、可复现、可判定的
失败样例，在 pipeline 边界注入受控故障：日期恰为 `2026-02-30` 时抛异常，
模拟 fuzz 抓到的契约违反。**这是测试夹具，不是产品缺陷**。
真实崩溃出现时，归约走同一条路径（`fails` 谓词可替换）。

## 结果

- 归约前字段数：**9**；归约后：**1**
- 责任字段：`date`
- 归约验证调用次数：**6**

| 检查 | 期望 | 结果 |
| --- | --- | --- |
| `single_culprit` | 成立 | 通过 |
| `one_minimal` | 成立 | 通过 |
| `still_fails` | 成立 | 通过 |
| `baseline_clean` | 成立 | 通过 |
| `negative_not_converged` | 成立 | 通过 |
| `calls_bounded` | 成立 | 通过 |

## 最小失败 brief（保留责任字段，其余回基线）

```json
{
  "city": "xian",
  "date": "2026-02-30",
  "hours": 6.0,
  "budget_cny": 1500,
  "party_size": 1,
  "styles": [
    "tang"
  ],
  "preferences": [],
  "must_include": [],
  "avoid": []
}
```

## 边界与不声称的事

- **1-minimal ≠ 全局最小**：保证「再删任一个字段就失败」，不声称是所有
  最小失败集里最小的一个。多字段组合失败时可能只找到其中一个。
- **test 必须确定性**：归约假设同一候选调用两次结果一致；本项目固定
  `MockProvider` 与种子，随机 provider 下不保证收敛。
- **不判断失败本身**：什么叫失败由 `fails` 谓词决定，本实验只做归约。
- 受控故障只覆盖「字段取特定值触发」这一类；字段缺失（fuzz 会删字段）
  是另一类变化，本实验不混在一起。
