# A tenant freeze

**What you see.** A tenant is frozen (suspended) while its runs are live.

**Check and do.**
1. Decided (H-4): a freeze should pause long runs until the tenant is reactivated, like quota. **The workers' half is built; the API's consumer is not yet** (owed, slice 7; contract in `docs/freeze-pause-proposal.md`): today a frozen tenant's runs end through scope re-resolution (`scope_revoked`) if access disappears. When built, only `generating` runs pause; runs still in the outline phases end as today.
2. Until it is built, ask the API team before freezing a tenant that has runs in flight.

**Do not.** Do not rely on a freeze pausing runs.
