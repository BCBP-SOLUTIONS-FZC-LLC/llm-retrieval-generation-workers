# HLD wording that must change: the Ingestion workers get their own repository

Written 9 December 2026 by the Worker Pool. **Source of the decision: the TL decided it verbally; the Ingestion owner reported it; it is not yet written down.** The HLD is not edited here. Read against `LLM-HLD.md` v0.35 (2026-12-07, `llm-hld` at `086272a`). Line numbers are v0.35's and move when other edits land.

`llm-retrieval-generation` has an untracked draft with proposed replacement text, `docs/draft-hld-alignment-ingestion-workers.md` (9 December; read, not verified line by line). This list is the exact wording to change, so the two can be checked against each other. It adds §5.7 (line 911), which that draft says it did not re-read.

## What the HLD says today and what must change

| HLD line | Today (exact, live text) | What must change |
|---|---|---|
| 45 | "It is composed of three microservices and a Temporal worker pool" | Two worker pools now: Ingestion's and Retrieval & Generation's. §14 "Four deployables: three services and one worker pool" (line 724) has the same count |
| 52 | "LLM Worker Pool \| Temporal workers executing ingestion, re-index, long-form generation and extraction workflows and activities (LLD LD-88)" | Drop "ingestion, re-index"; add a row for the Ingestion workers |
| 77 | diagram node `WP["LLM Worker Pool<br/><i>durable ingestion<br/>workflows</i>"]` | The pool in this diagram is the Ingestion one; it is no longer `LLM Worker Pool` |
| 391 | "`llm-retrieval-generation-workers` for the worker pool" | Name the namespace of each pool; the Ingestion workers' namespace is a Platform item (Ingestion open item P10) |
| 475 | "The Ingestion Service, the Retrieval & Generation Service, and the LLM Worker Pool form one logical domain" | Four deployables now touch the databases: say which role each holds |
| 480, 481 | writers/readers columns "Retrieval & Generation, worker pool" | "worker pool" is ambiguous: name R&G's, and add Ingestion's workers where they write `llm_corpus` |
| 551 | `subgraph WF["Ingestion workflow — LLM Worker Pool"]` | The ingestion workflow runs in the Ingestion workers, not in the LLM Worker Pool |
| 801-806 (§5.4 table) | "Namespace `llm-retrieval-generation-workers`"; "Primary role: Executes ingestion, re-index, long-form generation and extraction workflows and activities. ... **CHANGED (v0.27).** Generation workflows run in the Worker Pool (LLD LD-88)" | The pool serves R&G only: generation and extraction. Ingestion and re-index move to a new §5.4a for the Ingestion workers |
| 810 (Workflow logic) | "Deterministic orchestration of ingestion, long-form generation, structured extraction, and re-index campaigns" | Drop ingestion and re-index |
| 814 (Task queue separation) | "The ingestion and re-index queues are Ingestion's and unchanged here. Generation and extraction each have three work queues ... (six in all)" | The first sentence goes (they are not in this pool's HLD section any more); the six queues stay |
| 817 (Role separation) | "Ingestion workers and generation workers are separate deployments running separate activity sets under separate database roles, matching the write-authority split in §4.1" | Separate **repositories** as well as deployments; the split of roles is unchanged |
| 911 (§5.7 Temporal) | "... two dedicated Temporal namespaces — `llm-ingestion` and ... the namespace for generation and extraction (Worker Pool LLD PL-9) ... Workers run in the `llm-retrieval-generation-workers` Kubernetes namespace with their own resource quota and RBAC" | Each pool runs in its own Kubernetes namespace; the sentence names only `llm-retrieval-generation-workers` |
| 2499 (§17 scaling table) | "\| Ingestion workers \| 2 \| Task queue depth \| 10 \|" | Stays as a row, but it is not part of the `llm-retrieval-generation-workers` deployment; say so |
| 2547-2548 (deployment diagram) | `subgraph LWK["namespace: llm-retrieval-generation-workers"]` containing `IW["Ingestion workers"]` and `GW1["Generation workers"]` | `IW` moves out of the `llm-retrieval-generation-workers` namespace |
| 2618 (§18.2) | "`llm-retrieval-generation-workers` \| Workflow definitions and activity registration" and "`llm-ingestion-service` \| Ingestion API, ingestion activities, corpus migrations" | `llm-retrieval-generation-workers` is R&G's workflows and registration only; add a row for the Ingestion workers' repository (name proposed `llm-ingestion-workers` in Ingestion's open item P1; not decided). The `llm-ingestion-service` row: "ingestion activities" needs a check against where Ingestion puts them |
| 2623 | "The Worker Pool depends on the engine and the shared plain types by pinned tag" | Add that the Ingestion workers pin Ingestion's own engine API by tag (their LLD says so: `ingestion-lld-reset-scope.md`) |
| change-log | no v0.36 row | A row, with the changed sentences struck through, as the HLD's own convention asks |

## Not verified

- Whether other HLD sections use "the Worker Pool" for ingestion (grep found these places by the words `worker pool`, `Worker Pool`, `llm-retrieval-generation-workers` and `ingestion workers`; a reading of every section was not done).
- Whether the Ingestion activities stay in `llm-ingestion-service` (§18.2 line 2618 says so; the owner's own `ingestion-lld-reset-scope.md` says activities and the engine API stay there and the workflows go to `llm-retrieval-generation-workers`: that sentence is now superseded by this decision and needs the owner's confirmation).
