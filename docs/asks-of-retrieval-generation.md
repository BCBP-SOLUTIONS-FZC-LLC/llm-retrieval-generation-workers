# What the Worker Pool needs from Retrieval and Generation (API service and engine)

From `llm-workers`, 2 December 2026. Read against your `origin/main` 7d72479 (engine API 1.3.2, LLD rev 2.170) and your branch `feat/completion-pass-*` at 5f55e2b (engine 1.4.0, LLD rev 2.179). Everything here was read from your code and documents; where I could not verify it, it says so. Finding numbers (FC-n) are in `docs/worker-pool-questions-for-teams.md`.

State of the Worker Pool: 72 of the 85 rules it owns are built and tested (85%); `make ci` 297 passed, 99%; 40 tests on the real engine (re-pinned to `engine-v1.3.2` on 2 December) (Postgres, S3, Valkey, Qdrant). **Status 2 December:** answered in the sibling's `docs/reply-to-worker-pool-asks.md`; the workers are re-pinned to `engine-v1.5.0` (the tag exists and carries `load_facts`, `ContentIntegrityFailure` and the FC-12 fix). **One new ask: FC-18** (the refiner takes `DocumentFact`, `load_facts` returns `FactView`). What is still open is marked below.

## 1. Blocking: needs a decision or a fix from you

**1. The engine tag (FC-7): DONE.** The sibling cut `engine-v1.3.2` (object `8e547f7`, on `7d72479`, carrying 1.3.1 and 1.3.2: `domain`, `dedicated_queue`, `x-payer`) and the workers re-pinned to it on 2 December 2026 (297 tests, 40 on the real engine). The usage feed's go-live order (FC-16) is therefore met on our side: they may switch it on. **Still open:** the next tag (1.4.0 on their PR #28, 1.5.0 with `load_facts` and the FC-12 fix) and our re-pin to it.

**2. `run_extraction` fails as the worker's database login (FC-12).** Admission calls `CorpusTenderGate.require_open` (`rag/infrastructure/persistence/generation/probes.py:65,79`), which runs `SELECT ... FROM collections ... FOR SHARE`. A row lock needs the UPDATE privilege, and `rag_activity` has `SELECT` only (`migrations/corpus/0002:233`; no later migration grants more). Found by running extraction on the real engine: `permission denied for table collections`, and the run closes `artefact_store_unwritable`. This is still true at your `origin/main` and at your branch.
- Ask: either grant `UPDATE (tender_closed_at)` on `collections` to `rag_activity` in a corpus migration, or make the gate read without a lock. Until then production extraction fails.

**3. A read of a run's facts (FC-4, WOQ-23, ADR-0003 gap 7).** `record_facts` writes `document_facts`, and `s.facts.current_facts(tx, artefact_id)` exists inside the engine, but no export reads them. So stage 2 gets no facts as context (LLD §6.1) and `refine_instruction` is called with `facts=()`; only the coherence pass compares them, after the sections are written.
- Ask: export `load_facts(ctx: RunContext) -> Sequence[FactView]` (`fact_key`, `value`) for the artefact's current facts, superseded ones excluded, under the run's tenant and the same terminal-run rules as `record_facts`.
- The workers read them inside the section activity and pass them to `compose_prompt` and `refine_instruction`; they never enter Temporal history, so the plain types do not change.
- Tests we would expect: two recorded facts come back; after a regeneration the new ones; another tenant's run raises `RunGone`.

**4. The Temporal namespace per environment (FC-1).** Our chart uses `llm-generation-<env>` (dev, staging, prod). Your chart sets `TEMPORAL_NAMESPACE: llm-generation` for every environment (`deploy/helm/values.yaml:99`) and `TEMPORAL_ADDRESS` is empty. Neither chart forces the other to agree, and a mismatch fails silently (runs start where nobody polls). Ask: one name per environment, written in both charts (Platform PL-9 owns the names).

## 2. Contract confirmations I need (answers change what the workers do)

**5. Search attributes at start (FC-2).** `TenantId`, `RunKind`, `ArtefactId`, `RunStatus` are set by nobody: your `start_workflow` (`infrastructure/temporal/client.py:109-117`) sets none, and the workers do not upsert any (an upsert of an unregistered attribute fails the workflow task). The operator's live-run list returns nothing. Proposal: you set them in `start_workflow` once Platform registers them (PL-8); no workflow change. Agree?

**6. Usage correlation id (FC-3, your rev 2.170).** The Worker Pool agrees, in principle, to send the platform id as `x-correlation-id` and to move `run:section:attempt` into a usage-record field, once the Gateway confirms the field. The change is engine-side (`gateway_context`); the workers keep passing `section_ref` and `attempt`. The field name is yours to define (your `remaining-work.md` row 62 waits on this and a tag). When it lands we update WA-19 and G-14 with the re-pin.

**7. An entitlement denial must not look like a quota refusal (FC-13).** Your `remaining-work.md` row 7 is still open: any `429` maps to a quota refusal, and the workers turn a `QuotaRefused` into a suspension of up to 30 days (WA-17). A fail-closed `ENTITLEMENT_UNAVAILABLE` would suspend a run for a month. Which status or header marks it? When the engine types it, the workers map it to a retryable error with backoff and no suspension.

**8. `regime` and `structure` (FC-14, your rev 2.178).** They arrive as top-level run-input keys, opaque strings up to 256 characters, and Tender says a **person** sets them (OQ-123). They would enter Temporal history in the workflow input, which is identifiers, enums and counts only (`test_no_content_in_history.py`). Please confirm they are codes or labels. If they are free text, the workers will accept the payload codec as the control and record it in ADR-0006; I need your answer, not a silent change.

**9. Can a run start with `tender_id` null (FC-15, your ART-10, rev 2.179)?** The workers' types allow it. If W-1, A-5 or W-6 can, I add a test with `tender_id=None` and `scope_seed.tender_id=None`.

**10. Extraction and the freeze (FC-6).** Confirmed from your `freeze.py` (`PauseTenantRuns`): every `generating` async run is paused, extraction included, and `resume` goes to the run's own `workflow_id`. The workers now pause extraction the same way (it was a real gap on our side). No answer needed; tell me if that is not intended.

**11. Things I read as built in your code; please confirm so I close them (FC-8).** The zombie sweep as an alert only (rev 2.165; automatic restart declined, ASYNC-8); regeneration-start recovery (rev 2.156); plan refusal `403 PLAN_NOT_RECOGNISED` (rev 2.156); the `LLMOutboxLag` rule (rev 2.160); no default profile for generation, with `ProfileUnavailable` and `ProfileVersionNotFound`; `MembershipRevoked` and the departments consumer (rev 2.168, 2.160). The workers recover a lost run through the quiet-async alert, their own reconcile loop and W-8 by an operator.

**12. The trace across the API request (FC-11).** The workers now record one span per section-graph node under the SDK interceptor's activity span. A trace that starts at your request needs your `start_workflow` client to carry the trace context in Temporal headers (the SDK's tracing interceptor on the client). Please add it.

**13. `membership-rag-q` (freeze consumer).** Your LLD still lists it as proposed (`:4053`). The workers' half is built; the queue does not exist. Who creates it, and when? The freeze pause cannot be driven by IAM's `TenantStateChanged` until it does.

## 3. Engine asks (smaller)

**14. A typed error for a missing database permission.** The "database role errors" alert cannot be rendered because a permission error from `rag_activity` is not told apart from any other store failure. Export a distinct error or a distinct `error_type`.

**15. `CONTENT_CHECK_FAILED` (FC-10, Tender LLM-8).** `translate` leaves it untyped, so the workers retry it three times and fail the section `internal`. If Tender needs it told apart mid-run, export a typed error and add a failure reason (the workers cannot add one; the enum is yours).

**16. Engine 1.4.0 on your branch: how the workers will take it.** Nothing here is built or hard-coded in the workers, because it is untagged. Confirm each is as I read it:
- `ContentIntegrityFailure` (a subclass of `ContentUnavailable`: digest mismatch or a reference outside the tenant prefix) is permanent. The workers will map it to a **non-retryable** error and close the section `failed`, matched before the retryable `ContentUnavailable`. This answers my earlier ask E4.
- `gateway_context` gains a fourth parameter `capability=""`, sent by extraction only. The workers do not call it; the contract snapshot changes at the re-pin.
- `PRINCIPAL_HASH_SALT` (read by `build_engine`): it must equal the API pods' value or old and new instruction-refinement rows stop sharing a cohort. It is a secret to be provisioned in `llm-workers-secrets`; an empty value keeps the unsalted hash. Please confirm it is never logged.
- `project_grants=False`: the worker's engine writes no `collection_grants`, and no new `rag_activity` grant is needed through corpus 0008 and generation 0008. I will run the real-engine harness against your branch's migrations before the re-pin.
- `cancel` reason is a fixed code (`caller_requested`, `scope_revoked`, `tender_purged`); the workflow never reads or stores it and accepts any string. The `revise_outline` token pattern (1 to 256 characters, no control characters, no leading or trailing whitespace) has no check against the pack's skeleton, and the workers do not validate either (dropping an entry changes the revision). Is that intended?

## 4. Things I need you to correct or confirm in your repository

- **Instruction length.** Your `docs/worker-pool-contract.md` at `origin/main` says 2000 characters; your LLD §5.2 says 8000 (fixed on your branch). The workers have no length check; my mirror now says 8000.
- **Fan-out (FC-17).** A comment in your `config.py` says six `fanout_*` and `activity_*` settings are "read by the Worker Pool". They are constants in the workers' `tuning.py` (ADR-0004), not environment. WP-7's "10 per tenant" is enforced by the `TenantSlots` workflow per tenant **per queue**, so a tenant can hold 10 on a generation queue and 10 on an extraction queue; WP-14 (a global bound) is built (`FANOUT_MAX_GLOBAL`, a fleet cap per queue), so "nobody's" is stale.
- **Stale status lines.** Your `remaining-work.md` row 10 and `usage-feed-and-provider-model-map.md:63` call 1.3.2 and 1.4.0 uncommitted; git shows 1.3.2 on `origin/main` and 1.4.0 committed on a branch, and `x-payer` is already in `ee759e0`.
- **The Worker Pool's reply in your `docs/reply-to-tender-llm-generation-and-retrieval.md`.** It is committed on your branch (`0d1e3a5`). I later edited it (plan refusal is yours, `403 PLAN_NOT_RECOGNISED`; the tag wording). Please confirm those edits are in what you commit.
- **Ingestion assumptions (not yours to answer; please carry it to Ingestion).** The workers' real-engine harness seeds the corpus with the engine's own `Collection.create(...).activate()` and the Qdrant payload and `document_chunks` DDL from your tests. Your own comment says the collection naming is "Ingestion's to confirm". So the harness proves the workers and the engine agree with each other, not that either matches Ingestion's real index (including whether a Qdrant payload index on `language` exists).
- **Sweeping `record_checkpoint` rows (WA-13).** The engine appends a checkpoint row per call by design, and the real-engine tests show they accumulate. Your side owns the sweep ("swept on section completion"); please say whether it exists.
- **Erasing one person's text (Tender LLM-9).** The workers never hold the reviewer's words. Erasing review-context text on a person's erasure request is the API's item, and the engine's `llm-context` call is not built. Please state where it is.

## 5. What the workers do the day each answer arrives

- Next tag exists: set the tag, `uv lock`, apply the `ContentIntegrityFailure` mapping, copy `engine_api_v1.json`, run `make ci` and `make real-engine-test`, update the docs.
- `load_facts` exists: pass the facts into `compose_prompt` and `refine_instruction`, test across a regeneration.
- FC-12 fixed: drop the harness grant, keep the extraction test.
- Search attributes set: `list_live_runs` filters work without a code change; the table fallback is not built.
- Correlation field named: update `call_model`'s labels with the engine, WA-19 and G-14.
- Entitlement marker typed: a retryable error with backoff.
