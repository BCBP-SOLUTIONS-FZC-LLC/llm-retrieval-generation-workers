# ADR-0007: IAM and profile errors, load shedding, and building against an untagged engine

Status: accepted by the workers (1 December 2026); three parts are decisions to confirm (WOQ-20, WOQ-21, WOQ-22).

## Context

Engine 1.3.x adds seven typed errors for what IAM and the Domain Profile Service say, and reads the profile for a run's `domain`. Its tag did not exist when this was written (the tag `engine-v1.3.2` was cut on 2 December), and our rule is to pin by tag. LLD §12.4 (LW-17) asked for load shedding by tier and no controller existed. The sibling's `RunFailureReason` enum is the API's and has no reason for an inactive tenant, an IAM refusal or a profile fault.

## Decisions

1. **Build against the untagged engine, do not pin it.** The commit `ee759e0` was extracted and used as a path source in a throwaway worktree; the mapping, the fake engine, the contract file and the real-engine tests pass there. The delta is saved as a patch against the main tree (`.cache/staged-engine-1.3.1.patch`, not committed). **Superseded 2 December 2026:** the tag `engine-v1.3.2` (on `7d72479`, which carries `ee759e0`) was cut; the pin moved to it, the patch was applied (`.cache/staged-patch-engine-v1.3.2.patch`), and `make ci` and `make real-engine-test` pass. The real tag added a reference collection (corpus migration 0005), so one real-engine test expects two collections.
2. **`TenantAccessSuspended` is waited out by the workflow, not the activity** (LW-23). IAM's answer is cached for up to 330 s, so the error can arrive while the row says `generating`. The activity returns the pause only when the row says `suspended`/`tenant_suspended`; otherwise it raises, non-retryable at the activity, and the workflow asks again with a backoff for `TENANT_ACCESS_GRACE_SECONDS` (600), then fails the run `tenant_suspended`. A section that is still refused closes failed with `tenant_suspended`, a reason that ends the run. Alternatives rejected: an in-activity wait (a phase activity's timeout is 300 s, shorter than the grace); the activity policy's own retries (three attempts over seconds). Decision to confirm: WOQ-20.
3. **Failure reasons reuse the sibling's enum** (WOQ-21): inactive or read-only tenant `scope_revoked`; IAM unavailable or refused and profile unavailable or missing `internal`, told apart by the `error_type` label. A new reason is the API's migration; confirm or ask for one.
4. **Load shedding needs refusals from several tenants** (LW-24). One tenant that has used its quota gets 429s that say nothing about Gateway capacity. The shedder acts only when at least a quarter of the model-calling attempts in the window were refused, from at least three tenants, with at least twenty attempts, and the refused tenants must be at least half of the tenants seen. A Gateway 429 does not say whether it is a quota or a capacity refusal, so a few tenants over their own quota could otherwise slow everyone; a capacity-class signal from the Gateway would be better (to ask the AI team). It uses the SDK's `CustomSlotSupplier` (experimental) because the Python worker's fixed slot count cannot change at run time.
5. **The engine's own metrics stay off** (WOQ-22). They would be `llm_retrieval_generation_workers_*` now (1.2.0), but they add about thirty series and eventcommon's `platform_*` metrics to a worker, which nobody has reviewed against the Observability Standard.

## Consequences

The main tree is whole and passes `make ci` at the pinned engine, which is now 1.3.2 (the change is uncommitted until you commit it). Load-shedding thresholds are guesses until a real Gateway is available.
