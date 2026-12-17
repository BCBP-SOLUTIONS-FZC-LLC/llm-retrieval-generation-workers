# What the Ingestion workers may copy from this repository, and what not

Written 9 December 2026, for the Ingestion owner. The Ingestion workers get their own repository (TL decision, reported by the owner, not yet written down). Rule ids are this repository's LLD (`docs/lld/llm-lld-retrieval-generation-workers-service.md`). What is stated about the Ingestion design is **assumed from their open items, not read in full**.

## Copy as is

| Pattern | Why it carries over |
|---|---|
| **WD-1** workflows import only the standard library, `temporalio` and the plain types; no I/O, clock, randomness | A Temporal sandbox rule, not an R&G rule |
| **WD-2, WD-3** activities call a **public** engine API; no SQL, driver, `boto3` or raw HTTP client in the workers repository | Holds if Ingestion has its own engine API package, as its scope document says (activities and engine API in `llm-ingestion-service`, pinned by tag). If Ingestion's activities themselves need S3 or SQL, WD-3 does not carry over and the rule needs rewriting, not dropping |
| **WD-4** the engine never imports the workers repository and has no `temporalio` dependency | Same reason: the dependency points one way |
| **WD-7** `temporalio.activity` and `temporalio.workflow` imports confined to `activities/` and `workflows/` | Pure layout |
| **WV-1, WV-2** a change to a workflow's commands uses `workflow.patched`; names of activities, signals and workflows never change | Temporal's own replay rule |
| **WV-3** replay of recorded histories in CI (`make replay`, `make record-histories`) | The mechanism is general. **Record the histories of the Ingestion scenarios.** Re-recording is allowed until the first deploy and never to make a replay pass after it |
| **ADR-0002** payload codec (AES-256-GCM, key id as associated data), failure converter, `KeyProvider` port, key mounted by the platform, content-free `ApplicationError` | The mechanism. **Ingestion's histories carry more sensitive content than R&G's** (they handle decrypted document plaintext: Ingestion open item P10): the no-content test must scan for document bytes and parsed text, not only for prompts |
| `_guard.run_activity`: one place that maps engine errors to results or `ApplicationError(type, fixed message)` | The shape. The mapping table is Ingestion's own |
| Architecture tests (`make arch`), the content canary scan, `make metrics-lint` | The method; rewrite the lists of forbidden imports and the canary strings |
| CI jobs and names the org ruleset requires (six, checked on the ruleset `protect-main-branch` on 16 December 2026: `Build image (cache)`, `Trivy CVE scan`, `Smoke tests`, `Validate / Quality / quality`, `PR summary`, `Validate / Test / test`, plus one approving review; `Validate / Dependencies` is not yet required), the image build, trivy, signing | Same org ruleset. Change the image name and the signing identity |
| The chart's shape: one Deployment per queue, probes, RBAC and a NetworkPolicy, `irsaRoleArn` per ServiceAccount, the codec key and secrets mounted | The structure; every value is Ingestion's |
| Workflow numbers as code (ADR-0004), not environment | A rule against a replay hazard |

## Do not copy as is

| What | Why |
|---|---|
| The names: `llm_retrieval_generation_workers_*` metrics, `llm-retrieval-generation-workers*` Secrets, namespace, image path, `llm-generation-<env>` Temporal namespace | Each is this deployment's contract (`VERSIONING.md`); the Ingestion pool needs its own namespace and a prefix Platform ratifies (the Observability Standard: Tier 3, named for the service) |
| WB-1 (imports `rag.engine` and the plain types only) and `engine_api_v1.json`, `engine-bump.yml` (pins `engine-v*` tags of the R&G repository) | R&G's engine. Ingestion needs its own pin, tag pattern and contract snapshot |
| The task queues and their tiers (six queues, control queues, `dedicated_queue`, the load shedder keyed on Gateway attempts) | Built for generation: Gateway calls, tenant slots per queue (`TenantSlots`, ADR-0005), fan-out limits. Ingestion's work (parsing, scanned pages, admission at intake: its open item A11) has a different bottleneck; copy the idea of a per-tenant bound, not the numbers |
| Quota pause and the freeze pause (`QuotaRefused`, `TenantAccessSuspended`, `suspended` rows, `pausable` activities, the 30-day bound) | Specific to the Model Gateway's quota and to `generation_runs`. Ingestion's own statuses and tenant states must be read from its design |
| `types.py` plain types, the run-state rows, the `GenerationSuspended` event, run input fields (`regime`, `structure`, `scope_seed`) | R&G's; Ingestion's inputs are its own |
| The IRSA permissions (PL-2: `s3:PutObject` on `tenants/*`, `kms:Encrypt` with the tenant context, the codec key) | R&G's grants. Ingestion also decrypts: key-service access is a separate review |
| `docs/` numbers: 99 LLD rules, 85 owned, the traceability matrix and the test counts | Counts of this service. Ingestion writes its own |
| A replay history recorded on a developer machine | One of ours has a local file path in a recorded stack trace (`docs/rename-impact-assessment.md`): record in CI or scrub paths |

## Not verified

- That Ingestion has an engine API package the workers can import (their scope document says so; their LLD was not read in full).
- That the org ruleset requires the same six checks and one review for a new repository (verified only for this repository).
- Whether the shared `corpusscope` package (the owner's R17) changes WD-3 for Ingestion.
