"""WW-2: a long wait starts a fresh history when Temporal suggests it, and the run is not lost.

The gate waits 30 days and re-reads the row every hour, so its history grows until Temporal
suggests continuing as new. The new run rebuilds its state from the run's row (WW-1), so
nothing is carried but the input.
"""

from harness import stack


async def test_a_long_gate_continues_as_new_and_still_ends_the_same_way() -> None:
    async with stack() as s:
        handle, raw = await s.start()
        result = await handle.result()  # nobody approves: 30 days of hourly rechecks
        assert result["status"] == "failed" and result["failure_reason"] == "gate_expired"
        latest = await s.client.get_workflow_handle(raw["artefact_id"]).describe()
        assert latest.run_id != handle.first_execution_run_id  # it did continue as new
        assert s.db.failure_reason == "gate_expired"


async def test_a_continued_gate_still_takes_an_approval() -> None:
    async with stack() as s:
        handle, raw = await s.start()
        await s.wait_status("awaiting_outline_approval")
        # let enough hourly rechecks pass for the history to grow, then approve
        await s.env.sleep(20 * 24 * 3600)
        await s.approve(s.client.get_workflow_handle(raw["artefact_id"]))
        assert (await handle.result())["status"] == "complete"
