# A quiet async run

**What you see.** An asynchronous run shows no progress for longer than `QUIET_ASYNC_RUN_SECONDS`; the API's sweep job exits 2. Exit 2 means that **any** sweep raised an alert, not only the quiet-runs one, so read which sweep alerted (exit 1 is a failure of the job, 64 an unknown sweep name). Also `llm_retrieval_generation_workers_run_deadline_total` for a run that passed the 6-hour deadline (`RUN_MAX_SECONDS`).

**Check and do.**
1. The sweep lists the run. Look at its workflow: is it open, waiting on a signal, suspended, or retrying an activity?
2. A run past its deadline is failed by the workflow itself; a quiet one with no workflow is a lost workflow (`lost-workflow.md`), which an operator restarts by hand: the quiet-runs sweep only alerts, it restarts nothing.
3. A draining pod leaves its workflow RUNNING for another pod to continue: that is normal during a rollout, not a fault.

**Do not.** Restart through the API, never by editing rows.
