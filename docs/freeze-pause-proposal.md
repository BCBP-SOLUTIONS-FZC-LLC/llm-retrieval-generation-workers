# Proposal: pausing a run when its tenant is frozen (the row and signal contract)

**Status (30 November 2026):** a proposal from `llm-retrieval-generation-workers`; **the API side answered all five questions (below) and accepted it with one change: only `generating` runs are paused.** **Both halves are built: the workers' (merged, PR #2) and the API's (its PR #26, `ee759e0`); the queue `membership-rag-q` does not exist yet (infrastructure).** It answers "I need the row and signal contract agreed with you before I build it" (WOQ-18, decided H-4: a freeze pauses long runs until reactivation, like a quota suspension).
**Today:** a freeze makes the tenant's collections unretrievable, so a run's next re-resolution is empty and the run ends `scope_revoked`. The reason `tenant_suspended` and the column `suspended_at` already exist (migration 0006).

## What the workers already do that this reuses

A run whose row says `suspended` already waits in one loop (`_wait_suspended`): it reads the row on a `resume` signal and at least every hour, returns to work when the row says `generating`, and fails after 30 days from `suspended_at`. A quota refusal uses it today. A workflow that is started on a `suspended` row goes straight into that loop (restart check). So the pause needs two small things on the workers' side and a clear order on the API side.

## The proposal (recommended: no new signal)

**1. The API side, on `TenantStateChanged{suspended}`, in this order:**
   a. In **one transaction**, move every live run of the tenant (`generating`, `outline_building`, `awaiting_outline_approval`) to `suspended` with `failure_reason = tenant_suspended` and `suspended_at = now`. Do **not** touch terminal runs.
   b. **Only after that commits**, freeze the tenant's collections.
   This order matters: a section that re-resolves scope in between must find the row already `suspended`, or it will see an empty scope and end the run `scope_revoked`.

**2. The workers' side (built, 30 November 2026):**
   a. When a section's re-resolution is empty (`ScopeRevoked`), the activity reads the run's row. If it says `suspended` with `failure_reason = tenant_suspended`, the result is a **suspension, not a failure** (the same kind of result as a quota refusal), and the workflow enters the existing suspended wait. Otherwise it is `scope_revoked` as today.
   b. No new signal. A signal is a hint and the row is the truth: sections re-resolve per section and every phase reads the row, so the workflow learns at the next boundary. Sections already past their re-resolution finish; no new section starts.
   c. The 30-day limit stays, counted from the row's `suspended_at`. When it runs out the run fails with the row's reason, `tenant_suspended` (built: `_common._wait_suspended` fails with `tenant_suspended` when the row says so, else `quota_exhausted`).

**3. Reactivation, API side (as built, their rev 2.160):** collections first, **no IAM read**, then set the row back to `generating` with `failure_reason` cleared and `suspended_at` null, **then** raise `resume`. A lost `resume` is recovered by the hourly row read (the metric `llm_retrieval_generation_workers_reconcile_recovered_total` rises and a ticket alert names it).

## Alternative: add a `suspend` signal
The API would raise `suspend` after the commit and the workflow would stop starting sections at once instead of at the next boundary. It adds a signal name (names are fixed forever, WV-1) and a handler for a gain of at most one section's duration. Not recommended unless the pause must be immediate.

## Questions for the API side
1. Is the order in 1 (rows first, then collections) possible in the consumer, and is the first step one transaction?
2. A run `awaiting_outline_approval` while frozen: its gate timer keeps running and can expire (`gate_expired`) during a long freeze. Acceptable, or should the gate's deadline be extended on reactivation?
3. A purge during a freeze still ends runs (LD-109). Confirm.
4. Freeze longer than 30 days: the run fails `tenant_suspended`. Acceptable?
5. Which row edge writes `suspended` for a run that is `outline_building` or `awaiting_outline_approval`? The engine's run state machine allows `suspended` from which states today?

## What would be built on the workers' side
A small change in the re-resolution activity and its error mapping (2a), the failure reason for the 30-day end (2c), tests in the existing fake (a frozen row, a resume, the 30-day end), a runbook update (`tenant-freeze.md`), and the LLD and traceability rows. About a day of work once the answers are in.

## The API side's answers (30 November 2026, checked in its code; nothing built)

| # | Answer |
|---|---|
| 1 | Rows first, then collections: **possible**. The runs are in `llm_generation` and the collections in `llm_corpus`, so it is **two transactions in that order**, each one transaction. A redelivery repeats them harmlessly |
| 2 | Accepted. With the change under 5, a run `awaiting_outline_approval` keeps its gate timer, and a long freeze can end it `gate_expired` |
| 3 | Confirmed: a purge during a freeze still ends the runs (LD-109); `suspended -> cancelled` exists |
| 4 | Accepted: after 30 days the run fails `tenant_suspended` (the enum value exists, migration 0006) |
| 5 | **A correction to the proposal.** `suspended` is reachable **only from `generating`** (`RUN_TRANSITIONS`, `domain/generation/run.py`); `outline_building` and `awaiting_outline_approval` have no edge to it, and `suspended` returns only to `generating`, so a paused outline-phase run would resume past its approval, which is wrong. **Their position: pause `generating` runs only; outline-phase runs keep today's behaviour** (the next re-resolution gives `scope_revoked`). Smaller, and part 2a of the proposal stays as written: it only ever sees a `generating` run |

**So step 1a of the proposal changes:** move only the tenant's `generating` runs to `suspended`; do not touch `outline_building` or `awaiting_outline_approval` (they end `scope_revoked` on their next re-resolution, or `gate_expired`).

**Also checked by the API side (30 November):** the database does not guard run transitions (the state machine is code only). A pause emits `GenerationProgressed` with `reason` = the row's `failure_reason`, so a freeze pause carries `tenant_suspended` (today the event knows `quota_exhausted` only). Whether the Stream Gateway's browser message knows `tenant_suspended` is not checked. Since API LLD rev 2.186 a quota suspension also publishes `GenerationSuspended`; a freeze pause publishes none (`test_a_tenant_freeze_pause_is_not_a_quota_suspension_and_publishes_none`).

**`TenantAccessSuspended` is not a freeze signal.** The engine can raise it while the row still says `generating` (I-8 is cached up to 300 s), so the workers never pause on the error: the row is the only pause state and only the API's consumer writes it.

**Built on the workers' side (merged, PR #2):** the re-resolution activities read the row (`_guard._paused_for_freeze`; `check_scope`, the section activity, `capture_facts`, `coherence_pass`), `suspend_for_quota` keeps a freeze reason, the 30-day end fails with the row's reason; tests `test_tenant_freeze.py` and `test_pause_guard.py`. The API's consumer step that suspends the rows is also built (its PR #26, `ee759e0`); only the queue `membership-rag-q` is missing.

## Review notes (2026-11-30, security review of the workers' half)
* `outline` is not pausable by design: a run in `outline_building` is never moved to `suspended`, so it ends `scope_revoked` (answer 5). **Correction (1 December):** extraction runs pause too: the API's freeze selects every `generating` run with a workflow id, extraction included, and `run_extraction` is `pausable` (test: `test_an_extraction_run_paused_for_a_freeze_waits_and_resumes`).
* The engine's `run_scope` binds the tenant and reads nothing, so the second scope in `_paused_for_freeze` cannot itself raise `ScopeRevoked`.
* A resume clears `failure_reason` in the engine (`Run.resume`), so a stale `tenant_suspended` cannot misread a later quota suspension.
