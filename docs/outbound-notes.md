# Notes to forward (1 December 2026)

One note per team, ready to send. Each states what the Worker Pool found, what it needs, and what it will do when the answer comes. The finding numbers (FC-n) are in `worker-pool-questions-for-teams.md`. Nothing here has been sent.

## Engine team (the sibling repository's engine, `rag.engine`)

**New (FC-18).** `refine_instruction(..., facts: Sequence[DocumentFact])` reads `f.superseded_at` (`refiner.py:90`) and, for a contradicted fact, `fact.established_by_section_id` (`domain/generation/instruction.py:123`); `load_facts` returns `FactView(fact_key, value)`, which has neither. The workers now put the facts in stage 2's prompt context but cannot pass them to the refiner. Ask: accept `FactView` in `refine_instruction`, or return the richer type from `load_facts`. Also confirm that a completed section needs no checkpoint row: the workers now write one only for a section that does not complete, because `save_section` deletes them.

**1. A read of a run's facts (FC-4, WOQ-23, ADR-0003 gap 7).** `record_facts` writes `document_facts`, and `s.facts.current_facts(tx, artefact_id)` exists inside the engine, but no export reads the facts back. Stage 2 therefore gets no facts as context (LLD §6.1) and `refine_instruction` is called with `facts=()`.

Ask: export `load_facts(ctx: RunContext) -> Sequence[FactView]` where `FactView` holds `fact_key` and `value` for the artefact's current facts (superseded ones excluded), under the run's tenant and the same terminal-run rules as `record_facts`. The workers read them inside the section activity and pass them to `compose_prompt` and `refine_instruction`; they never enter Temporal history (WS-6), so the plain types do not change.
Test we would expect: a run with two recorded facts returns exactly those; after a regeneration it returns the new ones; another tenant's run raises `RunGone`.

**2. A typed error for a missing database permission (alerts).** The "database role errors" alert (LLD §15.4) cannot be rendered because a permission error from `rag_activity` is not told apart from any other store failure. Ask: a distinct error, or a distinct `error_type`.

**3. `CONTENT_CHECK_FAILED` (FC-10, Tender LLM-8).** `translate` leaves it untyped, so the workers retry it three times and fail the section `internal`. If Tender needs it told apart, export a typed error and the API needs a failure reason.

**4. Tags (FC-7).** `engine-v1.3.0` exists and has the same errors and signatures as `ee759e0` but no `domain` key. **Done:** `engine-v1.5.0` (`7da36b0`) is cut and the workers are pinned to it since 2 December (after `engine-v1.3.2`).

**5. `run_extraction` fails as `rag_activity` (FC-12).** `CorpusTenderGate.require_open` runs `SELECT ... FROM collections ... FOR SHARE`; a row lock needs the UPDATE privilege and `rag_activity` has `SELECT` only (corpus migration 0002:233). Found by running extraction on the real engine: `permission denied for table collections`, the run closes `artefact_store_unwritable`. Either grant `UPDATE (tender_closed_at)` on `collections` to `rag_activity`, or read without a lock. Platform: the worker's corpus login needs whichever you choose.

**6. Corpus login (FC-5).** From 1.3.1 the scope query also reads `tender_departments` in `llm_corpus`. The grant exists in `migrations/corpus/0004`; the worker docs now list it.

## API service

- **FC-1 Temporal namespace.** The workers' chart uses `llm-generation-<env>` per environment; the API chart sets `TEMPORAL_NAMESPACE: llm-generation` everywhere. Pick one name per environment and write it in both charts. A mismatch fails silently (runs start where nobody polls).
- **FC-2 Search attributes.** `TenantId`, `RunKind`, `ArtefactId` and `RunStatus` are set by nobody. We propose the API sets them in `start_workflow` (no workflow change), once Platform registers them (PL-8).
- **FC-3 Usage correlation id (their rev 2.170).** The Worker Pool agrees to send the platform id as `x-correlation-id` and to move `run:section:attempt` into a usage-record field, once the Gateway confirms the field. The change is engine-side (`gateway_context`); the workers keep passing `section_ref` and `attempt`.
- **FC-6 Extraction and the freeze.** Your freeze pauses every `generating` run, extraction included. The workers now pause an extraction run the same way. Please confirm that is meant, and that the resume goes to `ExtractionWorkflow`.
- **FC-8 Items our handoff lists as owed.** From your `origin/main` 7d72479 we read A1 (zombie sweep, as an alert), A2 (regeneration start), A4 (plan refusal), A6 (`LLMOutboxLag`), E2 (no default profile) and E7 (`MembershipRevoked`, departments) as built. Please confirm so we close them.
- **FC-9.** Your contract doc says the instruction limit is 8000 characters (ours said 2000, corrected) and WP-14 (a global fan-out bound) is "nobody's"; the workers built it (`FANOUT_MAX_GLOBAL`, a fleet cap per queue).
- **Trace context (FC-11).** The workers now record one span per section-graph node under the SDK's activity span. A trace spanning the API request needs the API's `start_workflow` to carry the trace context in Temporal headers (the SDK's tracing interceptor on the client).

## Platform

- **FC-1, FC-2** as above: the namespace name per environment, and registering the search attributes (PL-8).
- **Network policy (PL-3).** The chart's egress and ingress selectors are placeholders and the prod default is open (`egress: allow all`, `/metrics` reachable from the cluster). We need the peers' labels and ports; the chart then narrows them.
- **Temporal UI sign-in (codec server, WS-13).** Parked until you say how people sign in to the UI.
- **Names (PL-3, PL-4):** the final namespace and ServiceAccount names.
- **Burn-rate alerts.** The chart now renders the section SLO at its starting value as two ticket alerts. They become pages once the load run calibrates the objective.

## Model Gateway

- **Capacity-class refusal.** A `429` cannot tell a tenant's quota from a capacity limit, so load shedding reads a pattern across tenants (three or more, half of those seen). A distinct signal for capacity would make it exact. Please say whether one exists or is planned.
- **FC-3** above: the usage-record field for the correlation id.

## IAM

All five confirmations the Worker Pool owes (IAM section 4) are recorded in `iam-gaps-and-status.md` in the sibling repository. One reply is still owed: that the workers read `TenantStateChanged` only through the API's consumer (`membership-rag-q`), never directly.

## Tender

The Worker Pool's answers to the nine items are in the sibling's `docs/reply-to-tender-llm-generation-and-retrieval.md` (committed on their branch, `0d1e3a5`). Ours to add if asked: the content check is not told apart from an internal failure mid-run (FC-10).
