# What the LLM Worker Pool needs from Tender: status after Tender's reply of 27 November 2026

**For:** the Tender team. **From:** the `llm-retrieval-generation-workers` repository (the Worker Pool that generates tender documents).
**Date:** 2026-11-27, updated after Tender's reply (Tender HLD v0.11).
**Status words:** *Closed* (settled, nothing to do), *Open* (a question is waiting).

Plain terms. **The profile** is the Domain Profile and Language Pack that Tender resolves for a tenant at a pinned version; the workers read it when a run starts. **A run** is one generation of one document. **A section** is one part of it. **Foundation sections** are written first; the rest must agree with their facts.

## Summary

| # | Subject | Status |
|---|---|---|
| 1 | Where the outline comes from | Closed, final |
| 2 | The two field names, and **where they sit in the response** | Names closed; flat shape confirmed (HLD v0.12). **Settled by the HLD. Nothing to ask now; the version field's name will come with the Tender LLD** |
| 3 | A finished document with failed or gap sections | Closed, final |
| 4 | A regeneration instruction that contradicts a fixed fact | Closed, final |
| 5 | Progress to the browser | Closed, final |
| 6 | Calls from the workers | Answered. Admission open (Platform); **one new question: which headers the Domain Profile Service expects** |
| 7 | A profile outage read as "no outline" | Answered by Tender. The change is in the engine; we agree and have passed it on |
| 8 | Who receives the LLM events | Closed, with Tender's addition |
| 9 | The completeness verdict | Closed |
| 10 | A Tender purge during a live run | Closed |

## What we recorded from Tender's reply

1. **Outline:** the pinned profile's skeleton for the run's capability (section types, order, foundation flags). No model builds an outline.
2. **Field names:** `outline_skeletons` (a capability to an ordered list of `{ref, section_type, is_foundation}`, at most 200 entries) and `fact_keys` (at most 500). `ref` is the skeleton entry's stable key.
3. **Failed or gap sections:** the Tender Service reads `sections_failed` and `sections_gap`. A failed section stays open for a person to retry (a regeneration) or write by hand; a gap section raises a gap record; nothing blocks the document. The Worker Pool does nothing further.
4. **A contradicting instruction:** the run keeps the fact fixed in stage 1, records the conflict and shows it on the finished document; Tender records an unsupported-statement gap on the section.
5. **Progress:** the Tender Service relays nothing. The LLM subsystem's own consumer posts to the Workflow Stream Gateway.
6. **Worker calls:** the Tender Service serves the workers no route. The **Domain Profile Service** serves the profile and admits the Worker Pool's namespace once Platform fixes it (Tender asks for that admission). The access check is IAM's Tender ACL check, so its admission is IAM's. A worker call carries its mesh identity, the tenant in `x-tenant-id`, and the system-caller headers `x-tenant-roles: iam-system` and `x-user-id`. **IAM has since told us workers are admitted to its own services as `llm-system`, not `iam-system`** (see C).
7. **Outage:** the Domain Profile Service answers `503` when it cannot serve (retry) and `404 PROFILE_VERSION_NOT_FOUND` when a pinned version does not exist (do not retry). Generation and extraction never run on the platform default profile; only search and answers may, marked degraded.
8. **Events:** tenant administrators are not recipients by default; on a restricted Tender only users who hold a grant are named, never a department. The workers pass `recipients` through unchanged.
9. and 10. As built.

## What is still open

### A. Nothing to ask Tender now; what we wait for from the Tender LLD
Tender HLD v0.12 settles the route, the twenty top-level fields, the pinned and latest reads and the concerns. Thank you. The mapping from those fields to what the generation subsystem reads is the engine side's work. These items are **open and recorded, and wait for the Tender LLD**:
1. **The name of the field that carries the version in the profile response**, and whether the Language Pack has a version of its own.
2. **The inner fields of the other concerns** (the HLD gives the inner fields only of `outline_skeletons`, `fact_keys` and `language_pack`), so the engine can map the profile and not invent a body.
3. **An example body**, for a pinned read, a `404` and a `503`.
4. **The Tender AsyncAPI** (the `TenderDepartmentsChanged` event, from Tender's reply to the AI team).
5. **The final namespace and ServiceAccount** are ours to send, once Platform fixes them.

**One new question for Tender (headers).** You named `x-tenant-roles: iam-system` and `x-user-id` for a worker's call. IAM's three services admit workers as the principal `llm-system` (`x-user-id: llm-system`, `x-tenant-roles: llm-system`) and refuse `iam-system` for them, because that value is valid on every internal route, writes included. **Which value does the Domain Profile Service accept from a worker, and is a worker's `x-user-id` a fixed name?** The engine sets one request context for all its calls.

### B. Your two asks of us
* **Ask 1: a fallback to the default profile must be a retryable error for generation, or the engine must raise.** We agree, and we are not working around it in the workers. The change belongs in the engine (`llm-retrieval-generation`): it returns the default profile today and also retries a `404`. We have passed your statement on, because it settles the error design: `503` retryable, `404` not. Until it is done, a run whose profile cannot be read fails closed.
* **Ask 2: the namespace and ServiceAccount.** Today the chart's defaults are namespace `llm-retrieval-generation-workers` and ServiceAccount `llm-retrieval-generation-workers`. They are **provisional** until Platform sets the final names (open items PL-3 and PL-4); we will send the final ones as soon as they are fixed so the Domain Profile Service and IAM can admit them.

### C. Open on others (for your information)
* **Platform:** the namespace admission to the Domain Profile Service.
* **IAM:** answered on 29 November: workers are admitted as `llm-system` on three read routes (memberships, the access check, `llm-context`). Their code is not merged or deployed yet.

## Where this comes from in the repository
`docs/worker-pool-questions-for-teams.md` (the Tender section and the closed table), `docs/lld/llm-lld-retrieval-generation-workers-service.md` (§6, §9, §11, §20), `docs/adr/0003-engine-api-gaps.md` (the engine and the profile call), `generation/src/llm_retrieval_generation_workers/activities/engine_api.py`.
