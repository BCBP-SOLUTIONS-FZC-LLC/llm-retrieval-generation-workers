"""Failure injection and load, on the fake engine: what the runbooks say happens, as tests.

* A write that fails for a while and then recovers does not lose the run (database outage).
* A terminal write that fails for a while and then recovers is recorded, not ``UnrecordedFailure``.
* A worker that dies in the middle of a section: a new worker finishes the run.
* Many documents at once: the per-tenant bound holds, every run ends, and the slots are free after.
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fake_engine import FakeDb, FakeEngineApi, make_input
from harness import QUEUE, local_stack, slots, stack
from llm_retrieval_generation_workers import tuning
from llm_retrieval_generation_workers.activities.build import build_activities
from llm_retrieval_generation_workers.queues import control_queue
from llm_retrieval_generation_workers.types import SlotRequest
from llm_retrieval_generation_workers.workflows import WORKFLOWS, TenantSlots
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker


async def test_a_stage_write_that_fails_for_a_while_and_recovers_does_not_lose_the_run() -> None:
    async with stack(FakeDb()) as s:
        real, calls = s.api.begin_stage, {"n": 0}

        async def flaky(ctx, stage):  # noqa: ANN001, ANN202
            calls["n"] += 1
            if calls["n"] <= 3:  # the database is down for the first three tries, then back
                raise RuntimeError("database unreachable")
            return await real(ctx, stage)

        s.api.begin_stage = flaky  # type: ignore[method-assign]
        handle, _ = await s.start(outline_gate=False)
        assert (await handle.result())["status"] == "complete"
        assert calls["n"] > 3


async def test_a_terminal_write_that_recovers_is_recorded_not_lost() -> None:
    db = FakeDb(
        behaviors={"1": ["inference"] * 3}
    )  # the foundation section fails: the run must fail
    async with stack(db) as s:
        real, calls = s.api.fail_run, {"n": 0}

        async def flaky(ctx, reason, stage):  # noqa: ANN001, ANN202
            calls["n"] += 1
            if (
                calls["n"] <= 4
            ):  # unreachable for the first four tries (minutes of backoff, skipped)
                raise RuntimeError("database unreachable")
            return await real(ctx, reason, stage)

        s.api.fail_run = flaky  # type: ignore[method-assign]
        handle, _ = await s.start(outline_gate=False)
        result = await handle.result()  # not UnrecordedFailure: the retries outlast the outage
        assert result["status"] == "failed" and db.status == "failed"
        assert db.count("fail_run") == 1 and calls["n"] == 5


@asynccontextmanager
async def _workers(env: WorkflowEnvironment, api: FakeEngineApi) -> AsyncIterator[None]:
    """One generation worker and its control worker, as ``harness`` builds them."""
    work, control = build_activities(api, env.client)
    async with (
        Worker(
            env.client,
            task_queue=QUEUE,
            workflows=WORKFLOWS,
            activities=work,
            max_concurrent_activities=8,
            max_cached_workflows=0,  # no sticky queue: the dead worker's cache cannot hold a task
        ),
        Worker(
            env.client,
            task_queue=control_queue(QUEUE),
            activities=control,
            max_concurrent_activities=16,
        ),
    ):
        yield


async def test_a_worker_that_dies_in_a_section_is_replaced_and_the_run_finishes() -> None:
    db = FakeDb(call_delay=1.0)
    api = FakeEngineApi(db)
    env = await WorkflowEnvironment.start_time_skipping()
    try:
        handle = await env.client.start_workflow(
            "GenerationWorkflow",
            make_input(outline_gate=False),
            id="restart-1",
            task_queue=QUEUE,
        )
        async with _workers(env, api):
            async with asyncio.timeout(30):
                while db.active == 0:  # a model call is in flight: the worker is in a section
                    await asyncio.sleep(0.02)
        # the first worker pair is gone mid-section (its activity was cancelled with it)
        async with _workers(env, api):
            result = await asyncio.wait_for(handle.result(), 120)
        assert result["status"] == "complete"
        assert all(x["state"] == "complete" for x in db.sections)
    finally:
        await env.shutdown()


async def test_many_documents_at_once_keep_the_bounds_and_free_the_slots(monkeypatch) -> None:  # noqa: ANN001
    """On the real clock (a dev server): the test server's skipped time turns every wait into churn.

    The polls are shortened (1 s) so the contention resolves quickly; the bounds are the real ones.
    """
    monkeypatch.setattr(tuning, "ACQUIRE_POLL_SECONDS", 1)
    monkeypatch.setattr(tuning, "ACQUIRE_BACKOFF_MAX_SECONDS", 1)
    sections = [(str(i), "scope", False) for i in range(1, 9)]
    db = FakeDb(
        call_delay=0.3, skeleton=[("0", "intro", True), *sections]
    )  # a slow runner still overlaps
    async with local_stack(db) as s:
        documents = 6
        handles = [(await s.start(outline_gate=False))[0] for _ in range(documents)]
        results = await asyncio.wait_for(asyncio.gather(*(h.result() for h in handles)), 120)
        assert [r["status"] for r in results] == ["complete"] * documents  # none stuck or lost
        # the fake keeps one run, so its peak is the concurrency of one tenant's model calls
        assert tuning.FANOUT_MAX_PER_DOCUMENT < db.peak <= tuning.FANOUT_MAX_PER_TENANT
        # every lease was released: the tenant's slots are free for a new request
        handle, acquire = await slots(s, "t-after", limit=tuning.FANOUT_MAX_PER_TENANT)
        first = await acquire("probe")
        assert (await asyncio.wait_for(first.result(), 30)).granted
        await handle.execute_update(TenantSlots.release, SlotRequest("probe"))
        await handle.terminate()
