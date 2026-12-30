# shotplan

> Turn a vague "I want a Hanfu photoshoot in Xi'an" into an **executable, checkable, traceable** hour-by-hour plan.

**Latest real-model run (2026-11-27):** 67/69 hard-pass (97.1%) on 80 cases, 63/69 first-pass, mean 0.9158, total cost ¥5.89 ([full report](docs/real-model-full-2026-11-27.md)).
> An evaluable agent system, not another chat box.

[中文 README](README.md) · [Live demo](https://shotplan-demo-lydp.onrender.com) · ![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![CI](https://github.com/zhaozilong6666/shotplan/actions/workflows/ci.yml/badge.svg) ![coverage](https://img.shields.io/badge/coverage-93%25-brightgreen)

---

## Why this exists

LLMs are excellent at producing plans that *look* beautiful: five outdoor locations in one day, makeup scheduled after the shoot, invented landmark names, double the budget. Impressive in a demo, useless in production.

This project argues something plain: **quality in an AI application must be measurable, not a matter of taste.** So generation is not the finish line. Before generation, a deterministic check decides whether the brief is satisfiable at all. After generation, a validator that does not use any model grades the output against testable rules. A controlled eval suite then proves the measurement actually separates good plans from bad ones.

Hanfu travel photography was chosen because its constraints are real: golden-hour windows, transfer time between sites, makeup before shooting, a hard budget ceiling, weather fallbacks — and a human can judge whether the result makes sense.

| | Common approach | This project |
| --- | --- | --- |
| Output | Free text | Structured `Plan`: time blocks, costs, citations |
| Quality | Try another prompt | 18 deterministic rules + dimension scores |
| Impossible brief | Fabricate a plan anyway | Pre-generation check returns reasons, gaps, suggestions and theoretical minimums |
| Failure handling | Regenerate once | Validation report becomes a repair hint; **worse drafts are rejected** |
| Evidence | Screenshots | 80 regression cases + 320 holdout briefs + real HTTP load test + three-arm persistence experiment + 55 CI gates (heavy gates run on one Python version) |
| Gate validity | "CI is green" | 20 injected mutations must all be caught by the real gate |
| Unseen inputs | One hand-written suite | 320 mined holdout briefs, kept separate so baselines stay comparable |
| Grounding | None | Every location id must exist in the knowledge base |
| Why this slot | Model narration or nothing | Each shoot block reads back style tags, the solar window, crowd and weather risk from the knowledge base |
| Follow-up | Re-enter the form | Remembers the last brief and applies deterministic changes like "more budget", "relax it" or "switch to Hangzhou", listing what changed |
| Run records | None | Full trace, latency, tokens and estimated cost per run |
| Barrier to entry | Needs an API key | Core is standard-library only; runs right after `git clone` |

## Quick start (no account, network or API key)

```bash
git clone https://github.com/zhaozilong6666/shotplan.git
cd shotplan
python -m shotplan.cli plan
python -m evals.run_eval --write-report
python -m evals.mutation_lab --check    # prove the quality gate itself works
python -m evals.case_miner --check      # holdout set: unseen brief combinations
python -m evals.http_load --check       # real uvicorn service under HTTP load
python -m evals.worker_lab --check      # controlled experiment on the bottleneck claim
```

`python -m pip install -e ".[api,dev]"` enables the Web UI and tests; the core engine needs nothing else.

## What happens in one run

```mermaid
flowchart LR
    A[Fuzzy brief] --> Z[Feasibility check<br/>no model involved]
    Z -->|impossible| Z2[Structured refusal<br/>reason / gap / suggestion]
    Z -->|feasible| B[Structured retrieval<br/>places / styles / light]
    B --> C[Provider generation<br/>offline or real model]
    C --> D[Parse into Plan<br/>trust boundary]
    D --> E[Hard-constraint validation<br/>no model involved]
    E -->|fails| F[Repair hint]
    F --> C
    E -->|passes| G[Plan + validation report + trace]
    G --> H[SQLite history]
```

Two decisions deliberately sit **outside the model**: whether the request is satisfiable, and whether an output is executable. See [ADR 0002](docs/adr/0002-validator-outside-model.md) and [ADR 0007](docs/adr/0007-feasibility-before-generation.md).

### Impossible briefs

```bash
python -m shotplan.cli plan --budget 100
# [BUDGET_BELOW_MINIMUM] 100 CNY is below the minimum executable cost of 350 CNY
#   Gap: 250 CNY short
#   Suggestion: raise the budget to at least 350 CNY, or use the simplest styling package and a free location
```

Exit code `3`. The API returns HTTP 200 with `status: "infeasible"` and a `feasibility` object; the Web UI renders a dedicated refusal view. Minimums (350 CNY / 1.5 hours) are computed from the knowledge base, not hard-coded.

## Evaluation: an experiment with a control group

Running an eval only against a planner you wrote yourself makes it easy to build a scorer that always returns full marks. So both providers run over **the exact same 80 cases**:

| Metric | Rule agent (`good`) | Control (`naive`) |
| --- | ---: | ---: |
| Hard-constraint pass rate | **100%** | 13.8% |
| Average score | **0.9766** | 0.2974 |
| Cases passed | **80 / 80** | 11 / 80 |

The **0.6792** gap is the point. `naive` deliberately ignores time, transfers, budget, sourcing and invents locations. The gate does more than compare two averages: it requires the control plan to still trigger **each of its known defects** (a rule-level coverage floor), plus a delta floor and control-group ceilings. Otherwise silently deleting one hard rule is invisible — the control plan is so broken that its `constraints` score is already clamped at 0. See [ADR 0009](docs/adr/0009-gate-sensitivity.md).

Cases: `normal` 30, `conflict` 23, `edge` 16, `infeasible` 11. The last group describes briefs that are **mathematically unsatisfiable**; the correct behaviour is a structured refusal, not a fabricated plan. Since feasibility is checked before generation and is provider-independent, both providers share that verdict — differentiation comes from the other 69 cases.

```bash
python -m evals.run_eval --write-report
python -m evals.run_eval --compare evals/baselines/v6-naive.json
python -m evals.mutation_lab --check
python -m evals.case_miner --check
```

The generated [eval report](docs/eval-report.md) is committed, so a reviewer can see the conclusion without running anything — including a concrete "change → score drop → gate rejects → rollback restores" example. See [evaluation methodology](docs/evaluation.md) and [problem & metrics](docs/problem-and-metrics.md).

## Holdout challenge set (unseen briefs)

80/80 green can also mean the rules were tuned against those exact 80 briefs. So the [failure library](docs/failure-gallery.md) and the knowledge base drive a deterministic grid of **360 candidate briefs** (8 cities x 5 styles x 9 pressure profiles x 4 rotating seasons). The miner **never reads any case's expected output**; it only sees brief fingerprints for deduplication. 40 deliberately contradictory briefs are rejected by the pre-generation feasibility check, leaving **320 unseen holdout cases**; city x style coverage goes from 19/40 to **40/40**, good hard-pass 100%, naive 0%, minimum score gap 0.7687. See the [mining report](docs/case-mining.md) and [ADR 0010](docs/adr/0010-holdout-challenge-set.md).

The holdout lives in `evals/challenge/` and is **not** read by `run_eval`: the main suite stays a stable regression baseline so v1-v6 snapshots remain comparable. `python -m evals.case_miner --check` is CI gate #12.

## Real HTTP load test

Every earlier throughput number came from calling Python functions directly. [http-load.md](docs/http-load.md) starts a real `uvicorn` subprocess with 1 / 2 / 4 workers and sends `POST /api/plan` over loopback with httpx, so HTTP parsing, ASGI middleware, full plan+trace JSON serialisation, the network stack and **several OS processes writing the same SQLite file** are all included. Single worker at concurrency 8 reaches about **251/s** with P95 **39.9 ms**; 1000 real requests produced **0 errors and 0 lost writes**.

The interesting finding: adding workers did **not** scale linearly. Four workers reached only **0.52x** the single-worker throughput, because every request writes one run record and WAL allows just one writer at a time — the bottleneck moved from the GIL to shared state. Throughput and latency are reported, never gated (ADR 0008); `--check` asserts only machine-independent contracts and is CI gate #13.

## Controlled experiment: was it really the write lock?

The HTTP load test *inferred* that several workers contending for one SQLite writer caused the slowdown. [worker-bottleneck.md](docs/worker-bottleneck.md) tests it: `SHOTPLAN_PERSIST_RUNS=0` makes the **same production code** skip the run-history write, and 12 scenarios (1/2/4 workers x on/off x 2 rounds, median) are interleaved in one batch. Disabling persistence lifts 1-worker throughput **2.48x** and 2-worker **3.59x**; the 4w/1w ratio moves from **0.89** to **1.59**, so this batch supports the write-lock attribution.

But the verdict is computed, not hard-coded: another independent run had 4 workers **2.42x faster** than 1, so the fall-off itself did not reproduce and the logic can return `inconclusive`. Only "synchronous persistence is the largest single cost" reproduces reliably. See [ADR 0011](docs/adr/0011-controlled-experiment-over-inference.md). `--check` gates only the switch semantics (on = all persisted, off = 0 persisted), as CI gate #14.

## Write-behind persistence: implementing the recommendation

The experiment above ended with a recommendation — move the run-history write off the request path, do not delete history — which had never been implemented or tested. [persistence.md](docs/persistence.md) does both. `SHOTPLAN_PERSIST_MODE=off|sync|async` selects between no write, the status quo, and a per-process writer thread that batches up to 32 rows per transaction.

Same product code, three arms interleaved in one batch: async is **2.96x** faster than sync at 1 worker and **1.95x** at 4 workers, recovering about **47%** of the write cost, with P95 falling from 186 ms to 93 ms and **zero lost writes** across all three arms. (Another independent batch measured 5.5x and 45%: the recovered share is stable, the absolute multiple is not.) The default stays `sync`: "every accepted request is stored" is an existing promise, and `async` trades a bounded loss window on a hard kill for that speed. The window is not hand-waved — a child process calls `os._exit` mid-queue and the parent counts the rows, so both the committed survivor set and the loss are measured.

The queue never drops on saturation: it falls back to a synchronous write and counts `sync_fallbacks`. Failed batches retry once, then increment `failed` instead of killing the writer thread. `/api/config` exposes `pending / written / failed / sync_fallbacks`. `--check` is CI gate #15 and asserts only the three arms' storage contracts — a saturated queue is a latency problem, not a durability one.

## Pipeline contract: a stage table, a wall-clock budget, and a trust boundary

The flow used to exist only as a hand-drawn diagram, and the repair loop was bounded by a retry count only. Both are now structural. `STAGES` in `pipeline.py` declares all six nodes with inputs, outputs and failure transitions; `scripts/build_pipeline_doc.py` **generates** [pipeline-contract.md](docs/pipeline-contract.md) from it, and CI fails when the document drifts. A test asserts every trace event emitted at runtime is a declared stage, so adding a step without declaring it fails the build rather than the review.

The retry count alone does not bound latency: two generations x three HTTP attempts x a 30 s timeout is a 183 s worst case. `SHOTPLAN_PIPELINE_BUDGET_S` adds a wall-clock deadline that stops opening new repair rounds and **returns the best draft so far**, with a `REPAIR_BUDGET_EXCEEDED` soft issue, instead of discarding work that already passes most rules. The parser at the trust boundary was also hardened: braces inside strings, prose after the JSON, two objects, trailing commas, and `"免费"` where an int belongs are all handled, and the last one used to escape as a bare `ValueError` — an HTTP 500. See [ADR 0013](docs/adr/0013-explicit-stage-table-and-budget.md).

## More verifiable evidence

1. **[Repair-loop experiment](docs/repair-experiment.md)** — three constructed providers over the same 69 satisfiable briefs. A repairable provider goes from 0% to 100% hard-pass in one round (69/69); all 69 "repairs" from a provider that ignores hints are rejected; all 69 worse-than-original repairs are blocked by the monotonic guard. Every accept/reject decision is read from the run trace.
2. **[Failure gallery](docs/failure-gallery.md)** — 527 structured failure records in 6 categories, each with the input brief, observed output fragment, expected rule and repair suggestion. New rules should be backed by a real failure; real-model failures get appended in the same format later.
3. **[Observability dashboard](docs/observability.md)** — `python -m shotplan.cli stats`, `GET /api/stats` and a Web tab aggregate stored runs by provider / prompt version: pass rate, average score, P50/P95 latency, cost, repairs and structured refusals. Data comes from the full SQLite payloads, with no second metrics table.
4. **[Gate-sensitivity lab](docs/mutation-report.md)** — 20 controlled mutations (3 on generation, 1 on feasibility, 16 on validation, including 7 false-positive injections) are injected in-process, run through the same 80 cases and the real gate, and must all be rejected; every one is rolled back and compared field-by-field. The previous gate caught only **12/20**; the fixed gate catches **20/20**.
5. **Engineering evidence** — [fuzzing](docs/fuzz-report.md) (1000 mutated inputs, 0 crashes), [benchmark](docs/benchmark.md) (p50 ≈0.2 ms), [load test](docs/loadtest.md) (600 concurrent requests, 0 errors / 0 lost writes), [real output examples](docs/examples.md) and [threads vs processes](docs/scaling.md) (1.04× vs 1.72×).

6. **[Holdout challenge set](docs/case-mining.md)** — 360 mined candidates, 320 unseen briefs accepted, 40 infeasible negative controls rejected, coverage 19/40 -> 40/40. Independent of the regression suite so historical baselines stay comparable.

7. **[Real HTTP load test](docs/http-load.md)** — 1/2/4 uvicorn workers, ~251/s at concurrency 8, 1000 requests with 0 errors / 0 lost writes; 4 workers are slower than 1 (the write-lock attribution is tested in the section above).

8. **[Controlled experiment](docs/worker-bottleneck.md)** — 2.48x throughput when persistence is off; the write-lock claim is supported in this batch but explicitly marked conditional, with an `inconclusive` verdict path.

## Architecture and layout

```
shotplan/
├── src/shotplan/
│   ├── domain/        # Pure data structures, rules, pre-generation feasibility
│   ├── knowledge/     # Curated places / styles + exact retrieval tools
│   ├── agents/        # Providers, versioned prompts v1/v2, parser, validator
│   ├── pipeline.py    # Feasibility → retrieval → generation → parse → validate → repair
│   ├── observability.py # Aggregate run history into a quality dashboard
│   ├── tracing.py     # Latency / tokens / cost / events
│   ├── storage.py     # SQLite run history
│   ├── api.py         # Optional FastAPI layer
│   ├── web/           # Dependency-free single-page UI (shipped in the package)
│   └── cli.py         # CLI entry point
├── evals/             # 80 cases + 320 holdout briefs, mutation/mining/HTTP/AB labs
├── tests/             # unit tests (count: pytest --collect-only)
└── docs/              # Architecture, metrics, 25 ADRs, ops; personal material in docs/portfolio/
```

The core uses only the Python standard library; FastAPI / pytest / ruff are optional layers. This makes "runs with no credentials" a design decision, not a compromise.

## Architecture decisions (ADRs)

| # | Decision | Reason |
| --- | --- | --- |
| [0001](docs/adr/0001-core-zero-dependency.md) | Core has no framework dependency | Zero-friction execution; schema validation at the API boundary |
| [0002](docs/adr/0002-validator-outside-model.md) | Validation does not use a model | Quality definitions must stay stable across models and prompts |
| [0003](docs/adr/0003-exact-retrieval-over-vectors.md) | Exact retrieval, not vectors | Tiny KB, exact constraints, every item must be citable |
| [0004](docs/adr/0004-versioned-prompts.md) | Prompts are versioned code | Regressions must be attributable to a specific change |
| [0005](docs/adr/0005-no-frontend-framework.md) | No frontend framework / build step | Spend the complexity budget on agent logic |
| [0006](docs/adr/0006-scoring-determinism.md) | Fixed-precision scores with exact summation | Identical inputs must produce bit-identical scores on Python 3.10–3.13 |
| [0007](docs/adr/0007-feasibility-before-generation.md) | Feasibility before generation | "Can this be done?" is arithmetic, not a model task |
| [0008](docs/adr/0008-fuzz-and-benchmark-gates.md) | Fuzzing and benchmarks as gates | "Never crashes" and "never slow" must be testable, not reviewed by hand |
| [0009](docs/adr/0009-gate-sensitivity.md) | Test the gates themselves with mutations | A green CI run does not prove the checks work |
| [0010](docs/adr/0010-holdout-challenge-set.md) | Keep the holdout challenge set separate | Regression baselines must stay comparable across versions |
| [0011](docs/adr/0011-controlled-experiment-over-inference.md) | Controlled experiments before causal claims | A plausible mechanism is not an intervention |
| [0012](docs/adr/0012-write-behind-persistence.md) | Write-behind queue for run history | The write is the bottleneck, but speed must not silently drop rows |
| [0013](docs/adr/0013-explicit-stage-table-and-budget.md) | Stage table plus a wall-clock budget | Diagrams drift; retry counts do not bound latency |
| [0014](docs/adr/0014-request-constraints-are-hard-rules.md) | `must_include` / `avoid` are hard rules | A retrieval hint cannot stop a model from ignoring an explicit condition |
| [0015](docs/adr/0015-reproducible-run-trace.md) | Trace records KB and rule fingerprints | Historical scores must remain explainable after data or rules change |
| [0016](docs/adr/0016-source-refs-must-resolve.md) | Citations must resolve in the KB | A fabricated citation is worse than no citation |
| [0017](docs/adr/0017-one-settings-object-per-run.md) | One Settings object per request | Two config objects make the trace unable to explain the actual request |
| [0018](docs/adr/0018-derived-explanations.md) | Explanations are derived from the KB, not narrated by the model | Model narration is uncheckable, costs tokens and drifts between samples |

## Optional: real model, UI, deployment

```bash
cp .env.example .env
# Set SHOTPLAN_PROVIDER=openai_compatible and add your key (never commit .env)
python -m pip install -e ".[api,dev]"
python -m shotplan.cli serve          # http://127.0.0.1:8000
docker compose up --build
```

Any OpenAI-compatible endpoint works (OpenAI, DeepSeek, local Ollama / vLLM). Without a key everything runs in `mock` mode. Versioned v1/v2 prompts and `--prompt-version` are ready for a real-model comparison experiment.

Deployment guards are opt-in: set `SHOTPLAN_API_KEY` and `SHOTPLAN_RATE_LIMIT_PER_MINUTE` to protect `/api/plan` and `/api/runs*`, and keep the 1 MB request-body cap. Every response carries `X-Request-ID` (client-supplied ids are validated against a safe alphabet), one structured access-log line records method, path, status and duration, and `/api/plan` stores the same id in `trace.config.request_id`. Run history is kept forever by default; `SHOTPLAN_RETENTION_DAYS=N` prunes records older than N days at startup. CORS is intentionally disabled — the bundled UI is same-origin, so a wildcard would only widen exposure.

## Roadmap

- [x] Phases 1–3: domain, knowledge base, validator, pipeline, tracing, API/Web, eval suite, write-behind persistence, CI gates
- [x] Phase 4 offline work: 80 cases, `INFEASIBLE` branch, repair lab, failure library, prompt v1/v2 framework, cost/latency reporting, gate-sensitivity lab, 200-brief holdout challenge set, real HTTP load test with multiple uvicorn workers
- [ ] Phase 4 remaining: real-model comparison experiments (needs an API key)
- [ ] Phase 5: public online demo, bilingual polish, final resume materials

## Known limitations (stated up front)

- The knowledge base is a small hand-curated sample, not live merchant/pricing data.
- Feasibility minimums (350 CNY / 1.5 h) are theoretical values derived from static data; no real-time prices, closures, weather or availability.
- The offline `good` provider is a **deterministic implementation written against the rules**; its high score is an upper-bound reference, not evidence of model quality.
- Estimated cost is 0 in offline mode; real-model cost/latency comparisons are not yet measured.
- Real booking/payment, authentication and concurrent writes are out of scope. The knowledge base covers eight cities (Xi'an, Luoyang, Hangzhou, Suzhou, Nanjing, Beijing, Chengdu, Kaifeng); adding a city means adding data, cases and a baseline together.
- The 20 mutations cover all 18 rule codes but are still hand-picked regression categories: they prove those specific regressions are caught, not that the gate is infallible.
- The 320 holdout briefs come from a fixed grid (combination diversity, not real customer distribution); they show the judgement chain generalises, not that a real model would score well.
- The HTTP load test is a single-machine loopback sample with no TLS, reverse proxy or real-model latency; two runs on the same machine can differ by nearly 2x for 4 workers, so these numbers are a scale reference, not production QPS.
- Only "synchronous persistence is the largest cost" reproduced reliably in the A/B experiment; "the write lock causes the 4-worker fall-off" is conditional and one independent run did not reproduce the fall-off at all.
- Performance and concurrency numbers come from a single machine (concurrency 1/4/8, threads vs processes), not production QPS; the pipeline is synchronous and the API moves it off the event loop with a thread pool.
- Fuzzing proves "any input returns a structured result", not "any input gets a good plan" — quality is still the eval suite's job.

## For interviews

> "I built an evaluable planning agent. The point wasn't calling a model — it was writing 'executable' as 18 testable rules (12 hard constraints plus 6 soft scores), checking satisfiability *before* generation, grading outputs with a validator that never uses a model, feeding the report back as a repair hint, and refusing worse rewrites. To make quality comparable I built 80 eval cases across eight cities (plus 12 three-city gap-fill cases) and a deliberately broken control provider. I didn't stop at '80/80 green': I mutation-tested the gate itself with 20 injected faults and found the old gate missed 8 cases where a single validation rule was silently deleted — the control plan is so broken that losing one issue barely moves its score. After adding rule-level coverage, all 20 are caught. I also mined 320 briefs the main suite had never seen, kept in a separate holdout so the historical baselines stay comparable. Finally I ran the real service under load and found adding workers made it slower. Instead of stopping at a plausible story about SQLite contention, I added a switch and ran an on/off controlled experiment — and let the verdict be 'inconclusive' when the slowdown itself failed to reproduce. A deterministic fuzzer also guarantees no malformed brief can crash the service."

Detailed Q&A: [docs/portfolio/interview-notes.md](docs/portfolio/interview-notes.md).

## License

MIT
