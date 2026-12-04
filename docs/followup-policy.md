# 追问策略：rules / hybrid / model / shadow

`SHOTPLAN_FOLLOWUP_POLICY` 决定谁来回一个追问轮次。**默认 `rules`**。

## 四种策略

| 策略 | 谁回答 | 模型调用 | 实测（v5 / v6 冻结集） |
| --- | --- | --- | --- |
| `rules` | 确定性快路径 | 0 | 58/60 · 55/60 |
| `hybrid` | 快路径，拒答或有歧义才调模型 | ~20–25 次/60 | 58/60 · 56/60 |
| `model` | 模型提案 → 编译器 → 约束图 | 60 次/60 | **60/60 · 59/60** |
| `shadow` | 快路径回答，同时算模型并记录差异 | 60 次/60 | 行为等同 `rules` |

## 为什么默认不是 model

`model` 在两套冻结集上都是最高分、且零回归，但它每题约 **4 秒**并有 token 成本；
`rules` 是亚秒级且免费。对一个“改表单”的交互来说，4 秒是能感知的延迟。

结论：**证据支持 model，产品默认仍保守**。这不是技术判断，是等待成本的判断。

## shadow 是切换前的最后一步

`shadow` 用 `rules` 回答，同时跑一遍模型，把两边的字段差异写进 JSONL：

```bash
SHOTPLAN_FOLLOWUP_POLICY=shadow
SHOTPLAN_FOLLOWUP_SHADOW_PATH=var/shadow-followup.jsonl
```

每行包含 `text`、`previous`、`rules`、`model_followup`、`diff`（只列不一致的字段）、
`notes`。收集 100–200 条真实对话后，用 `diff.agree` 的比例判断：

- 分歧率很低 → 说明 rules 够用，不必为 4s 付费；
- 分歧里 model 更对的比例高 → 有理由切 `model`；
- 分歧集中在少数说法 → 把这些说法补进规则，比切模型便宜。

## 接口行为

`POST /api/followup` 现在返回三个策略字段：

```json
{ "policy": "rules", "used_model": false, "policy_notes": ["..."] }
```

- `policy` 是**实际生效**的策略，可能因“未配置模型”而降级；
- `used_model` 表示这一轮是否真的调了模型；
- `shadow` 策略额外返回 `shadow_diff`，便于前端或调试直接看到分歧；
- `policy_notes` 记录降级原因，例如 `policy=shadow 但未配置模型，已退回 rules`。

## 代码位置

- `src/shotplan/followup_policy.py`：策略分派，`apply_policy()` 是唯一入口；
- `src/shotplan/followup_hybrid.py`：混合策略；
- `src/shotplan/ir/agent.py`：模型提案 → 编译器链路；
- 测试：`tests/test_followup_policy.py`（6 条）与 `tests/test_api.py`（端点 2 条）。

## 切换判据（不是分数，而是“分歧时谁对”）

总分高 2 分不足以改默认；真正的问题是：**当两边给出不同答案时，谁更常对？**

`python -m evals.policy_decision --from-ab <json...>` 直接算这个：

```python
switch_recommended = model_ok > rules_ok and not rules_wins
```

即：模型必须**严格更常对**，且**一例都不能输掉规则已经做对的**。平局也保留免费路径。

### 三套冻结集的决策表

| 冻结集 | 规则 | 模型 | 模型赢 | 规则赢 | 分歧时模型正确率 | 建议切换 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| v4 | 52 | 54 | 6 | **4** | 60% | **否** |
| v5 | 58 | 60 | 2 | 0 | 100% | 是 |
| v6 | 55 | 59 | 4 | 0 | 100% | 是 |
| v7 | **60** | 59 | 0 | 1 | 0% | **否（规则反超）** |

转折点很清楚：v4 的 4 次“规则赢”全部是模型自己做算术算错（把“省下三百”给成
1200/unresolved/1700）。把算术交给编译器 `delta` 算子之后，v5、v6 再没出现规则赢。

### shadow 日志同样能算这张表

```bash
SHOTPLAN_FOLLOWUP_POLICY=shadow
SHOTPLAN_FOLLOWUP_SHADOW_PATH=var/shadow-followup.jsonl
python -m evals.policy_decision --from-shadow var/shadow-followup.jsonl
```

输出 `agreement_rate`、`disagreements`、`recognised_gap`（一边识别一边拒答的次数）、
以及按字段排序的分歧频次。分歧集中在少数说法时，补规则比切模型便宜。
