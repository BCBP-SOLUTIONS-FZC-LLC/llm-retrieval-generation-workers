# llm-retrieval-generation-workers: questions for other teams (v3)

From the TL's review of the llm-retrieval-generation-workers LLD v0.1 and the workers LLD's own open questions. Updated 2026-11-23 after the Workflow reply `resp-llm-workers-wf` (22 Nov, from Workflow Engine and Tender).

**Workers LLD draft 2 is written on the defaults in Part A.** A different answer reopens only the sections its row names. Part B rows are our **summary** of each team's reply, not quotations: the source is `resp-llm-workers-wf` itself. A row moves to Part B only when its team has answered it.

Reference: workers LLD `docs/lld/llm-lld-retrieval-generation-workers-service.md` (§ numbers and WOQ ids), the review (P0, WF, G ids), `docs/worker-pool-contract.md`.

**Count (2026-11-30):** 22 open, 35 closed, 57 in total. (Updated 2026-11-30 after the IAM note: IA-4 is closed; IA-5, TE-6 and LLM-9 are new; IA-3 is partly answered.) Before that, 2026-11-27: 20 open, 34 closed, 54 in total. (Updated 2026-11-27 after Tender's reply: TE-1, TE-2 and TE-3 are closed, TE-4 is new.) Before that: 18 open, 28 closed, 46 in total, as counted on 2026-11-25. (Updated 2026-11-25 after the Workflow Stream Gateway reply: PL-10 and the LLM-1, 2, 4, 5, 7, 8 answers are closed; PL-11, TE-2 and I-2 are open. The TL's rows H-1 to H-9 were decided the same day and are closed.)

## What changed since v2

- The Workflow team answered **WE-3, WE-4, WE-5 and WE-8**. They are closed (Part B).
- Their answers move several rows to the platform / cluster operator team: certificates, retention and search attributes, server version, namespace names.
- **IA-2 and IA-5 are removed from IAM.** The Workflow team says IAM does not decide retention or search attributes (now PL-8) or the event consumer (now PL-10). **IA-1 is kept as a confirm row**, because Workflow's earlier note said "ensured by IAM (envoy)" and their newer reply says the mesh does not carry the Temporal connection; only IAM could settle it. **IAM answered on 26 November 2026: no IAM or Envoy part; IA-1 is closed (Part B).** The certificate itself is PL-7, still open.
- New rows: PL-6 to PL-10, C-1 (Commercial), H-9 (TL), TE-1 (Tender).
- **2026-11-25, Workflow Stream Gateway reply.** The LLM subsystem runs its own event consumer (LLM-8), so **PL-10 is closed**. New open rows: **PL-11** (the consumer's namespace, Platform), **TE-2** (Tender confirms it no longer relays progress), **I-2** (Ingestion's browser events). LLM-1, 2, 4, 5, 7 and 8 are in Part B.
- **2026-12-02.** The sibling cut `engine-v1.3.2`; the workers re-pinned to it (297 tests, 40 on the real engine).
- **2026-12-01.** IAM's three caller changes are merged (checked in their repositories); IAM emits `TenantStateChanged` (IA-3 row). The API's half of the freeze pause is built (its PR #26); only the queue is missing. Engine 1.2.0 closed the metrics-identity gap; engine 1.3.1 (`ee759e0`) is built against, not pinned (no tag). No row moved between the lists.
- **2026-11-25, the TL's rows.** H-1 to H-9 were decided (the TL left them to the engineer) and moved to Part B. Two builds are owed: the freeze pause (H-4) and refusing an unknown plan (H-9).

---

## Part A. Open questions, by team

### 1. Platform (cluster operator)

The team that runs the Temporal cluster and the database and cloud roles.

| # | Question | Why we ask | Our default | Blocks | Status |
|---|---|---|---|---|---|
| PL-1 | `rag_activity` is `NOLOGIN` by design. Which **login role** (a member of `rag_activity`) will the workers connect as, and who provisions it (OQ-67)? One per tier (standard, enterprise, strict) so a strict pool's credentials cannot reach standard data? | A worker needs a login; today only a group role exists | `llm_retrieval_generation_workers_login`, one per tier | Slice 1 | waiting |
| PL-2 | The IRSA role for the workers: `s3:PutObject` on `tenants/*` and `kms:Encrypt` with the `tenant_id` encryption context, like `deploy/irsa/policy.json` | Section text is written to S3 by the worker | Same policy as the API's | Slice 1 | waiting |
| PL-3 | Network policy only: will the `llm-retrieval-generation-workers` namespace be admitted to Tender, the Gateway and `llm-context` (WOQ-8)? The identity itself is IA-3 | Workers re-read memberships and call the Gateway per section | The platform's service identity | Slice 1 | waiting |
| PL-4 | Record the `llm-retrieval-generation-workers` namespace in the platform topology (the Definition Service limits connector aliases to `.tender-app.svc.cluster.local`, WF-6) | No impact while workers expose no API | Nothing | Not blocking | waiting |
| PL-5 | Outbox relay: worker events (`OutlineReady`, `SectionCompleted`, ...) stop when the API pods are down, because the relay runs only in the API pods. Acceptable, or should workers run a relay? | Events wait in the outbox | Accept, and alert on outbox age | Slice 7 | waiting |
| PL-6 | **Server version (from WE-5).** Which Temporal server version do you run, and does it support Worker Deployments? Do the defaults hold on our namespace (1000 task queues per deployment, 100 deployments per namespace)? | The workers pin versions with a deployment name plus build ID. Sections and extraction are pinned; the parent run, which can wait 60 days, auto-upgrades with replay-checked patch markers so old builds need not stay alive that long | Worker Deployments: sections pinned (your default), the long parent auto-upgrades (workers LLD LW-12) | Slice 1 | waiting |
| PL-7 | **Certificates (from WE-3).** Workflow dials Temporal with a client cert and key from mounted files (`TEMPORAL_TLS_CERT_PATH`, `TEMPORAL_TLS_KEY_PATH`), trusting the system CA store. Who issues ours? One certificate for the API and one for the workers (so the namespace can tell them apart), or one shared? | Workers cannot connect without it | Two certificates, same setting names, no CA path | Slice 1 | waiting |
| PL-8 | **Retention and access (from WE-4).** What history retention will you set on the `llm-generation` namespace? Will you register search attributes `RunKind`, `ArtefactId`, `RunStatus` (`TenantId` exists) and let only the API's certificate start and signal? | An operator needs a tenant-scoped list of live runs; history holds identifiers only and must expire | 14 days after close, those four attributes, API-only start and signal | Slice 1 | waiting |
| PL-9 | **Namespace names (from WE-2).** One namespace per deployment is agreed. What are the exact names for staging and prod? | They go into `deploy/helm/values-staging.yaml` and `values-prod.yaml` | `llm-generation-<env>` | Slice 1 (small config PR) | waiting |
| PL-11 | **Namespace (from LLM-3).** The LLM subsystem's own event consumer calls the Workflow Stream Gateway as ServiceAccount `llm-retrieval-generation`. What namespace does it run in, for the gateway's mesh policy? | The gateway keeps a placeholder namespace and refuses our calls with `403` until it is set | Nothing; calls stay refused | Forwarder go-live | waiting |
| PL-12 | **Registry: `temporal_` prefix (Observability Standard).** The Temporal SDK's own telemetry (21 families on the runtime's endpoint, `temporal_*`) is reported by `fastapicommon-metricslint` as an unclassified name, because `exempt_prefixes` is `go_`, `process_`, `promhttp_`, `python_`. Please add `temporal_` | The names are the SDK's; renaming or hiding them is not ours to do | Named exception in ADR-0006; the test pins it | Linter on the SDK endpoint | waiting |
| PL-13 | **Registry: a family with no series.** The linter reads the `service` label from a series, so a labelled collector that has not recorded yet is reported as `llm__<metric>`. Should it fall back to the registry identity or skip the family? | Our CI drives every path once to avoid it | Drive each path in the test | None | waiting |
| PL-14 | **Registry: label vocabularies on Tier 3.** A registry label's value list applies to any metric using that name (`outcome` accepts only `success`, `failure`, `error`). Is that intended for service-owned metrics? | We renamed our label to `result` | `result` | None | waiting |
| PL-15 | **Registry: two `llm_*` candidates.** `llm_scope_revoked_total` and `llm_tokens_total`, shared with `llm-retrieval-generation` (`docs/observability-registry-requests.md`) | Domain-shared names need ratification | Keep `llm_retrieval_generation_workers_*` names | None | waiting |

### 2. IAM team

| # | Question | Why we ask | Our default | Blocks | Status |
|---|---|---|---|---|---|
| IA-3 | **IAM answered on 29 November 2026 (the IAM note; their code is on branches, not merged or deployed). What we still owe IAM.** Workers call as the new principal `llm-system`, valid on three read routes only: I-8 memberships `GET /api/v1/internal/users/{user}/memberships?tenant_id=`, the Tender ACL check TAC-4 `GET /internal/tenants/{t}/tenders/{tender}/acl/{user}` (no `/api/v1`) and `GET /api/v1/internal/users/{user}/llm-context`, with `x-user-id: llm-system`, `x-tenant-roles: llm-system` and `x-tenant-id` (each header once; a repeat is `401`). **This is not the `iam-system` that Tender named for the profile call.** Admission: ServiceAccount `llm-retrieval-generation-workers`, pod label `app.kubernetes.io/name: llm-retrieval-generation-workers`, namespace `llm-retrieval-generation-workers`, Istio sidecar in staging and prod, and egress to `iam-org-membership`, `iam-tender-acl` and `iam-user-profile` (namespace `iam`, TCP 8080): **three base URLs, not one `IAM_BASE_URL`**. IAM asks us to confirm five things: (1) `llm-system` works with the engine's system-caller context (engine side), (2) our chart's ServiceAccount and label (**confirmed from the chart: all worker Deployments carry both**), (3) sidecar injection on `llm-retrieval-generation-workers` (Platform), (4) the egress rule (the chart's `egressTo` now names the three services; the policy stays allow-all until PL-3), (5) the API service's namespace and label for its own `llm-context` call (IA-5). The engine's client sets no headers yet (it will set `llm-system` per call) and three base URL settings exist. **`reresolve` does not read `subscription_status`, `read_only` or the membership status, so a suspended tenant or member passes today, and an IAM `5xx` or `400`/`403` arrives untyped (the engine owes typed errors and the checks).** The worker must stop on `subscription_status` of `suspended`, `trial_expired` or `offboarded`, on `read_only`, on a suspended membership and on `404`, and never read a `5xx` as "not a member" (the engine side to say what it checks). I-8 is cached up to 300 s, so a removal can take that long to stop a section unless `MembershipRevoked` is consumed | A worker that cannot re-resolve scope must fail closed, and one with no way to read IAM cannot run | `llm-system`, the headers and the three routes above | Slice 1 | **Checked in IAM's repositories on 1 December 2026:** the three caller changes are merged (`iam-org-membership` #78, `iam-tender-acl` #34, `iam-user-profile` #78, 29 November) and `llmWorkersCaller.enabled: true` is set in the dev, staging and prod values of each (deployment cannot be read from a repository). The I-8 cache is 300 s ± 30 s, so 330 s at most (a tenant status change does not evict it). Our five confirmations: (1) the engine sets `llm-system` per call (engine source at `ee759e0`), (2) the chart's ServiceAccount and label are confirmed, (3) the sidecar is Platform's, (4) the chart's `egressTo` names the three services (the policy stays allow-all until PL-3), (5) the API's namespace, label and identity are in `llm-retrieval-generation/docs/iam-gaps-and-status.md` section 1. **One reply to IAM is still owed.** `TenantStateChanged` is emitted by IAM Org & Membership on `iam.membership.events` on any real change of tenant status or plan, reactivation included (EVT-16; checked in its repository). Partly answered; the reply is owed |
| IA-5 | **The API service's own `llm-context` call (from the IAM note of 29 November).** IAM found that `llm-retrieval-generation`'s `llm-context` client probably fails today: it sends the end user's id as `x-user-id` and no system role, and IAM's network policy admits pods `rag-generation` in namespace `ai`. IAM asks for the API service's namespace and pod label and whether it should call as `llm-system` too. **The engine side decided on 30 November that the API's three IAM clients always send `llm-system`; the API's namespace and pod label are still to be sent to IAM** | Without it the API generates without prompt layer 3 and nothing errors | The API service's namespace, label and identity | Slice 1 | identity decided; **IAM acted on 1 December 2026 (IAM-1) on the namespace we first gave it, before we withdrew `tender-app` on 3 December (read from GitHub, 22 December 2026): `iam-org-membership` rev 2.70 admits the API on I-8 as `llm-system`, and `iam-user-profile` (1 December) corrected its `internalCallers` for `llm-context` to pod label `llm-retrieval-generation` in namespace `tender-app`. Both name `tender-app`: that was our first answer to IAM, when all the services were to share Tender's namespace, and we have since withdrawn it. Our proposed namespace is now `llm-retrieval-generation` (11 December 2026, R&G LLD rev 2.195), not yet confirmed by Platform (PL-11); the stream gateway and Entitlements admit `llm-rag`, so three peers name three namespaces (R&G OQ-118). When Platform confirms one, it is still to be sent to IAM** |

### 3. Commercial

| # | Question | Why we ask | Our default | Blocks | Status |
|---|---|---|---|---|---|
| C-1 | The Workflow team chooses a dedicated queue from the Entitlements `dedicated_workflow_queue` grant and the plan in `TenantStateChanged`, and says admitting the LLM namespace to the Entitlements read is a Commercial item. Will you admit it, and is the plan the field we should read? | Queue choice must agree with what the tenant bought | Plan from the identity (`x-plan`) only | Slice 0 | **answered through the engine side (30 Nov 2026, Entitlements' reply, API LLD rev 2.159): the API picks the dedicated queue and stores the boolean run-input key `dedicated_queue`; only the API reads it, on a restart. Nothing to build or re-pin here; `task_queue_for` and `tier_for` are test-only, kept as the reference for WQ-1, WQ-2 and WQ-6; the engine keeps reading the plan for the identity re-read and the Gateway `x-plan`. Commercial's side read from GitHub on 22 December 2026: Entitlements admits the Retrieval and Generation API to ENT-I1 read-only and reads `feature_flags` (`dedicated_workflow_queue`) when a run starts (its CHANGELOG), from namespace `llm-rag`, "pending Platform" (PL-11). Nothing is left with Commercial except that namespace. Closed here** |

### 4. TL

All nine rows (H-1 to H-9) were decided on 25 November 2026 and moved to Part B.

One new open row (30 November 2026):

| # | Question | Why we ask | Our default | Blocks | Status |
|---|---|---|---|---|---|
| LLM-9 | **Do generated sections need the user's prompt layer 3 (`llm-context`: display name, job title, writing tone, templates, context documents, preferred model)?** The engine has no `llm-context` call (`compose_prompt` takes a string) and the workers pass `""`, so no section has layer 3 today, though the LLD says it is read per section. A worker that needs it is a new engine function, a new tag, an IAM route admission (already given to `llm-system`) and a place in the history-free design (the text must not enter Temporal history) | Without it generated text ignores the user's tone and templates | Decide: build it, or record that long-form generation has no layer 3 | Slice 5 | waiting (the LLM TL) |

### 5. Tender

| # | Question | Why we ask | Our default | Blocks | Status |
|---|---|---|---|---|---|
| TE-6 | **The system-caller headers the Domain Profile Service expects.** Tender named `x-tenant-roles: iam-system` and `x-user-id`; IAM's own services admit workers as `llm-system` and refuse `iam-system` for them (it is valid on every internal route, writes included). Which value does the Domain Profile Service accept from a worker, and is a worker's `x-user-id` a fixed name? | The engine sets one request context for all its calls; two values need two contexts | The value IAM's note gives for its three routes (`llm-system`) | Slices 2 and 6; blocks the staging smoke run | waiting |
| TE-4 | **The profile's mapping and one field name (from Tender's reply of 27 November; Tender HLD v0.12).** The HLD settles the route, the pinned and latest reads, the concerns, the twenty flat top-level fields, the flat `language_pack` and the `domain` and `profile_version` call fields. **What is left is the engine's:** its `DomainProfile` (for example `section_profiles`, `required_inputs`, `document_roles`) and `LanguagePack` (`language`, `version`, `terminology`) differ from Tender's twenty concerns, so the engine maps one to the other, and the key names in `language_pack` are the generation subsystem's own shape, which Tender accepted. **Tender owes, in its LLD:** the name of the version field in the response (and whether the Language Pack has its own version), the inner fields of the concerns other than `outline_skeletons`, `fact_keys` and `language_pack`, and an example body (a pinned read, a `404`, a `503`) | The engine rewrites its codec and client; a body it cannot read becomes the default profile and a run that fails "outline missing" | We build nothing on a guess; the engine side adapts | Slices 2 and 6; blocks the staging smoke run | waiting (engine side; the Tender LLD) |

### 6. Ingestion author

| # | Question | Why we ask | Our default | Blocks | Status |
|---|---|---|---|---|---|
| I-2 | **Browser events (from LLM-6).** Does Ingestion publish events for a browser? If so: its event `source`, its types, and whether they carry `recipients` | The Workflow Stream Gateway routes no Ingestion events until you say | None | Not blocking | waiting |
| I-1 | **WOQ-12 / D-4:** will the Ingestion workers live in the same repository (`llm-retrieval-generation-workers`) as a second workspace member? | The HLD puts both in one repository as separate deployments | Workspace layout; specify only generation | Not blocking | **Answered "no"** (9 December 2026): TL decision, reported by the Ingestion owner on 9 December 2026, not yet written down; the Ingestion workers get their own repository |

---

## Part B. Closed (answered)

Our summary of the Workflow and Tender rows, from `resp-llm-workers-wf` (22 Nov 2026, version 1.0), unless marked earlier.

| # | Their answer | Our resolution | Lands in |
|---|---|---|---|
| WE-1 | Yes. One cluster serves all domains with one namespace per domain... `llm-generation` is recorded as a namespace of the cluster. Shard count, capacity and upgrade notice are cluster-operator items | **Closed.** | Workers LLD §5.1; contract §1 |
| WE-2 | One namespace per deployment environment... The exact pattern is the cluster operator's to set. | **Closed.** Names are PL-9. | Helm values (PL-9); LD-107 |
| WE-3 | The Execution Service dials with a client certificate and key from mounted files (`TEMPORAL_TLS_CERT_PATH`, `TEMPORAL_TLS_KEY_PATH`) and trusts the system store; no CA path, no API key; API and worker share one certificate. The mesh... does not carry this connection. Issuing certificates is a cluster-operator action | **Closed.** Our names match. Envoy is not involved, so the earlier ensured by IAM (envoy) is withdrawn. Remove our optional `TEMPORAL_TLS_CA_PATH`. Issuer is PL-7. | `config.py`, `.env-example`, contract §1, LD-107 (small config PR); workers LLD §14.3 |
| IA-1 | **IAM, 26 November 2026.** IAM and Envoy have no part in the worker-to-Temporal connection. Envoy Gateway covers inbound JWT validation and `ext_authz` on mesh-internal HTTP calls; the Temporal connection is a direct outbound TLS channel. IAM does not issue, rotate or validate the certificate (a cluster-operator action, PL-7), and supplies no CA path. The earlier "ensured by IAM (envoy)" note is withdrawn | **Closed.** | Workers LLD §14.3, rev 0.6 |
| WE-4 | Retention and search attributes are per-namespace settings set by the cluster operator; no retention value is recorded; `TenantId` exists; start/signal limits are an operator rule | **Closed.** Values are PL-8. | Workers LLD §5.1, §14 |
| WE-5 | The llm-retrieval-generation-workers pin the versions: Worker Versioning on, a deployment name plus a build ID, default behaviour pinned. The cluster operator states the server version | **Closed.** Our default moves from build-id sets to Worker Deployments (sections pinned; the parent auto-upgrades, workers LLD LW-12). Server version is PL-6. | Workers LLD §5.5, §17.4 |
| WE-6 | No request quota is set by Workflow; it is a cluster setting and depends on callers | **Closed with our default** (`FANOUT_MAX_GLOBAL`). Reopen if a limit is set. | Workers LLD §12 |
| WE-7 | Removed. It is a workflow-side pre-warm, dropped from the next revisions; no LLM consumer expected | **Closed, nothing to do.** Our LLM pre-warm wording was wrong. | Workers LLD (drop the WF-7 note) |
| WE-8 | Event consumer: configuration, matching by event type, onboarding agreed when types are ready. Stream Gateway: fixed event set today, planned to become configurable, no date. Consumer choice is a Platform decision | **Closed.** Superseded by LLM-8: we run our own consumer, so there is no platform choice (PL-10 closed). | Workers LLD §15.5 |
| PL-10 | (our row) Which event consumer does the platform standardise on for LLM events | **Closed 2026-11-25** by LLM-8: our own consumer. No Platform decision needed; only the namespace (PL-11) | Workers LLD §15.5 |
| LLM-1 | Event `source` is `llm-retrieval-generation`, also for the workers' events | **Closed.** | LLD rev 2.144; workers LLD §11 |
| LLM-2 | The `recipients` shape is final (LD-83) | **Closed.** | Workers LLD §11, WEV-1 |
| LLM-4 | Tender: administrators do not receive LLM events; Tender names the users and departments in `recipients` | **Closed.** | Nothing here |
| LLM-5 | Tender: all ten event types reach the browser as `llm.<type>` | **Closed.** | Workers LLD §11 |
| LLM-7 | Agreed: a message that can never succeed goes to the dead-letter queue, a transient failure retries | **Closed.** | Workers LLD §15.5 |
| LLM-8 | Decided: our own consumer posts each event unchanged to `POST /api/v1/internal/events` as the system caller; the Workflow Engine's consumer does not carry LLM events | **Closed from our side.** Tender's confirmation is TE-2. LLM-3 (namespace) is PL-11, LLM-6 is I-2 | Workers LLD §15.5 |
| WE-9 | The difference is acceptable. Dedicated queue comes from the `dedicated_workflow_queue` grant and the plan in `TenantStateChanged`; tier read at run start; unknown or missing plan refuses the run. Entitlements admission is a Commercial item | **Closed.** Plan strings are IA-4, unknown plan is H-9, Commercial is C-1. | Workers LLD §5.3 (drop the per-tenant-queue paragraph) |
| T-1 | Skeleton only (Tender HLD §7.5, TND-D21, §12.6) | **Closed, final** (Tender, 27 November 2026, HLD v0.11). | Workers LLD LW-9; slice 2 |
| T-2 | Handled on the LLM side; Tender decides how to proceed | **Closed, final.** `GenerationCompleted` carries both counts; Tender reads them, a failed section stays open for a retry or a hand edit, a gap raises a gap record, nothing blocks the document. | LD-108; workers LLD WOQ-4 |
| T-3 | Goes to the caller (TND-Q37) | **Closed, final:** keep the established value, surface the conflict; Tender records an unsupported-statement gap on the section. | LLD A-5 and A-7; workers LLD WOQ-5 |
| TE-1 | Tender's own agreement on the counts and on a contradicting instruction | **Closed, 27 November 2026** (T-2 and T-3 above). | Workers LLD §6.1, §6.4 |
| TE-2 | Tender no longer relays progress | **Closed, 27 November 2026.** Tender relays nothing; its HLD v0.11 says so. | Workers LLD §15.5 |
| TE-3 | The pack field names | **Names closed, 27 November 2026:** `outline_skeletons` and `fact_keys` stand, limits 200 and 500. Where they sit is TE-4. | Workers LLD §6.1; ADR-0003 |
| TE-5 | The Tender outage read as "no outline" | **Answered:** the Domain Profile Service answers `503` (retry) or `404 PROFILE_VERSION_NOT_FOUND` (do not retry); generation and extraction never run on the default profile. The engine owns the change; Tender asked the same of us. | ADR-0003 |
| IA-4 | `x-plan` values | **Closed, 29 November 2026 (IAM note):** `x-plan` is exactly one of `starter`, `pro`, `enterprise` (lower case, from the database enum; a fourth plan needs a migration on IAM's side). It is never a `model_tier`; a trial is a status (`subscription_status`), not a plan; it is empty on operator requests; it comes from I-8 (`plan`), not I-17. `ENTERPRISE_PLANS = {enterprise}` is right. The plan is read at the start and fixed for the run (WQ-6) | Workers LLD §5.3, WQ-7 |
| Tender asks | Ask 1: treat a fallback to the default profile as a retryable error for generation, or have the engine raise. Ask 2: name the namespace and ServiceAccount | **Ask 1:** the engine owns it (owed there); the workers fail closed meanwhile. **Ask 2:** namespace `llm-retrieval-generation-workers`, ServiceAccount `llm-retrieval-generation-workers` (chart defaults), provisional until Platform sets them (PL-3, PL-4). In our reply to Tender | Workers LLD §20.2 |
| H-1 | Decided 25 Nov 2026 (the TL left it to the engineer): yes, `llm-retrieval-generation-workers` owns the section graph and orchestration activities | **Closed.** D-2 stays recorded until the HLD owner updates the repository table | Workers LLD §4.1, D-2 |
| H-2 | Six queues | **Closed.** | Workers LLD §5.3 |
| H-3 | One strict queue per kind until regions are named. A long run stays on its start queue, so a region added later keeps the old strict workers until those runs end | **Closed.** Reopens when regions are named | Workers LLD §5.3, §9.2, WQ-8 |
| H-4 | **A freeze pauses long runs** until reactivation (`tenant_suspended`), like quota. A purge still ends runs | **Closed. Built on both sides** (workers: merged; the API's consumer: its PR #26). Only the queue `membership-rag-q` does not exist yet (infrastructure) (WOQ-18) | Workers LLD §9.5 |
| H-5 | As built. Tender sees the completeness verdict on `generation_completed` and `artefact_regenerated` | **Closed.** | Workers LLD §6.1, D-9 |
| H-6 | One wheel | **Closed.** | Workers LLD §4.6 |
| H-7 | Re-based on HLD v0.30, then v0.31 (LLD rev 0.5; its only change is the progress relay already in D-19). The v0.29 to v0.30 diff changes only the §18.2 repository name | **Closed.** | Workers LLD header, D-7 |
| H-8 | Engine by git tag; starting SLO values | **Closed.** Calibrate at slice 8 | Workers LLD §4.6, §15.5 |
| H-9 | **A missing or unknown plan is refused**, like the Execution Service | **Closed. Build owed** (WOQ-19): the plan strings are confirmed (IA-4), so it can be built in the API service | Workers LLD §5.3, WQ-7 |

How changes ship: documentation and the workers LLD need no new code PR (they go into #20 if it is still open, otherwise a small docs PR). Configuration changes (namespace names; `TEMPORAL_TLS_CA_PATH` is already removed) are a small code PR with a CHANGELOG entry. Code in `llm-retrieval-generation-workers` waits for that repository to exist.

## Part C. What the open rows will change when they close

| Row | If answered as our default | This repo | Workers LLD |
|---|---|---|---|
| PL-1 to PL-5 | Login per tier, same IRSA policy, relay stays in API pods | `deploy/` only if a policy file is added | §10.1, §16, §17 |
| PL-6 | Worker Deployments: sections pinned, the parent auto-upgrades; build-id sets if unsupported | None | §5.5, §17.4 |
| PL-7 | Two certificates, no CA path | None: `TEMPORAL_TLS_CA_PATH` is already removed | §14.3 |
| PL-8 | 14 days, four attributes, API-only start | None | §5.1, §14 |
| PL-9 | `llm-generation-<env>` | `values-staging.yaml`, `values-prod.yaml` | §5.1, §16 |
| PL-11 | Placeholder stays; calls refused with `403` until set | None until the forwarder is built | §15.5 |
| PL-12 to PL-15 | Registry answers (SDK prefix, empty families, label vocabulary, shared names) | None until answered; the exception is pinned in a test | §15.1 |
| I-2 | No Ingestion events | None | §15.5 |
| IA-3 / IA-4 | Service identity; plan at start | IA-4 closed (strings confirmed). IA-3: `llm-system` on three routes; a worker fails closed until IAM's code is deployed | §14, §9.2 |
| C-1 | Plan from identity only | None | §5.3 |
| H-1 to H-9 | Decided (Part B) | `rag-engine` stays one wheel; a freeze pauses runs (built on both sides); `choose_queue` refuses an unknown plan (build owed in the API service; IA-4 is closed) | §1.2, §20 |
| TE-4 | The engine's codec maps Tender's flat profile (and the version field's name arrives) | The engine's client and codec are rewritten to the flat shape and Tender's route (503 versus 404); until then a body it cannot read ends runs as "outline missing" | §4.2, §6.1, ADR-0003 |
| I-1 | Workspace layout only | None | §3 |

**Tender's items in one file, in plain language (shareable with Tender):** `docs/tender-gaps.md`.

**The engine and API-service items in one file (for the llm-retrieval-generation side):** `docs/handoff-llm-retrieval-generation.md`.


## Found in the full check of 1 December 2026 (sibling `origin/main` 7d72479, engine API 1.3.2; its branch `feat/completion-pass-*` at 5f55e2b carries engine 1.4.0 and LLD rev 2.179, committed but not merged and not tagged)

Read from their repository; none of it is confirmed by a reply. Each is a position or a question, not a fact we rely on.

| # | To | Finding | What we need |
|---|---|---|---|
| FC-1 | Platform, API | **Temporal namespace.** Our `values-{dev,staging,prod}.yaml` use `llm-generation-<env>`; the API chart sets `TEMPORAL_NAMESPACE: llm-generation` for every environment, and neither forces the two to agree. A mismatch is silent: runs start where no worker polls | One namespace name per environment, written in both charts (PL-9) |
| FC-2 | Platform, API | **Search attributes** (`TenantId`, `RunKind`, `ArtefactId`, `RunStatus`): the API's start call sets none, the workers set none, so the operator's live-run list is empty | Register them (PL-8); then say who upserts: the API at start, or the workers in the workflow (we prefer the API: no workflow change) |
| FC-3 | API | **Usage correlation id** (their rev 2.170): send the platform id as `x-correlation-id` and move `run:section:attempt` into a usage-record field. Our WA-19/G-14 fix the `run:section:attempt` format | Our agreement or objection. Position: agree, once the Gateway confirms the field; the change is in `call_model` and `verify` only |
| FC-4 | Engine team | **Stage 2 has no facts** (WOQ-23, ADR-0003 gap 7) | A read of a run's facts |
| FC-5 | Engine team | From 1.3.1 the scope query also reads `tender_departments` in `llm_corpus`; the corpus login must read it as well as `collections` and `index_generations` | Our LLD now lists the third (§9, §16); the grant exists in their migration |
| FC-6 | API | Their freeze pauses **extraction runs** too. We now pause them (`run_extraction` is `pausable`) | **Confirmed from their code** (`rag/application/workflows/freeze.py`, `PauseTenantRuns`): every `generating` async run with a `workflow_id`, extraction included; `resume` goes to the run's own id. Closed |
| FC-7 | Engine team | **(Superseded by the answer below: `engine-v1.3.2` is cut and pinned.) Tags.** `engine-v1.3.0` is the only tag past 1.1.0 (peels to 27b87de): same errors and signatures as `ee759e0`, no `domain` key. 1.3.1 (`ee759e0`) and 1.3.2 (`7d72479`, `dedicated_queue` in the known keys) are on `origin/main`, untagged. **1.4.0 is committed on their branch** (`0d1e3a5`, `5f55e2b`), not merged, untagged: `ContentIntegrityFailure` (a subclass of `ContentUnavailable`, permanent), a fourth `gateway_context` parameter `capability`, `principal_hash_salt`, `project_grants=False`. Their `remaining-work.md` row 10 still calls 1.3.2 and 1.4.0 uncommitted | Which tag the workers pin. The staged patch targets `ee759e0` (1.3.1) and passes there; a tag of 1.3.2 is the better target, and 1.4.0 needs the `ContentIntegrityFailure` mapping first (non-retryable, before the retryable `ContentUnavailable` branch) |
| FC-8 | API | Our handoff lists A1 (zombie sweep), A2 (regeneration start), A4 (unknown plan), A6 (outbox alert), E2 (default-profile fallback) and E7 (`MembershipRevoked`, departments consumer) as owed or open. Their repository shows them built (rev 2.156 to 2.168) | Confirm; we then close them in the handoff |
| FC-9 | API | Their contract doc says the instruction limit is 8000 characters (ours says 2000) and WP-14 (global fan-out bound) is "nobody's"; we built `FANOUT_MAX_GLOBAL` | Update their text |
| FC-10 | Us | `CONTENT_CHECK_FAILED` stays untyped in `translate`; we retry it 3 times, then fail the section `internal` | The engine's typed error, if Tender needs it told apart |
| FC-11 | API | A trace across the API request needs the API's `start_workflow` to carry the trace context in Temporal headers (the SDK tracing interceptor on the client). The workers now record a span per section-graph node under the activity span | Add the interceptor on the API client |
| FC-12 | Engine team, Platform | **`run_extraction` fails as the worker's database login.** Admission calls `CorpusTenderGate.require_open` (`rag/infrastructure/persistence/generation/probes.py`), which runs `SELECT ... FROM collections ... FOR SHARE`. A row lock needs the UPDATE privilege, and `rag_activity` is granted `SELECT` only (corpus migration 0002 line 233). Found by running extraction on the real engine: the run closes `artefact_store_unwritable` with `permission denied for table collections`. The workers' harness adds `GRANT UPDATE (tender_closed_at) ON collections` to get past it | Decide: grant the column to `rag_activity` in a corpus migration, or change the gate to read without a lock. Until then production extraction fails |
| FC-13 | API, Gateway | **An entitlement denial must not look like a quota refusal** (their `remaining-work.md` row 7, still open). Today any `QuotaRefused` suspends the run for up to 30 days (WA-17). A fail-closed `ENTITLEMENT_UNAVAILABLE` would suspend a run for a month | Which status or header marks it. When the engine types it, the workers map it to a retryable error with backoff (no suspension) |
| FC-14 | API, Tender | `regime` and `structure` arrive as top-level run-input keys (their rev 2.178), opaque strings up to 256 characters that a **person sets** (OQ-123). They would enter Temporal history in the workflow input, which is identifiers, enums and counts only | Confirm they are codes or labels, or the workers accept the payload codec as the control and record it in ADR-0006 |
| FC-15 | API | Can W-1, A-5 or W-6 start with `tender_id` null (tender-less artefacts, their ART-10, rev 2.179)? The workers' types allow it | If yes, a worker test with `tender_id=None` |
| FC-16 | API (usage feed) | Their usage feed rejects a span with no `payer`. `x-payer` is sent from engine 1.3.1; engine 1.3.1 and later send it. **Met: the workers have been pinned at `engine-v1.3.2` since 2 December 2026**, so the feed may go on (their `usage-feed-and-provider-model-map.md`) | Closed |
| FC-17 | API | Their `config.py` comment says six `fanout_*`/`activity_*` settings are "read by the Worker Pool". They are constants in the workers' `tuning.py` (ADR-0004), not environment; and WP-7's 10 per tenant is enforced by `TenantSlots` per tenant per queue | Correct the comment |

## The sibling's reply of 2 December 2026 (`llm-retrieval-generation/docs/reply-to-worker-pool-asks.md`)

Their commit is local; the file is read, not yet pushed. Verified: the tag `engine-v1.3.2` is on `origin` and peels to `7d72479`.

| Ask | Their answer | What it means here |
|---|---|---|
| FC-7 tag | **Pushed:** `engine-v1.3.2` on `7d72479` (carries 1.3.1 and 1.3.2: `domain`, `dedicated_queue`, `x-payer`). Next tag is 1.5.0, after their PR #28 and a second branch | Re-pin to `engine-v1.3.2` (the staged change is re-run on the tag first) |
| FC-16 order | (1) this tag, (2) the workers re-pin, (3) only then the usage feed. The feed's AWS topic and queue are not provisioned, so nothing is dropped now | The re-pin precedes the feed |
| FC-12 | Cause confirmed. They **removed the lock** instead of widening the grant (LD-120, not signed off by their TL). Local, **not in any tag**; `engine-v1.3.2` still has the bug | Keep the harness grant until the tag that carries the fix |
| FC-4 / WOQ-23 | Engine team | **Closed** (`load_facts` for stage 2; the refiner via 1.6.0) | |
| FC-1 namespace | Their LLD says `llm-generation`; names are Platform's (PL-9). They did not copy our `llm-generation-<env>` | Open with Platform |
| FC-2 | Agreed: set at start once registered (PL-8). Not built | Open with Platform |
| FC-3 | Agreed in principle; waits on the Gateway field name and an engine tag | Open |
| FC-13 | Blocked: the Gateway status or header is unknown (their TL-5) | Open with the Gateway |
| FC-14 | Opaque strings up to 256 characters, no value list: treat as free text, the codec is the control (ADR-0006) | Recorded; ADR-0006 to say so |
| FC-15 | **No:** W-1 and W-6 require `tender_id` (`start.py:96,115`) | Closed; no `tender_id=None` test needed |
| FC-6 | Confirmed (`freeze.py:77`) | Closed |
| FC-8 | Confirmed, each checked (regeneration-start recovery not re-read) | Closed |
| FC-11 | Not built; their TL decision on a proposed sentence for their LLD §16.3 | Open |
| `membership-rag-q` | Does not exist; created with AWS provisioning, no date | Open (infrastructure) |
| Typed permission error | Blocked on `pgcommon` (needs `is_insufficient_privilege`); the engine maps no store errors today | Alert stays unrendered |
| FC-10 | Blocked on Tender: a new failure reason is a migration | Open |
| Engine 1.4.0 | Confirmed as read. `PRINCIPAL_HASH_SALT` is a plain `str` today; they offer `SecretStr` | **Yes, please make it a `SecretStr`** |
| Corrections | Instruction length 8000 on their branch; fan-out comment fixed; status lines fixed | Closed on merge |
| WA-13 | **A gap on their side:** checkpoints are not deleted at section completion (LLD §4.5.6); only an age-based sweep and a purge | Rows accumulate until their age sweep runs; they offer to build the completion delete: **yes, please** |
| LLM-9 | Not built; waits on their TL and Legal (D-28) | Open |

Our answers to their three questions: a read of a terminal run in `load_facts` may stay refused (the workers read facts only inside a live run); yes to `SecretStr`; yes to building the checkpoint delete at completion. After their PR #28 merges we diff `reply-to-tender-llm-generation-and-retrieval.md` against our edits.

## Engine 1.5.0 (re-pinned 2 December 2026)

| # | To | Finding | Ask |
|---|---|---|---|
| FC-18 | Engine team | **Closed 2 December 2026 by engine 1.6.0** (their PR #31, tag `engine-v1.6.0`): `FactView` now carries `established_by_section_id` and `superseded_at` (always `None`), and `refine_instruction` accepts it through a structural `FactLike`. History: `refine_instruction` took `DocumentFact` objects that the earlier `FactView` did not carry | The workers pass the facts to the refiner on a regeneration (`test_a_regeneration_gives_the_refiner_the_established_facts`) |
| FC-12 | Engine team | **Closed in 1.5.0** (the tender gate takes no row lock) | The workers dropped the harness grant; the extraction test stays and passes |
| FC-4 / WOQ-23 | Engine team | **Closed** (`load_facts` for stage 2; the refiner via 1.6.0) | |
| WA-13 | Engine team | Engine 1.5.0 deletes a section's checkpoint rows in `save_section`. The workers' checkpoint is written after the section is saved, so it would stay: **the workers now write one only for a section that does not complete** | Confirm that a completed section needs no inspection row |
| `PRINCIPAL_HASH_SALT` | Engine team | A `SecretStr` now, no API change | Provision it in `llm-retrieval-generation-workers-secrets`, equal to the API pods' value |

