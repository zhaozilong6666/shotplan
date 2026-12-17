# 修错记录（错题本）

> 规则：**发现错误 → 当次改动内写一条记录 → 补测试或可核对证据 → 更新 CHANGELOG**。
> 记录不写“下次注意”，只写可执行的动作。编号按发现顺序，不按严重程度。

## 索引

| 编号 | 日期 | 一句话 | 状态 |
| --- | --- | --- | --- |
| L001 | 2026-11-24 | 强杀长跑留下 789MB 临时库，四小时数据只存了计数 | 已修 |
| L002 | 2026-11-24 | ICS 只有 `TZID`，没有 `VTIMEZONE` | 已修 |
| L003 | 2026-11-24 | 长跑状态每 30 秒做全表聚合，测量工具干扰写路径 | 已修 |
| L004 | 2026-11-24 | `make soak` 默认 4 worker，与 E29 结论矛盾 | 已修 |
| L005 | 2026-11-24 | 16 分钟“服务卡死”实际是 Windows 系统睡眠 | 已修 |
| L006 | 2026-11-24 | README 写“十四份材料”，实际列了十五份 | 已修 |
| L007 | 2026-11-26 | 单写者 sidecar 没有消除 4 worker 尾延迟，写竞争不是唯一原因 | 已记录 |
| L008 | 2026-11-26 | `off` 模式把 25,962 个成功请求算成“丢写” | 已修 |
| L009 | 2026-11-26 | 把 httpx keep-alive 复用造成的超时当成服务端尾延迟 | 已修 |
| L010 | 2026-11-26 | 30s 请求里 pipeline 只有 2ms，之前缺少分段才反复猜根因 | 已记录 |
| L012 | 2026-11-26 | 分段算平后，30s 不在任何应用段内，持久化被推翻 | 已记录 |
| L013 | 2026-11-27 | 30s 在 `rate_limit` 的 `call_next` 里，端点各段只有 45ms | 已记录 |
| L014 | 2026-11-27 | 换纯 ASGI 中间件仍有 30s，BaseHTTPMiddleware 也不是根因 | 已记录 |
| L015 | 2026-11-27 | 根因是 uvicorn 共享 accept socket；独立端口 25,001 请求 0 错误 | 已定位 |
| L016 | 2026-11-27 | pytest 全绿但 ruff/mypy 失败，CI 会被拒 | 已修 |
| L017 | 2026-11-27 | README/作品集仍写 653 测试、93.15% 覆盖率，实际 662/91.50% | 已修 |
| L018 | 2026-11-27 | 部署文档说 `make soak` 默认 4 worker，实际已是 1 worker；async 行掉到表格外 | 已修 |
| L019 | 2026-11-27 | 汇总文件命名蹭了 `real-model` 前缀，被快照门禁当成第 9 份快照 | 已修 |
| L020 | 2026-11-28 | 默认持久化三处不一致，unit 还建议 sync 时开 4 worker | 已修 |
| L021 | 2026-11-30 | 交互演示 `data.js` 带随机 request_id，每次构建都漂移 | 已修 |
| L011 | 2026-11-26 | 以为 30s 卡在 commit，writer 内部却没有任何 >1s 日志 | 已记录 |
| L022 | 2026-12-15 | 记忆探针第一版把「回指提问」当缺口，算出 27.7% | 已修 |
| L023 | 2026-12-16 | 行尾 CRLF 让 `git status` 报 192 个改动，`git diff` 只有 35 个 | 已修 |
| L024 | 2026-12-16 | 报告按未跟踪语料生成，提交那一刻就过期，本地绿 CI 红 | 已修 |

## L001 · 强杀长跑留下临时库

- **症状**：`D:/WorkBuddy/temp` 多出 789MB `shotplan-soak-*`；四小时运行只有 live 计数，没有完整报告。
- **根因**：`TemporaryDirectory` 依赖正常退出清理；进程被 `TaskStop` 强杀时 `finally` 不执行。
- **修复**：从残留 SQLite 补算服务端分位（164,956 行、P99.9 5.09ms），删除库；`soak` 启动时按 `soak.pid` 清理死进程目录，无 PID 的目录超过 12 小时才删。
- **验证**：`docs/soak-partial-4h24.md`；短跑结束后无残留目录。
- **防复发**：长跑启动写 PID；强杀后下一次启动自动回收；手工清理入口写进本文。

## L002 · ICS 缺 VTIMEZONE

- **症状**：导出只有 `DTSTART;TZID=Asia/Shanghai`，严格日历客户端可能拒绝或按错误时区解析。
- **根因**：只考虑了宽松解析器；`TZID` 引用没有自带时区定义。
- **修复**：加入 `VTIMEZONE`（`+0800`，无夏令时），保留 `TZID`。
- **验证**：`tests/test_export.py` 断言 `BEGIN:VTIMEZONE`、`TZID`、`TZOFFSETTO:+0800`。
- **防复发**：导出格式变更必须同时更新结构测试，不依赖某个客户端碰巧能读。

## L003 · 长跑状态的全表聚合

- **症状**：`soak` 每 30 秒调用 `RunStore.summary()`，在 16 万行时做多次全表聚合。
- **根因**：实时状态只需要行数，却复用了给面板用的重量级统计。
- **修复**：新增 `RunStore.count()`，状态和结束统计改用 `COUNT(*)`。
- **验证**：`tests/test_storage.py` 断言 `count()` 与 `summary()["total_runs"]` 一致。
- **防复发**：测量工具自身的 SQL 开销要按“被测路径”对待，状态查询不跑聚合。

## L004 · soak 默认与实验结论矛盾

- **症状**：E29 已证明 `batch` 下 2 worker 起出现 30s 尾延迟，`make soak` 仍默认 4 worker。
- **根因**：改了部署建议，没有同步默认入口。
- **修复**：`make soak` / `soak.py` 默认 1 worker；`docs/soak-index.md` 旧 4 worker 报告标为历史基线。
- **验证**：新默认 30 分钟 1154/1154、0 慢请求。
- **防复发**：默认值变更必须同时改 Makefile、argparse 默认、索引和部署文档，四处缺一不可。

## L005 · 系统睡眠伪装成服务卡死

- **症状**：高强度长跑第 7 分钟到第 23 分钟没有任何采样，看起来像服务冻住。
- **根因**：Windows 进入睡眠，进程被挂起；事件日志有 Kernel-Power 会话切换。
- **修复**：`soak` 在 Windows 调用 `SetThreadExecutionState` 阻止系统睡眠（不阻止关机）。
- **验证**：后续 120 分钟运行无时间空档。
- **防复发**：先查 OS 事件日志，再怀疑应用；长跑默认 keep-awake。

## L006 · README 材料数量写错

- **症状**：标题写“十四份可核查的材料”，正文列了 15 项。
- **根因**：新增第 15 项时只加列表，没有改标题和作品集文案。
- **修复**：README 改为“十五份”，作品集一页纸同步为 15 份。
- **验证**：人工核对 1–15 编号连续；`doc-claims` 通过。
- **防复发**：新增/删除材料时把“数量”当作一个字段一起改，不靠记忆。

## L007 · 单写者 sidecar 的否定结果

- **症状**：4 worker + 单写者 sidecar 仍出现 11 次 `ReadTimeout`/30 分钟，最大 30s；1 worker + 同 sidecar 0 错误、最大 512ms。
- **根因（假设被推翻）**：此前把多 worker 尾延迟主要归因于多进程 SQLite 写竞争；把写者收敛到一个进程后，4 worker 的尾延迟仍在，说明写竞争不是唯一原因。
- **修复**：不把 sidecar 设为默认；默认仍是 `batch + 1 worker`；sidecar 保留为可选实验。
- **验证**：`docs/single-writer.md`；4 worker 30,650 请求/11 错误，1 worker 11,957/0 错误。
- **防复发**：架构变更必须做“改前/改后 + 1/4 worker”对照，不能只验证新组件在单 worker 下干净就宣布解决。

## L008 · `off` 模式把成功请求算成丢写

- **症状**：4 worker、`off`、20 分钟的 soak 报告写“丢写 25,962”，恰好等于全部成功请求。
- **根因**：`lost = max(0, ok - rows)` 假设所有模式都落库；`off` 模式 `rows=0` 是预期行为，不是丢写。
- **修复**：`lost` 在 `off` 模式固定为 0；报告显示“—（off 不落库）”，不冒充 0 丢写。
- **验证**：重生成 `docs/soak-off-4w-20m.md`，丢写行显示“—（off 不落库）”。
- **防复发**：指标公式必须写明前置条件；`rows=0` 在 `off` 下是契约，不是异常。

## L009 · keep-alive 复用伪装成服务端尾延迟

- **症状**：4 worker、`off`、带 keep-alive 的 20 分钟出现 4 次 30s 超时；禁用连接复用后同样配置 0 错误、最大 271ms。
- **根因**：soak 所有线程共享一个 `httpx.Client`，连接复用到 4 个 worker；陈旧/半关闭连接把客户端等待放大成 30s，服务端中间件却记录不到 >1s 的请求。
- **修复**：soak 增加 `--no-keepalive`；诊断时把“客户端连接复用”作为控制变量，不和服务端尾延迟混在一起。
- **验证**：`off` + `--no-keepalive` 13,449/13,449，0 错误；`batch` + `--no-keepalive` 仍有 4 次超时，说明持久化路径还有独立问题。
- **防复发**：任何“服务端慢”的结论，先看服务端 `X-Server-Duration-Ms`/慢日志；没有服务端慢记录就不要归因于应用。

## L010 · 分段前把 30s 的剩余时间都算成 store.save

- **症状**：4 worker + batch 的慢请求服务端总耗时 30,352ms，但同一个请求的 `pipeline_ms` 只有 2.2ms。
- **根因**：没有在响应里带分段耗时，之前只能从总时长猜是 SQLite、uvicorn 还是客户端；当时把剩余时间归给 `store.save`；后续分段证明这个归因也不成立。
- **修复**：`/api/plan` 返回 `X-Pipeline-Duration-Ms`，慢日志同时记录总耗时和 pipeline 耗时。
- **验证**：30 分钟复现里两个慢请求分别为 30,352ms / pipeline 2.2ms、30,268ms / pipeline 0.5ms；后来补全 body/queue/persist/post 分段，剩余时间不在 `store.save`。
- **防复发**：延迟问题先加分段，再谈归因；总耗时不能定位到具体阶段。

## L011 · 没有 `_write` 慢日志不等于 commit 没问题

- **症状**：4 worker + batch 的 30s 请求，pipeline 只有 2.2ms；给 `RunWriter` 加 queue_wait/write_ms 后，20 分钟 4 个错误没有产生任何 >1s 的 `_write` 日志。
- **根因**：慢请求卡在写者线程开始执行之前（队列等待、线程调度或进程暂停），而不是 `save_rows`/commit 内部；之前的“写锁”假设过粗。
- **修复**：记录 `queue_wait_ms_max` / `write_ms_max` / `slow_events`，并在 `SHOTPLAN_WRITER_LOG` 写慢批次；下一步加入队 watchdog。
- **验证**：20 分钟 4 worker 的错误全部没有 writer 慢日志；同一批请求行仍全部落库。
- **防复发**：没有某一段的慢日志，只能证明“不在这段”，不能证明“就是下一段”；继续加观测点，不用猜测填空。

## L012 · 分段算平后，30s 不在任何应用段内

- **症状**：三个 30.3s 级慢请求，body/queue/pipeline/sink/persist/post 各段合计只有约 26–49ms，剩余约 30.2s 没有归属。
- **根因**：之前只测了 pipeline 和 persist，把“总时长减去已知段”直接归给下一个猜测（先是 SQLite，再是 writer 队列）；没有把端点前/ASGI 中间件也纳入分段。
- **修复**：响应头增加 `X-Body-Duration-Ms`、`X-Queue-Duration-Ms`、`X-Persist-Duration-Ms`、`X-Post-Duration-Ms`；慢日志同时记录全部段。
- **验证**：`docs/single-writer.md` 的分段总账；持久化、SQLite、writer 队列均被排除。
- **防复发**：总时长必须能被各段加平；加不平就继续加观测点，不能把差额归给下一个假设。

## L013 · 30s 在 BaseHTTPMiddleware 的 `call_next` 里

- **症状**：慢请求 `duration_ms` 30,265ms，`pre_endpoint_ms` 1.6ms，端点 body/queue/pipeline/sink/persist/post 合计约 45ms，但 `rate_limit_ms` 30,264ms。
- **根因**：时间在 `rate_limit` 的 `await call_next()` 返回路径/响应流，不在端点函数、路由或依赖；`BaseHTTPMiddleware` 把响应体包装成流，实际发送/恢复发生在中间件层。
- **修复**：目前只加观测，不改默认；下一步用纯 ASGI 中间件或临时移除 `BaseHTTPMiddleware` 做对照。
- **验证**：2026-11-27 的 20 分钟 4 worker 运行，两个慢请求都呈现同一形态。
- **防复发**：分段要覆盖“端点外”的中间件；所有段加平之前，不要宣布根因。

## L014 · 纯 ASGI 中间件仍有 30s

- **症状**：`SHOTPLAN_PURE_MIDDLEWARE=1` 移除两个 BaseHTTPMiddleware 后，4 worker + batch 仍出现 1 次 30s 超时/24,037 请求。
- **根因**：不是 BaseHTTPMiddleware 的 `call_next`/响应流；范围继续缩小到 uvicorn 多进程 accept、事件循环或进程调度（也可能是客户端在 30s 边界的行为）。
- **修复**：保留纯 ASGI 开关作为诊断工具，不改变默认中间件。
- **验证**：纯 ASGI 20 分钟 24,036/24,037 成功、最大 30,017ms；与 BaseHTTP 版本形态一致。
- **防复发**：一次只替换一个层，替换后仍复现就继续往下，不把“新组件干净”当成旧组件是根因。

## L015 · 30s 根因是 uvicorn 共享 accept socket

- **症状**：4 worker + batch 有 1–5 次 30s 超时；4 个独立端口、每个单 worker、共用同一个 SQLite，20 分钟 25,001 请求 **0 错误**、最大 514ms。
- **根因**：`uvicorn --workers 4` 在 Windows 上共享监听 socket，accept/调度偶发 30s 卡顿；不是 SQLite、writer、BaseHTTPMiddleware、pipeline 或客户端 keep-alive。
- **修复**：不把 `--workers N` 当扩展手段；默认保持 1 worker，扩展时用 N 个独立端口 + 反向代理。
- **验证**：`docs/soak-independent-20m.md`；`off` 独立端口 10 分钟 13,759/0，`batch` 20 分钟 25,001/0。
- **防复发**：多进程/共享 socket 的问题，必须用“独立端口”对照；只换应用层组件无法排除它。

## L016 · pytest 全绿不等于 CI 会绿

- **症状**：662 个单测全过，但 `ruff` 报 1 个未使用导入、`mypy` 报 6 个类型错误；CI 会直接拒绝。
- **根因**：本地只跑了 pytest，没有跑 `ruff`/`mypy`；新增的 writer_service、TimedSink 和纯 ASGI 中间件留下了类型问题。
- **修复**：删除未使用导入；writer_service 重命名循环变量；storage 混排行显式构造 `list[tuple]`；去掉无效的 `type: ignore`。
- **验证**：`ruff check src tests evals scripts` 全过；`mypy` 37 个源文件 0 错误；662 passed / 91.50%。
- **防复发**：提交前至少跑 `ruff + mypy + pytest`，不能只看 pytest；CI 的 `make check` 就是这三件事。

## L017 · 对外质量数字过期

- **症状**：README 徽章写 93.15%，作品集写 653 个单测/93.15%，实际是 662/91.50%。
- **根因**：测试数量增长后只更新了聊天里的数字，没有同步 README、英文 README、作品集三处。
- **修复**：全部改为 662 个单测 / 91.50%；README 增加“质量边界与复核”链接。
- **验证**：`grep -rn "653\|93.15" README.md README.en.md docs/portfolio` 无残留。
- **防复发**：测试数量/覆盖率变化时，把“对外数字”当成一个发布步骤，和 CHANGELOG 一起改。

## L018 · 部署文档与默认值漂移

- **症状**：`deploy/README.md` 写“`make soak` 默认 30 分钟、4 worker”，实际 Makefile 早已改成 1 worker；worker 表里 `async` 行落在引用块之后，渲染时不在表内。
- **根因**：E29 改默认值时只改了 Makefile 和长跑索引，没有回头改部署文档；表格插入新段时又破坏了行顺序。
- **修复**：改为“1 worker”；把 `async` 行移回表格；新增“多端口 + 反向代理”验证段。
- **验证**：`make soak` 的默认参数与文档一致；渲染检查无孤立表格行。
- **防复发**：默认值变更要同时改 Makefile、argparse 默认、部署文档、README 和索引，五处缺一不可。

## L019 · 汇总文件被快照扫描器误认

- **症状**：`make gates` 第 18 道 `repair_attribution --check` 失败，报 “drift: run --write”；原因是新增的汇总文件放在 `evals` 目录、命名又蹭了 `real-model` 前缀，被当成第 9 份真实模型快照，但只有汇总、没有 `per_case`。
- **根因**：扫描器按 `evals/real-model*.json` 匹配；汇总文件命名落进了快照命名空间。
- **修复**：移到 `docs/real-model-summary.json`，展示页生成器改读新路径；`repair_attribution` 恢复 8 份快照。
- **验证**：`repair_attribution --check` 通过；40/40 门禁全绿。
- **防复发**：新增数据文件前先看目录扫描规则；汇总和逐例快照分开放，文件名不要蹭前缀。

## L020 · 默认值三处不一致，unit 注释还建议 `--workers 4`

- **症状**：代码默认 `sync`、systemd unit 默认 `batch`、ROADMAP 写“默认 sync”、ADR 0019 同时说“batch 可作为默认推荐”和“默认仍是 sync”；unit 注释还写“sync 时把 `SHOTPLAN_WORKERS=4`”，与刚刚定位的 30s 共享 accept 根因相反。
- **根因**：默认值在代码、unit、部署文档、路线图、ADR 五处分别维护，没有契约测试；ADR 0019 收口时只改了大方向，没有回头删旧注释。
- **修复**：明确“代码/CLI 默认 sync；systemd unit 默认 batch + 1 worker”；删掉 workers=4 注释；加 `tests/test_deploy_defaults.py` 钉住；ROADMAP 与 ADR 同步。
- **验证**：默认值测试 3 条通过；40/40 门禁全绿。
- **防复发**：默认值变更必须同时改代码、unit、部署文档、ROADMAP/ADR，并留一条契约测试；只改一处就是下一次漂移。

## L021 · 演示快照带随机 request_id

- **症状**：`python scripts/build_demo.py` 每次运行都让 `demo/data.js` 产生 9 行 diff，内容只是 `request_id` 变化；演示页无法做“生成物不漂移”门禁。
- **根因**：构建脚本直接复制 `/api/plan` 的 `request`，没剔除每次运行重新生成的 `request_id`。
- **修复**：`snapshot()` 里 pop 掉 `request_id`；加 `--check`、`make demo-check` 和 CI 步骤，检查 `demo/data.js` 是否与流水线输出一致。
- **验证**：连续两次 `--write` 后再 `--check` 为 current；40/40 门禁 + demo-check 通过。
- **防复发**：任何“由运行生成再提交”的静态数据，先剔除时间戳/随机 ID，再加 `--check`。

## L023 · 行尾把 192 个文件变成“已修改”，而 diff 里只有 35 个

- **症状**：`git status --short | grep -c "^ M"` 报 **192**，`git diff --name-only` 只有 **35**；`git diff --stat` 一度显示 34 文件 4894 行增删，`git diff --ignore-all-space` 只剩 142 行。抽样 `CHANGELOG.md`、`demo/app.js` 与 `git show HEAD:` 逐字节相同，`git diff --exit-code HEAD -- CHANGELOG.md` 退出码 0，但 `git status` 仍说它改了。
- **根因**：Windows 上 `Path.write_text(text)` 的 `newline` 默认是 `None`，会把 `\n` 写成 `\r\n`；仓库里 107 处 `write_text(` 只有 23 处显式传了 `newline=`。系统级 `D:/git/Git/etc/gitconfig` 里 `core.autocrlf=true`，归一化后内容哈希与 HEAD 相同，`git diff` 算不出差异；而索引里记的 stat 大小是 CRLF 时代的，`git status` 拿它比对就判脏。**同一份文件，status 说改了、diff 说没改。**
- **修复**：① `git config core.autocrlf false`；② 对 `git diff --quiet HEAD` 为真的文件执行 `git add`（内容级 no-op，只为刷新 stat）；③ 给三个写入器补 `newline="\n"`：`evals/run_eval.py:473`（`docs/eval-report.md`）、`evals/collect_failures.py:193` 与 `:199`（`evals/failures/cases.jsonl` 与画廊页）；④ 新增 `scripts/check_line_endings.py`，用 `git ls-files --eol` 逐文件比对 index 与 worktree 的行尾，并扫 `docs/*.md` 里未跟踪的 CRLF 报告；⑤ 接成 `make gates` 第 50 道。
- **验证**：注入验证——把 `docs/lessons.md` 用默认 `newline` 重写（变 CRLF）后门禁报 `FAIL docs/lessons.md: index=lf worktree=crlf` 且退出码 1，还原后 0 处不一致；`make gates` EXIT=0，`pytest` 1116 passed，`git status` modified 与 `git diff` 计数相等。
- **防复发**：`scripts/check_line_endings.py` 是常规门禁（不是一次性脚本），新写的报告生成器必须传 `newline="\n"`，否则下一次 `make gates` 直接红。另外**不要用 `.gitattributes` + `git add --renormalize .` 事后补行尾规则**——试过一次，`evals/mutation.json` 572/572、`docs/report-audit.md` 171/171、`docs/mutation-report.md` 90/90 行假 diff，等于把噪音放大十倍。

## L024 · 报告统计的是旧语料，一提交就过期

- **症状**：`pytest` 里 `tests/test_report_audit.py::test_the_report_on_disk_matches_the_corpus` 报 `扫描报告 | 143 份（747 KB）` 对 `140 份（733 KB）`，`脚本生成 | 71 份` 对 `69 份`；报告是几分钟前刚 `--write` 出来的，本地 `--check` 通过。
- **根因**：`scripts/audit_reports.py` 的 `tracked_only()` 只把 `git ls-files docs` 里的文件算进语料，这是对的——审计对象是仓库而不是工作目录。但我 `--write` 时 `docs/` 下还有 3 个 md 没 `git add`，报告按 140 份算；提交动作把这 3 份纳入索引，语料变 143 份，报告在落地那一刻就过期。脚本注释里已经写过这个陷阱，但没有门禁挡住，只靠人记得先 add。
- **修复**：新增 `untracked_docs()`（`git ls-files --others --exclude-standard docs`，异常时返回空表），`--check` 遇到未跟踪 md 直接退出码 2 并点名文件，`--write` 打印"本次统计不含它们"；顺带给 `--write` 补 `newline="\n"`。补完这一处，`docs/report-audit.md` 就从 `check_line_endings.py` 的 by-design CRLF 白名单里除名了——它此前一直是 L023 那类 CRLF 写入器，只是被白名单挡住没暴露；`newline` 修好后文件一次转成 LF（172 行，不是 900 行），白名单从三个缩到两个。测试两条：`test_an_untracked_draft_makes_check_fail_instead_of_comparing_stale_numbers`、`test_write_says_which_drafts_it_left_out`。
- **验证**：注入验证——`printf '# 临时草稿\n' > docs/__zz_probe_draft.md` 后 `--check` 退出码 2 并打印 `docs/ 下有未纳入索引的 md：__zz_probe_draft.md。先 git add 再 --write…`；删掉后退出码 0。`pytest tests/test_report_audit.py` 13 passed。
- **防复发**：凡是"生成物要和语料一起提交"的脚本，都必须自己判断语料是否已经完整纳入索引，不能依赖作者记得先 `git add`；报错要点名缺哪些文件，只说"语料变了"等于没说。

## L025 · 文档承诺了一个不存在的 flag，两个月没人发现

- **症状**：`docs/FRAMEWORK.md:121` 把「`plan --ir` 只读输出，API 行为不变」列为 P1 交付项，而 `rg -n -- "--ir"` 全仓**只命中这一行文档**，`src/shotplan/cli.py` 的 `plan` 子命令里没有这个参数。读者照着敲就是 `error: unrecognized arguments: --ir`。
- **根因**：不是「忘了实现」，而是**承诺与实现之间没有任何机械连接**。这行只出现在一个地方，没有测试引用它、没有门禁扫它、跑 CLI 的人不会去敲一个自己没见过的 flag——于是它可以长期为假而不触发任何信号。人工 review 也拦不住：检查者读的是 diff，不是「文档 vs argparse」的全集比对。
- **修复**：两头都补。① 实现 `--ir`：`src/shotplan/cli.py` 新增 `_emit_plan_ir(result, args)`，经 `shotplan.ir.travel.to_ir` 输出 `ir/1` 只读视图，`--out` 写 IR、`--persist` 照常写历史，`status != "ok"` 或没有 slots 时向 stderr 说明并退回普通报告，退出码语义不变（infeasible 仍是 3，硬约束不过仍是 2）。② 新增 `scripts/check_doc_flags.py`：从 `build_parser()` 的 `_SubParsersAction` 直接读每个子命令真实的 `option_strings`（不 grep `add_argument`，这样别名、parent parser、默认值全都自动跟上），再扫全部 `*.md` 比对，不一致退出 1。接成 `make gates` 第 51 道。
- **验证**：注入验证两次。① 删掉 `--ir` 的 `add_argument` 块 → 门禁点名 `docs/FRAMEWORK.md` 与 `docs/runbook.md` 并退出 1，还原后 0 处；② 第一版门禁只认 `shotplan.cli <sub> --flag` 前缀写法，而 FRAMEWORK 写的是裸代码段 `` `plan --ir` ``——**门禁在真正出问题的那处是瞎的**，补上 `SPAN` 匹配后两种写法都能抓到。`tests/test_boundaries.py` 两条测试锁住两种写法与「仓库当前全绿」。
- **防复发**：文档里出现「某个命令支持某个 flag」时，先跑一次确认它真的能解析，再把这句话写进去；一个只被文档提到一次的接口，默认当成不存在。凡是有单一事实源的东西（argparse、schema、枚举），都值得一条从事实源出发的反向扫描门禁——正向的「实现有没有测试」拦不住「文档写了没实现」。

## L026 · 手写的 schema 一定会和 dataclass 漂移，除非它从 dataclass 生成

- **症状**：`docs/FRAMEWORK.md:118` 把「`PlanIR` 数据模型与 JSON schema」列为 P1 交付项，
  但全仓没有 schema 文件、没有 `jsonschema` 引用，`[project.dependencies]` 是空列表。
- **根因**：和 L025 同源——文档承诺了不存在的东西。但这次真正要防的不是「补一个文件」，
  而是补完以后**它会再次漂移**：手写 schema 的字段名、required 列表、枚举值全靠人同步，
  dataclass 加一个字段，schema 静默地少校验一个字段，没有任何信号。这类错误比缺文件更坏，
  因为门禁会亮绿灯。
- **修复**：把 schema 变成 dataclass 的投影。`src/shotplan/ir/schema.py` 为 6 个非根类各维护
  一份字段片段，`_object_schema()` **双向核对**：字段没有片段抛
  `RuntimeError("... has fields with no schema fragment: [...]")`，片段里有多余字段抛
  `"... schema fragments name fields that do not exist: [...]"`；`_required()` 用
  `default is MISSING and default_factory is MISSING` 推 required，不维护第二份名单。
  `scripts/build_ir_schema.py --check` 比对提交产物（过期报 `STALE`）+ 用 `jsonschema`
  校验离线套件 69 个可生成方案。`jsonschema` 只进 dev extra，缺包时门禁**失败**而非跳过。
- **验证**：注入两次。① 给 `Action` 加 `priority: int = 0` 并写进 `to_dict` →
  schema 生成当场抛 `RuntimeError: Action has fields with no schema fragment: ['priority']`，
  `tests/test_ir_schema.py` 在 fixture 阶段 2 failed / 47 errors（不是「少校验一个字段」而是
  整个生成器拒绝工作）；② 把提交文件里一处 `additionalProperties` 改成 `true` →
  `--check` 报 `STALE docs\plan-ir.schema.json does not match the dataclasses; run --write`
  退出 1，还原后 0。
- **防复发**：凡是「同一份结构要出现在两个地方」的场景（schema、TS 类型、文档表格、
  常量清单），要么生成，要么双向核对字段全集；只写单向断言（「每个字段都在 schema 里」）
  挡不住 schema 里多出来的鬼字段。另外 schema 只该管**结构**：重复 action id、悬空
  `resource_ids` 都能过 schema，必须由 `PlanIR.from_dict` 拒绝——两条测试专门钉住这个分工，
  免得有人以为有了 schema 就不用跑关系校验。

## 新增一条的模板

```markdown
## LNNN · 一句话

- **症状**：
- **根因**：
- **修复**：
- **验证**：
- **防复发**：
```
L022 · 测量前先读样例，分类口径对齐被测对象

- **症状**：`evals/memory_probe.py` 首版把 CrossWOZ 里「这家店什么时候营业」这类
  回指提问计入「记忆缺口」，得出 27.7%，偏大一个数量级。
- **根因**：分类口径没有对齐意图分流的语义——`classify()` 只分了「自足 / 上下文」，
  而上下文里提问与修改是两回事：提问被拒答本来就是对的（`followup.py` 判 question），
  记忆帮不上忙；只有「回指修改被拒答」才是真缺口。
- **修复**：分类改为四分法（自足 / 回指提问 / 回指修改 / 回指存疑），缺口只算回指修改；
  实测从 314 条降到 10 条下界（0.4%）。
- **验证**：`docs/memory-probe-2026-12-15.md`；`make gates` 全绿。
- **防复发**：任何测量脚本写分类逻辑前，先抽 20 条真实样本人工看一遍再定口径；
  词表用「也 / 吧 / 再」这类口语助词当修改动词会误伤信息请求。
