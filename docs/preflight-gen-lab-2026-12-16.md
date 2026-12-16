# 预检-生成一致性（2026-12-16）

> 由 `evals/preflight_gen_lab.py` 生成，不要手改；协商层或可行性变了重跑 `--write`。

## 结论

- 协商选项总数：**58**
- 预检与生成判定不一致：**0**
- 预检说可行、生成失败：**0**
- 预检说不可行、生成却成功：**0**

全部选项的预检判定与生成结果一致：`verified` 标注成立。

## 全量明细

| 城市 | 水位 | 来源 | 选项 | 预检 | 生成 | 一致 | 成本/预算 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| beijing | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| beijing | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| beijing | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| beijing | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 790/1500 |
| beijing | roomy | tradeoffs | 外景只保留 故宫（其余 7 个不去） | 可行 | 成功 | ✓ | 810/1500 |
| beijing | roomy | tradeoffs | 外景只保留 故宫 + 时长 7 小时 | 可行 | 成功 | ✓ | 810/1500 |
| chengdu | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| chengdu | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| chengdu | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| chengdu | tight | tradeoffs | 外景只保留 武侯祠（其余 7 个不去） | 可行 | 成功 | ✓ | 400/400 |
| chengdu | tight | tradeoffs | 外景只保留 武侯祠 + 时长 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| chengdu | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 800/1500 |
| chengdu | roomy | tradeoffs | 外景只保留 武侯祠（其余 7 个不去） | 可行 | 成功 | ✓ | 800/1500 |
| chengdu | roomy | tradeoffs | 外景只保留 武侯祠 + 时长 7 小时 | 可行 | 成功 | ✓ | 800/1500 |
| hangzhou | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| hangzhou | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| hangzhou | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| hangzhou | tight | tradeoffs | 外景只保留 西湖断桥（其余 5 个不去） | 可行 | 成功 | ✓ | 400/400 |
| hangzhou | tight | tradeoffs | 外景只保留 西湖断桥 + 时长 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| hangzhou | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 770/1500 |
| hangzhou | roomy | tradeoffs | 外景只保留 西湖断桥（其余 5 个不去） | 可行 | 成功 | ✓ | 750/1500 |
| hangzhou | roomy | tradeoffs | 外景只保留 西湖断桥 + 时长 7 小时 | 可行 | 成功 | ✓ | 750/1500 |
| kaifeng | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| kaifeng | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| kaifeng | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| kaifeng | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 833/1500 |
| kaifeng | roomy | tradeoffs | 外景只保留 清明上河园（其余 7 个不去） | 可行 | 成功 | ✓ | 870/1500 |
| kaifeng | roomy | tradeoffs | 外景只保留 清明上河园 + 时长 7 小时 | 可行 | 成功 | ✓ | 870/1500 |
| luoyang | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| luoyang | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| luoyang | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| luoyang | tight | tradeoffs | 外景只保留 洛邑古城（其余 4 个不去） | 可行 | 成功 | ✓ | 400/400 |
| luoyang | tight | tradeoffs | 外景只保留 洛邑古城 + 时长 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| luoyang | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 750/1500 |
| luoyang | roomy | tradeoffs | 外景只保留 洛邑古城（其余 4 个不去） | 可行 | 成功 | ✓ | 750/1500 |
| luoyang | roomy | tradeoffs | 外景只保留 洛邑古城 + 时长 7 小时 | 可行 | 成功 | ✓ | 750/1500 |
| nanjing | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| nanjing | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| nanjing | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| nanjing | tight | tradeoffs | 外景只保留 中华门瓮城（其余 5 个不去） | 可行 | 成功 | ✓ | 400/400 |
| nanjing | tight | tradeoffs | 外景只保留 中华门瓮城 + 时长 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| nanjing | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 770/1500 |
| nanjing | roomy | tradeoffs | 外景只保留 中华门瓮城（其余 5 个不去） | 可行 | 成功 | ✓ | 800/1500 |
| nanjing | roomy | tradeoffs | 外景只保留 中华门瓮城 + 时长 7 小时 | 可行 | 成功 | ✓ | 800/1500 |
| suzhou | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| suzhou | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| suzhou | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| suzhou | tight | tradeoffs | 外景只保留 平江路（其余 5 个不去） | 可行 | 成功 | ✓ | 400/400 |
| suzhou | tight | tradeoffs | 外景只保留 平江路 + 时长 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| suzhou | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 830/1500 |
| suzhou | roomy | tradeoffs | 外景只保留 平江路（其余 5 个不去） | 可行 | 成功 | ✓ | 750/1500 |
| suzhou | roomy | tradeoffs | 外景只保留 平江路 + 时长 7 小时 | 可行 | 成功 | ✓ | 750/1500 |
| xian | tight | headroom | 预算提高到 650 元（比最低成本多 300 元） | 可行 | 成功 | ✓ | 650/650 |
| xian | tight | headroom | 时长延长到 2.5 小时（比最低时长多 1 小时） | 可行 | 成功 | ✓ | 400/400 |
| xian | tight | tradeoffs | 时长延长到 3 小时 | 可行 | 成功 | ✓ | 400/400 |
| xian | roomy | tradeoffs | 时长延长到 7 小时 | 可行 | 成功 | ✓ | 750/1500 |
| xian | roomy | tradeoffs | 外景只保留 西安城墙（其余 6 个不去） | 可行 | 成功 | ✓ | 870/1500 |
| xian | roomy | tradeoffs | 外景只保留 西安城墙 + 时长 7 小时 | 可行 | 成功 | ✓ | 870/1500 |
