# The disaster-recovery drill

**What it proves.** The workers hold no state. A Temporal loss, or a restored database, is recovered by restarting each live run from its row (LLD §17.6, §13.3). This is a slice 8 exit criterion. **It has never been run.** It needs a cluster, a database backup and the API's restart route, so it cannot be done until infrastructure exists.

**What is where.**
* The run's source of truth is the `llm_generation` database: `run_input` and `current_stage` on the run's row. Workflow history is not the truth.
* A restart is the API's route, `POST /api/v1/operator/generations/{id}/rematerialise` (W-8). It needs the `platform_operator` role, the run's `tenant_id` in the body (not `x-tenant-id`; API LLD rev 2.207) and a ticket reference, accepts a run that is `generating`, `suspended` or `awaiting_outline_approval`, answers `409` for a workflow that is still live, and starts the workflow again under the same id. The workflow reads the row, skips finished sections and continues the stage. Only the API starts workflows.
* A run still `pending` on an A-5 artefact is not covered by W-8 (LLD §13.3): the client's retry with the same idempotency key, or the orphan sweep, starts it.
* The Temporal cluster's backup and the retention of its history are the Workflow Engine team's (PL-8). The database's backup and rollback follow the API service's runbook.

**The drill (in staging).**
1. Start 10 documents of 20 sections or more, in different states: some in outline approval, some generating, one suspended on quota.
2. Simulate the loss: terminate every open workflow of the namespace, or point the workers at an empty namespace. Optionally restore the database from a backup taken a few minutes earlier.
3. Count the runs whose row is `generating`, `suspended` or `awaiting_outline_approval`. For each, restart it through W-8 (the API's bulk path, WO-4, covers many).
4. **Pass:**
   * every such run continues and reaches `complete` or its stated failure;
   * no section is written twice with different content (WB-8);
   * a gated run re-arms its gate from the row; one whose gate passed fails at once with `gate_expired`;
   * no readable text appears in the new histories;
   * the time from the loss to the last restart is recorded.
5. Record the numbers in the changelog, then update LLD §17.6 and `docs/lld-traceability.md` in the same change.

**Not covered.** Loss of the encryption key (`payload-codec-key-rotation.md`): histories written under it cannot be decoded, but the rows are intact, so the restart path above still works.
