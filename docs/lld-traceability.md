# LLD to code traceability

LLD rev 0.23 (HLD v0.36; engine 1.7.0 adopted, see ADR-0003 and ADR-0007) (`docs/lld/llm-lld-retrieval-generation-workers-service.md`). Paths are under `generation/src/llm_retrieval_generation_workers/`
(code) and `generation/tests/` (tests). Status: **B** built and tested here, **P** partial, **E** owned by the engine or
the API service (not verifiable here), **N** not built.

## Score

| | Rules | B | P | E | N |
|---|---|---|---|---|---|
| Invariants WD to WO (§22.1) | 99 | 72 | 9 | 14 | 4 |

Of the **85 rules this repository owns** (99 minus 14 owned by the engine or the API): **72 built and tested (85%)**, **9 partial**,
**4 not built** (WA-13 and WO-4 are other teams'; WR-4 needs them first and then a workers' check; WO-3 is decided not built). Rules are the code-shaped part of the LLD. The operational sections (alerts, SLOs, runbooks, DR
drill, load test) are built as far as they run without a cluster; see "Sections without rule ids".
Engine: **1.9.1** is adopted (tag `engine-v1.9.1` on `21307ef`, re-pinned 22 December 2026; 1.9.0 before it, `998d7fe`, 18 December 2026; 1.8.0 before that, `812b91c`, 15 December 2026; 1.7.0 before that, `a7083e8`, 10 December 2026; prompt screening errors mapped terminal; ADR-0003 gaps 1 to 5 closed). Gap 6 (the engine's metrics identity) is in the tag; adopting it here is open (WOQ-22). `GenerationSuspended` is in the pinned tag. The IAM and profile errors are mapped (LLD §4.4).

## Rules

### WD layer rules (§3.3): 7 B
| ID | St | Where | Test |
|---|---|---|---|
| WD-1 workflows import stdlib, temporalio, plain types | B | `workflows/*` | `unit/test_architecture.py::wd1` |
| WD-2 activities use the public engine API only | B | `activities/engine_api.py` (sole importer; one internal import, ADR-0001) | `::wb1` |
| WD-3 no SQL, asyncpg, boto3, qdrant, HTTP client | B | whole tree | `::wd2_wd3` |
| WD-4 engine never imports workers, no temporalio | B | checked in the sibling repo | `::wd4` |
| WD-5 shared logging, metrics, tracing libs | B, with two named exceptions: Temporal SDK telemetry, and the 9 workflow-side metrics (workflow code cannot import fastapicommon). Logs, traces, the ops server and the 12 activity-side metrics go through `platform-fastapicommon` (ADR-0006) | `observability/{setup,ops,app_metrics,metrics}.py`, `worker.py` | `::rule1_*`, `unit/test_observability_platform.py`, `unit/test_metrics.py`, SIGTERM test |
| WD-6 nothing logs or labels content | B | `observability/metrics.py` label allow-list | `unit/test_metrics.py`, `security/` |
| WD-7 activity and workflow imports confined | B | | `::wd7` |

### WB engine boundary (§4.5): 8 B, 1 E
| ID | St | Where | Test |
|---|---|---|---|
| WB-1 | B | `activities/engine_api.py` | `test_architecture::wb1` |
| WB-2 pin an exact version | B | `generation/pyproject.toml` pins the annotated tag `engine-v1.9.1` (locked at `21307ef`) | `unit/test_engine_contract.py` (the snapshot is byte-equal to the tag's) |
| WB-3 additive changes, 60-day window | E | engine policy | |
| WB-4 snapshot contract test, both repos | B (this repo's half) | | `unit/test_engine_contract.py`, `unit/test_real_engine.py` |
| WB-5 no content to the workflow | B | `types.py` | `unit/test_types_and_payloads.py`, `security/` |
| WB-6 never write a terminal run | B | `activities/_guard.py` | `unit/test_guard_and_activities.py`, `workflow/test_generation_flow.py::cancel_during_stage2` |
| WB-7 engine has no temporalio | B | | `::wd4` |
| WB-8 writes idempotent | B: the skip logic here, and **a repeat of each write on real Postgres changes nothing the second time**: the outline, `begin_section` (a `generating` section is "proceed", a finished one is skipped), `save_section` (one version), gap, failure, facts (superseded), conflicts (one open conflict), the document version, `complete_run`, `suspend_for_quota`, `fail_run`. **One exception by design:** `record_checkpoint` appends an inspection row per attempt (a retry adds one) | `activities/generation.py::write_section` | `::idempotent...` against the fake; `real_engine/test_writes_on_the_real_engine.py` |
| WB-9 every engine write as `rag_activity` on a real DB | **B**: every engine write, including `retrieve` (it writes the retrieval set) and `run_extraction`, runs as the non-superuser login on throwaway Postgres 19 (the floor stays 18) with Qdrant and a Gateway HTTP stub, and a whole document runs through Temporal (`test_document_on_the_real_engine.py`, `test_extraction_on_the_real_engine.py`). Caveat: the corpus and Qdrant seeds are the engine's own assumptions about Ingestion; FC-12 was found here | | `real_engine/` |

### WQ queues (§5.3): 6 B, 1 P, 1 E
| ID | St | Where | Test |
|---|---|---|---|
| WQ-1, WQ-2 tier rules, strict never shared | B (reference only here: no worker code calls `task_queue_for`; the API enforces it) | `queues.py` | `unit/test_queues.py` |
| WQ-3 one selector everywhere | P | selector here; callers (start, restart, resume) are the API's | |
| WQ-4 children on the parent's queue | B | `workflows/generation_workflow.py::_fan_out` | `workflow/` |
| WQ-5 six queues | B | `queues.py` | `test_queues.py` |
| WQ-6 plan read once from input | B | `queues.py::tier_for` | `test_queues.py` |
| WQ-7 refuse missing or unknown plan | E (the API refuses at admission: `require_known_plan`, `403 PLAN_NOT_RECOGNISED`, sibling rev 2.156, `origin/main` 7d72479; the worker hook was removed) | the API service | |
| WQ-8 one strict queue per kind | B | `queues.py` | `test_queues.py` |

### WDT determinism (§5.4): 5 B
`tests`: `unit/test_architecture.py::workflows_use_no_clock...`, `replay/test_replay.py` (including a deliberate
non-determinism that must fail). Code: `workflows/*` (workflow time only, every loop waits).

### WV versioning (§5.5): 5 B, 1 P
| ID | St | Where | Test |
|---|---|---|---|
| WV-1 patch markers | P (infrastructure only; no change has shipped, so none exist) | `versioning/patches.py` | |
| WV-2 names never change | B | `llm_models.workers` constants, `@workflow.defn(name=)` | `unit/test_names_and_order.py` |
| WV-3 replay gate in CI | B for the CI half: 11 histories are committed in `generation/tests/replay/histories/` (`make record-histories`), CI replays them and a canary scan proves they carry no content. The nightly export of live histories is infrastructure and not built. Until the first deploy the fixtures may be re-recorded in the same change (CHANGELOG line); from the first deploy a patch marker is required | `versioning/replay.py`, `.github/workflows/ci.yml` | `replay/test_replay.py` |
| WV-4 patch retention | B | `versioning/patches.py::retention_days` | `unit/test_patches.py` |
| WV-5 one Worker Deployment per queue | B on the local dev server (the deployment is the queue and the build the image tag, checked with `describe_worker_deployment`); whether the real cluster supports Worker Deployments is PL-6 | `versioning/deployment.py`, `worker.py` | `integration/test_versioning_server.py` |
| WV-6 pinned vs auto-upgrade | B | `@workflow.defn(versioning_behavior=)`; checked on the real classes and on a dev server | `unit/test_patches.py`, `integration/test_versioning_server.py` |

### WA activities and graph (§5.6, §7): 17 B, 1 P, 1 N
| ID | St | Where / test |
|---|---|---|
| WA-1 scope first | B: `_guard.run_activity` opens `run_scope`; on real Postgres as a non-superuser, no tenant bound returns zero rows and another tenant's section is `RunGone` | `real_engine/test_adapter_on_the_real_engine.py::test_6_...` (`make real-engine-test`, Docker) |
| WA-2 re-resolve before corpus reads | B: `section_steps.py`, `generation.py`; `unit/test_guard_and_activities.py`, `unit/test_names_and_order.py` (order, facts and coherence) |
| WA-3, WA-14, WA-16 background heartbeat, ids only | B: `activities/heartbeat.py`; `::heartbeats_beat...` |
| WA-4 ids only in results | B: `types.py`; `::write_section_returns_identifiers_only` |
| WA-5 repeat safely | B: `::idempotent`, `workflow/::restart...` |
| WA-6 translate errors once | B: `_guard.py`; `::errors_become_fixed...` |
| WA-7 write only through the engine | B: `test_architecture` |
| WA-8 never write a terminal run | B: `::never_writes_a_terminal_run` |
| WA-9 one graph, one activity | B: `graphs/section_graph.py` |
| WA-10 a death re-runs the activity | B: no resumable checkpoint exists |
| WA-11 checkpoint holds no text | B: `unit/test_graph.py` |
| WA-12 retry ceiling of two | B: `test_graph.py`, `workflow/::weak_verification...` |
| WA-13 sweep checkpoints | N: **owner: the engine and the API.** Engine 1.5.0 deletes a section's checkpoint rows in `save_section`; an age sweep removes the rest. The workers write a checkpoint only for a section that does not complete (`test_write_section_returns_identifiers_only`, `test_a_gap_keeps_its_inspection_checkpoint`, `test_w_facts_and_conflicts_do_not_pile_up_and_a_checkpoint_is_an_append`) |
| WA-15 clean rollback on cancel | B: `CancelledError` passes through `_guard` (the rollback is the engine's); `unit/test_names_and_order.py` |
| WA-17 quota is a result everywhere | B: `::quota_is_a_result_in_every_model_calling_activity`, `workflow/` quota tests |
| WA-18 no LangGraph checkpointer | B: `test_graph.py`, `test_architecture` |
| WA-19 correlation `run:section:attempt` | P: ref and attempt passed to every Gateway call; `retried_tokens` counted; joining Gateway usage is not built |

### WG gate and signals (§8): 8 B
All in `workflows/generation_workflow.py` (`_gate`, signal handlers) and `workflows/_common.py`; tests in
`workflow/test_generation_flow.py`: approval, revision, expiry, stale and duplicate signals (WG-1, 2), duplicate
cancel (WG-3, in `cancel_during_stage2`), lost cancel (WG-4), lost approve and revise (WG-7), restart with gate
re-armed from the row (WG-8), resume ignored when not suspended (WG-6). WG-5 (buffered signals) holds because
handlers only record; no dedicated test.

### WW waits, bounds, policies (§6, §8.5): 5 B
| ID | St | Note |
|---|---|---|
| WW-1 one reconcile loop | B | `_common._wait_suspended`, `_gate` |
| WW-2 timer loop, continue-as-new only when suggested | B | timer loop built. `TenantSlots` continues as new (no test forces it). `GenerationWorkflow` continues as new at its two wait points (the gate loop and `_wait_suspended`) when Temporal suggests it, never in a fan-out, with nothing carried but the input: the row is the truth and the restart check rebuilds the state (`_common._continue_if_suggested`; `workflow/test_continue_as_new.py`). The 30-day gate wait reaches the suggestion in the test server. The run deadline restarts with each continuation |
| WW-3 run deadline | B | `workflow/test_failure_paths.py` (not durable across restarts, as the LLD says) |
| WW-4 poison breaker | B | `::poison_breaker_stops_the_run` |
| WW-5 explicit policies | B | `generation_workflow._fan_out`, `section_workflow`; cancel test |

### WR residency (§9.2): 2 B, 1 P, 1 N
WR-1 B (`::residency_refusal_is_terminal`). WR-2 P (strict pool only in `deploy/helm` values; no regions). WR-3 B.
WR-4 N (a tenant stricter mid-run fails closed: a per-section residency re-read and `fail_run(residency_capacity)`; the LLD marks it not built. **Blocked on IA-3 and an additive engine change; the workers then add the fail-closed check**, so it is not only another team's).

### WT transactions (§10.2): 5 E. WEV events (§11): 6 E
The engine owns every transaction and every event. Here only exercised through the fake (for example WEV-5, one
terminal event, in `::fail_run_is_guarded...`). Verifying them needs the real database.

### WS security (§14): 9 B, 3 P, 1 E
| ID | St | Where / test |
|---|---|---|
| WS-1 tenant bound on every query | P: engine; the real-DB tests cover the section read, the run and section writes and the IAM reads (another tenant's id is `RunGone` and its rows are untouched); not every retrieval or fact query |
| WS-2 no roles or departments in input | B: `types.py`, plain types |
| WS-3 re-resolve per section | B: `section_steps.py`, `workflow/` scope tests |
| WS-4 tenant-prefixed keys | E |
| WS-5 strict only on strict queues | P: queue rules built; region and pod placement are deploy-side |
| WS-6 no content in history | B: `security/test_no_content_in_history.py` |
| WS-7 no content in logs, labels, spans | B: label allow-list; `caplog` check |
| WS-8 checkpoint holds no text | B: `test_graph.py` |
| WS-9 canary test | B: `security/` |
| WS-10 instruction not in history | B: scrubbed in `_common._begin`; `security/` |
| WS-11 failure hygiene | B: `_guard.safe_error`; `unit/test_guard_and_activities.py` |
| WS-12 failure converter | B: `codec/failure.py`; `unit/test_codec.py` |
| WS-13 payload codec | P: `codec/`; encrypted end to end (`integration/test_codec_end_to_end.py`); the codec server for the UI is not built and is parked until Platform confirms how the Temporal UI signs people in (a server without sign-in either cannot run safely or refuses everything); the key is a mounted file, not KMS (ADR-0002) |

### WO operator (§15.7): 2 P, 2 N
WO-1, WO-2 P (`operator/commands.py`: the listing needs registered search attributes, PL-8; the drain only reports
pollers, it does not stop them). WO-3 N (decided not built, WOQ-16; **closed by decision**). WO-4 N (**owner: the API's W-8 route**; nothing to build here).

## Sections without rule ids

| § | Topic | Status |
|---|---|---|
| 5.1, 14.3 | mTLS client cert from mounted files, system trust | B (`worker.py::_tls`); issuer and namespace names are other teams' (PL-7, PL-9); IAM has no part (IA-1 closed) |
| 5.2 | names and ids | B |
| 5.6 | timeouts, heartbeats, retries | B (`tuning.py`, `workflows/_common.py`) |
| 6.1 to 6.3 | the three workflows, LW-5 | B for the workflow logic. **Stage 2 now receives the facts** (engine 1.5.0 `load_facts`, `test_stage_2_gets_the_established_facts_and_stage_1_does_not`, `test_w_load_facts_returns_the_current_facts_only_and_refuses_a_terminal_run`); **the refiner gets them too** (engine 1.6.0, `test_a_regeneration_gives_the_refiner_the_established_facts`). The pack keys are an assumed Tender contract |
| 6.4 | regeneration | B: workflow path built and tested; instruction refinement reads `load_section_text` (ADR-0003; a read failure is retryable and bounded) |
| 7.2 | the 15 activities | 15 built and tested against the fake engine; on the real engine through the adapter and Temporal: `run_state`, `begin_stage`, `check_scope`, `outline`, `write_section`, `capture_facts`, `coherence_pass`, `mint_document_version`, `complete_run`, `fail_run`, `fail_section`, `suspend_for_quota` the slot pair, **`reresolve`, `retrieve` and `run_extraction`** (Qdrant, the corpus and the Gateway's HTTP interface seeded in the harness; only the drafting model call and verification are stand-ins). Extraction found FC-12: the worker's database login cannot run it (a `FOR SHARE` needs UPDATE) |
| 9.1 | quota suspend and resume | B; the 30-day failure is recorded (engine 1.1.0 has `suspended -> failed`; `test_suspension_timeout_records_a_failure_from_suspended`) |
| 9.5 | RunGone ends quietly | B; freeze pause **built on both sides**: the workers' half (`_guard._paused_for_freeze`, `test_tenant_freeze.py`, `test_pause_guard.py`, the real-engine freeze test) and the API's consumer (its PR #26). Only the queue `membership-rag-q` does not exist yet (infrastructure) |
| 10.1 | DB roles, grants | N (platform; PL-1) |
| 12.1, 12.2 | fan-out bounds, TenantSlots | B (document and tenant bounds); the global bound is fleet-size config only |
| 12.3 | control queue, capacities | B |
| 12.4 | load shedding by tier | B (1 December 2026): `shedding.py` (the controller and a custom slot supplier on a standard queue), `activities/_guard.py` (records an attempt only if it reached the Gateway; `test_the_guard_feeds_the_load_shedder_only_from_model_calling_activities`), `worker._slots`, the gauge `load_shed_steps`; `tests/unit/test_shedding.py` with a fake clock, the real scrape in `test_metrics_lint.py`. Thresholds are starting values; never run against a real Gateway |
| 13.2 | terminal write retried 60 min, then `UnrecordedFailure` | B |
| 13.3 | recovery (W-8, orphan restart, zombie sweep) | restart-from-row B; the sweep is the API's: built as an alert only (rev 2.165); an operator restarts by hand with W-8, an automatic restart was declined (ASYNC-8) |
| 13.5 | graceful shutdown | B (`worker.py`, `integration/test_worker_bootstrap.py`) |
| 15.1 | 25 metrics | **21 built and emitted**: 12 on fastapicommon (activity side), 9 on Temporal's meter (workflow side). One more gauge outside the 25, `client_certificate_expiry_seconds` (only where a client certificate is configured; read from the file at each scrape; seen by the linter in `test_metrics_lint.py`), feeds the certificate alert. **4 not built, with the reason** (none is declared in code): `runs_suspended`, `runs_awaiting_gate`, `tenants_waiting` (state gauges with no event when the state ends; counting them from Temporal needs custom search attributes, PL-8), `cost_per_document` (no price source). `load_shed_steps` is built (a gauge read at each scrape, standard queues only). `tokens_per_section` became the counter `section_tokens_total` and `workflow_history_events` the counter `workflow_history_events_total` (a histogram must end `_seconds`); `outcome` became `result`. **Observability Standard applied (rev 0.7):** every metric is Tier 3 `llm_retrieval_generation_workers_*` with `domain`, `service`, `environment` set centrally on both endpoints, and the platform linter passes on the real scrape of both (`make metrics-lint`), except the SDK's `temporal_*` families, a named exception (PL-12). All 21 built metrics are seen by the linter in the real run (`make metrics-lint` drives each path). Two scrape endpoints per pod (8080, 9464); the chart's PodMonitor for both is off by default (ADR-0006) |
| 15.2 | tracing | B for what the workers can do: one span per section-graph node (`graphs/section_graph.py`, via `fastapicommon.telemetry.new_tracer`, tested with an in-memory exporter) under the SDK interceptor's activity span; the trace across the API request needs the API's start call to carry the trace context (FC-11); `init_tracing` (fastapicommon) where an exporter endpoint is set, plus the SDK tracing interceptor; tested in process only |
| 15.3 | logs | B: logs and traces go through fastapicommon (`get_logger`, `configure_logging`, `init_tracing`). One exception: the Temporal Rust core's own logs keep their own format |
| 15.4 | alerts | P (`alerts.enabled` renders a PrometheusRule with 14 rules for 12 of the 17 alert rows: unrecorded failure, run deadline, poison breaker, lost signals, restart loop, client certificate expiry, schedule-to-start latency (the SDK's histogram, in milliseconds), workflow task failures, control-queue backlog, queue backlog age (standard page, dedicated ticket; a worker-side proxy), gate expiries and two SLO burn alerts at the uncalibrated starting value; `unit/test_metrics.py` checks that each names a registered metric and an existing runbook. Not rendered: workflow history above 10,000 events (the metric sums ended workflows, so it cannot say one is long), suspended runs (metric not built), quiet async runs and outbox age (the API's: their sweep and `LLMOutboxLag`), database role errors (no distinct error: engine ask); the reasons are in `docs/runbooks/README.md`. Never applied) |
| 15.5 | SLOs | P: `docs/slo.md` holds the starting values and the query that measures each; **none measured**, and no burn-rate alert exists until a load run calibrates them (a cluster) |
| 15.6 | runbooks | B as documents (`docs/runbooks/`, 18 plus an index: the 16 incident runbooks, `worker-rollout.md` and `disaster-recovery-drill.md`; written from the code and the LLD, never exercised in an incident) |
| 16 | configuration | B (`config.py`), except workflow tunables are code (ADR-0004) |
| 17.1 to 17.3 | image, Helm, scaling, placement | B (the chart was rendered and linted with `helm` v4.3.2 on 2026-11-27: `helm lint` and `helm template` for dev, staging and prod values, 20 objects each, no error; never applied to a cluster, no schema validation. autoscaling is off by default and the chart refuses to render it on without `kedaTemporalScaler`; per-environment `values-dev|staging|prod.yaml` exist; `make chart-check` also validates the manifests with kubeconform (the KEDA and Prometheus Operator CRDs are skipped); the NetworkPolicy is allow-all until `networkPolicy.egress` is set (PL-3). Image not built; network policy egress open until PL-3) |
| 17.4, 17.5 | rollout, rollback | B as documents (`runbooks/worker-rollout.md`, `worker-rollback.md`); config in the chart; never run on a cluster |
| 17.6 | DR drill | P: the procedure is written (`runbooks/disaster-recovery-drill.md`); **the drill itself needs a cluster and a backup and has never been run** |
| 17.7 | pipeline | B: `ci.yml` runs on every pull request (quality, tests with the coverage gate, real engine, image build, smoke, Trivy); green on PRs #2 and #3. `engine-bump.yml` (the scheduled bump PR, LLD §4.6) is written and linted with `actionlint` and **never run** (needs the secret `ENGINE_BUMP_TOKEN`). The deploy gate and image publishing are planned (VERSIONING.md) |
| 18.1 | unit, workflow, replay, architecture, contract | B; 98.5% coverage (314 passed, `make ci` on engine 1.6.0, 7 December 2026; the replay fixtures run) |
| 18.1 | integration on real Postgres | **B** for what runs without a cluster: `make real-engine-test` (42 tests: 41 pass and 1, the `GenerationSuspended` one, skips on the real engine 1.6.0; it passes against the engine's `main`; Docker, a CI job, not in `make ci`) runs the workers' adapter, activities and workflows against the real engine 1.6.0 on throwaway Postgres 19 (the floor stays 18), an S3 emulator (floci), Valkey and Qdrant; Tender, IAM and the Gateway are HTTP stubs. It covers every engine write and its idempotency, tenant isolation of reads and writes, the freeze pause, the IAM `404` and the quota suspension on real rows, and **a whole document through Temporal on a dev server to `complete`** (`test_document_on_the_real_engine.py`). **Stand-ins, named:** the drafting model call and verification are replaced at the workers' own port; the Gateway's HTTP side is a stub (constant embeddings, canned rerank, refiner and extract answers), so this proves plumbing, not retrieval quality. The corpus and Qdrant seeds follow the engine's own placement and the sibling's tests, which are the engine's assumptions about Ingestion, not Ingestion's index. Not run: load at scale, a cluster |
| 18.7 | failure injection | P: the cases that fit the fake (quota per phase, Gateway outage, residency, scope, purge, cancel in stage 2, lost signals, breaker); a worker dying mid-section and being replaced (`workflow/test_resilience_and_load.py`, test server, fake engine), a stage and a terminal write failing and recovering, and many documents at once are B; DB read-only, S3 and Temporal restarts, and kill-a-worker on a real cluster are N |
| 18.8 | security tests | P: canary, codec; two-tenant isolation B on real Postgres for the section read and for the section writes (`real_engine/`), N for retrieval and fact queries |
| 19 | slices 1 to 6 | logic built; slices 7 and 8 partial |

## What is left (2026-12-01)
The goal set by the owner: the service is 100% built before infrastructure exists. **Everything that runs without a cluster, a peer's deployment or the engine tag is built.** What remains, by who holds it:

1. **Engine re-pin: DONE on 2 December 2026, to `engine-v1.6.0`** (on `18cf335`; before that `engine-v1.5.0` and `engine-v1.3.2`). The staged change (the seven new errors, the bounded wait for `TenantAccessSuspended`, the contract file, the fake, the real-engine tests) is applied and passes. `ContentIntegrityFailure` is mapped non-retryable, stage 2 receives the facts (WOQ-23 closed), the FC-12 harness grant is dropped, and a completed section writes no checkpoint (the engine deletes them). The refiner gets the facts (FC-18 closed by engine 1.6.0). Engine metrics adoption (WOQ-22) is decided: not now.
2. **Decisions: all taken, 1 December, on the advisor's recommendation (the tech lead delegated them):** WOQ-20 (600 s, then `fail_run(tenant_suspended)`), WOQ-21 (the staged mapping, no new reason), WOQ-22 (not now: `enable_metrics=False`; revisit at the next engine tag), LLM-9 (no change on the workers' side). **Open asks:** WOQ-23 (the engine has no read of a run's facts, so stage 2 gets none) and FC-1 to FC-12 in `docs/worker-pool-questions-for-teams.md`.
3. **The API's:** per their `origin/main` 7d72479 the zombie sweep (an alert, rev 2.165), regeneration-start recovery (rev 2.156) and plan refusal (rev 2.156) are built; what is left is the queue `membership-rag-q` (infrastructure) and the search attributes at start (FC-2). The `engine-bump.yml` schedule is off on purpose until a tag newer than the pin is the one wanted.
4. **Needs infrastructure or a peer's deployment:** cluster apply, Worker Versioning (PL-6), network policy labels (PL-3), the Istio sidecar, the DR drill, the load run and the SLO calibration (and the burn-rate alerts that follow), `ci.yml` and `engine-bump.yml` first runs, image publishing, a real Gateway for the shedding thresholds, IAM and Tender deployments, the Tender LLD (profile body).
5. **Parked:** the codec server, until Platform confirms how the Temporal UI signs people in.
6. **Not buildable honestly:** `runs_suspended`, `runs_awaiting_gate`, `tenants_waiting` (need custom search attributes, PL-8) and `cost_per_document` (no price source); retrieval quality and the drafting model call (they need a real Gateway and model).
