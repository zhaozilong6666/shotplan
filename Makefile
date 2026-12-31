.PHONY: help robustlab install test lint typecheck check watch soak soakab demo demo-check live-smoke meetingroom ir-dual graph-dual compiler-dual policy-decision real-probe eval mutation mine report fuzz bench load httpload workerlab persistlab pipelinedoc compare-v7 scale examples gates kb citygap sweep transfer probes sample thresholds analysis showcase serve plan smoke clean

PYTHON ?= $(if $(wildcard .venv/Scripts/python.exe),.venv/Scripts/python.exe,python)
B ?= evals/out/latest.json
URL ?= https://shotplan-demo-lydp.onrender.com

help:
	@echo "shotplan commands"
	@echo "  install   安装可选依赖 (api + dev)"
	@echo "  test      运行单元测试（含覆盖率门槛）"
	@echo "  lint      ruff 静态检查"
	@echo "  typecheck mypy 类型检查（src/shotplan）"
	@echo "  check     快速回路：lint + 类型 + 单测（日常改动用这个，不跑 40 道门禁）"
	@echo "  eval      运行评测集并生成报告"
	@echo "  mutation  变异测试：注入受控故障验证门禁有效，并刷新报告"
	@echo "  mine      从失败案例库挖掘盲测挑战集并刷新报告"
	@echo "  report    评测 + 与当前基线对比"
	@echo "  fuzz      确定性模糊测试（1000 次变异，生成报告）"
	@echo "  bench     性能基准（P50/P95、吞吐、堆峰值）"
	@echo "  load      并发负载测试（错误数、丢写、饱和点）"
	@echo "  httpload  真实 uvicorn 服务 + 多 worker 的 HTTP 压测"
	@echo "  workerlab 持久化开/关对照实验，验证多 worker 瓶颈归因"
	@echo "  persistlab 写入 off/sync/async 三组对照，验证异步化收益与不丢写"
	@echo "  soak      无人值守长跑：默认 30 分钟、1 worker、batch 持久化"
	@echo "  soakab    1 vs 4 worker 交替长跑，比较长尾（默认 2 轮 × 10 分钟）"
	@echo "  demo      重新生成交互式演示的离线数据（demo/data.js）"
	@echo "  demo-check 校验 demo/data.js 与流水线输出一致"
	@echo "  live-smoke 对线上 Render Demo 做真实 HTTP 冒烟（URL=...）"
	@echo "  meetingroom 跑第二领域会议室 DomainPack 的 20 个用例"
	@echo "  ir-dual   六条 IR 规则与旧验证器在 80 例上双跑"
	@echo "  graph-dual 60 段多轮在旧快路径与约束图路径上双跑"
	@echo "  compiler-dual 60 段在旧路径与 provider→编译器路径上双跑"
	@echo "  policy-decision 汇总 A/B 与 shadow 日志，判断是否该切默认"
	@echo "  real-probe 真实语料误触发率（CrossWOZ）"
	@echo "  compare-v7 与 v7 真实模型基线做配对非劣比较（B=...）"
	@echo "  pipelinedoc 从代码里的状态表重新生成流水线契约文档"
	@echo "  productlab 产品层测量（一句话理解 / 三策略 / 协商）"
	@echo "  scale     线程 vs 进程扩展性对比"
	@echo "  examples  重新生成 docs/examples.md 真实输出示例"
	@echo "  gates     本地跑一遍 CI 的全部质量门禁"
	@echo "  kb        重新生成知识库健康度 / 下一步队列 / 交接页"
	@echo "  citygap   三城补充回归（成都 / 北京 / 开封）"
	@echo "  sweep     可行性判定的影响面（442 条 brief）"
	@echo "  transfer  20 分钟转场够不够（三角不等式上下界）"
	@echo "  probes    边界探针：单边改动必须被检出"
	@echo "  sample    重新生成 README 里的示例输出"
	@echo "  thresholds 重新生成阈值来源表（哪个数是量出来的）"
	@echo "  analysis  重新生成四份分析（转场模型、按城市、敏感性、余量）"
	@echo "  robustlab 69 例上把半径抬到 5 分钟，量代价（已进 gates）"
	@echo "  showcase  重新生成展示页数据块"
	@echo "  plan      用离线 mock 生成一份示例方案"
	@echo "  serve     启动 Web / API (需要 install)"
	@echo "  smoke     门禁 + 评测 + CLI 冒烟，一条命令验证全仓"

install:
	$(PYTHON) -m pip install -e ".[api,dev]"

test:
	$(PYTHON) -m pytest --cov=src/shotplan --cov-fail-under=85

lint:
	$(PYTHON) -m ruff check src tests evals scripts

typecheck:
	$(PYTHON) -m mypy

eval:
	$(PYTHON) -m evals.run_eval --write-report

mutation:
	$(PYTHON) -m evals.mutation_lab --write
	$(PYTHON) -m evals.run_eval --write-report

mine:
	$(PYTHON) -m evals.case_miner --write
	$(PYTHON) -m evals.case_miner --check

# Daily loop: fast enough to run before every commit. Full evidence gates are
# `make gates`, reserved for milestones and CI.
check: lint typecheck test

# Watch loop: re-run unit tests on every .py change under src/ or tests/.
# Uses watchexec (see windows-dev-env skill). Coverage is skipped here for speed;
# `make check`/`make test` still enforce the 85% gate. Ctrl+C to stop.
watch:
	watchexec -w src -w tests -e py --clear --restart -- $(PYTHON) -m pytest -q --no-cov

report:
	$(PYTHON) -m evals.run_eval --write-report --compare evals/baselines/v6-naive.json

fuzz:
	$(PYTHON) -m evals.fuzz --iterations 1000 --write-report

bench:
	$(PYTHON) -m evals.benchmark --write-report

httpload:
	$(PYTHON) -m evals.http_load --write
	$(PYTHON) -m evals.http_load --check

workerlab:
	$(PYTHON) -m evals.worker_lab --write
	$(PYTHON) -m evals.worker_lab --check

persistlab:
	$(PYTHON) -m evals.persist_lab --write
	$(PYTHON) -m evals.persist_lab --check

robustlab:
	$(PYTHON) -m evals.robustness_lab --write

# Rebuild the static interactive demo from the offline pipeline.
demo:
	$(PYTHON) scripts/build_demo.py --write

demo-check:
	$(PYTHON) scripts/build_demo.py --check

meetingroom:
	$(PYTHON) -m evals.meetingroom_lab --check

ir-dual:
	$(PYTHON) -m evals.ir_dual_run --check

graph-dual:
	$(PYTHON) -m evals.graph_dual_run --check

compiler-dual:
	$(PYTHON) -m evals.compiler_dual_run --check

# 读取已保存的 A/B JSON 或 shadow JSONL；不调用任何 provider。
policy-decision:
	$(PYTHON) -m evals.policy_decision --from-ab $(AB_FILES)

# 真实语料误触发率；需要先下载 CrossWOZ（见 evals/real_utterance_probe.py）。
real-probe:
	$(PYTHON) -m evals.real_utterance_probe --corpus $(CROSSWOZ)

# Unattended stability run: 30 minutes, 1 worker, batch persistence.
soak:
	$(PYTHON) -m evals.soak --minutes 30 --workers 1 --mode batch --write

# Interleaved 1w/4w comparison at higher write pressure. Re-render without
# re-running: python -m evals.soak_ab --rerender
soakab:
	$(PYTHON) -m evals.soak_ab --minutes 10 --write

compare-v7:
	$(PYTHON) -m evals.pair_compare --a evals/baselines/v7-real-2026-11-27.json \
		--b $(B) --regression-margin-pp 3

pipelinedoc:
	$(PYTHON) scripts/build_pipeline_doc.py --write
	$(PYTHON) scripts/build_pipeline_doc.py --check

gates:
	$(PYTHON) -m evals.run_eval --check
	$(PYTHON) -m evals.mutation_lab --check
	$(PYTHON) -m evals.repair_lab --check
	$(PYTHON) -m evals.repair_operator_lab --check
	$(PYTHON) -m evals.collect_failures --check
	$(PYTHON) -m evals.case_miner --check
	$(PYTHON) -m evals.fuzz --check --iterations 500
	$(PYTHON) -m evals.benchmark --check
	$(PYTHON) -m evals.loadtest --check
	$(PYTHON) -m evals.http_load --check
	$(PYTHON) -m evals.worker_lab --check
	$(PYTHON) -m evals.persist_lab --check
	$(PYTHON) scripts/build_pipeline_doc.py --check
	$(PYTHON) scripts/build_rule_map.py --check
	$(PYTHON) scripts/build_thresholds.py --check
	$(PYTHON) -m evals.product_lab --check
	$(PYTHON) -m evals.domain_portability --check
	$(PYTHON) -m evals.multi_turn_lab --check
	$(PYTHON) -m evals.memory_probe --check
	$(PYTHON) -m evals.tradeoff_lab --check
	$(PYTHON) -m evals.preflight_gen_lab --check
	$(PYTHON) -m evals.repair_attribution --check
	$(PYTHON) scripts/check_knowledge_freshness.py --max-age-days 180
	$(PYTHON) scripts/check_snapshot_hygiene.py
	$(PYTHON) -m evals.fault_injection --check
	$(PYTHON) -m evals.slo_baseline --check
	$(PYTHON) -m evals.http_smoke --check
	$(PYTHON) scripts/check_doc_claims.py
	$(PYTHON) scripts/check_doc_flags.py
	$(PYTHON) scripts/build_ir_schema.py --check
	$(PYTHON) scripts/render_readme_sample.py --check
	$(PYTHON) -m evals.experiment_log --check
	$(PYTHON) scripts/audit_reports.py --check
	$(PYTHON) scripts/kb.py --check
	$(PYTHON) -m evals.city_gap --check
	$(PYTHON) -m evals.feasibility_sweep --check
	$(PYTHON) -m evals.transfer_check --check
	$(PYTHON) -m evals.probe_lab --check
	$(PYTHON) -m evals.annotation_kit --check
	$(PYTHON) scripts/validate_knowledge.py --check
	$(PYTHON) scripts/check_gate_count.py
	$(PYTHON) -m evals.scaling --check --requests 300
	$(PYTHON) -m evals.examples --check
	$(PYTHON) scripts/build_constant_checklist.py --check
	$(PYTHON) scripts/check_deploy_config.py --check
	$(PYTHON) -m evals.batch_lab --check
	$(PYTHON) -m evals.robustness_lab --check
	$(PYTHON) -m evals.robustness_fuzz --check
	$(PYTHON) -m evals.simulation_lab --check
	$(PYTHON) -m evals.counterfactual_lab --check
	$(PYTHON) -m evals.policy_lab --check
	$(PYTHON) -m evals.agent_lab --check
	$(PYTHON) -m evals.generality_lab --check
	$(PYTHON) -m evals.cross_domain_lab --check
	$(PYTHON) -m evals.state_audit_lab --check
	$(PYTHON) -m evals.write_set_honesty_lab --check
	$(PYTHON) -m evals.metamorphic_lab --check
	$(PYTHON) -m evals.shrink_lab --check
	$(PYTHON) -m evals.trace_metamorphic_lab --check
	$(PYTHON) -m evals.dialogue_metamorphic_lab --check
	$(PYTHON) -m evals.pairwise_lab --check
	$(PYTHON) -m evals.tway_lab --check
	$(PYTHON) -m evals.styling_lab --check
	$(PYTHON) -m evals.optimal_gap_lab --check
	$(PYTHON) -m evals.optimal_gap_lab --real evals/out/real-model-gap-30-plans.jsonl --check
	$(PYTHON) -m evals.gap_ab_lab --check evals/out/real-model-gap-20-r3-hint-plans.jsonl evals/out/real-model-gap-20-r3-nohint-plans.jsonl --report docs/gap-ab-repair.md
	$(PYTHON) -m evals.gap_ab_lab --check evals/out/real-model-gen-20-r3-onsugg-plans.jsonl evals/out/real-model-gen-20-r3-offsugg-plans.jsonl --report docs/gap-ab-gen.md --experiment gen
	$(PYTHON) scripts/check_line_endings.py

kb:
	$(PYTHON) scripts/kb.py --write
	$(PYTHON) scripts/kb.py --check

citygap:
	$(PYTHON) -m evals.city_gap --write
	$(PYTHON) -m evals.city_gap --check

sweep:
	$(PYTHON) -m evals.feasibility_sweep --write
	$(PYTHON) -m evals.feasibility_sweep --check
	$(PYTHON) -m evals.transfer_check --check
	$(PYTHON) -m evals.probe_lab --check

transfer:
	$(PYTHON) -m evals.transfer_check --write

thresholds:
	$(PYTHON) scripts/build_thresholds.py --write

sample:
	$(PYTHON) scripts/render_readme_sample.py --write

# The four analysis pages take about a minute together and change only when the
# rules, the knowledge base or the eval set change. They are not gates: an always-on
# diagnostic is just a slower gate, and these answer questions rather than block work.
analysis:
	$(PYTHON) -m evals.transfer_model --write
	$(PYTHON) -m evals.transfer_by_city --write
	$(PYTHON) -m evals.sensitivity --write
	$(PYTHON) -m evals.eval_margin --write

showcase:
	$(PYTHON) -m evals.cost_latency --write-report
	$(PYTHON) -m evals.benchmark --out evals/benchmark.json --write-report
	$(PYTHON) scripts/build_showcase.py

serve:
	$(PYTHON) -m shotplan.cli serve --port 8000

plan:
	$(PYTHON) -m shotplan.cli plan --city xian --date 2026-10-04 --hours 6 --budget 1500 --style tang

# 3 repeats of the full suite: run-to-run spread, ~90 min, costs real money.
repeat:
	$(PYTHON) -m evals.real_model_lab --repeat 3 --concurrency 3 --retry-errors 1 \
		--write --out evals/real-model-repeat3.json --report-path docs/real-model-repeat3.md

# Paired prompt A/B on a stratified 30-case subset (~60 calls).
# Both arms must use the same cases: that is what makes the CI half as wide.
ab-prompt:
	SHOTPLAN_PROMPT_VERSION=planner-v2 $(PYTHON) -m evals.real_model_lab \
		--profile iterate --write --out evals/out/ab-v2.json --report-path evals/out/ab-v2.md
	SHOTPLAN_PROMPT_VERSION=planner-v3 $(PYTHON) -m evals.real_model_lab \
		--profile iterate --write --out evals/out/ab-v3.json --report-path evals/out/ab-v3.md
	-$(PYTHON) -m evals.pair_compare --a evals/out/ab-v2.json --b evals/out/ab-v3.json \
		--out evals/out/prompt-ab.md

smoke: lint typecheck test gates plan

clean:
	rm -rf .pytest_cache .ruff_cache evals/out
