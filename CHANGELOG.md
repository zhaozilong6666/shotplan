# Changelog

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循语义化版本。

## [Unreleased]

### Fixed

- **两个必去地点 + 截止时，窗口只算了单点形状（2026-12-30）**：截止预检的 `shapes`
  原来只算「影棚自拍 / 去一个外景」两种单点形状；`must_include` 有两个地点时，最短
  可执行方案是强制路线（妆造 + 影棚→必去①→必去② 的转场 + 每地一段最短拍摄）。
  扩展随机 fuzz（2000 例，seed 31）抓到 19 例：西安 7h + 上午收工 + 必去书院门/
  大唐芙蓉园 预检可行（窗口 180 分钟），生成端交出 09:00–10:55 妆造、11:25–11:55
  书院门拍摄、12:30–12:00 大唐芙蓉园拍摄（`PIPELINE_ERROR`）；19 例全是「两个必去
  地点 + 截止（多数晨间收工）」。修复：`required_places` 非空时
  `required_shape = makeup_minutes + Σ KB 转场（影棚→必去1→必去2…）+ shoot_floor ×
  len(required_places)`，`shapes = [required_shape]`。修复后扩展 fuzz seed 31/32/33
  各 2000 例 0 不一致；`tests/test_feasibility.py` +1，单测 1271→1272；
  ADR 0034 第二补充节与实验 E71。
- **avoid 掉室内影棚时，截止预检静默跳过（2026-12-30）**：deadline 预检只在
  `studio is not None` 时算 `shapes`——用户 avoid 室内影棚后
  `search_locations(indoor=True, exclude=req.avoid)` 为空、`shapes` 空，
  `if shapes:` 整段跳过，`TIME_BELOW_DEADLINE` 从不触发。随机 fuzz（1500 例，
  seed 20261230）抓到 5 例：北京 6h + `10:00前结束` + avoid `indoor_studio_bj`
  预检可行，生成端交出 09:00–10:45 妆造 + 10:45–10:00 拍摄（`PIPELINE_ERROR`）。
  修复：`studio is None` 时按「首个买得起的可用户外点原地妆造 + 原地拍摄
  （无转场）」把 `makeup_minutes + shoot_floor` 计入 `shapes`。修复后 fuzz 两个
  种子各 1500 例 0 不一致；`tests/test_feasibility.py` +1，单测 1270→1271；
  ADR 0034 补「avoid 掉影棚时的形状」节与实验 E70。
- **最短预约 1.5 小时的地板漏了影棚费（2026-12-30）**：`MIN_FEASIBLE_HOURS = 1.5` 是
  最短可预约时长，而 1.5 小时 = 90 分钟：压缩妆造 60 + 最短拍摄块 30 正好用满，
  20 分钟转场放不下 → 规划器只能留在妆造影棚拍（妆造 300–400 元 + 影棚 380–420 元
  + 50 元）。但 `check_feasibility()` 的地板仍是 `300 + 0 + 50 = 350` 元，默认方案
  能去外景。把 hours 扩到 {1.5, 2.5, 3, 5, 8, 10, 12}、3 个日期、budget
  {400, 800, 1500} 扫 2520 例：**195 例预检可行但生成 hard_pass=False**
  （全是 1.5h × 预算 400/800 的 `BUDGET_EXCEEDED`，8 城都有）；另一条同源：
  1.5h × `must_include` 的 360 例组合里 140 例不一致，其中杭州 1.5h 唐制 +
  必去灵隐寺的 `TIME_BELOW_REQUIRED_LOCATIONS` 没算 影棚→灵隐寺 的 40 分钟转场，
  生成端交出 17:52–17:42 的负时长块（`PIPELINE_ERROR`）。修复：预检在预算检查前
  用与生成端相同的 `best_style_for(budget)` 选风格，遍历买得起的外景看
  `妆造 + KB 转场 + 最短拍摄 ≤ 预约分钟数` 是否成立；一个都到不了就把地板改为
  `styling_price + 影棚费 + 50`（西安唐制 850）并让 `BUDGET_BELOW_MINIMUM` 文案
  点名影棚；`negotiate()` 对只剩预算原因的候选按 `minimums.min_budget_cny` 迭代
  跟随（1.0h/100 元 brief 重新给出 2 个已验证选项）；`TIME_BELOW_REQUIRED_LOCATIONS`
  的 needed 加上 影棚→首个必去地点 的 KB 转场。修复后 2520 例 → 0 不一致
  （195 例改判不可行）、360 例 → 0 不一致（250 例不可行）；`evals/tway_lab.py`
  hours 因子加 1.5（需求 2114→2367、case 140→173、0 不一致）；
  `tests/test_feasibility.py` +2 并更新边界断言的预算 350→850，
  `evals/metamorphic_lab.py` MR-08/MR-09 基准调整（检查点仍 113），单测
  1268→1270；新增 ADR 0036 与实验 E69。
- **「上午收工」只免了 LIGHT_MISUSE，方案却排到日落（2026-12-30）**：
  `wants_morning_finish()` 认「上午收工 / 中午前 / 上午拍完 …」，但此前只做两件事——
  光线对齐器不把方案推进傍晚、校验器不报 `LIGHT_MISUSE`——没有任何代码要求方案真的
  在中午前结束：西安 4 小时 1500 元唐制 +「上午收工」交回 14:26–18:26 的排期，
  issues 为空；1440 例晨间收工扫描 1440 例全部晚于 12:00 收工。修复：
  `constraints.finish_by_minutes()` 把这类 brief 当作隐式 12:00 截止（与显式
  `HH:MM前结束` 取更早者；「晨光」等光线词不受影响），`check_feasibility()` 的
  `TIME_BELOW_DEADLINE` 窗口、`MockProvider._good` 的倒排、validator 第 8 节
  `END_AFTER_DEADLINE`（expected `<= 12:00`，规则码不增）与 `robustness.py` 两处
  deadline 预算统一读它。修复后 1440 例 0 例晚于 12:00、0 例预检/生成不一致、
  预检拒绝 140 例（6h + 中午前：妆造 126 + 最短拍摄 60 = 186 > 180，还差 6 分钟）；
  `evals/tway_lab.py` 第八因子 deadline 扩为三值（需求 1861→2114，case 136→140，
  0 不一致）；`tests/test_feasibility.py` +3、`tests/test_validator.py` +1、
  `tests/test_tway_lab.py` 更新，单测 1264→1268；新增 ADR 0035 与实验 E68。
- **截止偏好从不进预检，生成端按预约时长而不是窗口排（2026-12-30）**：`17:00前结束`
  这类截止偏好在 validator 是硬规则 `END_AFTER_DEADLINE`，生成端也按
  `min(日落, 截止)` 倒排，但 `check_feasibility()` 从不读它；且截止把 `end_limit`
  压短后，`remaining`/`count`/`fits` 仍按预约的 `hours × 60` 算，尾部拍摄块被截成
  `end < start` → `PIPELINE_ERROR: slot N ends before it starts`。1920 例
  deadline × hours × tier 扫描 501 处不一致（扩到 6000 例宽扫描同样清零）。修复：
  `MockProvider._good` 用 `span_minutes = end_limit − cursor` 排剩余时间块；
  `check_feasibility()` 新增 `TIME_BELOW_DEADLINE`——窗口 `min(截止, 日落) − 09:00`
  放不下「影棚自拍」或「去外景」任一种可执行形状即拒（妆造按所选风格/升级档，
  加最短拍摄块与转场/影棚费）；`EARLIEST_START_MINUTES` 收进 `constraints.py` 共用；
  `ir/travel_conflicts.py` 归到 `preferences`。顺带修好 12 小时上限的 5 个 edge 用例
  长期软扣分（C27/C47/C59/C68/C78 得分 → 1.0，主集均分 0.9749→0.9766、
  差值 0.6775→0.6792）。`evals/tway_lab.py` 加第八个因子 deadline（1861 需求 /
  136 case）；`tests/test_feasibility.py` +5、`tests/test_tway_lab.py` 更新，
  单测 1259→1264；新增 ADR 0034 与实验 E67。
- **升级档的预检地板漏了影棚费与转场（2026-12-30）**：ADR 0031 的 t=3 覆盖数组只有六个因子，
  12-28 新增的妆造档位不在其中。把「妆造升级」补成第七个因子后（941→1355 个三元组需求、
  130→138 个 case），当场抓到 4 处「两小时 × 800 元 × 升级」brief 预检可行、生成
  BUDGET_EXCEEDED；七因子穷举 2880 例共 77 处（标准档 0 处），分三条根因：① 完整妆造块把
  2–3 小时预约占满后不够一次最短转场，拍摄只能留在妆造影棚，影棚费（380–420 元）从来不在
  预算下界里；② `MockProvider._good` 先把摄影费按空场地算满 300 再把影棚费加进去，总价被
  顶超预算；③ 必去地点的时间账仍按压缩档 60 分钟与「一个地点零转场」估算，杭州 2h 必去
  灵隐寺升级放行后生成端交出「结束早于开始」的拍摄块。修复：`check_feasibility()` 升级档
  在「无转场时间」时把影棚费计入地板（不足报 `BUDGET_BELOW_MINIMUM`），`must_include` 按
  `影棚 → 必去地点` 的 KB 转场重算 `TIME_BELOW_PREMIUM_STYLING`；`_good` 先把影棚费记入
  `loc_costs` 再算摄影费。`tests/test_styling_tier.py` +3、`tests/test_tway_lab.py` +1，
  单测 1255→1259，新增 ADR 0033 与实验 E66。
- **档位诚实只查了一个方向（2026-12-29 补充）**：首版 `STYLING_TIER_MISMATCH` 只在
  「买了升级却按压缩档排」时触发，两个方向漏网：升级 brief 下方案不写 `style_id`
  （或写了知识库没有的风格）时，完整档分钟无从核对，核对被静默跳过；标准 brief 下
  方案自报 `tier = 妆造升级`，卖出的是客户没付钱的档位，而外层条件直接不进。第 4b
  节改为双向外加「缺证据即失败」：无风格、未知风格都记症状；未购买升级却标升级档
  同样硬失败，并按方向给不同建议文案。`RULES` 该条文案同步改成双向表述。
  `tests/test_styling_tier.py` 补 3 条（缺 `style_id`、未知风格、标准档自报升级），
  6→11 项，单测总数 1252→1255。
- **档位声称与实际排期不一致会静默通过（2026-12-29）**：ADR 0032 的最后一个重读条件落地——provider 换成真实模型后，模型可能写着 `styling.tier = 妆造升级` 却按压缩档排妆造块。`validate()` 新增第 4b 节硬规则 `STYLING_TIER_MISMATCH`：购买升级时档位标记必须是升级档，且妆造块实际分钟不少于知识库完整档（`makeup_minutes + costume_minutes`），违规报硬失败并建议「延长到完整档，或取消升级按标准档重新报价」。同步补第 20 个受控变异（诚实假阳性注入：追加 `ValidationIssue` 后重算 `hard_pass`，被真实门禁拦下）、3 条单测与可移植性表条目；规则数 17→18（硬 11→12），变异 19→20（旧门禁 12/20）。
- **IR round-trip 丢掉来源引用顺序（2026-12-16）**：`to_plan(to_ir(plan))` 在
  **69 个可生成的离线方案上全部**与原方案不等，唯一差异字段是 `source_refs`——
  值集合完全一致，只是被重新排序（`['styles.json#tang', 'locations.json#guangren_temple']`
  变成 `['locations.json#guangren_temple', 'styles.json#tang']`）。根因是
  `src/shotplan/ir/travel.py` 的 `to_plan()` 用
  `sorted({item.ref for item in ir.evidence ...})` 重建，把 `to_ir()` 按 slot 顺序
  建立的 evidence 顺序丢了。为什么两道检查都没报：`evals/ir_dual_run.py` 只比对
  **硬约束码集合**（规则不看 ref 顺序），`tests/test_plan_ir.py` 只断言了
  `slots[0].source_refs`，没人断言 plan 级。现在 `to_plan()` 改走新的
  `_evidence_refs_in_order()` 按 evidence 顺序去重还原（已验证 evidence 顺序在
  69/69 上与原 `source_refs` 顺序一致），`ir_dual_run` 增加 round-trip 逐字段比对，
  `tests/test_plan_ir.py` 补 2 条回归测试（去掉修复后两条都红）。

- **报告按未跟踪语料生成，提交那一刻就过期（2026-12-16）**：`--write` 跑的时候
  `docs/` 下还有 3 个 md 没 `git add`，报告按 140 份算；提交动作把它们纳入索引后
  语料变 143 份，`tests/test_report_audit.py` 立刻报 `扫描报告 | 143 份` 对 `140 份`。
  `tracked_only()` 只算已索引文件是对的（审计对象是仓库不是工作目录），错在脚本没有
  检查语料是否已经完整。新增 `untracked_docs()`：`--check` 遇到未跟踪 md 退出码 2 并
  **点名缺哪些文件**，`--write` 打印"本次统计不含它们"，同时给 `--write` 补
  `newline="\n"`。记录见 [lessons.md](docs/lessons.md) L024。

- **评测分数与单测数在文档里的漂移（2026-12-10）**：规则版 80 例的均分已从
  **0.9796** 变成 **0.975**、差值 **0.6822 → 0.6776**，但 README、README.en、
  resume/onepager/notes、`problem-and-metrics.md`、`ROADMAP.md`、`USER_TASKS.md`
  与 `docs/index.html`（含分组明细 0.9894/0.9724/0.9576）都在引用旧值；单测数也从
  968 涨到 1005。全部对齐到 `docs/eval-report.md` 的当前值，并把这类数字纳入门禁：
  `check_doc_claims.py` 现在从生成好的评测报告回读 good/naive/delta，按四种实际写法
  逐处比对（「平均得分」表行、portfolio 的 `good X / naive Y` 成对写法、`差值 X`、
  英文 `The X gap`），README.en 也进入检查范围。为什么不能用宽松的「含均分的行」：
  README 里「均分 **0.9158**」是真实模型的另一组测量，不是旧值。补 2 个门禁自测
  （四种写法必须被读到；陈旧的 0.9796 必须被判红）。
- **追问回答的可信度（2026-12-10）**：`_apply_answers` 先用 `_replace` 写回回答再
  `normalized()`，但假设清单记的是**原始回答**并统一标成 `stated`。于是一句「六」
  会被 `as_float` 换成默认 6 小时，却在 trace 里冒充客户原话，`_missing_critical`
  因此不再追问；`hours=15` 被 clamp 成 12 却仍记「客户说 15」；`budget_cny=-100`
  记成 0、`party_size=0` 记成 1、非 ISO 的 `date` 与清单外的任意键也都成了
  `stated`。现在写回的是需求里真正生效的值，clamp 在 `note` 里说明，读不成数的
  回答不标 `stated`（保留原猜测，agent 再问一次），清单外的键直接忽略；城市回答
  先过知识库别名（「杭州」→ `hangzhou`）。`questions_for` 合并释义时补上
  `question`→`ask` 的键翻译（此前直接 `extend`，下游按 `ask` 取值会 KeyError）。
  补 5 个回归测试。
- **导出缺日期时的崩溃（2026-12-10）**：`plan_to_ics` 对没有 `date` 的 payload 会拿
  `" 16:26"` 去 `strptime`，抛出的 `ValueError` 说的是格式不匹配而不是真正缺的东西。
  现在在函数开头就明确拒绝（`plan has no date; an ICS export needs one`），与
  `/api/runs/{id}/export.ics` 已有的 422 路径一致；Markdown 标题在无日期时也不再
  留下双空格。补 2 个回归测试。
- **面试材料里的陈旧分母（2026-12-10）**：`4/8` 应是 `4/9`（当前 9 处变异里旧门禁漏 4 处），
  evaluation.md 与 portfolio 文档各一处；单测数随本轮测试增删对齐到 968。
- **英文 README 的陈旧数字（2026-12-10）**：中文版更新到 17 条规则 / 9 处变异 / 8 座城市 /
  320 盲测之后，英文版还停在 15 条规则、五座城市、8 处变异、200 briefs、27 道门禁，
  覆盖率徽章也还印着 91.29%。全部对齐到当前值；`check_doc_claims` 的覆盖率口径补上
  shields 徽章的匹配（`coverage-90%25` 的百分号是转义的，不匹配就永远发现不了漂移），
  现在四份文档一致报 90。
- **IR 编译器的敌意输入防御（2026-12-10）**：`ir/compiler.py` 的 docstring 承诺
  「schema 之外的一切带原因拒绝」，但探测发现模型输出里的几类输入会绕过去：
  - `field` 是 dict/list 时，`field not in FIELDS` 直接抛 TypeError（未捕获的 500）；
  - `confidence: NaN/inf` 因为 `nan < threshold` 恒为 False 而绕过置信度门控；
  - `delta: NaN` 一路走到 `int(round(nan))` 抛 ValueError，NaN hours 甚至能写进图；
  - list 字段的元素是 dict 时能通过类型检查，之后 materialise 成满屏 dict 的
    PlanRequest；
  - `city: ""`、`date: "2026-10-4"` 这类能通过类型检查的内容垃圾，会把一条 patch
    变成整轮拒绝；
  - `unresolved` 无限堆积，模型重复同一个问题五十次就是五十条。
  全部在编译器边界拦截（field 必须是 str、confidence/delta 必须有限、list 元素必须
  是 str、city 非空、date 严格 `YYYY-MM-DD`、unresolved 去重），并补了 7 个回归测试。
- **第三轮审查的转场与披露修复（2026-12-10）**：
  - 转场下限一直是 `MIN_TRANSFER_MINUTES = 20` 的常数，而知识库自己的
    `estimate_transfer` 对同一对地点估 20-55 分钟。校验器现在取
    `max(常数, KB 估计)` 作为下限，所以「按 20 分钟排一段需要 40 分钟的转场」
    会真的报 `TRANSFER_BUFFER`，而不是碰运气通过。
  - 生成端跟着改：`MockProvider` 的 `transfer_strategy` 默认从 `fixed`
    换成 `kb`，按同一份估计排块，否则新的下限会让离线规划的每一例都违约。
    `fixed` 保留给变异实验做对照。
  - 排不下时不再整段丢弃必去地点：先缩短可选的拍摄点，必去地点受保护
    （此前收缩会把 `must_include` 一起裁掉，红队通过率掉到 20/24）。
  - 新软规则 `PARTY_SIZE_UNDISCLOSED`：`party_size > 1` 而妆造说明里没有任何
    人数口径（人/位/同行/人均/分摊/每人）时提示补齐。规则 16 → 17（11 硬 + 6 软）。
  - `validate()` 之后再 append 问题（修复循环、`_safe_save`）现在会经 `rescore()`
    重算分量与总分——此前新问题只进列表、不进分数，报告自相矛盾。
  - 探针 `transfer` 组的下限从 30 提到 60（覆盖 KB 估计的最大值 55），
    否则收紧后仍有一侧全部通过，探针失去区分度。

- **第二轮审查的安全与算术修复（2026-12-09）**：
  - `/api/understand` 与 `/api/followup` 原来没有鉴权，而 `SHOTPLAN_API_KEY`
    已保护 `/api/plan`；`/api/followup` 在 model/hybrid/shadow 策略下真的会调模型，
    等于免费模型调用。两者现已挂上同一道 key，并计入限流（`/api/followup` 1 slot）。
  - 请求体上限原来在依赖里执行，那时 body 早已被缓冲；超限且非 JSON 的请求返回 422
    而不是 413。新增 `body_limit` 中间件在 ASGI `receive` 侧边读边判，带不带
    `Content-Length` 都拦得住。
  - 限流桶之前只看 socket peer，部署在 nginx 后所有访客共用一桶。新增
    `SHOTPLAN_TRUSTED_PROXIES`：只有配置过的代理发来的 `X-Forwarded-For` 才采信，
    默认一个都不信（否则任何人都能伪造该头换桶）。
  - 单写者 sidecar `/save` 无鉴权，本机任意进程可伪造审计行；现在复用
    `SHOTPLAN_API_KEY`（默认关闭），`RemoteRunSink` 会转发该 key。
  - 校验器不再只信方案自报的花费：妆造与拍摄地点的知识库价格作为下限参与预算判定，
    并把方案/需求的「城市 + 日期」不一致判成硬失败（此前 xian 需求配 hangzhou 方案
    能 `hard_pass=True`）。
  - 结束早于开始的时间块（如 09:00–08:10）此前被当成短块放过；现在与非法时钟一样
    报 `TIME_OVERLAP`。
  - `must_include` / `avoid` 双侧改成大小写与空白归一化后才比较。
  - 光线窗口解析失败不再被 `except Exception` 静默吞掉并跳过 `LIGHT_MISUSE`：
    收窄到 `KnowledgeError`/`ValueError` 并显式报一条软问题。
  - 预检的必去地点时长改用 `min_shoot_block_minutes(hours)`，与校验器同一套算术；
    此前固定按 60 分钟算，短预约被误拒。
  - `_is_iso_date` 收紧到 `YYYY-MM-DD`：`strptime` 会接受 `2026-5-1`，直到生成阶段
    才炸成 500；同时避免 3.11+ 与 3.10 对 `20261004` 的判定不同（ADR 0006）。
  - 存储的 schema 缓存改为按文件身份（dev/inode）判定：删库重建或清空文件后不再
    永久命中缓存、报「no such table: runs」；初始化失败信息不再泄漏绝对路径。
  - `light_aligned` 在 `repair_short_shoots` 换掉方案后重新计算，trace 不再描述
    一个没有返回的方案。

### Added

- **`PlanIR` 的 JSON schema，从 dataclasses 生成（2026-12-17）**：`docs/FRAMEWORK.md:118`
  把「`PlanIR` 数据模型与 JSON schema」列成 P1 交付项，而全仓既没有 schema 文件也没有
  `jsonschema` 依赖——同 `plan --ir` 一样，是文档承诺了不存在的东西。手写 schema 的问题是
  它会和 dataclass 各自漂移，所以改成生成式：`src/shotplan/ir/schema.py` 为 6 个非根类各维护
  一份字段片段，`_object_schema()` 双向核对（字段缺片段报
  `has fields with no schema fragment`，片段多出字段报
  `schema fragments name fields that do not exist`），`_required()` 取
  `default is MISSING and default_factory is MISSING` 的字段。`build_schema()` 返回纯 dict，
  刻意**不 import jsonschema**，`[project.dependencies]` 仍是空列表；只有
  `scripts/build_ir_schema.py --check` 需要它，缺包时门禁**失败**而不是自跳过。
  `--check` 既比对提交的 `docs/plan-ir.schema.json` 是否过期（`STALE ... run --write`），
  也用 schema 校验离线套件里 69 个可生成方案翻出的 IR，输出
  `ir schema: 6 definitions, 69 real plan(s) validated, 0 schema violation(s)`。
  接成 `make gates` 第 52 道（`gate_count` 51 → 52），门禁数、单测数（1127 → 1177）
  同步。`tests/test_ir_schema.py` 50 条测试：覆盖性（每个字段在 schema 里、每个属性是真字段、
  required 就是无默认值字段、每个 object 都 closed、两次生成字节相同、`$ref` 全可解析）、
  接受（手写最小 IR、离线套件全部可生成方案）、拒绝（未知键、错版本、字符串 cost、
  区间越界、未知 op/hardness、confidence 1.4 等）。注入验证：① 给 `Action` 加
  `priority: int = 0` 并写进 `to_dict`，schema 生成直接抛 `RuntimeError`、fixture 阶段
  2 failed / 47 errors；② 把提交文件里一处 `additionalProperties` 改成 `true`，
  `--check` 报 `STALE` 退出 1，还原后退出 0。

- **`plan --ir` 与「文档里的 flag 必须真能解析」门禁（2026-12-17）**：
  `docs/FRAMEWORK.md:121` 把 `plan --ir` 写成 P1 交付项，而代码里根本没有这个 flag
  （`rg -- "--ir"` 全仓只命中那一行文档）。缺 flag 只是症状，病是**没有任何机制发现
  文档承诺了不存在的东西**：它只出现在一处，没有测试、没有门禁、读代码的人也碰不到。
  现在 `src/shotplan/cli.py` 的 `plan` 子命令有了 `--ir`（`_emit_plan_ir()`：走
  `shotplan.ir.travel.to_ir` 输出 `ir/1` 只读视图，`--out` 写 IR 文件，`--persist`
  照常写历史；`status != "ok"` 或没有 slots 时向 stderr 说明并退回普通报告，
  退出码语义完全不变）。新增 `scripts/check_doc_flags.py`：直接从
  `build_parser()` 读每个子命令的真实 option_strings，再扫全部 `*.md` 里的两种引用
  写法（`shotplan.cli <sub> --flag` 与裸代码段 `` `plan --ir` ``），比对不一致即退出 1。
  接成 `make gates` 第 51 道（`gate_count` 50 → 51），门禁数、单测数（1125 → 1127）
  同步。注入验证：① 删掉 `--ir` 后门禁点名两处文档（`docs/FRAMEWORK.md`、
  `docs/runbook.md`）并退出 1，还原后 0 处；② 只认带前缀的写法时漏掉 FRAMEWORK 那行，
  补上裸代码段匹配后两种写法都能抓到（`tests/test_boundaries.py` 两条测试锁住）。

- **行尾一致性门禁（2026-12-16）**：`git status` 报 192 个 modified 而 `git diff` 只有 35 个，
  抽样文件与 HEAD 逐字节相同。根因是 Windows 上 `Path.write_text` 的 `newline` 默认 `None`
  会把 `\n` 写成 `\r\n`，而 `core.autocrlf=true` 让内容归一化后与 HEAD 同哈希——
  `git diff` 算不出差异，`git status` 却拿 CRLF 时代的 stat 大小判脏。修掉三个写入器
  （`evals/run_eval.py`、`evals/collect_failures.py`、`evals/preflight_gen_lab.py`、
  `evals/tradeoff_lab.py`、`evals/memory_probe.py`）的 `newline`，并新增
  `scripts/check_line_endings.py`：用 `git ls-files --eol` 逐文件比对 index 与 worktree，
  三个 HEAD 本就是 CRLF 的生成物显式列为 by-design，未跟踪的 CRLF 报告也一并扫出。
  接成 `make gates` 第 50 道（`gate_count` 49 → 50），文档与作品集里的门禁数、
  单测数（1114 → 1116）同步。注入验证：把 `docs/lessons.md` 写成 CRLF 后门禁红并退出 1，
  还原后 0 处不一致。记录见 [lessons.md](docs/lessons.md) L023。

- **stop 分支有证据了（2026-12-08）**：决策表 14 → 17 条，新增一组对照（同一 brief、
  只换生成器）：naive → plan→stop/failed，good → plan→deliver，naive + 不可行 brief →
  negotiate（先判可行再生成）。A15 的理由锚定真实模型 80 例里的 C28/C62（修 1 次仍不合格），
  并用单测锁住这条引用。模型决策器在 17 条上 17/17，两次运行推翻 3 条 / 2 条——
  算术边界上的不稳定已写进报告。

- **决策表扩到 14 条（2026-12-08）**：新增 8 条覆盖六个可行性码（时长/预算/冲突/未知地点）
  与边界（350 元正好可行）、追问补全、排除不冲突；规则决策器 14/14。
- **模型决策器（2026-12-08）**：`agent.decide_with_model` 只提案，守卫（缺字段→ask、
  不可行→negotiate、可行却协商→plan）负责处置；同一张表 14/14，12 条提案被采纳、
  2 条被推翻且都是算术边界。见 `docs/agent-decider-ab.md`。

- **ADR 0023（2026-12-04）**：追问默认走规则路径；模型作可选项。依据是延迟差三个
  数量级（规则 p95 0.03ms vs 模型 3.75s/次）与精度已接近（跨域 0.81–2.2% vs 0–1.67%）。
- **模型路径跨域测量**：电影域 0/60、旅游域 1/60 误触发，与规则同量级。

- **跨域真实语料探针（2026-12-04）**：接入 KdConv 旅游/电影/音乐三域（3443 条 ≤25 字），
  测出 7.2–7.6% 误触发；`real_utterance_probe --text-file` 可复跑任意语料。
  报告 `docs/cross-domain-probe-2026-12-04.md`。

### Fixed

- **五类跨域误触发**：年份/分钟/电话/距离/报价被当预算，“便宜”被当时长缩短，
  形容词被当指令。误触发降至电影 0.81% / 音乐 0.93% / 旅游 2.20%，七套合成题零退化。

- **不确定即提问（2026-12-04）**：`uncertain` 升级为闸门，歧义句拒绝执行并说明两种读法；
  真实语料误触发 0.18% → **0.00%**（0/2265），七套合成题 420 段零损失。

### Fixed

- **拒答仍返回已改请求**：歧义拒答时返回原 request，避免客户端“请确认”与改表单同时发生。
- **复合句误判歧义**：跨逗号的“时间缩到五小时，预算降到一千二”不再被当成两读。

- **追问意图分流（2026-12-04）**：`Followup.intent` = adjust|question|new_task|small_talk，
  `/api/followup` 响应带 intent；真实语料误触发 1.9% → **0.18%**（4/2265）。
- **模型路径同口径测量**：60 条真实语料上触发 1 条（1.7%），与规则路径相当。

- **真实语料误触发探针（2026-12-04）**：接入 CrossWOZ 中文旅游对话（2265 条 ≤25 字
  真实用户话术），测出 12.9% 误触发；`evals/real_utterance_probe.py` 可复跑。
  报告 `docs/real-utterance-probe-2026-12-04.md`。

### Fixed

- **真实输入误改三处**：“多少”被当减少、城市名嵌在专名里被误换、疑问句被当指令。
  误触发率 12.9% → 1.9%，七套合成题无退化。

- **影子闭环验证（2026-12-04）**：v6 修前一致率 93.3%，按分歧字段补规则后 v7 达 98.3%；
  v7 上旧路径 60/60 反超模型 59/60，判据转为“不切默认”。

### Fixed

- **预算降词**：`割/让` 进 `NUMBER_LOWER_WORDS`，只在数字旁表示减少；
  “让人少一点”仍是舒适偏好，不再误改预算。

- **影子回放（2026-12-04）**：`evals/shadow_run.py` 离线复现 shadow 策略；v6 上 60 轮
  一致率 93.3%，4 处分歧全在 `hours`。报告 `docs/shadow-replay-2026-12-04.md`。
- **第七套冻结盲测（2026-12-04）**：新 60 段 0 重叠；旧 57 / 模型 59，规则赢 0 例。

### Fixed

- **口语时长词**：`TIME_UNIT` 支持“钟”，增量词补 `续/增/拉长/加长`；裸“长”仍排除。
- **伪增量词**：“差不多/不少”等被等长屏蔽，修掉“两千三差不多吧”→3800 的误算。

- **切换判据工具（2026-12-04）**：`evals/policy_decision.py` 从 A/B JSON 或 shadow JSONL
  计算“分歧时谁对”，判据为「模型严格更常对且一例不输」；三套冻结集据此从 v4 的
  “不切”翻转为 v5/v6 的“可切”。新增 `make policy-decision` 与 5 条测试。

- **追问策略开关（2026-12-03）**：`SHOTPLAN_FOLLOWUP_POLICY` = rules|hybrid|model|shadow，
  默认 rules；`/api/followup` 返回实际生效的 policy/used_model/policy_notes；
  shadow 记录两边差异到 JSONL，用于切换前收集真实流量证据。
  文档 `docs/followup-policy.md`。

- **第六套冻结盲测（2026-12-03）**：新 60 段 0 重叠；旧 55 / 混合 56 / 全模型 59，
  连续第二套零回归；报告 `docs/constraint-blind-v6-2026-12-03.md`。

### Fixed

- **近邻增量词与目标词**：`延/添/宽` 合并进近邻判定，`成/为` 视为目标词；
  修掉“再延一小时”→1 小时、“缩成三小时”→减 3。
- **风格别名重复**：名字与别名同位置命中时去重，修掉“明制替换魏晋风”变追加。

- **第五套冻结盲测（2026-12-03）**：新 60 段 0 重叠；旧 58 / 混合 58 / 全模型 60，
  全模型首次 0 回归；报告 `docs/constraint-blind-v5-2026-12-03.md`。
- **不确定信号与交棒（2026-12-03）**：`Followup.uncertain` 标记三类歧义
  （同字段多数字、加减混用、两数字间夹加减词），混合策略在此也调模型；
  在 v5 上误报 0 次、命中 0 次（20 次调用全部来自 guard 拒答）。

- **第四套冻结盲测（2026-12-03）**：新 60 段与前三套 0 重叠；先冻结基线再修代码；
  冻结时旧 52 / 混合 55 / 全模型 54，混合 5 个失败全部是旧路径自信改错；
  报告 `docs/constraint-blind-v4-2026-12-03.md`。

### Fixed

- **旧路径五类确定性缺陷**：倒装增量（三百省掉）、单位与增量优先级、
  `17:30` 被当歧义、截止线索缺 结束/撤/离开/离场、替换时误删未点名风格。
- **增量算子**：编译器新增 `op:delta`，由代码算 `base + delta`，不让模型做算术。

- **旧路径 guard 修复（2026-12-02）**：时长待定、再给两小时、明制代替唐制；
  修复后混合策略在同一套已开发盲测上 59/60，25 次模型调用。

- **混合策略盲测（2026-12-02）**：旧路径先走、拒答才调模型；56/60、24 次调用、103s；
  旧路径误识别 3 例仍无法修；报告见 `docs/constraint-hybrid-blind-2026-12-02.md`。

- **约束提案盲测（2026-12-02）**：新 60 段盲测旧路径 52/60、模型 59/60、7 漂移；
  模型在这套题上更好，但不切默认；报告见 `docs/constraint-ab-blind-2026-12-02.md`。

- **真实模型约束 A/B（2026-12-02）**：60 段开发集上旧路径 60/60、模型提案 59/60、
  1 路径漂移；提示词迭代三轮，不切默认；报告见 `docs/constraint-ab-2026-12-02.md`。

- **P2 provider→编译器链路（2026-12-02）**：`propose_constraints` 只返回 JSON；
  `apply_compiled_turn` 走 provider→编译器→图；60 段离线 A/B 0 漂移；
  新增 `make compiler-dual`、CI 步骤与 5 条测试。

- **P2 约束编译器（2026-12-02）**：模型提案 JSON 的白名单/类型/置信度/硬约束删除检查；
  `compile_proposal` 与 `compile_and_apply`；5 条离线测试。

- **P2 领域冲突（2026-12-02）**：约束图物化后复用 `check_feasibility`，预算/时长不可行
  在生成前可见；API 合并通用与领域冲突；新增 3 条测试。

- **P2 API 切换（2026-12-02）**：`/api/followup` 支持 graph 入参并返回 graph/patches/conflicts；
  旧键兼容；新增冲突检测与 API 测试。

- **P2 图路径双跑（2026-12-01）**：60 段对话旧快路径 vs 约束图路径 **0 漂移**；
  新增 `make graph-dual`、CI 步骤与 3 条重放测试。

- **P2 约束 patch 起步（2026-12-01）**：`apply_followup_with_graph` 将现有单轮变更
  转成带 provenance 的 `ConstraintPatch`；旧快路径不变；新增 5 条测试与口径文档。

- **P1 IR 双跑（2026-12-01）**：六条核心规则在 IR 上实现，80 例离线集 69 个方案
  硬码 0 不一致；新增 `make ir-dual`、CI 步骤与 3 条规则测试。

- **P0 Plan IR（2026-12-01）**：新增领域无关 `PlanIR`/`ConstraintGraph` 与旅拍双向适配器，
  10 条 round-trip 测试；ADR 0021/0022 与字段映射落地；702 单测 / 91.65%。

- **模型层加固（2026-12-01）**：显式 `max_tokens` 被截断时仍有 2× / 不设上限的升级阶梯，
  避免长方案永久解析失败；新增 2 条 provider 测试。

- **P1 开发修复（2026-12-01）**：修复“时间压到五小时，预算一千二”把预算误判为减 1200、
  以及“把唐制换成宋制”仍保留唐制；封存 58/60 不回调，开发集新增 2 条测试。

- **P1 新 60 段封存（2026-12-01）**：58/60、20/20 guard、Wilson 下界 88.6%；合成集门槛通过，
  V23/V38 失败保留不回调；真实用户试用仍未做。

- **P1 60 段封存首轮（2026-12-01）**：56/60、20/20 guard；S14v1 的歧义时间题记为
  题错不修原始结果；另修「再延长两小时」「别太赶」「放松点」开发用例。

- **第二领域原型（2026-12-01）**：新增会议室 DomainPack（8 房间、7 条硬规则、
  容量/布置/撤场/设备/重叠）；20 例中 12 正 + 8 应拒全部命中，旅拍核心改动 0；
  `make meetingroom` 与 CI 步骤接入；686 单测 / 91.59%。

- **P2 设计（2026-12-01）**：ADR 0020 定义薄 DomainPack 边界与验收，明确不做插件框架；
  P1 补 `别太贵`/`时间短一点` 同义词；682 单测 / 91.80%。

- **线上 Demo 冒烟（2026-12-01）**：新增 `scripts/live_smoke.py` 与 `make live-smoke`；
  Render 实例实测 health/home/catalog/plan/计时头全通过，冷启动约 13s、预热 0.4–2s；
  README 增加在线 Demo 链接。

- **演示门禁（2026-11-30）**：`build_demo.py` 剔除随机 `request_id`，新增 `--check`、
  `make demo-check` 与 CI 步骤；`demo/data.js` 现在可重复构建（L021）。

- **P1 解析增强（2026-11-29）**：支持 `总价`、无单位大额默认预算、句末城市回退（“改回西安”）；
  新增 3 条测试；681 单测 / 91.70%。

- **P1 封存首轮（2026-11-28）**：30 段封存对话（24 变更 + 6 guard）首跑 **29/30**，
  失败 S13 只转开发用例、不回调封存集；同时修掉「复合句目标词串到下一字段」与
  「唐制不要了，换魏晋」的作用域问题（`followup.py`）。

- **v7 配对非劣比较（2026-11-28）**：`pair_compare --regression-margin-pp` 按 case 配对 + bootstrap，
  `make compare-v7 B=...` 可门禁“相对 v7 下降超过 3pp”；新增口径文档与 2 条测试。
  单次快照只做非劣判断，不宣称小差异。

- **架构收口（2026-11-28）**：统一默认值口径（代码/CLI `sync`；systemd unit `batch + 1 worker`），
  删除 unit 中与 ADR 0019 冲突的 `workers=4` 建议；新增 `tests/test_deploy_defaults.py`；
  P1 多轮预注册验收口径 `docs/p1-multi-turn-acceptance.md`；P2/P3 停止规则与 v7 单次快照
  的配对比较约束写入 ROADMAP（L020）。

- **门禁修复（2026-11-27）**：真实模型汇总改名 `docs/real-model-summary.json`，避免被
  `evals/real-model*.json` 快照扫描器误认；40/40 门禁恢复全绿（L019）。

- **真实模型全量 80 例（2026-11-27）**：wujie-api `deepseek-v4.1-flash-1017`，低 reasoning、
  max_tokens 2000、并发 4：**67/69 硬通过（97.1%）**、均分 **0.9158**、首轮可用 63/69、
  1 次上游超时、总成本 **¥5.89**、P50/P95 74.3/146.4s（[报告](docs/real-model-full-2026-11-27.md)，E34）。

- **真实模型 30 例验证（2026-11-27）**：wujie-api `deepseek-v4.1-flash-1017`，低 reasoning、
  max_tokens 2000、并发 3：22 个生成用例 **22/22 硬通过**、均分 **0.9215**、首次输出可用
  22/22、0 异常、总成本 **¥1.60**、P95 137s（[docs/real-model-iterate-2026-11-27.md](docs/real-model-iterate-2026-11-27.md)，E33）。

- **部署文档校准（2026-11-27）**：修正 `make soak` 仍写 4 worker 的过期说明，并把掉出表格的
  `async` 行移回；新增 L018。

- **多端口扩展配方（2026-11-27）**：新增 `deploy/shotplan@.service`、`deploy/nginx.conf`、
  `scripts/edge_proxy.py`；4 个单 worker 后端 + 边缘代理 30 分钟 **34,113 请求、0 错误、
  最大 663ms**（[docs/soak-proxy-30m.md](docs/soak-proxy-30m.md)）。nginx 本身仍需 Linux 验证。

- **质量契约测试（2026-11-27）**：新增 5 条契约，覆盖 `/api/plan` 的 6 个分段响应头、
  remote writer 配置、writer 批量落库、非 200 映射、`save_rows` 公共接口；
  单测 662 → **667**，覆盖率 **91.55%**。

- **Windows CI smoke（2026-11-27）**：新增 Windows py3.12 job，跑 ruff/mypy/unit/HTTP smoke，
  补上 Linux-only CI 看不到的路径与进程行为；多 worker 30s 长跑仍由本地 E30 证据覆盖。

- **质量收口（2026-11-27）**：修复 ruff/mypy 的 7 个问题（此前只有 pytest 绿）；
  新增 [docs/quality-assurance.md](docs/quality-assurance.md) 明确“有保证/没保证”的边界；
  README/作品集的 653 个单测、93.15% 覆盖率更新为 662/91.50%（L016/L017）。

- **定位 30s 尾延迟根因（2026-11-27）**：4 个独立端口（每个单 worker）+ 共用同一 SQLite，
  20 分钟 25,001 请求 **0 错误、最大 514ms**；`uvicorn --workers 4` 的共享 accept socket
  才是根因，不是 SQLite/writer/middleware（L015，[docs/single-writer.md](docs/single-writer.md)）。

- **纯 ASGI 中间件对照（2026-11-27）**：`SHOTPLAN_PURE_MIDDLEWARE=1` 移除 BaseHTTPMiddleware 后，
  4 worker + batch 20 分钟 24,037 请求仍有 1 次 30s 超时；中间件也不是根因，范围只剩
  uvicorn 多进程/进程调度（L014）。

- **中间件分段（2026-11-27）**：`X-Pre-Endpoint-Ms` / `X-RateLimit-Ms` 显示慢请求的
  端点前仅 1.2–1.6ms、端点各段约 45ms，而 `rate_limit` 的 `call_next` 为 30.2s；
  范围压到 BaseHTTPMiddleware 的响应流，持久化/SQLite 正式排除（L013）。

- **请求分段算平（2026-11-26）**：慢日志增加 body/queue/persist/post 段；30,256ms 的
  慢请求各段合计约 29ms，剩余 30.2s 在端点进入前/ASGI 中间件层，**持久化、SQLite、
  writer 队列全部被排除**（L012，[docs/single-writer.md](docs/single-writer.md)）。

- **writer 入队 watchdog（2026-11-26）**：每 0.5s 检查队列最老项，记录 queue age、
  CPU、线程数；20 分钟 4 worker/23,024 请求的 1 个 30s 错误没有任何 >2s 队列日志，
  说明卡点在 writer 看到行之前，而不是 SQLite commit（[docs/single-writer.md](docs/single-writer.md)）。

- **RunWriter 内部分段（2026-11-26）**：记录 `queue_wait_ms_max` / `write_ms_max` /
  `slow_events`，`SHOTPLAN_WRITER_LOG` 写慢批次；20 分钟 4 worker 的 4 个错误没有
  任何 >1s 的 `_write` 日志，说明等待在写者线程启动前，而不是 commit 内部（L011）。

- **写路径分段（2026-11-26）**：`/api/plan` 增加 `X-Pipeline-Duration-Ms`，慢日志同时记录
  总耗时与 pipeline；复现到 30,352ms 的请求里 pipeline 仅 2.2ms，时间在 `store.save`。
  4 worker + batch + 禁 keep-alive 30 分钟 33,223 请求/5 错误；sidecar + 双端禁复用
  20 分钟 22,622/2 错误——单写者仍未消除长尾（L010，[docs/single-writer.md](docs/single-writer.md)）。

- **连接复用对照（2026-11-26）**：`soak --no-keepalive` 显示 4 worker + `off` 在
  **13,449 请求中 0 错误、最大 271ms**；此前的 `off` 4 次超时是 httpx keep-alive
  复用造成的客户端假尾延迟（L009）。`batch` + 禁用复用仍有 4 次超时/10.5 分钟，
  持久化等待是独立问题。

- **持久化排除实验（2026-11-26）**：4 worker + `off`（完全不落库）20 分钟仍有 **4 次
  `ReadTimeout`、最大 30s**，5 个 >1s 请求；说明尾延迟不依赖 SQLite/sidecar，
  持久化整体可排除（[docs/soak-off-4w-20m.md](docs/soak-off-4w-20m.md)）。修复 `off` 模式
  把成功请求误算为丢写的指标错误（L008）。

- **单写者 sidecar 验证（2026-11-26）**：新增可选 `writer_service`、`RemoteRunSink`、
  `RunStore.save_rows` / `RunWriter.submit_row`；30 分钟 4 worker 对照仍有 **11 次
  `ReadTimeout`、最大 30s**，1 worker 对照 0 错误、最大 512ms。结论是否定的：写竞争
  不是唯一原因，sidecar 不设为默认（[docs/single-writer.md](docs/single-writer.md)）。

- **5 小时 4 分长跑（2026-11-25）**：1 worker、batch、并发 6、0.5s；
  **304.03 分钟、195454/195454 成功、0 错误、0 重启、0 丢写**；10.71 req/s，
  P50/P95/P99.9 48.66/89.89/169.23ms，最大 490.08ms，0 个 >1s 慢请求
  （[docs/soak-5h.md](docs/soak-5h.md)）。

- **修错记录制度（2026-11-24）**：新增 [docs/lessons.md](docs/lessons.md) 错题本，固定「症状/根因/修复/验证/防复发」五项；本次补记 L001–L006。顺手修正 README「十四份材料」实际列了十五份的数量错误，作品集一页纸同步。

- **审计修复（2026-11-24）**：ICS 增加 `VTIMEZONE`，不再只靠 `TZID` 让客户端猜时区；
  `RunStore.count()` 替代长跑每 30 秒的全表 `summary()` 聚合，避免测量本身干扰写路径；
  `soak` 启动时按 PID 清理被强杀进程留下的 `shotplan-soak-*` 临时库（4h24m 那次留下 789MB）。

- **45 分钟无人值守收口（2026-11-24）**：1 worker、batch、并发 6、0.5s；
  **45.02 分钟、28816/28816 成功、0 错误、0 重启、0 丢写**；10.67 req/s，
  P50/P95/P99.9 54.64/87.51/150.75ms，最大 519.14ms，0 个 >1s 慢请求
  （[docs/soak-45m.md](docs/soak-45m.md)）。原 8 小时计划按 21:00 截止，
  4h24m 时手动停止，部分记录见 [soak-partial-4h24.md](docs/soak-partial-4h24.md)。

- **长跑实时状态（2026-11-24）**：`evals/soak.py` 新增 `--status/--live`，每 30 秒重写
  `evals/out/soak-*-status.json` 与 `soak-*-live.md`；长跑不用等结束就能看到请求、错误、
  重启、落库行数。已启动 8 小时无人值守运行（1 worker、batch、并发 6、0.5s）。

- **默认部署切到 batch + 1 worker（2026-11-24）**：`deploy/shotplan.service` 与
  `.env.example` 默认改为 `SHOTPLAN_PERSIST_MODE=batch`、`SHOTPLAN_WORKERS=1`；
  30 分钟新默认长跑 **1154/1154 成功、0 错误、0 丢写**，P99.9 99.74ms、最大 137.74ms、
  0 个 >1s 慢请求（[docs/soak.md](docs/soak.md)）。

- **soak 默认改为 1 worker（2026-11-24）**：E29/2 worker 对照显示，`batch` 下从 2 worker
  就开始出现 30s 级尾延迟；`make soak` 与 `soak.py` 的默认 worker 数从 4 改为 **1**，
  `docs/soak-index.md` 把旧的 4 worker 报告标为历史基线。

- **2 worker 高强度对照（2026-11-24）**：60 分钟、batch、并发 6、0.25s；
  **69103 请求、69092 成功、11 个错误、0 重启、69099 行、0 丢写**；19.19 req/s，
  P50/P95/P99.9 40.27/65.32/217.86ms，最大 30.0s，慢请求 >1s 有 20 个
  （[docs/soak-high-60-2w.md](docs/soak-high-60-2w.md)）。结合 1 worker 2 小时 0 错误、
  4 worker 2 小时 20 错误：多进程 SQLite 写竞争从 2 worker 就开始出现。

- **E29 交替长跑：长尾与 worker 数相关（2026-11-23）**：新增 `evals.soak_ab` 与 `make soakab`，
  同一会话内 1/4 worker 交替各 2 轮 × 10 分钟、并发 8。4 worker 两轮都出现 30s 级停顿
  （11 个 `ReadTimeout`、31 次 >5s、最大 30.0s），1 worker 两轮 0 次、最大 0.84s，判定 confirmed
  （[docs/soak-ab.md](docs/soak-ab.md)）。`soak.py` 报告新增 P99.9 / 最大 / >1s / >5s；
  `deploy/shotplan.service` 的 worker 数改为 `${SHOTPLAN_WORKERS}`，batch 建议设 1；
  长跑报告索引见 [docs/soak-index.md](docs/soak-index.md)。

- **单 worker 高强度 120 分钟（2026-11-23）**：1 worker、batch、并发 6、0.25s；
  **120.03 分钟、142751/142751 成功、0 错误、0 重启、0 丢写**；19.82 req/s，
  P50/P95 42.34/83.57ms（[docs/soak-high-120-1w.md](docs/soak-high-120-1w.md)）。
  对比 4 worker 同负载：134042 请求、20 个 `ReadTimeout`、18.61 req/s——多进程 SQLite
  写竞争是长尾来源，当前写模型下单 worker 反而更稳、吞吐略高。

## [0.11.0] - 2026-11-23

### Added

- **高强度 120 分钟长跑（2026-11-23）**：4 worker、batch、并发 6、每 0.25s 一请求；
  **120.03 分钟、134042 请求、134022 成功、20 个 `ReadTimeout`（0.015%）**、
  0 重启、134041 行落库、0 丢写；18.61 req/s，P50/P95 44.69/66.83ms
  （[docs/soak-high-120.md](docs/soak-high-120.md)）。超时率约 10 次/小时，是持续长尾，
  不是随时间恶化；超时请求的行基本都已落库。

- **高强度 60 分钟长跑（2026-11-22）**：4 worker、batch、并发 6、每 0.25s 一请求；
  **60.03 分钟、71887 请求、71881 成功、6 个 `ReadTimeout`（0.008%）**、0 重启、
  71887 行落库、0 丢写；19.96 req/s，P50/P95 33.56/70.06ms
  （[docs/soak-high-60.md](docs/soak-high-60.md)）。6 个超时都是响应超时、行已落库，
  说明 20/s 下仍有偶发长尾；`soak.py` 同时补了并发模式与 Windows `keep_awake`。

- **120 分钟无人值守长跑（2026-11-22）**：4 worker、batch、每 1.0s 一请求；
  **120.03 分钟、6784/6784 成功、0 错误、0 重启、0 丢写**，P50/P95 55.33/89.09ms
  （[docs/soak-batch-120.md](docs/soak-batch-120.md)）。

- **自动重启验证（2026-11-22）**：`soak.py` 新增 `--kill-at-minutes`；30 分钟、4 worker、
  batch，第 10 分钟 `taskkill /F` 杀掉服务后自动重启。**1730/1730 成功、0 错误、
  0 丢写、1 次重启**，P50/P95 32.44/59.92ms（[docs/soak-restart-30.md](docs/soak-restart-30.md)）。

- **60 分钟无人值守长跑（2026-11-22）**：4 worker、batch、每 1.0s 一请求；
  **60.03 分钟、3402/3402 成功、0 错误、0 重启、0 丢写**，P50/P95 56.58/85.21ms
  （[docs/soak-batch-60.md](docs/soak-batch-60.md)）。

- **sync 模式 30 分钟长跑（2026-11-22）**：4 worker、每 1.0s 一请求；
  **1722/1722 成功、0 错误、0 重启、0 丢写**，P50/P95 43.37/62.01ms
  （[docs/soak-sync-30.md](docs/soak-sync-30.md)）。`soak.py` 支持 `--report` 指定报告路径。

- **无人值守长跑 + systemd（2026-11-22）**：新增 `evals/soak.py` 与 `make soak`；
  30.0 分钟、4 worker、batch、每 1.5s 一请求：**1165/1165 成功、0 错误、0 重启、
  0 丢写**，P95 61ms（[docs/soak.md](docs/soak.md)）。`deploy/shotplan.service` 提供
  `Restart=always` 的无人值守 unit。

- **导出补齐（2026-11-22）**：CLI 新增 `shotplan export --run-id <id> --format md|ics`；
  ICS 按 RFC 5545 折行（每行 ≤75 字节，UTF-8 字符不被截断）；Markdown 也渲染不可行原因（页面不可行视图加入口）；
  `serve --persist-mode` 补上 `batch` 选项。新增 3 个测试。

- **方案导出（2026-11-22）**：新增 `GET /api/runs/{run_id}/export.md` 与 `export.ics`，
  Web 结果区加下载链接。Markdown 是可直接转发的行程单；ICS 每个时间块一个 `VEVENT`，
  使用 `Asia/Shanghai` 时区。导出只读存储的 payload，不重跑规则。新增 4 个测试。

- **batch 契约进 CI（2026-11-22）**：`evals.batch_lab --check` 跑 1 worker、40 请求，
  断言 sync / async / batch 三组都是 0 错误、0 丢写；第 **40** 道门禁。

- **batch 硬杀验证（2026-11-22）**：3 轮 × 20 请求，`taskkill /F /T` 硬杀 uvicorn 后
  重新打开库，**60/60 行都在，0 丢写**（E28，[docs/batch-kill.md](docs/batch-kill.md)）。

- **新增 `batch` 持久化模式（2026-11-21）**：每个请求仍等到 commit 再返回，但并发请求
  共享一次提交。并发 8、200 请求：1 worker **3.24×**、4 worker **1.34×** sync 吞吐，
  P95 分别 139→54ms、138→69ms，0 丢写（E27，[docs/batch-write.md](docs/batch-write.md)）。
  默认仍是 `sync`；单请求没有可合并对象，batch 不给单请求提速。

- **E26 单请求阶段拆解（2026-11-21）**：同一 brief 各跑 50 次，in-process 1.09 ms、
  HTTP off 3.32 ms、HTTP sync 25.89 ms；**同步写库 22.58 ms（87%）**、HTTP/JSON 2.22 ms
  （9%）、pipeline 1.09 ms（4%）。预测「sync 慢 2–3×、preflight 最大」，实测 3.9× 且
  `generate` 最大（0.17 ms），E26 判 partial；见 [docs/stage-profile.md](docs/stage-profile.md)。
  同轮试过 `synchronous=normal`，只省约 1 ms，未采用。

- **E24 多 worker 写库复测（2026-11-20）**：1/2/4 worker 各 200 请求，两个解释器下丢写均为 0；
  但 v0.8.0 记录的 4 worker **0.52×** 回落不再复现（3.13 为 **2.99×**、3.12 为 **2.61×**），
  单 worker 绝对吞吐从 250/s 降到 29–48/s。旧快照是历史，当前快照由本次 3.13 运行生成；
  见 [docs/write-lock-retest.md](docs/write-lock-retest.md)。

- **修复 4 worker 冷启动的 SQLite 建表竞争（2026-11-20）**：复测中出现过 1 个 503
  `attempt to write a read-only database`。`RunStore._init` 对 `locked/readonly/busy`
  重试 3 次（50/100/150 ms），对永久错误不重试。修复后一轮 5 场景 0 错误；再用
  `startup_race_lab` 做 **20 轮 × 4 worker 冷启动**（E25）：**0 启动失败、0 个 503、
  0 丢写**。这仍不能证明概率为零；`http_load --check` 只跑 1 worker，覆盖不到这个竞争。

- **E23 确认：styling 比例改用四舍五入，3 小时档不再丢 1 分钟（2026-11-20）**：
  `180 * 0.35` 的浮点结果是 62.999…，原来的 `int()` 把它截成 62；改成 `int(round(...))`
  后是 63。80 条主集 hard_pass 仍 80/80、avg_score 0.9796 不变（E23 confirmed）。

- **Prometheus 抓取与告警配置（2026-11-19）**：新增 `deploy/prometheus/shotplan.yml`
  （15s 抓取 `/metrics`）与由 `docs/slo.md` 生成的 `shotplan.rules.yml`（5 条告警）。
  `scripts/check_deploy_config.py` 校验规则与文档同源、每条告警有 `expr/for/severity/summary`、
  表达式里的 `shotplan_*` 指标在 `observability.py` 中真实存在；另附 `blackbox.yml` 的
  `http_2xx` 模块（job 保留注释，接上 exporter 再启用）。第 39 道门禁。密钥仍由代理/配置管理注入，仓库不写。

- **`.env` 不再导出到子进程（2026-11-19）**：`load_dotenv()` 改为写入模块私有字典，
  `_env()` 优先读真实环境变量。uvicorn worker / `cli --reload` 不再顺带继承开发机的 key；
  每个进程自己加载 `.env`。测试从「断言 `os.environ` 被改写」改成「断言没有被改写」。
  文档同步：生产用环境变量注入，或设 `SHOTPLAN_SKIP_DOTENV=1`。

- **改常量清单：从 AST 生成「漏改会被谁抓到」（2026-11-19）**：新增
  `scripts/build_constant_checklist.py` 与 `docs/constant-checklist.md`。逐常量列出按名绑定
  （模块与行号）、`RULES` f-string 里的规则映射、卡边界的探针组和变异覆盖。11 个标量常量里
  只有 3 个有探针、3 个有变异，**8 个两者都没有**——这个数字比「门禁全绿」更能说明护栏缺口；
  清单同时写明它看不见的东西（复制成字面量的副本）。第 38 道门禁。

- **可行性下限补上变异：能拦住，但只有一条用例在守（2026-11-19）**：`MIN_FEASIBLE_HOURS`
  此前既无探针也无变异。新增 `feasibility/no-min-hours`（把 feasibility 模块绑定的 1.5 小时
  改成 0），9/9 变异被拦、回滚一致；但只有 **1 条** infeasible 用例真的翻车。这条下限实际上
  只由一条用例守着——结论是真话，样本很薄。实验 E21 先写预测「能拦住」，随后确认。

- **E22 被推翻：评测集看不见 50 元的最低转场成本（2026-11-19）**：给
  `MIN_TRANSFER_COST_CNY` 加 `feasibility/no-min-transfer-cost` 变异（改成 0），10 个变异里
  只有它存活——80 条用例没有一条落在「最低预算 ±50 元」的窗口里。这个常量实际由
  `tests/test_feasibility.py` 对 `min_budget_cny` 的断言守着，变异门禁看不见它。结论记为
  refuted，变异不保留：不能把已知幸存者留在门禁里。

- **可行性探针：闸门常量失效时，不生成方案也能被抓到（2026-11-19）**：新增
  `evals/probes/budget-floor.jsonl`（4 条）与 `hours-floor.jsonl`（3 条），以及
  `run_feasibility_group`——它直接断言「该拒绝的拒绝、该放行的放行」，不经过 planner。
  `baseline` 分别是 4/4、3/3；把 `MIN_TRANSFER_COST_CNY` / `MIN_FEASIBLE_HOURS` 改成 0
  之后，边界内侧各翻 1 条（BF01 / HF01）。这正是 E22 里 80 条评测集漏掉的那类改动；
  清单的探针覆盖从 3 个常量变成 5 个。

- **软规则探针：分数掉没掉，也要有人看（2026-11-19）**：`SHOOT_TOO_SHORT` 是软规则，
  不影响 `hard_pass`，方案级探针看不见。新增 `shoot-floor` 组：把同一份方案的拍摄块压到
  `floor - 1` 与正好 `floor`，前者应命中、后者不应命中；把 `MIN_SHOOT_BLOCK_FLOOR` 改成 0 后，
  1.5 小时那档（门槛 30 → 22）的 below 断言失守。清单的探针覆盖从 5 个常量变成 7 个。

- **备选与溯源也进了软规则探针（2026-11-19）**：新增 `alternatives` / `source-refs` 两组，
  把方案的 `alternatives` 清零、`source_refs` 只留 1 条，断言 `NO_ALTERNATIVE` /
  `NO_SOURCE_REF` 命中；`baseline` 各 6/6，禁用校验端常量后各 3/6，最低分分别从
  0.8025 → 0.8225、0.7775 → 0.8425。清单的探针覆盖 7 → 9，只剩 `STYLING_*` 两个。

- **STYLING_* 补行为测试（2026-11-19）**：`styling_minutes_for()` 此前只有间接覆盖。
  新增 1.5 / 2 / 3 / 4 / 5 小时五档断言：前两档压到 60 分钟下限，3h 是 62 分钟
  （`180 * 0.35` 浮点结果是 62.999…，`int()` 截断），4h 是 84，5h 才允许 85 分钟原值。
  这两个常量仍没有探针/变异，但至少有了直接断言。

- **清单补「函数测试」列（2026-11-19）**：从 `constraints.py` 的函数体反查常量，再找**直接
  import 这些函数**的测试。`STYLING_*` 与 `MIN_SHOOT_BLOCK_*` 现在能看到 `test_timeline.py`；
  11 个常量里 9 个有探针、4 个有变异、2 个仅靠函数测试，没有一个完全裸奔。

- **边界探针：单边改动必须被检出（2026-11-18）**：新增 `evals/probes/`（`transfer.jsonl` 12 条、
  `budget.jsonl` 4 条）与 `evals/probe_lab.py`。转场组每条 brief 卡在「刚好排得下第二个地点」
  （拍摄块 68–95 分钟）；预算组每条的成本刚好等于预算，1 元容差就能决定结果。
  三个场景跑同一批：`baseline` 12/12、`one-sided`（只在校验端收紧规则）**0/12**、
  `both-sides`（两端同步）12/12；预算组 4/4、0/4、0/4（生成端不读容差，单边即全部）。第 37 道门禁。

  这个对比才是探针的意义：常量在多个模块里各有一份（`from constraints import X` 复制值），
  只改一份不是「改规则」，而是让两个组件对规则产生分歧。真正的风险不是「常量取多少」，
  而是「改常量时漏了一处」——探针让这种遗漏立刻变红。

- **E19 的结论被修正一半：soft 规则不该用通过率衡量（2026-11-18）**：查规则表发现 16 条规则里
  只有 10 条是 hard，`SHOOT_TOO_SHORT` 是 **soft**——它影响分数，不影响 `hard_pass`。
  所以 E19「`MIN_SHOOT_BLOCK_MINUTES` 会让 ≥10 条 brief 失败」的预测从一开始就不可能成立。
  敏感性表加了「控制」列：6 个常量里只有 2 个直接参与硬判定。修正后：hard 常量最多影响 3 条；
  soft 常量连均分都不动（这批 brief 的拍摄块都远大于 90 分钟，没跨过门槛）；
  可行性常量 ±50% 没跨过任何 brief 的边界。
  **「评测集不敏感」这个结论只能用于 hard 常量**——拿通过率衡量 soft 规则是用错了尺子。

- **余量恒为 0：灵敏度被「整地点」粒度锁死（2026-11-18）**：E20 对主集 80 条逐条计算
  `hours×60 − 方案跨度`，69 条可行 brief 的余量**全部为 0**——不是巧合：planner 会把最后一块
  拍摄拉伸到结束时刻，所以方案总是排满的。这否定了「余量吸收参数扰动」的解释。
  真正的限制是粒度：方案能调的最小单位是 60 分钟以上的拍摄块，而常量扰动带来 5–20 分钟，
  跨不过那一档。E19 的连续指标（平均地点数 1.55 → 最极端 1.59）印证了这一点——
  不是「通过率太粗」，是方案没有比一个地点更细的旋钮。

  要让这些参数可测，需要时长更紧的 brief：刚好够两个地点、差十分钟就排不下。
  那是评测集设计的问题，调参解决不了。四份分析页由 `make analysis` 一次重建，
  不进 `make gates`——常开的诊断只是更慢的门禁。同时补上了此前只有声明、
  没有实现的 `make sample` / `thresholds` / `analysis` 三个目标。

- **敏感性扫描：这个评测集对 ±50% 的参数扰动几乎不敏感（2026-11-18）**：逐个扰动 6 个关键常量
  （×0.5 / ×1.5），在主集 80 条上比较。最多的一条（`MIN_TRANSFER_MINUTES`）只让 3 条从通过变失败，
  其余 4 个一条都不变，`MIN_SHOOT_BLOCK_MINUTES` 也是 0——E19 预测「≥10 条」，判 refuted。
  含义是：**用当前评测集分辨不出这些常量的精确值**。两种解释（排期有余量；通过与否由可行性拒绝和
  评分下限决定）指向同一个实践结论：为这些参数建模、调参的收益很低。E17/E18 两次测转场模型测不出
  差别，根因就在这里——不是模型选得对，是这面尺子看不见它。这张表应该放在任何参数实验之前。

  方法上的教训：第一版用 `value * factor` 把 int 变成 float，两个方向都报 69 条失败——
  那不是敏感性，是类型错误。扰动必须保持被扰对象的类型，已加测试锁定。

- **转场模型的四种取法，以及一个错了一个量级的预测（2026-11-18）**：新增
  `domain/transfer.py`（fixed / lower / rms / mean / sum）和 `evals/transfer_model.py`。
  同一批 92 条 brief 各排一次：fixed 78/81、lower 78/81、rms 76/81、mean 77/81、sum 73/81。
  E17 预测「rms 会让 10–25 条 brief 少排一个地点」，实测 **2 条**，判 refuted。
  原因在主集是西安：地点半径集中在 10–20 分钟，`rms` 与固定值的差距只有个位数分钟。
  真正会拉开差距的是 E16 里洛阳、杭州那种「一地在城郊一地在城里」的城市，而主集里没有它们。
  这个实验的结论因此是局部的，报告里写明了。

  两个副产物：`lower` 与 `fixed` 完全相等，因为所有策略都与 20 分钟取大——约束转场的不是几何，
  而是「最短留 20 分钟补妆搬器材」这条生意规则；第一版没取下限时 `lower` 崩到 26/81，
  排出了 5 分钟的转场。另外变异测试抓到我复制了一份常量（`FIXED_MINUTES = 20`），
  导致 `planner/no-transfer` 变异存活——改成引用 `MIN_TRANSFER_MINUTES` 后恢复拦截。

- **20 分钟转场够不够：给上下界，不假装给答案（2026-11-18）**：调度器把每次转场当成常量
  20 分钟，知识库却记了每个地点到中心的时间，两者从没对照过。用三角不等式
  `|a−b| ≤ 两点时间 ≤ a+b` 把 248 对同城地点分成三类：**21 对必然不够**（8%）、
  0 对必然够、227 对「可能」——92% 落在区间内，E16 的预测（≥80%）成立。
  但「可能」不等于「对」：这个测量只证明常量不是明显错的。
  真正的问题在洛阳（25% 的配对必然不够）和杭州（18%）：一地在城郊、一地在城里，
  20 分钟在结构上就不够。修法不是把常量调大——那会让市中心的短转场也被迫留 40 分钟——
  而是按地点算，知识库已经有那个数了。第 36 道门禁。

- **每个阈值都标注了它凭什么（2026-11-18）**：新增 `scripts/build_thresholds.py`，从
  `constraints.py` 读出 11 个标量常量，保留各自上方的注释，并标出注释里是否引用了实际运行。
  结果：**2 个有实测依据**——`MIN_SHOOT_BLOCK_FLOOR` 来自「7/8 real-model 失败其实是物理上做不到」，
  `STYLING_SHARE` 来自 C46 那次被压到 5 分钟的拍摄块；**9 个是设计选择**。
  这不是缺陷：产品参数就该先有值、再等失败来修正。但被追问「为什么是 60 不是 50」时，
  诚实的答案是「这是起点，E04/E06 正在动它」，而不是编一个来源。第 35 道门禁。

- **门禁稳定性实测：本机 8 道全稳，抖动更可能来自运行器（2026-11-18）**：
  `evals.gate_stability` 把依赖时序与负载的 8 道门禁各连跑 3 次。本机（Windows 11，18 核）
  全部 3/3 通过，最慢的是 `persist_lab`（13.2s）。于是那次 CI 失败要么发生在别的门禁上，
  要么与运行器有关——GitHub 的共享 runner 核数少得多，并发型门禁在 2 核上本来就会慢一个量级。
  两种可能都不该用放宽阈值或加重试来处理：前者等 `evals/out/gates.log` 指认，
  后者应该按运行器能力分档。这个脚本不进 `make gates`——诊断工具连跑 24 次，
  不值得每个 PR 都付这个钱；报告写清了测量环境，因为结论的含义取决于在哪跑。

- **CI 失败时留下门禁日志（2026-11-18）**：`8ce7373` 的 CI 在 `make gates` 这一步失败，
  而下一版（内容只多不少）全过，说明是偶发失败。排查时手上只有「make gates exited 1」——
  命令输出散在 job 日志里，而 job 日志需要独立权限、拿不到。现在门禁输出 tee 到
  `evals/out/gates.log` 并随 artifact 上传，`pipefail` 保证失败仍然让步骤变红。
  下次抖动可以直接看到是哪一道、错在哪个断言，而不是重跑碰运气。

- **README 的示例输出改成生成物（2026-11-18）**：那段示例是手抄的，已经过期——写着大雁塔与城墙、
  870 元，实际跑出来是青龙寺与广仁寺、750 元。不会有人发现，因为代码块看起来总是合理的。
  现在由 `scripts/render_readme_sample.py` 跑一次离线 planner，替换 `<!-- sample:begin/end -->`
  之间的内容，`make gates` 校验它与实际输出一致（第 34 道门禁）。plan id 每轮随机，
  统一替换成固定占位，否则没法逐字比对。

- **规则、测试、实验是三种不同的证据（2026-11-18）**：台账加了 `rules` 字段，
  E01 / E04 / E06 标出它们探测的规则；`python scripts/kb.py --why SHOOT_TOO_SHORT`
  现在能回答「这条规则有几份文档解释、被几条实验检验过门槛」。
  顺带修了一个恒为 0 的指标：健康页的「无文档解释的规则」一直是 0/16，因为生成物
  `rule-map.md` 列出了全部规则、被当成了「解释文档」。一个永远显示正常的指标比没有指标更危险——
  排除生成物后真实值是 2/16（`TIME_OVERLAP`、`MAKEUP_ORDER`），补上解释后回到 0/16，这次是真的。
  概览新增「被实验检验过门槛的规则」：2/16。规则全部写了、全部有测试、全部有文档，
  但只有两条的门槛被实验探测过——改阈值之前应该先看这个数，而不是等改完再说。

- **决策索引补到 18/18，并修掉一处自己制造的误报（2026-11-18）**：用 `--decide` 补了 8 条
  （盲测集独立存放、引用必须可解析、单一 Settings、评分确定性、模糊测试门禁、
  对照实验优先、写后置持久化、派生解释）。补完发现队列仍把这些 ADR 列成「缺失效条件」——
  分类规则只认代码引用，不认 `breaks_if`，于是刚还完的债又被记了一笔。
  现在 ADR 只要在索引里就不再进 P2：决策需要的锚点是可观测的失效条件，不是代码引用。
  P2 从 13 项降到 7 项，剩下的全是「测量做了但没登记编号」的历史报告。

- **反查：改一个文件之前，先问它牵连了哪些记录（2026-11-18）**：
  `python scripts/kb.py --why <path>` 列出直接引用它的文档、反引号里提到它文件名的文档、
  依赖它的决策、把它当证据的实验。这是所有引用检查的反向边——门禁回答「文档还对不对」，
  反查回答「我要动的东西牵连了什么」。对 `constraints.py` 跑一次会看到 4 份直接引用、
  8 份文件名提及、3 条决策（D02/D06/D07）和 3 条实验（E04/E06/E09）。
  同时把 `docs/portfolio/` 从知识库统计里排除：那不是项目记录，报告审计早已排除它，
  知识库统计却没有，两份报告因此对「哪些文档算语料」给出了不同答案。排除后 63 → 59 份。

- **决策索引也变成命令（2026-11-18）**：`python scripts/kb.py --decide ...` 追加一条决策，
  自动分配编号、填复核日期、校验 ADR 与实验引用，写完顺手重生成三份页面。
  三条硬拒绝：ADR 不存在、没写 `--breaks-if`、失效条件像「等以后业务需要的时候再说」。
  第一条用它登记的是 ADR 0007（可行性判定在生成之前），依据引 E15——也就是昨天那个
  「判定存在、但算术不完整」的漏洞。决策索引 9/18 → 10/18。

- **实验台账升级为命令：预测必须是写入动作，不是事后回忆（2026-11-18）**：
  `python -m evals.experiment_log --open ...` 分配编号、写入待结条目、顺手刷新报告页；
  `--close E15 --verdict ... --to ... --evidence ...` 填实测并校验证据文件真的存在。
  两处硬拒绝来自 E08 的教训：`--expect` 含「或」直接拒绝（两个可能指标等于没有指标），
  缺 `--metric` 同样拒绝——原先这两条只在报告里提示，而报告不会在该看的时候被打开。
  改判也拒绝：已结案的条目要翻案，只能手工编辑并写明原因。

- **用这条命令做的第一个实验：新规则有没有误伤（2026-11-18）**：
  E15 先写预测「盲测集 320 条里被拒绝 0 条」，再跑扫描：
  四组共 442 条 brief，主回归 80、三城 12、盲测 320、红队 30，
  盲测集全部可执行，0 误伤。结果见 [feasibility-sweep.md](docs/feasibility-sweep.md)，
  `evals.feasibility_sweep --check` 是第 33 道门禁。门禁 32 → 33。

- **真实模型调用不再静默（2026-11-18）**：跑一次 README 的快速开始来验证「不需要 key」这个承诺，
  结果在克隆目录里跑出了 `provider=openai_compatible` 并真的调用了一次。原因不是配置错，
  而是 `load_dotenv` 找的是**包所在目录**的 `.env`（editable 安装指向原仓库），克隆并不隔离配置。
  现在 `plan` 在非 mock provider 下会先往 stderr 打印一行提醒（含离线开关），README 也写清了这一点。
  测试用替身 provider 验证「提醒先于调用」，不产生真实请求。

- **决策索引区分「依据」与「案例」（2026-11-18）**：`docs/decisions.jsonl` 拆出 `examples` 字段。
  D08（prompt 版本化）引用 E03，但 E03 是「v3 不如 v2」的被推翻实验——它不是这条决策的依据，
  而是它的案例。原先只有一个 `evidence` 字段，检查器于是把这条决策报成「依据已被推翻」，
  等于把自己的最佳示例当成了错误。现在只有 `evidence` 参与推翻检查。

- **一次没有做成的检查，以及为什么不做（2026-11-18）**：想把手改过的过期数字自动化，
  于是扫了全部文档里的「N 个用例 / N 条规则 / N 道门禁」，与代码真值比对。
  63 份文档里 25 处「不一致」，逐条看真正过期的 **0 处**——其余是历史语境、序数、局部计数。
  机器分不清「当前值」与「当时的值」，这项检查没有进门禁。结论与判断依据写进
  [kb.md](docs/kb.md) 的盲区一节，避免以后重复尝试。

- **三城补充回归，以及它抓到的一个缺陷（2026-11-17）**：E08 的结论是主回归集只覆盖
  5 城，新增的成都 / 北京 / 开封只出现在盲测集里，而盲测集由 `make mine` 一次生成、
  门禁不重跑。并入主集会破坏 v1–v6 的可比性，所以 12 条用例放在
  `evals/cases_city/` 单独跑：[city-gap.md](docs/city-gap.md) 逐例列出结果，
  `evals.city_gap --check` 是第 32 道门禁。
  写用例时先写期望再跑，第一版就把「3 小时跑两个 90 分钟地点」标成「应当可执行」。
  实际 good 生成了一份只排进一个地点的方案，另一处必去地点消失，报
  `MISSING_REQUIRED_LOCATION`。根因是可行性判定只算「最便宜的单地点」与「最短闭环」，
  没把多个必去地点的停留时间加起来；补上 `TIME_BELOW_REQUIRED_LOCATIONS` 后，
  这类 brief 在生成前就被拒绝，并说明还差多少分钟。门禁 31 → 32。

- **知识库自检：让记录本身也能被证伪（2026-11-17）**：新增
  [kb.py](scripts/kb.py)，检查三类可机械解析的引用——文件路径是否存在、
  反引号里的函数是否还有定义、实验编号是否在台账里。第一版把「像标识符的
  反引号内容」全当引用，1027 个 token 里 888 个解析失败，误报率 86%，
  于是范围收窄到有确定解析器的三类，其余只报告不拦截。
  另有 `docs/decisions.jsonl`：给 ADR 补「什么情况下该推翻它」，
  并交叉检查「某条决策引用的实验是否已被推翻」。三份生成页
  （[kb-health.md](docs/kb-health.md)、[next.md](docs/next.md)、
  [HANDOFF.md](docs/HANDOFF.md)）由脚本渲染，`--check` 比对磁盘与数据。
  口径、豁免规则与已知盲区见 [kb.md](docs/kb.md)。门禁 30 → 31。

- **扩城实验结案：E08 从「待结」变「部分成立」（2026-11-17）**：实测
  盲测集覆盖 8 城 × 40 条，但 80 条主回归集仍只覆盖 5 城，新增的
  成都 / 北京 / 开封在回归集里是 0 条。也就是扩城买到了「能服务更多城市」，
  没买到「更早发现这三城的退化」。数据与两种补法见
  [city-coverage.md](docs/city-coverage.md)。这条实验挂了三天，原因是预测写成
  「通过率**或**覆盖度提升」且没有 metric——两个候选指标等于没有指标；
  台账报告现在会点名这类无法判定的写法。台账：待结 1 → 0。

- **数字与时刻解析：让「便宜 300」真的变成 1300（2026-11-17）**：新增
  [nlq.py](src/shotplan/nlq.py)。追问层此前只会做加法——白名单里只有「多/加/提高」，
  金额靠固定步长 300，因此「砍一点」「便宜 300」「预算两千」「降到 800」全部落到「未识别」。
  新模块用字符级规则读中文数字（含「两千五」「一千二」这类口语省略）、判断单位与
  绝对/相对（「降到 800」是绝对，「便宜 300」是相对），并把「下午五点」读成时刻。
  两条自我约束：**带单位的数一律当绝对量**（"4 个小时"就是四小时，不叠加"砍一点"）；
  **没有时段词的「六点」不猜**（06:00 与 18:00 同样可能，猜就是撒谎）。

- **风格否定替换：位置决定语义（2026-11-17）**：`followup.py` 增加 styles 解析。
  「不要唐制了，换宋制」按每个风格名前 4 个字符判断该次提及是否被否定，而不是全句扫否定词——
  否则同一句里被否定的和被点名的会被一起拒掉。去掉唯一风格会被**明确拒绝**并说明原因，
  不产出一个空的 styles 列表。

- **软规则 `END_AFTER_DEADLINE`（2026-11-17）**：「赶下午五点的高铁」现在会被校验。
  规则 15 → 16：方案结束时间晚于 brief 里写明的离开时刻即报软问题。
  这一步是必要的——识别到却只写进 preferences、没有任何规则读它，等于给方案加了一句注释。

- **实验台账：预测先写，事后不能改口（2026-11-17）**：新增 `evals/experiments.jsonl`
  （11 条真实实验）、`evals/experiment_log.py` 与自动生成的
  [experiments.md](docs/experiments.md)，成为第 30 道门禁。
  每条记录在动手**之前**写下问题、改动与预期，做完填实测与四种判定之一
  （确认 / 推翻 / 部分 / 待结）；`evidence` 必须指向真实文件，否则加载直接失败——
  点不动的结论不写进台账。
  - 首次汇总暴露两件事：**推翻率只有 20%**（2/10），而 **11 条实验散在 10 个方向**，
    没有任何一条累积到 3 次。报告对此的读法是：大部分实验只测「改动有没有效果」，
    没测「方向对不对」；分散则说明在各处试探，而不是在一条线上逐步否定。
  - 台账第一次用就抓到自己一条：**「加城没帮助」这个判断没有对照实验**。
    E08 被标为「待结」且证据留空——此前那句话是主观判断，不是结论。
  - 9 个测试守着数据质量：缺字段、重复 id、非法判定、证据文件不存在都会失败；
    另有两条测「样本少于 5 条时不许给比例结论」与「推翻率偏低必须被指出」。

- **报告语料审计：先分类再提问（2026-11-17）**：新增 `scripts/audit_reports.py` 与
  自动生成的 [report-audit.md](docs/report-audit.md)，成为第 29 道门禁。
  61 份文档里 **27 份是脚本产物**，`evals.real_model_lab` 一个就留下 9 份实例。
  混在一起算文本相似度，测到的是它们共用的模板而不是论证内容，因此先按生成器签名分类：
  - **脚本报告**问「同一实验有几个实例、哪份是当前结论」，并给出命名契约：
    `X.md` 覆盖写代表当前，`X-<日期>.md` 是一次快照。
  - **人写报告**问「是否互相重复」，用 TF-IDF + 字符 bigram 余弦（中文无空格，
    bigram 是零依赖的分词替代）。列对不聚类——单链接会把 A~B、B~C 连成 A~C，
    制造出根本不相似的「一簇」。
  - **引用检查**只认 `docs/`、`src/`、`scripts/`、`tests/`、`evals/` 开头的显式路径。
    裸文件名多为假设（`rooms.json`）或叙述（「曾有坏链 0007-preflight」），
    `evals/out/` 是被清理的产物。收窄前报警 134 处，收窄后 4 处——全部是真实过时路径。
  - **孤儿**按「人写 / 脚本生成」分开：前者要处理，后者是历史实例，属正常。
  - 9 个测试守着检测器本身：宁可漏报不可误报、报告不随语料漂移、审计自身不参与审计。

- **多轮追问第一次被测量：12 例通过 5 例（2026-11-17）**：新增
  `evals/multi_turn_lab.py` 与 `evals/multi_turn/cases.jsonl`。单轮 80 例磨到
  80/80 之后，真正没被测量过的是**第一轮之后**——真实用户不会一次说清需求。
  12 条用例覆盖缩短、带金额降价、换城市继承、否定换风格、复合调整、绝对预算、
  隐含截止时间、模糊降价、跨轮继承、改回原值、时长封顶，以及「说不清时该拒答」
  的守门用例。被测对象是 `followup.py` 的确定性规则，不调用模型，因此可复现、
  失败即规则缺口。
  - 基线 **5/12（42%）**；7 条失败收敛到三个缺口：只做加法（不认识「砍/降」）、
    不解析数字（「便宜 300」「预算两千」）、不碰字段级修改与隐含约束
    （「不要唐制」「赶五点的高铁」）。
  - `--check` 成为第 28 道门禁，守的是**报告与当前规则一致**，不是用例全过——
    42% 是待改进的事实，不该被门禁挡成红灯。
  - 报告见 [multi-turn.md](docs/multi-turn.md)；5 个单测守着评测脚本本身
    （用例唯一性、空断言、拒答仍可用、报告可复现、`request_id` 不泄漏）。

- **在上一轮条件上继续调整（2026-11-17）**：新增 `src/shotplan/followup.py`，
  对上一份 `PlanRequest` 应用一小套确定性调整，而不是让模型猜「再松一点」是什么意思：
  - 支持：预算多一点（+300 元）、时间多一点（+1 小时，封顶 12）、
    再松一点 / 少转场（加偏好）、人少一点 / 安静（加偏好）、便宜一点（加省钱偏好）、
    换到已收录城市（从知识库匹配城市名）。
  - 每次返回实际改了哪些字段；识别不了就回 `recognized=false` 并提示改表单，不静默猜。
  - `POST /api/followup`（无模型调用、受请求体上限保护）；Web 端在理解结果下出现
    「在上次条件上继续调整」输入框，应用后直接回填表单。
  - 8 个单测，含「未知措辞不猜」「空输入」「确定性」与 API 契约；
    HTTP 冒烟加入该端点，真实 uvicorn 下 14/14 通过。
  - 边界：只记住**最近一次**请求，不是多轮会话；没有历史消息与指代消解。

- **可行但贴底的 brief 也会在生成前给出余量选项（2026-11-17）**：新增
  `negotiation.headroom()`，只在预检已通过、但预算或时长距理论下限不足
  300 元 / 1 小时时返回 1–2 个选项（如「预算 400 → 650」「时长 2 → 2.5 小时」）。
  每项都重新跑 `check_feasibility`，不承诺具体会多出什么——只说明余量用途，
  并写明「具体方案以生成结果为准」。`/api/understand` 新增 `headroom` 字段，
  Web 端显示「当前条件可行，但离下限很近」，点「采用」直接回填表单。
  3 个单测 + API 契约测试。

- **每个拍摄块都有可核对的排期理由（2026-11-17）**：新增 `src/shotplan/explain.py`，
  从知识库回读证据，逐块解释「为什么是这里、为什么是这个时段」：
  - 风格匹配（请求风格与地点标签的交集）、黄金窗口覆盖分钟数（与校验器同一个 NOAA 窗口）、
    是否为你点名要求、室内/天气备选、人流与天气风险。
  - 全部由代码生成，不新增模型调用，也不把理由混进 `Plan`（模型输出）。API 的
    `explanations` 字段、CLI `plan` 与 Web 方案页都会显示；生成示例同步更新。
  - 新增 7 个单测，包含「部分覆盖只报实际分钟数（不足 30 分钟用『只有』）」与
    「未知地点不抛异常」两个诚实性边界。

### Changed

- **多轮追问从 5/12 到 12/12，并做了消融归因（2026-11-17）**：四个改动分别命中不同用例，
  可加性成立（`12 − 3 − 1 − 1 = 7`，正是关掉三项后的实测值）：
  数字解析 **−3 条**、风格替换 −1 条、结束时刻 −1 条，另有 `_apply_verbal` 从「只加」扩成
  「加/减」贡献 2 条。详见 [multi-turn-attribution.md](docs/multi-turn-attribution.md)。
  - **第一次消融是错的**：我把「关掉三个新函数」当成原版，跑出 7/12，而原版是 5/12。
    差额来自我改 `_apply_verbal` 时顺手加的降向词。基线只能用 `git show HEAD:` 实测，
    不能靠关函数近似。
  - **留出集首跑 9/12**：写于实现完成之后、不参与调试的 12 句换了说法的话，三条失败
    （漏「得走」这类离开措辞、漏不带「预算」二字的「便宜一点」、保护逻辑把拒绝误记成已识别）
    都是真缺口。修完 12/12，但**同一批句子改过三次，所以它从此只是回归用例**，
    不再有泛化证据价值。报告里按这个口径写，没有把它算成"泛化到 100%"。

- **公网 Demo 判定为不做，优先级转向交互深度（2026-11-17）**：`ROADMAP` 里
  「在线 Demo 部署」与「README 放 Demo 链接」从未完成，现在明确标为不做——
  没有真实用户与反馈渠道时，上线增加的是一个需要长期维护的公开链接和一次必须做对的
  脱敏打包（仓库含 `.env`），不增加任何可验证信息。新增「当前焦点 · 交互深度」一节，
  写明验收标准：同一套 12 例多轮用例通过率往上走，且每条失败能指到明确的规则缺口。
  阶段 9 的「公网跑一周真实流量」改为**当前不投入**，检查清单原样保留，具备条件可执行。

- **默认墙钟预算 120s → 180s（2026-11-17）**：一次全量评测里 2 例精确卡在 120.4s，
  被记成「模型失败」。三次对照（同两例）拆开归因：并发 6 / 120s 两例都失败，
  并发 1 / 120s 两例都通过（≈57s/例），并发 2 / 180s 两例都通过。
  结论是 per-request 预算必须覆盖**中转站排队**，而不只是模型时间；120s 是按低并发 P99 定的。
  - 180s 与 SLO 的 P95 ≤ 180s 一致，也覆盖默认推理那套实测（P95 119.8s、个别 ~160s）。
  - 改后全量重跑：80/80、0 异常、均分 0.9346。详见 [budget-vs-concurrency.md](docs/budget-vs-concurrency.md)。
  - `docs/pipeline-contract.md` 由代码重新生成。

- **GitHub Actions 升级到 v7（2026-11-17）**：`checkout` 4→7、`setup-python` 5→7、
  `upload-artifact` 4→7，覆盖 ci / weekly-eval / kb-freshness 三个 workflow。
  `setup-python@v7` 已移除未使用的 `pip-install` 输入，本仓库没有依赖它。
- **三策略对比新增「黄金窗口内拍摄分钟数」（2026-11-17）**：每份方案的实际差异里增加
  `light_minutes`（拍摄块与 NOAA 黄金窗口的重叠分钟数），界面直接显示，
  差异文案会写「黄金窗口内拍摄多/少 N 分钟」。这样「出片优先」不再只是一个标签：
  如果它没有真的把更多拍摄放进窗口，对比会当场暴露。
  没有拍摄块的拒绝方案直接记 0，不会因为非法日期在对比里抛 `KnowledgeError`。

### Fixed

- **提交动作本身改变了审计语料，四个 Python 版本同时红（2026-11-17）**：语料读的是 git 索引，
  `git add docs/multi-turn-attribution.md` 把份数从 61 变成 62，而审计页是 add **之前**生成的。
  本地门禁在 add 前跑、通过；CI 在 add 后跑、差那一行。
  这是同一个陷阱的第二次（第一次是未跟踪的草稿被算进本地语料）。
  规则已写进 `report-audit.md` 的口径：**先 add，再 `--write`**。

- **跨平台排序差异让同一份报告在本地与 CI 不同（2026-11-17）**：`sorted(Path)` 在
  Windows 上按大小写不敏感比较、在 Linux 上区分大小写，于是 `ROADMAP.md` 与
  `evaluation.md` 的顺序在两台机器上相反。这两份文档互为最近邻、边际信息量完全相同，
  其结果是在「信息量最低」列表里互换位置，`--check` 只在 CI 失败。
  修法不是放宽比较，而是消除「排序依赖输入顺序」：语料按 `p.name` 排序
  （`str` 比较按 code point，跨平台一致），边际信息量排序加显式的名字 tiebreak。
  新增测试断言语料顺序恒等于 `sorted(names)`。

- **审计把未跟踪文件算进语料，导致本地绿、CI 红（2026-11-17）**：`docs/HANDOFF.md`
  一直未加入 git，而 `collect()` 用 `docs/*.md` 通配把它算了进去——本地报告写
  「62 份」、CI checkout 后写「61 份」，`--check` 于是本地通过、CI 四个 Python 版本全部失败。
  改为 `git ls-files docs` 过滤：**被审计的语料是仓库，不是工作目录**；
  无 git 时退化为全量并承担后果。新增一条测试：未跟踪的草稿不得进入语料。
  排查过程本身也留了记录——本地 pytest 全绿，只有 CI 日志里的一处断言差异，
  且必须先用一个临时测试证明 pytest diff 的符号方向才敢下结论。

- **撤回一份文档的「当前基线」声明，并补齐孤儿入口（2026-11-17）**：
  `real-model-baseline-2026-11-16.md` 开头写着「这是当前基线」，但次日默认预算
  120s → 180s、又加入妆造压缩修复，它已经不是了。首行改为「已被 `real-model.md` 取代」。
  这是报告审计抓到的第一个真实腐化病例：**文档自称当前结论，而没有任何机制核对它**。
  同时修 4 处孤儿：`architecture.md`、`runbook.md`、`ingest.md` 在 README 里从未出现，
  `problem-and-metrics.md` 被写在反引号里（读者点不到）。ROADMAP 末尾新增「过程记录」
  区块，把 4 份历史文档收进统一入口。

- **短预约被排成「85 分钟妆造 + 5 分钟拍摄」（2026-11-17）**：模型照着知识库的标准妆造时长
  填表，发现总时长装不下就把缺口全压给拍摄，还在 notes 里写「仅能安排 5 分钟快拍」。
  校验器只软报一句，方案照样交付。
  - 修法：`constraints.styling_minutes_for()` 把「妆造能占多少」变成单一定义
    （`min(标准, max(60, 35% × 总时长))`，离线 mock 与线上共用）；新增
    `timeline.compress_styling_for_shoots()`，按连续妆造段把差额还给紧邻的拍摄块，
    拍摄块结束时间不动、只有开始时间前移，校验不劣化才采纳。
  - 诚实性两件：改时长必须改文案（把标签里等于旧时长的数字改掉，notes 追加「已由 5 分钟补足为 30 分钟」），
    `styling.makeup_minutes` 同步扣减，避免抬头与时间轴互相矛盾。
  - 实测：80 例全量里 `SHOOT_TOO_SHORT` **4 例 → 0 例**；上一轮点名的 C22/C43/C46/C53
    这轮都没有再触发。对同 4 例各跑 3 轮复核（12 次调用）：硬约束 12/12，
    `SHOOT_TOO_SHORT` 仍出现 **1 次**——**大幅下降，没有清零**，剩余那次落在
    「妆造与拍摄之间隔着 rest」的边界外。详见 [styling-budget.md](docs/styling-budget.md)。

- **评测报告的通过率把上游超时算成品质量失败（2026-11-17）**：`hard_pass_rate` 的分子分母
  包含 `status=error` 的用例——一次 502 或超时同时污染「可用率」和「方案质量」两个结论，
  与产品侧 `tests/test_storage.py` 立下的「断供不污染分母」相反。
  - 修法：新增 `delivered_cases` / `hard_pass_rate_delivered`（只统计成功产出方案的用例），
    报告在存在异常用例时同时给出两个分母，并写明哪个是「用户拿到什么」、哪个是「方案有多好」。
  - 只加字段不改旧字段，历史快照的比较不受影响；补 1 个单测锁定口径。

- **CI 因 workflow YAML 语法错误连续红（2026-11-17）**：`.github/workflows/ci.yml`
  第 68 行的步骤名 `name: All quality gates (single source of truth: Makefile)`
  含未加引号的冒号，GitHub 在启动阶段直接拒绝整个 workflow：页面只有一条
  `Invalid workflow file ... You have an error in your yaml syntax on line 68`，
  API 返回 `jobs=[]`，所以看起来像「运行失败」而不是「配置写错」。
  本地 27 道门禁全绿也发现不了——它们没有 YAML 解析器。
  - 修法：给步骤名加引号；新增 `tests/test_workflows.py`，用 PyYAML 解析全部
    workflow 并断言 `jobs` 与 `runs-on` 存在，把这类错误提前到单测。
  - `pyyaml` 加入 dev 依赖（核心运行时仍是零依赖）。
  - 验证：修复后的 Run #64 真正启动了 5 个 job（quality gates + Python
    3.10/3.11/3.12/3.13 测试矩阵），全部通过，无 error annotation。

- **黄金窗口改用 NOAA 日落近似（2026-11-17，取代此前的「仅经度校正」）**：新增零依赖 `src/shotplan/solar.py`，
  按城市 `latitude` / `longitude` 用 NOAA 公式算当地日落，取日落前 120 分钟为黄金窗口（固定 UTC+8）。
  与旧实现的差别都是可验证的：
  - 旧口径只按经度平移、全城市共用同一月级表，纬度与日长完全没有进入模型；旧窗口只差经度项且不随季节改变，
    新实现会随日期变化（西安 2026-01-10 日落 17:51、2026-07-10 19:59）。
  - 8 座城市全部补齐坐标；缺坐标的城市仍回退到月级季节表，`light_model_note` 写明回退规则与「未建模地形/天际线」。
  - 单测锁定具体日落值（西安 2026-10-04 = 18:26，北京窗口 15:54–17:54、成都 16:47–18:47），
    `valid_plan` 夹具改为拍摄块正好覆盖 16:26–18:26，完美分仍是 1.0。
  - 重算后主集 **80/80、均分 0.9796、对照组 0.2974、差值 0.6822**（旧口径 0.9792 / 0.6778）；
    盲测挑战集 320/320、good 均分 0.9885、最小差距 0.7625。分数变化来自窗口本身，不是新增用例。

- **`SHOOT_TOO_SHORT` 在短预约上必然误报**（规则 bug，不是模型 bug）。把 80 例里的 8 次失败逐个拉出来看：
  **7 例是 1.5–3 小时**的行程——妆造 90 分钟 + 转场 20 分钟之后，留给拍摄的只有 30–45 分钟。
  写死「不少于 60 分钟」的门槛在这种 brief 上物理不可满足，等于每次都在罚一个本来就做不到的要求。
  只有 C53（7 小时）是真的排短了。
  - 修法：门槛改为 `max(30, min(60, 预约时长 × 25%))`（1.5h→30、3h→45、4h 起→60），
    单点定义在 `constraints.min_shoot_block_minutes()`，**校验器与短块修复器共用同一函数**，
    避免「修一个本来合理的块」。
  - 报错文案带上实际门槛与预约时长，让人一眼看出为什么算短。
  - 实测（同一批 30 例）：`SHOOT_TOO_SHORT` **4 → 2**。剩下 2 例都是 1.5 小时行程，
    门槛已降到 30 分钟，说明模型排出的是不足 30 分钟的块——**这两次报错是对的**，不是误报。
    硬约束仍 30/30，均分 0.9280，软问题率 13% → 8.7%。
  - 这也修正了上一轮 `timeline.repair_short_shoots` 的一个副作用：它原本会把 1.5 小时行程里
    40 分钟的块当成缺陷去拉长，现在不会了。

- **当前基线：80/80 硬约束全过**（`docs/real-model-baseline-2026-11-16.md`）。换通道 + `reasoning_effort=low` 之后的
  第一份全量，历史第一次全绿。
  | | 旧通道 · 默认推理 | 本份 · low |
  |---|---:|---:|
  | 硬约束通过 | 70/80 (88.4%) | **80/80 (100%)** |
  | 平均得分 | 0.8150 | **0.9223** |
  | P50 / P95 | 76.5s / 119.8s | **33s / 68s** |
  | 耗时 / 成本 | 21.6 min / ¥1.34 | **7.4 min / ¥0.99** |
  | 输出 token/例 | 3775 | **2361** |
  提升不能全部归因于推理强度——两次之间还叠加了光线排程、短块补齐、引用净化、预算调整。
  能单独归因的是输出 token（-37%）与耗时（-66%），以及 30 例同批对照里 low 与默认的差异。
- **`pipeline_budget_s` 180 → 120**。`low` 下实测 P50 33s、P99 85s、最大 88s，120s 留 36% 余量；
  180s 只在默认推理（P95 120s、个别用例 160s）时才需要。注释里把两套数据都写明，
  避免以后有人沿用别的设置时预算反而成为失败源。
- 剩余软问题（80 例）：`SHOOT_TOO_SHORT` 8、`STYLE_MISMATCH` 1、`NO_ALTERNATIVE` 1、`NO_SOURCE_REF` 1，
  软问题率 13%。硬问题为 0。

- **推理强度默认建议 `low`**（`.env.example`）。这是本轮最有效的一处，且是纯配置：
  `deepseek-v4.1-flash` 的输出里约三分之二是推理 token，不是方案本身。
  - 实测（16 例部分样本，余额耗尽未跑满 30 例）：输出 token 均值 **4529 → 1848（-59%）**、
    平均耗时 **81s → 31s（-62%）**、硬约束 **16/16**、均分 **0.9179 → 0.9461**。
  - 逐例对照更直观：C03 5572→1723 tokens、115s→24s；C10 10455→4163 tokens、142s→87s，
    且 C10 的分数由 0.835 升到 0.88。
  - 结论：对这类"结构化输出 + 明确规则"的任务，模型的长推理几乎没有创造价值，
    只是把延迟和账单放大。这也是 `pipeline_budget_s` 之前被迫提到 180s 的根因。

- **`planner-v3` 实测更差，维持 v2**（负面结果，记录以免重复尝试）。同批 30 例分层样本：
  v3 硬约束通过率 **87.0%**、均分 **0.8868**、耗时 12.7 分钟；
  v2 为 **95.7%** / **0.9179** / 7.6 分钟。规则从 8 条加到 11 条并写得更细，
  模型反而更容易漏项。
  这与 `.env.example` 里既有的 `SHOTPLAN_PROMPT_ROUTER` 注释（「前瞻验证未通过，勿启用」）
  一致——本次是给那个结论补上可复现的数字，不是新发现。
  也再次说明：**领域规则该由代码兜底，而不是往 prompt 里堆**（同一时期把光线排程
  和短块补齐移到代码后，这两个错误类型分别归零与下降）。

- **报告曾把软规则标成硬规则**（`real_model_lab.py`）。`SHOOT_TOO_SHORT` 在 `constraints.RULES`
  里是 soft，却被列进「最常见的硬问题」表。现在按行显示级别，级别取自规则表而非渲染处猜测。
  这也纠正了本文件与 `architecture.md` 里我自己写错的「`LIGHT_MISUSE` 占硬问题 31/46」——
  它是 soft，正确说法是「占全部问题 47 条中的 31 条」。两份归档报告已按新格式重渲染。
- **`pipeline_budget_s` 默认值 60 → 180**。依据是实测：真实模型 P95 已 119.8s，
  且 C17 这一例需要约 160s 才生成完。60/120s 的预算等于保证约 4% 的请求必然失败，
  而这跟方案质量毫无关系——把它们算进「模型通过率」是错的归因。
  180s 只是覆盖 P99，不掩盖「输出 token 偏多」这个真问题（80 例输出 302k tokens）。
- **尾段过短的拍摄块由代码补足**（`timeline.repair_short_shoots`）。真实模型 30 例上
  `SHOOT_TOO_SHORT` 4 → 3：只救回一例，其余是中间块或总时长真的不够，不在这段代码的能力范围内。
  中间块不做拉伸——那会把后面全部推后，是重叠的来源。

- **光线排程从 prompt 移到代码**（`light.py` + `pipeline._validate_with_light`）。依据是 80 例真实模型实测：
  `LIGHT_MISUSE`（soft）占全部问题 47 条中的 31 条，格式与约束理解都没问题——模型会写「注意黄金光线」，然后把拍摄排在 11:00。
  - 做法：校验前先试一次**纯代码对齐**，把整条时间轴整体平移，让最后一段外景落进黄金窗口；
    总时长与活动顺序不变（只移最后一块是不够的：08:00 起算的 6 小时到 14:00 就结束，装不进 16:00-18:00）。
    只有对齐后 `(hard_pass, score)` 不劣化才采纳，绝不会为了光线换来时间/预算违规。
  - **尊重 brief**：用户明确说「上午收工」时不对齐。校验器也不再对这种方案报 `LIGHT_MISUSE`——
    以前它会教修复循环去违背用户的原始要求。判断逻辑单点放在 `constraints.wants_morning_finish()`。
  - 验证（同一天、同模型、同 prompt，只改这一处）：30 例分层样本上 `LIGHT_MISUSE` **31 → 0**，
    硬约束通过率 88.4% → **100%**，均分 0.8150 → **0.9143**，首次输出即可用 87.0% → **100%**。
    两次采样不同批，**0.099 的提升含采样成分**，能站住的结论只有「LIGHT_MISUSE 归零」；
    剩余 `SHOOT_TOO_SHORT`（4 次）不在本次范围。报告见
    [real-model-light-fix-2026-11-16.md](docs/real-model-light-fix-2026-11-16.md)。
  - 架构叙述同步：`architecture.md` 的「不交给 AI 的判断点」由两个变三个（可行性、校验、光线排程）。

- **选点从硬编码启发式改为多目标候选搜索**（`agents/mock.py`）：旧逻辑固定「一个普通场景 + 一个黄金光线场景」，是一条写死的猜测，无法针对不同 brief 做取舍。现在枚举候选集合（≤56 组，穷举即可解释），按六项加权打分——风格匹配 0.30 / 光线 0.22 / 人流 0.18 / 转场 0.14 / 预算 0.10 / 多样性 0.06——先过滤付不起的组合，再取最优；最长的主拍时段留给最匹配偏好的光线。
  - **效果，如实说**：主集 80 例均分 0.9778 → **0.9787**，盲测 200 例 **0.9886 持平**，硬约束 100%，变异门禁仍 **8/8**。+0.0009 在噪声范围内，**不宣称质量大幅提升**；真正的收益是按偏好换点（南京「上午」换到中华门、杭州「人少」换到西溪、洛阳两档分别换点）以及权重可论可调。
  - 顺带修掉一个真 bug：旧的 `budget_fit` 把「免费地点」算成 0 分（目标花费 70% 预算），等于系统性偏好收费景点，与「控制预算」的偏好正好相反。
  - 归档同步重算：eval-report / case-mining / mutation-report / examples。`_choose_points` 的候选集枚举与权重的说明写在函数 docstring 里，后续用评测调参而不是拍脑袋。

- **代码已同步到 GitHub**：`https://github.com/zhaozilong6666/shotplan`，远端 `main` 与本地 `c8fab2d` 完全一致，34 个提交 SHA 一一对应。
  - 内置 sites 发布通道持续失败（`SITES_UPLOAD_FAILED`，平台每次分配的随机实例域名不响应，见下），因此改走 `api.github.com`（该链路可达）完成代码发布。
  - 新增 `scripts/push_range_via_api.py`：原有 `push_via_api.py` 只能推「远端正好是 HEAD 父提交」的单步；远端落后 34 个提交时会拒绝，`--force` 又会造成历史分叉。新脚本逐个重建 `remote..HEAD` 中的每个 commit（真实 parent / tree / author / committer / message），**每个远端 SHA 都与本地一致**，最后一次性更新 ref；并强制检查「远端是本地祖先且无远端独有提交」，非快进直接拒绝。`--dry-run` 可预览。
  - 诊断记录：sites 上传失败与包体积无关（27.15MB→6.13MB 后仍失败）；基础域 `e2b.<区域>.sandbox.cloudstudio.club` 可达（302），但实例子域 `<uuid>.e2b.<区域>...` TCP 连上后 10–11 秒零字节，属平台侧实例不响应。

- **同一个需求给三种取舍，而不是一个「标准答案」**（`shotplan/compare.py` + `POST /api/compare` + 「方案对比」标签页）：出片优先 / 省钱优先 / 轻松优先，三份都**实跑完整 `run_plan` 并经过同一套校验器**，展示硬约束、综合得分、方案费用、拍摄点数、转场次数、有效拍摄分钟，以及**实际算出来的差异**（「少 95 分钟拍摄」「得分低 0.025」），不是营销文案。策略通过偏好词与候选排除改变选点，**不改用户声明的时长 / 预算 / 城市**；检测到两份方案相同时会显式标注「与 X 产出相同方案」，不假装三个选项。推荐依据来自用户自己的偏好词（「控制预算」→ 省钱优先），没有偏好时按「先过硬约束、再比得分」并写明依据。6 个新单测。

- **对比的诚信与部署边界（2026-11-16 修正）**：三种策略不再改写用户的 `hours` / `budget_cny` / `city`，差异只来自偏好词与候选排除，并用 `within_original_constraints` / `relaxations` 标注任何放宽；推荐只在「满足原始约束且硬约束通过」的方案里选，偏好策略未过硬约束时显式回退并说明原因。`/api/compare` 补 API key、按 3 个配额计费限流、请求体上限；`/api/understand` 同样受请求体上限保护。CI 改为直接 `make gates`（单一真相源），HTTP 冒烟新增 catalog / understand / compare 三个端点（13/13）。

- **产品层测量成为第 26 道门禁**（`evals/product_lab.py` → [docs/product-lab.md](docs/product-lab.md)）：43 句模板 + 45 句手写口语回归逐字段核对城市 / 时长 / 预算 / 风格 / 排除地点 / 人数；8 个 brief × 3 策略 = 24 次真实运行，验证「不改原始约束、全部过硬约束、推荐不选失败方案」；不可行 brief 的每个协商选项都通过真实预检。另有一批 15 句 holdout 只报告、不作为门槛。全部离线、零 API 成本；报告同时写明模板句不等于真实客户措辞的准确率。

- **后处理可见性与报告修正（2026-11-17）**：流水线丢弃伪造引用时把 `dropped_source_refs` 写入 `validate` 阶段的 trace，不再静默改数据；`wants_morning_finish` 只匹配明确的收工短语，避免「上午光线好」误跳过光线对齐；真实模型报告修正软问题计数（0/7 → 5/7）与软/硬标签，并在归档文档中标注修正。

- **黄金窗口按城市经度校正（2026-11-17）**：8 个城市在 `locations.json` 里补 `longitude`，`KnowledgeTools.light_window(date, city)` 以西安为基准按 4 分钟/度平移；北京 10 月窗口为 15:30–17:30、成都为 16:19–18:19，不再全城市共用同一窗口。纬度与日长仍未建模，`light_model_note` 已写明。评测均分 0.9792 / 差值 0.6778。

- **领域可迁移性成为第 27 道门禁（2026-11-17）**：`evals/domain_portability.py` 增加 `--check` / `--write`，把 `docs/generality.md` 里的规则分类块变成由 `constraints.RULES` 生成的内容，规则增删或文案变化会直接让门禁失败；同时修正了正文里“7 条要改文案、6 条逻辑直接成立”的旧口径，与实测的 14/15 逻辑可迁移、4/15 文案无领域词对齐。

- **让系统听懂一句话，并把推断摊开给你核对**（`shotplan/brief.py` + `POST /api/understand` + 前端一句话入口）：真实客户不再需要把意图翻译成 6 个表单字段。解析出 8 个字段，每条标注 `明说 / 推断 / 默认` + 证据片段 + 置信度；「温柔」「清冷」「氛围感」等美学词会低置信推断风格与光线偏好；关键时长来自推断时主动追问「我按 3 小时理解，对吗？」；年份不会被误读成预算；同一句话解析结果确定性一致（request_id 由输入派生）。
- **把「不可行」变成可点选的协商**（`shotplan/negotiation.py`）：预检拒绝时给 2–3 个最小改动方案（按最低条件调整 / 留点余量），**每项都实跑 `check_feasibility` 验证确实可行**才返回，并写清代价，点「采用」直接回填表单。
- [docs/intelligence-roadmap.md](docs/intelligence-roadmap.md)：回应「还是不智能」——诊断是**智能主要在判卷不在做题**，列出四个体感缺口的根因、本轮补了哪三层、以及按杠杆排序的 5 个下一步（多方案取舍 / 推荐理由 / 生成中协商 / 会话记忆 / 让模型真正参与规划）。明确写出这一层是确定性规则解析，不是大模型理解。
- 9 个新单测（`tests/test_brief.py`）。

- **产品能力：界面由知识库驱动，5 座城市全部真正可用**。此前前端城市下拉**写死只有「西安」**，知识库里另外 4 座城市用户根本选不到——数据加得再多也到不了产品里。新增 `/api/catalog`（城市 id / 名称 / 地点数 / 室内备选数 / 标签 / 最近核验日、风格列表与价格区间、知识库版本指纹），前端启动时动态重建两个下拉，并显示「知识库：5 城 · 40 地点 · 5 风格」与所选城市的资料核验日期。**以后新增城市只需改数据，前端自动出现**，不会再出现数据与界面分叉。3 个测试锁定：目录与知识库完全一致、每个城市都能真的产出可执行方案、前端不依赖硬编码列表。真实 uvicorn 下验证苏州方案 5 个时间块、硬约束通过。

- **知识库数据契约（`scripts/validate_knowledge.py`，阶段 8 扩城准备）**：校验 14 个地点字段 / 11 个风格字段、`id` 全库唯一、`best_light` 枚举、`indoor` 布尔、时长/交通/价格非负、客流与天气枚举、风格价格区间、`source` 非空、`last_verified_at` 合法非未来。现有 **5 城 40 地点 5 风格 0 问题**；故意构造的坏记录能被全部拦下（2 个单测）。`--check` 是第 25 道门禁。[docs/knowledge-contract.md](docs/knowledge-contract.md) 明确**不编造城市数据**：工具保证格式与可复核性，保证不了票价是真的，扩到 10 城仍需人工核验官方资料。

- **人类一致性标注工具链（`evals/annotation_kit.py`，阶段 8 收尾准备）**：生成 30 份**盲标注**方案（good/naive 各半随机打乱，校验器判定不出现在标注表以避免锚定）、两张空白 CSV、无序 Cohen's κ 与二次加权 κ 计算器、`--score` 输出逐题 κ 与所有分歧案例。计算器用已知答案自检（完全一致=1、完全相反=−1、相邻分歧加权 κ 高于极端分歧），4 个单测 + `--check` 门禁。**报告明确不含 κ 结论**——没有两位真人标注就写数字是伪造证据；ROADMAP 该项保持未勾选，只是把验收条件变成可执行的一步。见 [docs/annotation-kappa.md](docs/annotation-kappa.md)。
- **README 散文数字纳入门禁**（`scripts/check_doc_claims.py`）：从代码算出 10 个指标（80 用例 / 69 需生成 / 11 不可行 / 200 盲测 / 527 失败记录 / 15 规则 = 10 硬 + 5 软 / 5 城市 / 17 ADR），逐条比对 README 的 13 处声明。**又抓到 3 处真实问题并修正**：ADR「16 份」→ 17；测试数「301」实则已 400，判定为**自指数字**，改为不在散文里写死并由门禁禁止手写；面试稿把「15 条规则」写成「15 条硬约束」（与早先修过的口径错误同源）。门禁 23 道。详见 [architecture-review.md](docs/architecture-review.md) 末节。
- **HTTP 全链路冒烟 + 上线就绪度评估**（`evals/http_smoke.py`，真实 uvicorn 子进程、10/10 端点契约、已进门禁）：覆盖 health/config/rules/plan(可行+不可行)/runs/summary/stats/metrics/首页，重点验证「预检拒绝不算质量分母」「summary 与 stats 口径一致」「metrics 是状态感知 gauge」。单测走 TestClient 会跳过 lifespan 配置快照与 loopback 网络栈，这一层补上。
- **API + 真实模型最终冒烟（¥0.047）**：真实 uvicorn → `build_provider(cfg)` → real provider 一次调用，trace 同时出现构造值 `planner-v2` 与实际生效 `planner-v3`，`/api/summary` 与 `/metrics` 口径一致（pass=1.0、error=0.0、llm_cost=0.046667）。之前的复测只走了 eval harness 与 CLI，这一条补齐。
- [docs/release-readiness.md](docs/release-readiness.md)：明确「代码可部署、证据未到生产可用」，列出 6 项上线前必做（抓取端、黑盒探针、密钥注入、代理注入 key、SLO 重校准、多进程写锁复核）与 5 类只有真实流量才暴露的未知；**阶段 9 验收项「一周真实流量分布图」仍为空，不靠门禁勾掉**。
- 门禁 22 道（新增 http_smoke），README 数字由 `check_gate_count.py` 自动校验。
- **全仓体检 + 阶段 9 两项落地**：8 份快照/报告对全部同步、3 项辅助门禁通过、ADR 17/17、无残留断点。查出并修掉 4 个真实问题：① 上一轮 P1/P2 重构 19 个文件**未提交**（已补 `8fe1616`）；② 两份历史快照含完整 endpoint URL → 新增 `check_snapshot_hygiene.py`，历史显式列为例外、新快照再犯即红；③ README「16 道门禁」vs Makefile 实际 21 道 → 新增 `check_gate_count.py` 自动校验 README 每一处声明；④ `_safe_save` 漏捕获 `OSError ENOSPC`，会把有效方案变成 error，已修并在故障注入里验证。详见 [architecture-review.md](docs/architecture-review.md) 末节。
- **故障注入矩阵**（`evals/fault_injection.py`，12/12，纯离线、进门禁）：provider 超时/429/502、解析失败、SQLite 锁、磁盘满、无权限、知识库损坏、校验器异常、断供不污染分母、API 502/503 映射。绿色标准是「失败被分类、可追溯、不污染质量指标」，不只是「没抛异常」。见 [docs/fault-injection.md](docs/fault-injection.md)。
- **SLO 从实测推出**（`evals/slo_baseline.py` + [docs/slo.md](docs/slo.md)）：基线表由 7 份快照生成并纳入门禁。**纠正原假设**「95% 请求 30s 内返回」——实测 P50 40.5–91.5s、P95 63.9–171.8s，该目标从写下起就不可能达成。改为 P50 ≤95s / P95 ≤180s / 通过率 ≥90% / 上游错误率 ≤5% / 单次 ≤¥0.08，附 PromQL、告警规则、误差预算，并写清 gauge 不能用 `rate()`、可用性必须靠黑盒探针。
- **P1/P2 重构后的端到端复测（¥0.14）**：同批 4 例，重构前后通过率均 1.0、逐例 prompt 版本分布 `{v2:2,v3:2}` 完全一致；新快照带 22 项 `effective_config`，`temperature` 从 settings 读取（0.25）而非硬编码。首次运行上游挂起触发 deadline 降级（旧实现会无限卡住），并暴露 `real_model_lab` 只认 `PIPELINE_ERROR` 导致超时原因写成含糊文案——已抽成 `_fatal_message()` 覆盖 `DEADLINE_EXCEEDED` 并加单测；断点续跑 4/4 零错误。得分变化明确标注为**不可归因**（temperature 变动 + 单轮 4 例）。
- **架构收敛第二轮（P1/P2，13 个新单测，零 API 成本）**：见 [ADR 0017](docs/adr/0017-one-settings-object-per-run.md) 与 [架构评审末节](docs/architecture-review.md)。
  - **一个请求一个 Settings**：`get_settings()` 唯一入口、`build_provider(settings)` 强制传参、双对象触发 `ConfigError`（且不降级）；`run_plan` 顶层错误边界把 preflight/检索/validate 异常变成 `status=error` 而非 500。
  - **快照可复现**：`Settings.resolved()` 写入完整非敏感生效配置（含断点元信息，换配置续跑会被拒绝）；`temperature` 不再硬编码；报告新增「生效配置」表，7 份历史报告 `--check` 全部同步。
  - **指标改名**：`plan_cost_cny` / `llm_cost_cny` / `wall_ms` 别名，消除「同名字段指两种钱」；`/metrics` 加 `shotplan_llm_cost_cny`。
  - **边界**：`REPAIR_FAILED` soft issue 让被吞掉的修复可见；`ProviderError` 只留 host 并脱敏；写锁按库分片；`stats_rows` 加 `run_id` tiebreak。
- **P0 架构修复的端到端复测（¥0.24）**：router 开启下真实跑 4 条 holdout，快照给出 `{planner-v2: 2, planner-v3: 2}` 的逐例分布；CLI 两次 `--persist` 在 DB 分别落 v3 / v2；往 DB 注入一条 `status=error` 后 `hard_pass_rate` 仍为 1.0、`error_rate=0.5`（旧实现会报 0.5）。证据与剩余风险见 [docs/architecture-review.md](docs/architecture-review.md) 末节。**P1-1 配置双路径仍未解决，下一轮真实评测前处理。**
- **宏观架构评审 + 三项 P0 修复**：全仓只读扫描后写下 [docs/architecture-review.md](docs/architecture-review.md)——项目最强的「测量层」与「运行时层」已经分叉：一条请求有两个 Settings 对象、逐请求 prompt 版本没落库、我们在评测报告里修过的「断供不算质量差」在生产指标里原样保留、墙钟预算管不住 `generate`（今天三次卡死的根因）。全部 P0 已修，19/19 门禁，零 API 花费：
  - `GenerationResult.prompt_version` / `RunTrace.prompt_version_effective` / DB 列 / 评测快照分布，逐例可复现实际用的 prompt；
  - 质量指标只统计 `status=ok`，新增 error/infeasible 计数与比率、`/metrics` 两个新 gauge；
  - 用 `accepts_deadline` opt-in 把绝对 deadline 传给 HTTP provider，裁剪每次 `_post` 超时、ladder、重试与退避，慢生成直接返回 error。
  - 刻意不改 `PlanProvider` 协议（10+ 实现）、不加数据库列，理由写在文档里。
- **Prometheus 指标导出（离线）**：`GET /metrics` 返回 `text/plain; version=0.0.4`，覆盖运行数、硬约束通过率、P95/P50、修复数、花费、按状态分类与 provider × prompt_version 下钻，零新增依赖。刻意全部标为 **gauge**——数据来自最近 N 条的滑动窗口，标成 counter 会让 `rate()` 算出假增速；标签值做了转义，空库也输出完整 HELP/TYPE。5 个单测覆盖格式、转义、窗口语义与端点。见 [docs/observability.md](docs/observability.md)。
- **知识库新鲜度门禁（离线）**：`scripts/check_knowledge_freshness.py` 检查全部 45 条地点/风格记录的 `source` 与 `last_verified_at`，列出超过 N 天未核验、缺来源、日期非法（含未来日期）的条目；接入 `make gates`（阈值 180 天），过期会让 CI 变红，逼迫重新核对票价与光线条件。三个单测覆盖边界（恰好 180 天不算过期）。
- **修复循环归因（离线，零成本）**：`evals/repair_attribution.py` 汇总 8 份快照、315 条逐例记录，生成 `docs/repair-attribution.md` 并纳入门禁。结论：未触发修复的用例通过率 96.6%，修过 1 次的只有 80%；`MISSING_REQUIRED_LOCATION` 修复成功率 71%（5/7），`UNKNOWN_SOURCE_REF` 3/3、UNKNOWN_LOCATION 2/2，但样本 <10 一律标注「不下结论」——**没有任何一种失败被证明救不了**。未来快照的 `per_case` 新增 `initial_hard_codes` / `final_issue_codes`，可逐例追溯。
- **prompt 路由的前瞻验证（未通过）**：另造 16 条 holdout（8 光线敏感 + 8 普通，与调参集无重合），两臂各跑一轮。整体得分 +0.0007（95% CI [−0.0343, +0.0338]，测不出差异），光线组仅 +0.0025，`LIGHT_MISUSE` 7→8、软问题用例 43.8%→50%。**调参集上的 +0.0431 没迁移，是选择偏差**。`SHOTPLAN_PROMPT_ROUTER` 保持默认关闭。holdout 集、两臂快照与报告均已归档。见 [docs/router-validation.md](docs/router-validation.md)。
- **按 brief 选 prompt（默认关闭）**：`SHOTPLAN_PROMPT_ROUTER=1` 时，偏好出现「上午 / 正午 / 不拍傍晚 / 室内为主」或必去晨光、夜景限定地点，且时长 ≤10 小时，就改用 `planner-v3`；其余仍用 v2。实际使用的版本写入该次调用的 `metadata.prompt_version`，可逐例审计。**这还只是实现，不是结论**：必须在一批新用例上前瞻验证，不能用挑出这 12 条的同一批数据自证（选择偏差）。
- **红队 v2 与一次结论翻案**：12 条光线敏感 brief 让 `LIGHT_MISUSE` 触发 9/12（75%，主集 38%）。用这批题重测此前被否决的 `planner-v3`：得分 0.8279 → 0.8710，配对差值 **+0.0431（95% CI [+0.0127, +0.0763]，6 胜 0 负）**，`LIGHT_MISUSE` 9 → 7。结论修正为「**v3 对光线敏感 brief 有效、对普通 brief 无效且更贵**」，仍不设默认。方法论收获：A/B 样本必须让被检验的机制有机会失败。见 [docs/redteam-analysis.md](docs/redteam-analysis.md) 与 [docs/prompt-ab.md](docs/prompt-ab.md)。
- **红队集 v1 与一个反直觉结论**：30 条更难用例（长白天光线、多地点挤压、预算贴底、排除冲突、输入噪声 + 6 条预检拒绝），离线先验证「naive 0/24 全败、规则 Agent 21/24 可解」再花钱。真实模型 **23/24（95.8%）**，高于主集——**硬约束层已饱和**，真正的弱点是 `LIGHT_MISUSE`（红队 8 次、主集 26 次，比例一致）。报告新增 `soft_issue_rate` 指标，下一版红队将瞄准软问题。见 [docs/redteam-analysis.md](docs/redteam-analysis.md)。
- **首份三轮重复测量**：80 例 × 3 轮（240 次调用，¥4.36，86 分钟）。通过率 94.2%（65/69，95% CI 88.4–98.6%），三轮极差 0.0pp、得分极差 1.38pp。关键发现：4 个用例三轮全部 502 断供、从未响应，把通过率从「已响应用例 100%」拉到 94.2%——**分母里有什么，比极差多大更重要**。见 [docs/real-model-repeat3.md](docs/real-model-repeat3.md) 与 [measurement.md](docs/measurement.md)。
- **prompt A/B 与一个被否决的版本**：新增 `planner-v3`（枚举、60 分钟下限、光线时段对齐、输出前自检）与运行时开关 `SHOTPLAN_PROMPT_VERSION`；`make ab-prompt` 一条命令跑两臂并做配对比较。结果：22 个可生成用例上得分 +0.0115（95% CI [−0.020, +0.043]，测不出差异），成本却高 53%、输出长 56%、P50 慢 31%，**故不设为默认**。分析见 [docs/prompt-ab.md](docs/prompt-ab.md)。
- **成本杠杆与分档跑法**：新增 `SHOTPLAN_LLM_MAX_TOKENS` / `SHOTPLAN_LLM_TEMPERATURE` / `SHOTPLAN_LLM_REASONING_EFFORT`（默认关闭，端点不支持时自动丢弃字段并重试一次，设置写入 `trace.config`）；评测新增 `--profile smoke|iterate|full`（8×1 / 30×1 / 80×3）。实测账单显示输出 token 占九成，详见 [docs/cost.md](docs/cost.md)。
- **重复测量与可检测下限**：`real_model_lab --repeat N` 每例跑 N 轮，报告同时给「用例级 95% CI」与「轮次间极差」两类不确定性；新增 `evals/power.py` 计算样本量（69 例只能检测 8–11pp，检测 3pp 需 492–984 例）与 `evals/pair_compare.py` 做配对比较（区间跨 0 即拒绝下结论，退出码可直接当门禁）。方法见 [docs/measurement.md](docs/measurement.md)。
- **解析失败的一次有界修复**：`parse_plan` 抛错时不再直接返回 `error`，而是消耗一次修复预算、带着 schema 约束重生成（`repair_parse`，最多一次，仍失败才降级）。单元测试覆盖“修好”“预算为 0 不尝试”“一直坏也只试一次”三种路径。注意：三个真实 error 复跑未复现，说明它们是采样长尾，不能据此声称通过率提升——见 `docs/failure-taxonomy.md`。
- **报告自带不确定性**：真实模型报告对通过率与平均分输出 95% 自助法区间（固定种子，可复现）。n=69 时通过率区间约 ±5 个百分点，比多数人想声称的模型差异还宽。
- **[失败模式与测量不确定性](docs/failure-taxonomy.md)**：区分“构造失败”与“真实失败”，量化 527 条记录的规则分布，并对唯一的硬失败与三个 schema error 做根因分析。

### Changed

- **请求约束闭环**：`must_include` / `avoid` 从检索提示升级为硬规则（`MISSING_REQUIRED_LOCATION` / `AVOIDED_LOCATION`）；不可行判定新增 `UNKNOWN_REQUIRED_LOCATION` 与 `ALL_LOCATIONS_EXCLUDED`；`source_refs` 新增存在性硬规则 `UNKNOWN_SOURCE_REF`；规则 12 → 15（10 硬 + 5 软）。离线 planner 现在会优先安排必去地点，且不再用被排除的室内棚做妆造。见 [ADR 0014](docs/adr/0014-request-constraints-are-hard-rules.md)、[ADR 0016](docs/adr/0016-source-refs-must-resolve.md)。
- **可复现运行记录**：trace 增加 `kb_version` / `rules_version` / `wall_duration_ms` / 请求级配置快照；SQLite schema v2 增加 `status` 列与 `user_version` 迁移。见 [ADR 0015](docs/adr/0015-reproducible-run-trace.md)。
- **统计与保留**：`/api/stats` 改为读取轻量 SQL 列，不再解析完整 payload；`shotplan history --prune N` 可清理旧记录。
- **部署保护**：可选 `SHOTPLAN_API_KEY`、进程内限流、请求体大小限制；配置真实 provider 后客户端不能再通过 `mock_mode` 绕过；Docker 改为非 root + 命名卷。
- **错误语义与持久化隔离**：provider → 502、storage → 503、配置/知识库 → 500、解析/输入 → 422；写库失败返回方案 + `PERSISTENCE_FAILED` 软问题，不再否决结果。
- **打包修正**：`web/` 移入 `src/shotplan/web/` 并随包发布；默认数据库路径在非源码安装时回退到工作目录；补 `py.typed`；`shotplan eval` 在 wheel 环境下给出明确提示。
- **CI 拆分**：lint + 单元测试保留 3.10–3.13 矩阵；评测/变异/压测/对照实验等重门禁只在 3.12 执行一次，并加 `permissions` / `concurrency` / `timeout-minutes`。
- **配置与可观测性**：`Settings` 改为启动时解析一次（`app.state.settings`），可用依赖覆盖替换；新增请求 ID 中间件与单行结构化访问日志（`X-Request-ID` 回传，非法 id 会被替换），429 / 503 响应带 `request_id`；明确不启用 CORS，并补测试防止误加通配符。
- **知识库来源字段**：每个地点/风格条目新增 `source` 与 `last_verified_at`，加载时校验；新增「知识库超过一年未复核」测试。数据版本 1.1 → 1.2。
- **追踪闭环与保留策略**：`/api/plan` 把 HTTP `request_id` 写进 `trace.config`，历史运行可反查日志行；新增 `SHOTPLAN_RETENTION_DAYS`（启动时清理过期记录，默认 0 = 永久保留）与 `history --prune-days N`。
- **Docker 基础镜像固定 digest**：`python:3.12-slim-bookworm@sha256:935c3c5b…`（多架构索引，2026-11-13 通过 mirror.gcr.io 校验），避免重建时基础镜像悄悄漂移。
- **打包元数据现代化**：`license` 改为 SPDX 字符串 + `license-files`，构建要求 `setuptools>=77`，移除已废弃的 License classifier；构建不再出现 setuptools 弃用告警，wheel 元数据写出 `License-Expression: MIT`。
- **类型检查与依赖锁**：新增 mypy 配置（`src/shotplan`，23 个模块零错误）、`pytest-cov` 进入 dev extras、`requirements.lock` 记录一份可复现的 API + 开发环境；CI 增加类型检查步骤。

### Fixed

- **重复模式的三个聚合错误**：`min_score` 把「从未响应」（502）的用例按 0 分算进最低分；`preflight_refused` 把 3 轮累加成 33 次（实际 11 个用例）；只有不可行用例时通过率会除零崩溃。三处均已修正并有单测。
- `must_include` 被忽略仍能拿高分：C18 等 9 个用例此前是空转，现已真正覆盖。
- `source_refs` 只计数不校验：伪造引用此前仍能拿溯源分，现在直接硬失败。
- `SHOTPLAN_LOG_LEVEL` 是死配置；现在 CLI 与 API 启动时生效。
- **聚合接口的鉴权边界不一致**：`/api/summary` 与 `/api/stats` 此前在设置 `SHOTPLAN_API_KEY` 后仍可匿名访问，等于绕过了 `/api/runs` 的保护；现已一并要求 `X-API-Key`，公开接口只剩 `/api/health`、`/api/config`、`/api/rules`。内置面板不发送该头，受保护部署需由反向代理注入或改用独立前端。
- **文档口径错误**：简历与面试稿把「15 条规则（10 硬 + 5 软）」写成「15 条硬约束」，会把软评分说成硬失败；测试数与覆盖率同步为 304 / 90.9%。`PERSISTENCE_FAILED` 属于运维码而非方案规则，已在可观测性文档中单列说明，不进入 `RULES`。
- `pipeline.py` 两个 `__all__` 导致 `STAGES` / `Stage` 不在通配导出里；预检被重复计算的开销也一并去掉。
- 文档数字漂移：263 → 301 个测试、517 → 527 条失败记录、12 → 15 条规则、README「十四份/十二块」不一致；CHANGELOG 0.10.1 的重复条目。

### Added

- **数据接入管线：`scripts/ingest_city.py`**（`docs/ingest.md`）。这是对「一直加城市」的修正：
  知识库里 68 个地点的票价和开放时间都是手抄的，**没有任何机制能发现哪条过期了**，
  再加城市只会扩大不可复核的面积。
  - `fetch --url` 单页提取；`check` 巡检所有登记页面并与知识库逐条比对，标出 `DIFF`。
  - 只依赖标准库（`urllib` + `html.parser` + `re`），不破坏「零依赖可运行」。
  - 提取原则是**缺失优于错误**，三条规则都是被真实页面打脸后改的：
    「免费开放日的公告」不算 0 元（那是公告标题）；「服务时间 08:00–20:00」不算开放时间
    （那是客服值班）；「08:30 开放入馆 … 15:30 停止入馆 … 16:30 闭馆」要能跨过中间那个时间，
    得到 `08:30-16:30` + `last_entry 15:30`。
  - 实测两站：武侯祠 50 元 + `09:00-18:00` 与知识库一致；故宫票价未披露（**正确报告未知**，
    而不是猜 60）、补出 `08:30-16:30` 与周一闭馆。
  - 登记表 `src/shotplan/knowledge/data/sources.json` 用 `城市/地点id` 为键，
    测试会校验它不与知识库脱节。

- **真实模型全量实测（2026-11-16 · 80 例单次）**：`deepseek-v4.1-flash`，¥1.34、21.6 分钟。
  - 硬约束通过率 **88.4%**（61/69 个需生成方案的用例），平均分 **0.8150**，最低 0.5875。
  - 首次输出即可用率 **87.0%**；触发修复 5 次；**异常 4 例**（C02/C11/C12/C64）。
  - 硬问题分布说了实话：`LIGHT_MISUSE` **31 次**、`SHOOT_TOO_SHORT` 4、`REPAIR_FAILED` 4、
    `DEADLINE_EXCEEDED` 4、`UNKNOWN_LOCATION` 2。**光线排程是模型的主要短板**，
    不是约束理解、也不是格式。
  - 延迟 P50 **76.5s** / P95 **119.8s**，而 `pipeline_budget_s=120`——4 例异常基本是撞预算超时，
    属于通道速度问题而非模型能力问题，已在报告里分开说明。
  - 与 8 例 smoke（100% / 0.8595）的差距，一部分来自采样，一部分来自这两次之间知识库从
    5 城扩到 6 城；两份报告都保留，不合并成单一数字。
  - **结论**：规则规划器仍是主路径；模型的价值在开放表达与文案，而不是替代光线/时间的约束推理。
    下一步该做的是把光线排程从 prompt 里拿回到代码里，而不是继续调 prompt。
    报告见 [real-model-full-2026-11-16.md](docs/real-model-full-2026-11-16.md)。

- **知识库扩到 6 城 49 地点：加入成都**（`locations.json`）。票价逐个核实（2026-11-16）：
  武侯祠、杜甫草堂各 50 元（官网/票务页），锦里、宽窄巷子、人民公园、文殊院、东郊记忆、浣花溪均免费；
  另配 1 个室内影棚作雨天备选。五种风格在成都都能生成合规方案（得分 0.975–0.9975），
  选点也符合直觉（唐制→杜甫草堂、民国→东郊记忆、魏晋→浣花溪）。前端下拉与一句话解析
  都从知识库动态生成，无需改代码即可选到成都。
  - 扩城推翻了一个反例：`C50「知识库不支持的城市」`原先用 `chengdu` 当反例，收录后失效。
    改用仍未收录的 `beijing`，**期望值不变（仍须判为不可行）**，并在 description 注明
    「收录后需再换」——这不是放宽门禁，是反例前提变了。
  - 同时修掉三处「写死 5 城」：`test_case_miner` 的网格尺寸、`test_knowledge_contract` 的
    城市/地点数、以及 `test_knowledge_contract` 把 `TODAY` 钉在 11-15 导致新数据被判「未来日期」。
    全部改为从数据契约推导。
  - 顺带修一个报告 bug：`case_miner` 的文案原称「被筛掉的候选全部来自 conflicting」，
    实际 31 = 30 个冲突对照 + 1 个与回归集重复；测试的 `rejected == 城×风格` 假设也一并修正。
  - 盲测覆盖 19/30 → **30/30**，挑战集 200 → **239** 条，README/英文 README 的数字同步。
- **真实模型实测（2026-11-16 · smoke）**：接入中转站 `deepseek-v4.1-flash`，8 例部分取样。
  硬约束 **100%**、首次输出即可用率 100%、成本 **¥0.13/8 例**、P50 **58.6s**；
  但平均得分 **0.8595**，明显低于规则规划器的 **0.9787**，主要失分是 `LIGHT_MISUSE`（5 次）。
  结论：在「光线窗口」这类领域约束上，规则规划器仍优于通用模型；模型的价值应放在
  开放表达与文案，而不是替代约束推理。报告见 [real-model-smoke-2026-11-16.md](docs/real-model-smoke-2026-11-16.md)。

- **真实措辞测量：一句话理解补上口语短板**（`evals/product_lab.py` 第 26 道门禁新增两节）。
  模板集「国庆去X拍Y，预算Z元」只能证明映射没错，证明不了能听懂人话。新增 **30 句手写口语回归集**
  （期望值先写、解析器后改）与 **15 句 holdout**（写完即跑、**没有为它调过任何规则**）。
  - 回归集先测出的真实短板：城市/风格 100%，但**时长 82%、预算 81%、人数 80%**——不认
    「八百块」「三小时」「一千八」这类中文数字，不认「别超过」、后置「2000 预算」、
    「1200 到 1500」区间、「带女朋友」暗示同行。
  - 修复：中文数字解析（含口语省略「一千五」=1500）、`别超过/不要超过`、后置预算、
    范围取上限、暗示同行；顺手修掉 `_cn_number_in` 用 `len(suffix)` 切字符串的 bug
    （切的是正则长度，导致「八百块」被读成 800 或 8）。
  - 结果：回归集 **五字段全 100%**；**holdout 诚实暴露泛化上限：预算 86.7%、人数 93.3%**
    （「九百」「九百五」不带单位、「三个人」）。holdout **只报告、不作为门禁**，
    因为一旦为它调代码，它就不再是盲测。
  - 回归集门槛 90%，并校验「用户没提的字段必须标成推断/默认」——**谎称明说也算失败**。

- **`serve --persist-mode off|sync|async`**：演示异步写库不再需要改环境变量；CLI 会在启动时打印当前模式。配套测试断言该值真的进入应用进程环境。
- **[docs/portfolio/interview-onepager.md](docs/portfolio/interview-onepager.md)**：面试一页纸（30 秒开场、数字卡片、5 个必考问答、边界与现场可跑命令），由面试笔记压缩而来，每个数字带出处链接。
- **[docs/portfolio/resume.md](docs/portfolio/resume.md)**：按 AI 应用/Agent 开发方向写好的整段简历项目经历 + 技能清单 + 与 JD 要求的对应表；USER_TASKS 补充真实模型 key 的分步配置说明（含 `.env` 上传风险警告）。

阶段 4 剩余项：接真实模型跑 `openai_compatible`、记录 prompt v1/v2 的实测差异。详见 `docs/ROADMAP.md`。

## [0.10.1] - 2026-11-13

**Web 统计页接上写入队列的可视化，并补上 0.10.0 忘记更新的包版本号。**

### Added

- 「运行统计」标签页新增**持久化面板**：显示 `persist_mode`；`async` 模式下显示 `pending / written / failed / sync_fallbacks / batches / max_batch`，`pending > 0` 黄色告警、`failed > 0` 红色；附刷新按钮，每次切到该页自动重取。`/api/config` 缺失或不可达时不影响统计主视图。
- 演示路径：`SHOTPLAN_PERSIST_MODE=async python -m shotplan.cli serve` → 打开「运行统计」→ 连点几次生成，可看到 `pending` 从非 0 归零。
- `evals/persist_lab.py --report`：从已提交的快照重排 `docs/persistence.md`，不必重跑矩阵；边界段落里的「本批倍数」改为由快照计算——此前那句话是手改的，重跑矩阵后出现过结论段 5.13× 与边界段 11× 并存的内部矛盾。

### Fixed

- **`__version__` 仍为 0.9.0**：v0.10.0 的 Release 与 CHANGELOG 都写了 0.10.0，但包版本字符串漏改，`/api/health` 与 `pip` 元数据因此报旧版本。修复并在此记录——发布清单里应该有一行「版本字符串与 tag 一致」。



## [0.10.0] - 2026-11-13

**把上一版留下的建议实现出来，并给「解析信任边界」补上真实缺陷的修复**：v0.9.0 的结论是「同步写库是最大开销，应异步化而不是删掉历史」——这条建议当时既没实现也没验证。这一版实现三模式写入、量出收益与丢失窗口；同时把流水线从「顺序代码 + 手绘图」改成代码生成的状态表，并加墙钟预算。

### Added

- **`SHOTPLAN_PERSIST_MODE=off|sync|async`**（`Settings.persist_mode`，默认 `sync`）：`off` 完全不写；`sync` 沿用 v0.9.0 行为；`async` 交给进程内写线程批量提交，退出时排空。旧的 `SHOTPLAN_PERSIST_RUNS=0` 继续有效（映射到 `off`）。
- **`RunWriter`**（`storage.py`）：有界队列 + 单写线程 + `save_many` 批量事务；队列满时**退化为同步写**并计入 `sync_fallbacks`（不丢行）；批次失败重试一次、再失败计入 `failed` 而不杀线程；`flush()` 是真正的屏障。`get_writer()` 按数据库路径做进程级单例。
- **`/api/config` 暴露写队列状态**（`submitted / written / pending / failed / batches / max_batch / sync_fallbacks`），`lifespan` 在 shutdown 时排空队列。
- **三组对照实验**（`evals/persist_lab.py`）：`off / sync / async` × `1 / 4 worker` × 2 轮同批交替；压测框架新增 drain 轮询（响应返回 ≠ 行已提交），产物 [docs/persistence.md](docs/persistence.md) 与 `evals/persist_lab.json`。
- **`--check` 作为 CI 第 15 道门禁**：断言三组 0 错误、`off` 落库增量为 0、`sync`/`async` 增量等于成功请求数、服务端回报的模式与分组一致。吞吐与排空时间不进门禁。
- **`STAGES` 状态表 + 生成式契约文档**（`scripts/build_pipeline_doc.py` → [docs/pipeline-contract.md](docs/pipeline-contract.md)）：6 个节点的输入/输出/失败转移由代码生成，Mermaid 图同源；`--check` 比对文档漂移，是 CI 第 16 道门禁。
- **`SHOTPLAN_PIPELINE_BUDGET_S`**（默认 60s，0 关闭）：墙钟预算。超预算时停止开启新的修复轮次，**返回当前最优草稿**并追加 `REPAIR_BUDGET_EXCEEDED` 软问题；只有连第一次生成都没开始才返回 `status=error` + `DEADLINE_EXCEEDED`。
- **解析器硬化**（`planner.py`）：括号配平扫描替代 `find/rfind`；支持多个 JSON 对象时逐个尝试构建、跳过示例对象；末尾逗号与全角引号做**有记录的**修复（写进 trace 的 `notes`）；BOM / 零宽字符 / bytes 载荷；数字只接受无歧义形式（`300` / `"¥300"` / `"免费"`），读不出就 `ParseError`。
- [ADR 0012 写后置队列与可测量的持久性边界](docs/adr/0012-write-behind-persistence.md)、[ADR 0013 状态表与墙钟预算](docs/adr/0013-explicit-stage-table-and-budget.md)。
- 新测试 50 个（共 **263** 个，覆盖率 90%）：写后置队列 11 个（含子进程 `os._exit` 硬杀两条）、解析对抗 25 个（含 300 次确定性变异）、流水线契约 12 个、API 异步/关闭模式 2 个。

### Fixed

- **信任边界漏成 500**：`parse_plan` 里 `int(item.get("cost_cny") or 0)` 在模型返回 `"免费"` 时抛 `ValueError`；流水线只 catch `ShotplanError`，于是单个脏数字让 `/api/plan` 返回 500。现在解析层把一切异常收敛为 `ParseError` → `status=error` 的结构化失败。
- **JSON 定位错误**：`text.find("{")` + `text.rfind("}")` 在字符串值含 `}`、或 JSON 之后的说明文字含 `}` 时会切错；改为字符串与转义感知的括号配平扫描。

### Measured

- 异步相对同步：1 worker **2.96×**、4 worker **1.95×**；P95 186ms → 93ms；拿回约 **47%** 的写库开销；三组 **0 丢写**，排空窗口 0.04–0.13s。另一批独立运行得到 5.5× / 45%：**拿回比例稳定，绝对倍数随机器负载变化**。
- 同批内关掉写库比同步写快 **5.13×**。这个绝对值在三次测量里分别是 2.48× / 11× / 5.13×，说明差异来自磁盘、临时目录与后台负载而非代码。报告因此只做同批内相对比较。
- 硬杀窗口：子进程先 flush 再 `os._exit` → 父进程读到全部 N 条；不 flush 直接退出 → 读到 N−pending 条，与 `pending` 一致。

### Changed

- CI 新增 write-behind gate 与 pipeline-doc gate（共 16 道）；Makefile 新增 `persistlab` / `pipelinedoc` 并纳入 `gates`。
- 展示页新增「写入异步化」区块，数据全部读自 `evals/persist_lab.json`；`README` / `README.en` / `ROADMAP` / `runbook` / 面试笔记同步更新。


## [0.9.0] - 2026-11-13

**给上一版的性能归因补上对照实验**：v0.8.0 从一次测量推断「4 worker 变慢是共享 SQLite 写锁」，那是机制解释，不是受控实验。这一版加开关、做干预，并允许实验判定「不确定」。

### Added

- **`SHOTPLAN_PERSIST_RUNS`**（`Settings.persist_runs`，默认 `True`）：为 `0` 时 `/api/plan` 把 `store=None` 传给 `run_plan`，跳过运行历史写入；同一份产品代码路径，HTTP / ASGI / JSON / provider / 校验 / 修复全部不变。也有独立产品价值：无状态部署可关掉历史写入。
- **对照实验**（`evals/worker_lab.py`）：1/2/4 worker × 持久化开/关 × 2 轮、每轮 200 请求，两组在同一批内交替跑，取中位数并列出每轮原始值。产物 [docs/worker-bottleneck.md](docs/worker-bottleneck.md) 与 `evals/worker_lab.json`（标注 `machine_dependent`）。
- **判定逻辑先检验现象是否复现**：`interpret()` 检查有写入组逐轮 `4w/1w` 比值，可输出 `confirmed` / `partially_confirmed` / `not_reproduced` / `inconclusive` / `refuted`；`relation_text()` 随判定动态生成「与上一版报告的关系」，绝不写死「已证实」或「已证伪」。
- `--check` 作为 CI 第 **14** 道门禁：只跑 1 worker 开/关各 20 请求，断言 0 错误、**开 = 全部落库**、**关 = 0 落库**（证明开关真的生效）。吞吐与结论文字不进门禁。
- [ADR 0011 对照实验优先于归因推断](docs/adr/0011-controlled-experiment-over-inference.md)；9 个新测试覆盖 5 种判定、中位数聚合、开关语义与环境变量解析。

### Measured

- 关掉同步写库后 1 worker 吞吐 **2.48×**、2 worker **3.59×**：持久化是关键路径上最大的单项开销，这一条在所有轮次稳定。
- 有写入组 4w/1w 逐轮 **0.86 / 0.92**（中位数 0.89），关掉写入后 **1.59×**；本批数据**支持** v0.8.0 的写锁归因，不做推翻。
- **但结论是有条件的**：另一批独立探针里有写入组 4 worker 反而比 1 worker 快 2.42×，「回落」本身没复现，按同一套逻辑会得到 `inconclusive` / `not_reproduced`。因此 `docs/http-load.md`、展示页 note 与中英文 README 都改为标注「归因经对照实验支持但依赖负载稳定复现」，并公开逐轮原始值。
- 工程建议：把运行历史写入**异步化 / 批量化**移出同步关键路径（不是删掉历史——它是可观测性与回归追溯的基础）；worker 数实测找拐点，不是越多越好。

### Changed

- CI 新增 Worker/persistence gate；Makefile 新增 `workerlab` 目标并纳入 `gates`。
- 展示页新增「对照实验」区块；中英文 README、路线图、任务手册、排错手册、评测方法论、面试讲稿 Q&A、贡献指南按 v0.9.0 同步；版本 **0.9.0**。

### 边界

单机 loopback、离线 provider、小样本；绝对值跨运行可差数倍，只能看同一批内相对关系。主评测集仍 80/80、0.9788 / 0.3014，v1–v6 基线不受影响，默认持久化行为不变。

## [0.8.0] - 2026-11-13

**把性能证据从「调函数」推进到「跑服务」**：之前的吞吐全部来自进程内微基准，没有 HTTP 解析、ASGI 中间件、完整 plan + trace 的 JSON 序列化、loopback 网络栈，更没有**多个 OS 进程同时写同一个 SQLite 文件**。

### Added

- **真实 HTTP 压测**（`evals/http_load.py`）：启动真正的 `uvicorn` 子进程（1 / 2 / 4 worker），用 `httpx` 走 `127.0.0.1` 发 `POST /api/plan`，测并发 1 / 4 / 8 的吞吐与 P50/P95，并用 `GET /api/stats` 的 `total_runs` 增量校验每个成功请求都落库。产物 `evals/http_load.json`（明确标注 `machine_dependent`）与 [docs/http-load.md](docs/http-load.md)。
- `--check` 作为 CI 第 **13** 道门禁：只跑一组稳定场景（1 worker / 并发 4 / 40 请求），断言 0 错误、全部 `status=ok`、**0 丢写**与 P95 < 3000ms 的防挂上限。吞吐、延迟绝对值、worker 加速比**都不做断言**，沿用 [ADR 0008](docs/adr/0008-fuzz-and-benchmark-gates.md) 的原则。
- 10 个新测试（`tests/test_http_load.py`）：门禁契约（含「高 P95 在非门禁模式不该失败」）、快照标注、报告边界、brief 可执行性，以及一次真实 uvicorn 往返，用来锁住下面的代理回归。

### Measured

- 单 worker 并发 1 / 4 / 8：**116 / 238 / 251 /s**，P95 12 / 22 / 40 ms；1000 次真实请求 **0 错误、1000/1000 落库**。
- worker 扩展曲线（并发固定 8）：1 → 2 → 4 worker 为 **251 / 280 / 130 /s**，最佳是 2 worker（1.12×），4 worker 反而掉到 **0.52×**、P95 涨到 150 ms。
- 结论：进程内进程池里 worker 不共享状态，真实服务里每个请求都要写一条 run 记录，WAL 同时只允许一个写者，**瓶颈从 GIL 变成了共享 SQLite 写锁**。要横向扩展得先把共享状态移出关键路径，而不是只加 worker。

### Fixed

- **本机代理改写 loopback 请求**：首次运行时除 `/api/health` 外所有端点都返回 404，uvicorn 日志显示请求行是 `GET http%3A//127.0.0.1.../api/stats`（absolute-form）。原因是 `HTTP_PROXY` 让 httpx 把相对路径拼成完整 URL 发给代理。压测客户端改用 `trust_env=False`，并加真实往返测试防止回归。
- **展示页一致性门禁偶发红**：成本模拟的 P50/P95 之前用实测值取整到毫秒，实测值含本机流水线开销，`round(1200.6)` 会在某次运行变成 `1201`，导致 `git diff --exit-code docs/index.html` 无端失败。既然延迟本来就是价格卡配置值，报告与展示页改为直接显示该配置值（两列相同），实测值只留在 `evals/out/cost-latency.json`；新增两个「不同实测开销产生完全相同输出」的确定性回归测试。

### Changed

- CI 新增 Real HTTP load gate；`Makefile` 新增 `httpload` 目标并纳入 `gates`。
- 展示页新增「真实 HTTP 服务压测」区块（数据来自快照）、复现入口与 ADR 0008 补充说明；中英文 README、路线图、任务手册、评测方法论、排错手册、面试讲稿、贡献指南按 v0.8.0 同步。

### 边界

单机 loopback、无 TLS / 反向代理 / 真实模型延迟；同一台机器两次运行 4 worker 的吞吐能差近一倍，这些数字只是量级参考，不是生产 QPS。主评测集仍 80/80、0.9788 / 0.3014，v1–v6 基线不受影响。

## [0.7.0] - 2026-11-12

**把失败案例库从展示材料变成新用例的输入**：80/80 全绿也可能只是对着 80 道题调规则。新增一层独立的盲测挑战集，检验判定链在没见过的组合上是否一致。

### Added

- **盲测挑战集挖掘器**（`evals/case_miner.py`）：从 517 条失败记录按「问题码 × 城市」聚类，结合知识库构造确定性网格（5 城 × 5 风格 × 9 种压力配置 × 4 季轮换日期 = 225 个候选）。每个候选跑 `good` / `naive` 双 provider，需同时满足「不与主集重复、good 可执行且 ≥ 0.70、naive 被拒、得分差 ≥ 0.30」才纳入。**挖掘器不读取任何用例的期望输出**。
- `evals/challenge/cases.jsonl`（200 个盲测 brief）、`evals/case_mining.json`、[docs/case-mining.md](docs/case-mining.md) 三份产物由代码生成、逐字节可复现；`--check` 作为 CI 第 12 道门禁，会重新挖掘并比对产物。
- **负向对照**：25 个「同一地点既指定又排除」的不可满足 brief 被生成前可行性判定挡下；门禁要求它们**继续被筛掉**，否则判定为前置检查被削弱的回归，而不是覆盖率提升。
- [ADR 0010](docs/adr/0010-holdout-challenge-set.md)：为什么挑战集独立存放、不并入主集、不污染 v1–v6 基线。
- 8 个新测试（`tests/test_case_miner.py`）：网格确定性、指纹规范化、与主集不重复、产物一致性、负向对照与覆盖不变量、以及「手工篡改产物 / 负向对照消失 / 挑战集缩水」都会被门禁抓住。

### Changed

- CI 新增 Case-mining gate（12 道门禁）；`Makefile` 新增 `mine` 目标并纳入 `gates`。
- 展示页新增「盲测挑战集」区块（数据来自 `case_mining.json`），hero 说明、复现入口与 ADR 列表同步；中英文 README、路线图、任务手册、评测方法论、排错手册、面试讲稿、贡献指南按 v0.7.0 同步。

### Fixed

- **扩展性门禁会在小 workload 下误报失败**：CI 用 `--requests 300 --workers 1 2`，此时进程池 IPC / 调度开销会盖过并行收益，实测 2 进程吞吐（约 3599/s）低于 2 线程（约 4256/s），旧门禁把「进程不比线程慢」当硬断言，`SCALING GATE FAILED` 会让 CI 偶发红。速度是**机器与 workload 相关**的结果，不该进门禁（ADR 0008）。改为只检查机器无关的契约：0 失败、每个 arm 有耗时、多 worker 进程 arm 确实持有 ≥2 个真实 OS 进程 PID；速度对比降级为控制台与报告里的 informational note。连续三次 `--check` 退出码均为 0。`tests/test_scaling.py` 重写为验证这套新契约（含「进程慢 10 倍不应让门禁失败」的回归测试）。

### Measured

- 225 候选 → **200 纳入 / 25 筛掉**；城市 × 风格覆盖 **19/25 → 25/25**，主集未覆盖的新格子 6 个。
- 盲测集 good 硬约束通过率 **100%**、均分 0.9881；naive **0%**、均分 0.19；最小得分差 **0.7687**。
- `no_outdoor` 与 `micro_budget` 共 50 个候选全部通过，复核了室内备选硬编码与 C24 紧预算超支两处旧修复。
- 测试 **191 个**、覆盖率 **89%**；主评测集仍 80/80、0.9788 / 0.3014，历史基线不受影响。

## [0.6.0] - 2026-11-12

**给门禁本身做回归测试**：80/80 全绿不等于检查有效。注入 8 处受控故障后发现旧门禁漏掉 4 处「悄悄删掉一条校验规则」的改动，补齐对照组规则覆盖后 8/8 全部拦截。

### Added

- **变异测试实验室**（`evals/mutation_lab.py`）：3 处改生成端、5 处改校验端，全部在进程内注入并回滚，**不修改任何源文件**；跑同一批 80 用例、调用与 CI 完全相同的门禁函数。产物 [docs/mutation-report.md](docs/mutation-report.md) 与 `evals/mutation.json` 由代码生成、逐字节可复现，`--check` 作为 CI 第 11 道门禁。
- **对照组规则覆盖门禁**（`evals/scorers.py`）：`naive` 必须继续命中每条已知缺陷（`TRANSFER_BUFFER ≥ 100`、`UNKNOWN_LOCATION ≥ 90`、`BUDGET_EXCEEDED ≥ 30`、`TIME_OVERRUN ≥ 30` 及三条软规则各 ≥ 30），另加差值下限 0.45、对照组均分上限 0.45、硬约束通过率上限 0.30。门禁实现收敛到唯一函数 `eval_gate_problems`，实验室与 `run_eval` 共用。
- [ADR 0009](docs/adr/0009-gate-sensitivity.md)：记录盲点、决策、阈值取舍与备选方案。
- [docs/eval-report.md](docs/eval-report.md) 新增「对照组规则覆盖」与一处由代码生成的「改动 → 分数下降 → 门禁拦截 → 回滚复原」实例（good 均分 0.9788 → 0.1375 → 0.9788），满足阶段 4 的该项验收，无需 API key。
- 14 个新测试（`tests/test_mutation_lab.py` 13 个 + `tests/test_simulated_provider.py` 1 个），含「实验室与 CI 使用同一个门禁函数」的对象身份断言，以及成本报告延迟取整的确定性回归测试。

### Changed

- 展示页新增「门禁有效性」区块，且把原先手写的分组说明、对照组说明改为脚本生成（修掉页面仍写着「60 个用例 / 109 个单元测试」的漂移）。
- 中英文 README、路线图、任务手册、面试讲稿按 v0.6.0 同步；英文 README 补上此前遗漏的五座城市与 80 用例口径。
- `Makefile` 新增 `mutation` 目标并纳入 `gates`；CI 新增 Mutation gate。

### Measured

- 变异体 **8/8 被拦截、0 存活**；旧门禁只能拦住 **4/8**（漏掉的 4 个全是校验端削弱，good 均分保持 0.9788 不变）。
- 8 次回滚后与基线逐字段一致；测试 **180 个**、覆盖率 **89%**、评测 80/80、CI 11 道门禁 × 4 个 Python 版本。

## [0.5.0] - 2026-11-12

补上「不用装环境也能看输出」和「瓶颈到底在哪」两块：可复现的真实输出示例，以及线程 vs 进程的扩展性对比。

### Added

- **真实输出示例**（`evals/examples.py` + [docs/examples.md](docs/examples.md)）：四份实际运行结果——正常需求、带排除约束、12 小时上限、**不可满足预算**。每份含时间轴、花费、备选方案、假设、校验结论与运行步骤顺序。
- **线程 vs 进程扩展性实验**（`evals/scaling.py` + [docs/scaling.md](docs/scaling.md)）：同一 workload 下线程最好 **1.04×**、进程最好 **1.72×**（18 逻辑核），把「瓶颈是 GIL」从常识变成可复现数据。
- CI 增加两道门禁：示例文件必须与代码生成结果一致（`evals.examples --check`）、扩展性实验不得出现失败或「进程比线程慢」的异常。

### Changed

- 示例与扩展性报告只输出**确定性字段**：`plan_id` / `run_id` / 耗时一律不写入，否则文件在不同机器上无法逐字节一致，CI 比对只会变成噪声。

### Measured

- 线程：1 / 2 / 4 并行分别约 1.00× / 1.04× / 1.03×（GIL 上限）
- 进程：1 进程约 0.94×（启动与调度开销）、2 进程约 1.66×、4 进程约 1.72×
- 测试 **166 个**，覆盖率 **89%**

## [0.4.0] - 2026-11-12

第五座城市南京、评测扩到 80 用例，并补上并发这一层：**并发下不丢写、不报错**，顺手修掉两个只有压测才会暴露的存储缺陷。

### Added

- **第五座城市南京**（8 个地点：中华门瓮城、老门东、秦淮河夫子庙、中山陵、南京博物院、玄武湖、鸡鸣寺、室内影棚）；评测集扩到 **80 个用例**，`normal` 30、`conflict` 23、`edge` 16、`infeasible` 11，新增 `v6-naive.json` 基线。
- **并发负载测试**（`evals/loadtest.py` + [docs/loadtest.md](docs/loadtest.md)）：并发 1 / 4 / 8 各 100 次请求，断言「全部有应答、全部落到数据库」；同时给出吞吐、p50/p95 与饱和点。CI 增加第 8 道门禁。
- API 端点改为 `await run_in_threadpool(...)`：同步流水线不再阻塞事件循环。离线 provider 下只是「能同时处理第二个请求」，接真实模型后这是服务能否并发的分水岭。

### Fixed

- **并发写库丢数据 / 422**：API 每请求新建 `RunStore`，多个线程同时执行 `CREATE TABLE` + `PRAGMA journal_mode=WAL` 会互相抢锁，偶发 `attempt to write a readonly database`（表现为 HTTP 422）。改为进程级初始化锁 + 写锁 + 对 `locked` / `readonly` 的有限重试。
- **SQLite 写放大**：`journal_mode=WAL` 之后，并发 8 的 p95 从约 200ms 降到约 27ms，吞吐从约 100/s 提到约 310/s（同一台机器、同一批 brief）。
- 分位计算统一到 `evals.benchmark.percentile`，避免负载测试与基准各写一份、边界行为不一致。

### Measured

- 评测：80/80 通过，硬约束 100%，均分 **0.9788**；对照组 **0.3014**（13.8%），差值 **0.6774**。
- 修复实验：69 个可满足 brief，`repairable` 一次修复 **69/69**；`naive` 与 `regressing` 各 69 次候选全部被拒绝。
- 失败案例库：**517 条**（转场 198 / 编造地点 186 / 预算 69 / 超时 64）。
- 并发：600 次请求 0 错误、600/600 写入；p95 从约 200ms（修复前）降到约 27ms。
- 测试 **155 个**，覆盖率 **89%**。

## [0.3.0] - 2026-11-12

从「三城市 60 用例」扩展到「四城市 70 用例」，并把质量工程补上两层：**任意输入不崩**的模糊测试与**可门禁的性能基准**。同时让 malformed brief 不再可能触发 500。

### Added

- **第四座城市苏州**（8 个地点：平江路、拙政园、苏州博物馆、虎丘、山塘街、沧浪亭、金鸡湖、室内影棚）；评测集扩到 **70 个用例**，`normal` 26、`conflict` 20、`edge` 14、`infeasible` 10，新增 `v5-naive.json` 基线。
- **输入模糊测试**（`evals/fuzz.py` + [docs/fuzz-report.md](docs/fuzz-report.md)）：从真实 brief 变异出 1000 个垃圾输入（错类型、`NaN`、`1e400`、emoji 洪水、NULL 字段、不存在的日期、注入片段），断言 0 未捕获异常、0 不可序列化结果。每个用例带独立种子，`--only-seed` 可单条复现。
- **性能基准**（`evals/benchmark.py` + [docs/benchmark.md](docs/benchmark.md)）：延迟分位、吞吐、Python 堆峰值与分步耗时；延迟与内存**分两轮测量**，避免 `tracemalloc` 的开销污染延迟数字。实测 p50 ≈0.2ms / p95 ≈0.6ms、单核数千次/秒、堆峰值 0.02MB（数字随机器变化，门禁看绝对上限）。
- **`status="error"` 语义**：provider 抛错或输出不可解析时返回结构化错误结果（`PIPELINE_ERROR`），不再让异常穿透成 500。
- **`DATE_INVALID` 预检原因**：非法日期（如 `2026-02-30`）在生成前结构化拒绝，而不是让 `light_window` 抛 `KnowledgeError`。
- 新增两个 CI 门禁：`evals.fuzz --check`、`evals.benchmark --check`；展示页新增性能块，并把两处手写计数改为脚本生成。
- `Makefile` 新增 `fuzz`、`bench`、`gates`、`showcase` 目标，`report` 的基线修正为 `v5`。
- [ADR 0008](docs/adr/0008-fuzz-and-benchmark-gates.md)：记录两项门禁的决策、测量偏差（`tracemalloc` 污染延迟）与备选方案（Hypothesis、pytest-benchmark）被拒的理由。

### Fixed

- `PlanRequest.normalized()` 改为**全域函数**：`hours="abc"`、`budget_cny=None`、`styles` 传字符串或字典、`NaN`/`inf` 都不再抛异常，统一退化为文档化默认值并夹紧区间。此前这些输入会让 API 返回 500。
- `styles="tang"` 曾被按字符拆成 `["t","a","n","g"]`，现按单值处理。

### Measured

- 评测：70/70 通过，硬约束 100%，均分 **0.9778**；对照组 **0.3057**（14.3%），差值 **0.6721**。
- 修复实验：60 个可满足 brief，`repairable` 一次修复 **60/60**；`naive` 与 `regressing` 各 60 次候选全部被拒绝。
- 失败案例库：**437 条**（转场 171 / 编造地点 150 / 预算 60 / 超时 56）。
- 模糊测试：1000 次迭代，0 崩溃、0 不可序列化。
- 性能：p50 ≈0.2ms、p95 ≈0.6ms、p99 ≈2ms、单核数千次/秒、堆峰值 0.02MB。
- 测试 **148 个**，覆盖率 **89%**。

## [0.2.0] - 2026-11-12

从「单城市 12 用例」扩展到「三城市 60 用例」，并补齐生成前判定、修复实验、失败案例库与运行统计。核心主张不变：**质量必须可测量**。

### Added

- 生成前的**可行性判定**（`domain/feasibility.py`）：预算低于最低可执行成本、时长过短、未知城市、约束互相矛盾时，返回 `status=infeasible` + 原因/缺口/建议/理论下限，不调用 provider、不生成硬凑方案。CLI 退出码 3，API 与 Web 同步展示，见 ADR 0007。
- 评测集扩展到 **60 个用例**，覆盖西安 / 洛阳 / 杭州三座城市：`normal` 22、`conflict` 17、`edge` 12、`infeasible` 9；新增 `v4-naive.json` 基线（`v1`–`v3` 保留为历史快照）。
- **修复循环实验**（`evals/repair_lab.py` + [docs/repair-experiment.md](docs/repair-experiment.md)）：三种刻意构造的 provider 在 51 个可满足 brief 上对照；trace 新增 `accepted` 字段，让「单调保护拦截了几次」成为可测量数据。实测一次修复成功率 51/51，51 次更差修复全部被拒绝。
- **结构化失败案例库**（`evals/collect_failures.py` + `evals/failures/cases.jsonl` + [docs/failure-gallery.md](docs/failure-gallery.md)）：357 条记录、4 类硬约束违规，每条含输入 brief、输出片段、期望规则与修复建议。
- **可观测聚合面板**（`src/shotplan/observability.py` + [docs/observability.md](docs/observability.md)）：按 provider / prompt 版本聚合通过率、均分、P50/P95 延迟、成本、修复轮次与不可行数量；接入 `cli stats`、`/api/stats` 与 Web「运行统计」标签页。
- **成本/延迟模拟**（`evals/simulated_provider.py` + `evals/cost_latency.py` + [docs/cost-latency-simulation.md](docs/cost-latency-simulation.md)）：用可配置价格卡验证 token → trace → 报告 → 预算换算链路，并明确标注为模拟值。
- **CI 门禁**：修复实验（一次修复成功率、更差修复不得被接受）、失败案例库（数量、类别、字段完整性）、**覆盖率 ≥ 85%**、**展示页与评测产物一致**。
- **GitHub Pages 展示页**（`docs/index.html`）：指标、分组结果、修复实验、失败案例与 ADR 入口一页呈现；数据块由 `scripts/build_showcase.py` 从评测产物生成，杜绝手写数字漂移。
- prompt v1/v2 版本表、`get_system_prompt()`、真实模型 provider 的版本参数与 `--prompt-version` 评测参数，为接真实模型后的对比实验备好框架。
- 英文 [README.en.md](README.en.md) 与中文版互链；新增 `SECURITY.md` 与 Dependabot 配置。
- CLI 契约测试（`tests/test_cli.py`）覆盖退出码、JSON 输出、持久化、统计与命令转发。

### Fixed

- 紧预算用例 C24 暴露的实现缺陷：规则 planner 会挑收费景点导致 `BUDGET_EXCEEDED`。现在按剩余预算裁剪地点组合，并让 `best_style_for()` 先为转场预留 50 元、必要时自动降级妆造档位。修的是实现，不是调低用例期望。
- 多城市用例暴露的两处硬编码：妆造地点写死为西安 `indoor_studio`、客流备选写死为 `qinglong_temple`。已改为按当前城市的 `indoor_fallback` 与低客流地点动态选择。
- 评分聚合改用 `math.fsum` 并统一规整到 6 位小数：修复 Python 3.10/3.11 下满分方案得到 `1.0000000000000002`、导致 CI 两个矩阵失败的问题（3.12 起 `sum()` 使用补偿求和）。新增固定精度契约测试与 ADR 0006。
- trace 现在采用 provider 上报的 `duration_ms`，真实网络耗时与模拟延迟都能进入 P50/P95 统计。

### Changed

- `docs/portfolio/USER_TASKS.md` 改为按当前状态记录已完成/待办事项；GitHub 建仓、推送、描述与 topics 已由本机凭证完成。
- 新增 `scripts/push_via_api.py`：代理只放行 `api.github.com` 时，通过 Git Data API 完成等价推送（逐对象校验 SHA、密钥不落盘），并在排错手册记录故障处置。
- GitHub Pages 源设为 `main` 的 `/docs` 目录，附 `.nojekyll`。

### Measured

- 单元测试：116 passed，覆盖率 88%（`pytest --cov=src/shotplan`）。
- 评测：规则 Agent 硬约束通过率 100%、均分 0.9762、60/60 用例通过；对照基线 15.0% / 0.3115；差值 0.6647。
- 修复实验：51/51 一次修复成功；51 次更差修复全部拦截。
- CI：Python 3.10 / 3.11 / 3.12 / 3.13 四版本矩阵全绿。

### Known limitations

- 知识库为静态小样本（三城 24 个地点），无实时客流与票价。
- 离线 `good` provider 是当前规则下的上限参考，不是真实模型效果；评测体系的压力测试待接入真实模型。
- 成本/延迟报告是模拟值，不是厂商实测。
- 无用户鉴权、无并发写入、无真实预约/支付。

## [0.1.0] - 2026-11-12

阶段 1–3 完成：一个可评测、带硬约束校验的旅拍方案 Agent。

### Added

- 核心域：`PlanRequest` / `Plan` / `TimeSlot` / `ValidationReport` / `RunTrace`，仅用标准库实现。
- 12 条硬/软约束及其单一定义源 `domain/constraints.py`。
- 不依赖模型的确定性校验器，覆盖时间、流程、转场、预算、地点溯源与质量信号。
- 人工整理的知识库（西安 8 个地点 / 5 种妆造风格）与精确检索工具。
- 离线 provider（`good` 规则实现 + `naive` 对照组）、OpenAI 兼容 provider（urllib + 重试 + 降级）。
- 编排层：检索 → 生成 → 解析 → 校验 → 修复，修复结果单调不降保护。
- 运行追踪（耗时 / token / 估算成本）与 SQLite 运行历史。
- CLI（`plan` / `rules` / `config` / `history` / `eval` / `serve`）、可选 FastAPI 层、无构建原生单页界面。
- 评测体系：12 个用例（normal / conflict / edge）、对照基线、自动 Markdown 报告、回归阈值与「测量失效」检查。
- 76 个单元测试，逐条覆盖规则与边界。
- 文档：README、架构说明、问题与指标、评测方法论、5 份 ADR、路线图、排错手册、面试笔记、用户操作手册。
- CI 工作流、Docker / compose、pre-commit 配置、Issue 模板、一键初始化脚本。

### Measured

- 单元测试：76 passed。
- 评测：规则 Agent 硬约束通过率 100%、均分 0.9734、12/12 用例通过；对照基线 0% / 0.1900；差值 0.7834。
- 核心链路在零 API key、零第三方依赖环境下完整可运行。

### Known limitations

- 知识库为静态小样本，无实时客流与票价。
- 离线 `good` provider 是当前规则下的上限参考，评测体系的压力测试待阶段 4 接入真实模型。
- 未显式处理预算低于最低妆造成本的不可满足需求。
- 无用户鉴权、无并发写入、无真实预约/支付。
