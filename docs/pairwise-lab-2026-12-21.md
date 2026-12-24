# 组合交互一致性（2026-12-21）

> 由 `evals/pairwise_lab.py` 生成，不要手改；请求因子或规划器变了重跑 `--write`。

## 结论

- 因子：city × style × hours × budget × avoid × must_include
- pair 需求数：**207**
- 覆盖 case 数：**42**（seed=42，确定性贪心）
- 预检与生成不一致：**0**
- 修复器档位：`max_repairs=0`（与发现条件一致，最严格）

全部 case 的预检判定与生成结果一致：两两因子交互不破坏 `verified` 契约。

## 全量明细

| 城市 | 风格 | 时长 | 预算 | avoid | must | 预检 | 生成 | 一致 | 成本 |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | ---: |
| chengdu | tang | 6 | 800 | — | — | 可行 | 成功 | ✓ | 800 |
| kaifeng | republic | 4 | 1500 | avoid_free | must_paid | 可行 | 成功 | ✓ | 770 |
| luoyang | weijin | 2 | 400 | — | must_paid | 不可行 | 失败 | ✓ | 0 |
| suzhou | ming | 6 | 400 | avoid_free | — | 可行 | 成功 | ✓ | 400 |
| hangzhou | song | 2 | 1500 | — | — | 可行 | 成功 | ✓ | 700 |
| nanjing | song | 4 | 800 | avoid_free | must_paid | 可行 | 成功 | ✓ | 750 |
| xian | ming | 4 | 1500 | — | — | 可行 | 成功 | ✓ | 750 |
| beijing | tang | 4 | 400 | avoid_free | must_paid | 不可行 | 失败 | ✓ | 0 |
| beijing | republic | 2 | 800 | — | — | 可行 | 成功 | ✓ | 650 |
| luoyang | weijin | 6 | 1500 | avoid_free | — | 可行 | 成功 | ✓ | 790 |
| xian | ming | 2 | 800 | avoid_free | must_paid | 可行 | 成功 | ✓ | 800 |
| kaifeng | song | 6 | 400 | — | — | 可行 | 成功 | ✓ | 400 |
| nanjing | tang | 2 | 1500 | — | — | 可行 | 成功 | ✓ | 770 |
| hangzhou | republic | 6 | 400 | — | must_paid | 不可行 | 失败 | ✓ | 0 |
| hangzhou | weijin | 4 | 800 | avoid_free | must_paid | 可行 | 成功 | ✓ | 790 |
| chengdu | ming | 2 | 1500 | avoid_free | must_paid | 可行 | 成功 | ✓ | 800 |
| suzhou | tang | 2 | 1500 | — | must_paid | 可行 | 成功 | ✓ | 820 |
| kaifeng | ming | 2 | 800 | — | — | 可行 | 成功 | ✓ | 788 |
| luoyang | republic | 4 | 800 | — | — | 可行 | 成功 | ✓ | 710 |
| suzhou | song | 4 | 800 | avoid_free | must_paid | 可行 | 成功 | ✓ | 770 |
| beijing | weijin | 6 | 1500 | — | must_paid | 可行 | 成功 | ✓ | 800 |
| nanjing | ming | 6 | 400 | avoid_free | must_paid | 可行 | 成功 | ✓ | 400 |
| xian | song | 6 | 400 | avoid_free | — | 可行 | 成功 | ✓ | 400 |
| chengdu | song | 4 | 400 | — | — | 可行 | 成功 | ✓ | 400 |
| chengdu | republic | 4 | 1500 | — | — | 可行 | 成功 | ✓ | 650 |
| xian | republic | 4 | 400 | avoid_free | must_paid | 不可行 | 失败 | ✓ | 0 |
| hangzhou | tang | 2 | 800 | — | — | 可行 | 成功 | ✓ | 770 |
| chengdu | weijin | 2 | 400 | — | must_paid | 可行 | 成功 | ✓ | 400 |
| beijing | ming | 4 | 800 | — | — | 可行 | 成功 | ✓ | 752 |
| beijing | song | 4 | 400 | — | must_paid | 不可行 | 失败 | ✓ | 0 |
| luoyang | song | 4 | 1500 | — | must_paid | 可行 | 成功 | ✓ | 820 |
| hangzhou | ming | 6 | 1500 | — | must_paid | 可行 | 成功 | ✓ | 830 |
| kaifeng | tang | 6 | 1500 | avoid_free | — | 可行 | 成功 | ✓ | 833 |
| luoyang | tang | 4 | 1500 | — | must_paid | 可行 | 成功 | ✓ | 870 |
| luoyang | ming | 6 | 400 | avoid_free | must_paid | 不可行 | 失败 | ✓ | 0 |
| xian | tang | 4 | 400 | — | must_paid | 不可行 | 失败 | ✓ | 0 |
| xian | weijin | 6 | 400 | avoid_free | — | 可行 | 成功 | ✓ | 400 |
| suzhou | republic | 4 | 800 | — | — | 可行 | 成功 | ✓ | 650 |
| kaifeng | weijin | 6 | 400 | — | must_paid | 不可行 | 失败 | ✓ | 0 |
| nanjing | weijin | 4 | 800 | — | must_paid | 可行 | 成功 | ✓ | 780 |
| suzhou | weijin | 4 | 800 | avoid_free | must_paid | 可行 | 成功 | ✓ | 800 |
| nanjing | republic | 2 | 1500 | avoid_free | must_paid | 可行 | 成功 | ✓ | 700 |
