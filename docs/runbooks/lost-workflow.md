# A lost workflow (the run's row says running, no workflow exists)

**What you see.** A run is `generating`, `suspended` or `awaiting_outline_approval`, but Temporal has no open workflow for it (terminated, expired, or a start that never happened). **Nothing restarts it automatically**: the API's `zombie-runs` sweep (hourly, rev 2.165) only **alerts** on a `suspended` or `awaiting_outline_approval` run whose workflow is not running, and its TL declined an automatic restart (ASYNC-8). An operator restarts it by hand with W-8.

**Check and do.**
1. Find the workflow: the id is the artefact id. `temporal workflow describe -w <id>` in the right namespace.
2. The row is the truth. Restart the run with the API's restart route (W-8): `POST /api/v1/operator/generations/{id}/rematerialise`. It needs the `platform_operator` role, the run's `tenant_id` in the body (the route does not read `x-tenant-id`; API LLD rev 2.207) and a ticket reference, accepts a run that is `generating`, `suspended` or `awaiting_outline_approval`, and answers `409` for a workflow that is still live, so a healthy run is never started twice. The new workflow reads the row, skips finished sections and continues the current stage.
3. A gated run that is restarted re-arms its gate from the row; one whose gate passed fails at once with `gate_expired`.

**Do not.** Do not start workflows by hand. Only the API service starts them.
