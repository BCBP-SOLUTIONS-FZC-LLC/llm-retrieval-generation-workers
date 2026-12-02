# A tenant freeze

**What you see.** A tenant is frozen (suspended) while its runs are live.

**Check and do.**
1. Decided (H-4): a freeze should pause long runs until the tenant is reactivated, like quota. **Both halves are built** (the workers'; the API's consumer on `membership-rag-q`, whose queue does not exist until infrastructure does; contract in `docs/freeze-pause-proposal.md`). Only `generating` runs pause; runs still in the outline phases end `scope_revoked` as before. IAM can say "suspended" for up to 330 s before the row does: the workers will wait that out for 600 seconds (`TenantAccessSuspended`) and then fail the run `tenant_suspended`: **built with the re-pin to engine 1.3.2** (LLD §4.4, ADR-0007).
2. Both halves are built, but `membership-rag-q` does not exist yet, so no consumer runs until infrastructure creates it: ask the API team before freezing a tenant that has runs in flight.

**Do not.** Do not rely on a freeze pausing runs until the queue exists.
