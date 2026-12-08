# Agent 的决策表

命令：`python -m evals.agent_lab --write` ｜ 由代码生成，请勿手改

## 为什么单独测决策

流水线的六段顺序是写死的：preflight → retrieve → generate → parse → validate → repair。
它算得对，但它不**决定**任何事。agent 与它的差别是：面对同一句话，先判断现在该做什么。

| 动作 | 什么时候 |
| --- | --- |
| `ask` | 关键信息是猜的（城市、时长没说到），猜错整份方案作废 |
| `negotiate` | 按这个需求做不出可执行方案，生成只是浪费 |
| `plan` | 信息齐全且需求可行 |
| `deliver` | 做出来了且硬约束全过 |
| `stop` | 做出来了但修复用尽仍不合格——交出去就是骗人 |

## 结果

| 用例 | 输入 | 回答 | 动作 | 结局 | 期望 | 通过 |
| --- | --- | --- | --- | --- | --- | --- |
| A01 | 想拍汉服 | — | ask | needs_input | ask / needs_input | 是 |
| A02 | 想去西安拍汉服 | — | ask | needs_input | ask / needs_input | 是 |
| A03 | 想拍汉服，6 小时 | — | ask | needs_input | ask / needs_input | 是 |
| A04 | 想去西安拍汉服 | hours=6 | plan → deliver | delivered | plan → deliver / delivered | 是 |
| A05 | 10月4日去西安拍唐制，6小时，预算1500 | — | plan → deliver | delivered | plan → deliver / delivered | 是 |
| A06 | 10月4日去西安拍汉服，6小时，预算100 | — | negotiate | infeasible | negotiate / infeasible | 是 |

## 判定

**通过**：6/6 条决策与写死的期望一致。

## 每一条为什么这么定

- **A01**：城市和时长都没说，猜哪个都会让方案骨架变形
- **A02**：城市说到了，时长没说——时长决定能去几个地方
- **A03**：时长说到了，城市没说——默认西安是 to-do，不是答案
- **A04**：追问得到回答后继续推进，而不是重新解析一遍
- **A05**：信息齐全且可行，直接做
- **A06**：预算低于理论下限，生成只会浪费一次调用

## 不说明什么

- 不说明决策器是最优的：它是规则的、确定的、可测的基线。换成模型只需要替换 `decide`，
  动作集与判定不变——但模型版必须先在这张表上跑通。
- 不说明「问」在真实对话里够礼貌：这里只管该不该问，不管怎么措辞。
