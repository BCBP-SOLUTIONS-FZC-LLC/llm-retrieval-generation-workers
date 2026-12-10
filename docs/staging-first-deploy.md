# Staging: the first deploy, the load run and the failure-injection run

A checklist for the first time the workers run in a cluster. **Nothing here has been run.** The chart renders and validates (`make chart-check`), the image builds and passes the CVE scan, and the workflows are tested against a fake engine and, for the adapter, the real one; a cluster has never been involved. Each step says what to check and what a pass looks like, so the first deploy is a measurement.

Needs from other teams first (open items in `docs/worker-pool-questions-for-teams.md`): the Temporal address and namespace (PL-9), the client certificate and key (PL-7), the service identity for IAM, the Gateway and Tender (IA-3), network admission (PL-3), the database login and the IRSA role (PL-1, PL-2). Do not start without them: a worker that cannot reach IAM or the Gateway fails closed.

**Blocker (27 November):** do not run step 2 (the smoke run) until the engine reads the profile Tender serves (TE-4: the engine's mapping of the HLD's profile). Tender HLD v0.12 confirms the profile is flat (no `domain_profile` wrapper) while the engine's codec reads one, so every run would end "outline missing"; the engine also sends no system-caller headers yet (workers are `llm-system` to IAM, IA-3; the Domain Profile Service's value is TE-6), IAM's admission code is not deployed, the namespace needs Istio sidecar injection, and engine 1.2.0 is not tagged. The Domain Profile Service may not exist yet (Tender is at the HLD stage): until it does, the smoke run needs a stand-in for it. Steps 0, 1 and 5 do not depend on it.

## 0. Before the install

| Item | Detail |
|---|---|
| Image | The tag CI pushed from `main` (`ghcr.io/bcbp-solutions-fzc-llc/llm-retrieval-generation-workers:<tag>`). The tag is also the Worker Deployment build id |
| Secret `llm-retrieval-generation-workers-secrets` (`secretName`) | Loaded as environment. `GENERATION_DATABASE_URL` and `CORPUS_DATABASE_URL` (the `rag_activity` login, through PgBouncer, `PG_BOUNCER_MODE=true`), and the engine's own settings it reads itself (from engine 1.4.0 on the API's branch also `PRINCIPAL_HASH_SALT`: a secret that must equal the API pods' value, else old and new instruction-refinement rows stop sharing a cohort; empty keeps the unsalted hash): `S3_*`, `VALKEY_URL`, `QDRANT_URL`, `GATEWAY_BASE_URL`, the **three IAM base URLs** (`iam-org-membership`, `iam-tender-acl`, `iam-user-profile`, namespace `iam`, port 8080; IA-3) and the Domain Profile Service's address. The exact names are in `llm-retrieval-generation`'s `.env-example` |
| Secret `llm-retrieval-generation-workers-temporal-tls` (`temporal.tlsSecretName`) | `tls.crt` and `tls.key`: the client certificate |
| Secret `llm-retrieval-generation-workers-codec-key` (`codecKey.secretName`) | One entry named like the key id (for example `k1`): 32 raw bytes |
| Values | `values-staging.yaml`, plus `--set image.tag=<tag> --set temporal.address=<host:port> --set codecKey.keyId=k1`, and `--set autoscaling.kedaTemporalScaler=<address>` if autoscaling stays on |
| Namespaces | The Temporal namespace `llm-generation-staging` exists (the cluster operator creates it) |

## 1. Install and read the result

1. `helm template` with the same flags, and `kubectl apply --dry-run=server` against the cluster (catches what `kubeconform` cannot: admission, CRDs).
2. `helm install llm-retrieval-generation-workers deploy/helm/llm-retrieval-generation-workers -f deploy/helm/llm-retrieval-generation-workers/values-staging.yaml <flags>`.
3. **Pass:** every Deployment reaches Ready (`/ready` on the `ops` port answers), no pod restarts in 10 minutes, the PodDisruptionBudgets exist only for the standard queues.
4. **Make the build the current version of each Worker Deployment** (the workflows are PINNED and the server refuses a pinned workflow without it): `temporal worker deployment set-current-version`, once per queue deployment. **Pass:** a workflow can be started.
5. Scrape both ports (`ops` 8080 and `sdk-metrics` 9464): `llm_retrieval_generation_workers_*` and `temporal_*` appear with the labels `domain`, `service`, `environment`. Turn `podMonitor.enabled` and `alerts.enabled` on only where the Operator CRDs exist, and only after the platform decides the scrape target (one target or two).

## 2. Smoke run
One real document through the API service (not the workers directly): approve the outline, watch the sections, read the result.
**Pass:** the run reaches `complete`; `GenerationCompleted` is in the outbox with `sections_failed` and `sections_gap`; no readable text in the Temporal history (open one and look: identifiers and counts only; the payloads are encrypted by the codec); the traces and logs carry the run's ids.

## 3. Load run
Use staging's Model Gateway or a stub with a known latency, a few tenants, and documents of 20 to 40 sections. Increase the number of documents at once in steps (5, 10, 25, 50) and record each step.
**Before the first run:** the worker's `TEMPORAL_NAMESPACE` equals the API chart's value (FC-1); the corpus login can read `collections`, `index_generations` and `tender_departments`; the search attributes are registered (FC-2).

**Measure:** the 95th percentile of a section (target 3 minutes, `llm_retrieval_generation_workers_section_duration_seconds`), the time a task waits (`temporal_activity_schedule_to_start_latency`; check its unit first), `llm_retrieval_generation_workers_slot_wait_seconds`, the global in-flight count against `FANOUT_MAX_GLOBAL`, pod CPU and memory against the requests.
**Pass:** per-tenant concurrency never exceeds 10 and per-document never 5; no run is lost; backlog age stays under 5 minutes outside a quota event. **Then:** put the real numbers into the SLO table (LLD §15.5) and the calibration of the tuning constants (`tuning.py`); until then they are starting values.

## 4. Failure injection (one at a time; the matching runbook says what to do)
| Inject | Expect | Runbook |
|---|---|---|
| Delete a worker pod during a section | The activity is retried on another pod; the run completes; no section is written twice with different content | `worker-rollback.md` |
| Roll out a new build with a workflow-code change that has no patch marker | A non-determinism failure on the workflow task and an alert; roll back and the run continues | `non-determinism-after-deploy.md` |
| Block PgBouncer for 2 minutes, then 70 minutes | Two minutes: runs wait and continue. Seventy: terminal writes end `UnrecordedFailure`, the alert pages, a restart through the API's route recovers | `database-outage.md`, `unrecorded-failure.md` |
| Make the Gateway return errors for 5 minutes | Sections end `failed`; when most fail with one error the poison breaker stops the document | `gateway-outage.md`, `poison-section-breaker.md` |
| Refuse quota for a tenant | Runs `suspend` with `quota_exhausted`; restore it; they resume | `quota-suspension-storm.md` |
| Drop the approve signal (stop the API's signalling for a minute) | The run recovers from the row within the hour; `llm_retrieval_generation_workers_reconcile_recovered_total` rises | `lost-signal.md` |
| Terminate a run's workflow by hand | The row stays open; an operator restarts it with the API's restart route (role `platform_operator`, a ticket reference) | `lost-workflow.md` |
| Purge a tender during a run | The run ends quietly (`run_gone`) or `scope_revoked`; no page | `purge-during-a-run.md` |
| Let the Temporal client certificate expire in a copy of staging | Readiness fails; alert fires 14 days before in a real one | `expiring-temporal-certificate.md` |

## 5. Record the result
For each step: what passed, what did not, the numbers. Put them in the changelog and update the LLD (§15.5 SLOs, §17, §20) and `docs/lld-traceability.md` in the same change.
