# Notes to forward (updated 2 December 2026, after engine 1.6.0)

One note per team, only what is still open. The finding numbers (FC-n) are in `worker-pool-questions-for-teams.md`. Nothing here has been sent by me.

**Already done, do not redo:** the engine tag (`engine-v1.6.0`, re-pinned in the workers), `load_facts` and the refiner taking it (FC-18 closed), the FC-12 fix, `ContentIntegrityFailure`, the checkpoint delete at completion, `PRINCIPAL_HASH_SALT` as a `SecretStr`, the usage-feed go-live order (the workers are pinned past 1.3.1, so the feed may go on once its topic and queue exist), and the answers to FC-6, FC-8, FC-9, FC-15 and FC-17.

## Engine team (`rag.engine`, in the sibling repository)

**1. A completed section needs no checkpoint row.** Because `save_section` deletes a section's checkpoint rows, the workers now write one only for a section that does not complete (a gap or a failure). Please confirm that is what the engine intends.

**2. A typed error for a missing database permission.** The "database role errors" alert cannot be rendered because a permission error from `rag_activity` is not told apart from any other store failure. Blocked on the shared library (`pgcommon` has no SQLSTATE 42501 helper); the engine maps no store errors today.

**3. `CONTENT_CHECK_FAILED` (FC-10, Tender LLM-8).** `translate` leaves it untyped, so the workers retry it three times and fail the section `internal`. Only if Tender needs it told apart mid-run: a typed error and a failure reason (a migration).

**4. Provision `PRINCIPAL_HASH_SALT`** in `llm-retrieval-generation-workers-secrets`, equal to the API pods' value, or old and new refinement rows stop sharing a cohort.

## API service

- **FC-1 Temporal namespace.** Our chart uses `llm-generation-<env>`; yours sets `llm-generation` everywhere. One name per environment in both charts, from Platform (PL-9). A mismatch fails silently.
- **FC-2 Search attributes.** Agreed: you set `TenantId`, `RunKind`, `ArtefactId`, `RunStatus` in `start_workflow` once Platform registers them (PL-8). Not built yet.
- **FC-11 Trace context.** The workers record a span per section-graph node under the SDK's activity span. A trace across the API request needs your `start_workflow` client to carry the trace context in Temporal headers (the tracing interceptor), once your TL accepts the proposed §16.3 sentence.
- **FC-3 Usage correlation id.** Agreed in principle; the change is engine-side (`gateway_context`) and waits on the Gateway's field name and a tag.
- **`membership-rag-q`.** Does not exist; created with your AWS provisioning, no date. Until then IAM's `TenantStateChanged` cannot drive the freeze pause.
- **The Tender reply.** Please confirm the Worker Pool section merged in your `main` matches `docs/tender-reply-worker-pool-update.md`.
- **FC-14** (`regime`, `structure`): you answered free text; the workers record the payload codec as the control in ADR-0006. Nothing to do unless Tender defines a code list.

## Platform

- **FC-1, FC-2:** the namespace name per environment (PL-9) and registering the search attributes (PL-8).
- **Network policy (PL-3).** The chart's egress and ingress selectors are placeholders and the prod default is open (`egress: allow all`, `/metrics` reachable from the cluster). We need the peers' labels and ports.
- **Temporal UI sign-in (codec server, WS-13).** Parked until you say how people sign in to the UI.
- **Names (PL-3, PL-4):** the final namespace and ServiceAccount names.
- **Burn-rate alerts.** The chart renders the section SLO at its starting value as two ticket alerts; they become pages once the load run calibrates the objective.

## Model Gateway

- **Capacity-class refusal.** A `429` cannot tell a tenant's quota from a capacity limit, so load shedding reads a pattern across tenants. A distinct signal would make it exact. Does one exist or is one planned?
- **Entitlement denial (FC-13).** Which status or header marks `ENTITLEMENT_UNAVAILABLE`? Today it looks like a quota refusal and would suspend a run for up to 30 days.
- **FC-3:** the usage-record field for the correlation id.

## IAM

All five confirmations the Worker Pool owes (IAM section 4) are in `iam-gaps-and-status.md` in the sibling repository. One reply is still owed: the workers read `TenantStateChanged` only through the API's consumer (`membership-rag-q`), never directly.

## Tender

The Worker Pool's answers to the nine items are in the sibling's `docs/reply-to-tender-llm-generation-and-retrieval.md`. Ours to add if asked: the content check is not told apart from an internal failure mid-run (FC-10); `regime` and `structure` are free text that enters history (FC-14).
