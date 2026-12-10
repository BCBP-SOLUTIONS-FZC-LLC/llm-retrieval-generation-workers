# A worker rollout

**When.** A new worker build (image tag) goes out. LLD §17.4. Nothing here has been run in a cluster.

**Before it goes out (CI and you).**
1. CI is green on the pull request: `make replay` (recorded histories still replay, WV-3) and the architecture and contract tests. A change that alters the commands a workflow issues has a patch marker in `versioning/patches.py` (WV-1).
2. The build id is the image tag. The tag also carries the engine tag it pins (`generation/pyproject.toml`); a new engine tag was re-recorded in `generation/tests/contract/engine_api_v1.json`.
3. The release notes (`CHANGELOG.md`) say what changed for runs in flight.

**Roll out.**
1. Apply the chart with the new `image.tag`. Each work queue is one Worker Deployment named for the queue, so each queue gets its own new version. Wait until every pod is Ready (`/ready` on the `ops` port).
2. Make the new build the current version of each queue's deployment (`temporal worker deployment set-current-version`, once per deployment). A new run starts on it; `GenerationWorkflow` and `TenantSlots` move to it at their next task (they auto-upgrade, LW-12).
3. `SectionWorkflow`, `ExtractionWorkflow` and the activities are **pinned**: the old build keeps polling until the sections pinned to it end. **Do not scale it to zero until its pinned workflows have drained.**

**Check.** No `UnrecordedFailure`; `llm_retrieval_generation_workers_run_deadline_total` and `llm_retrieval_generation_workers_poison_breaker_total` flat; no restart loop; no rise in workflow task failures; schedule-to-start latency unchanged. A rise in any of them: roll back (`worker-rollback.md`).

**Retire the old build** only when no workflow can still be pinned to it. The retention rule is `versioning.patches.retention_days()` (gate + suspension + run). A patch marker is removed only after that long.

**Do not.** Do not roll out and delete the previous build in the same step. Do not change a workflow's commands without a marker: the failure shows up on the workflow task, after the deploy (`non-determinism-after-deploy.md`).

**If the cluster has no Worker Deployments** (PL-6 open): the fallback is build-id sets with the same markers and the same drain-before-retire rule (LLD §17.4). That path has not been built or tried.
