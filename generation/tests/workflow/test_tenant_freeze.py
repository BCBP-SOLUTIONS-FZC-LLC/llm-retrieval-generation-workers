"""A tenant freeze pauses a run instead of ending it (H-4; ``docs/freeze-pause-proposal.md``).

The API side commits the run's row ``suspended``/``tenant_suspended`` first and freezes the
collections second, so a re-resolution then finds an empty scope. The activity reads the row: a
suspended-by-freeze row is a suspension (a result, like a quota refusal), anything else is
``scope_revoked``. The row is the truth (WW-1); the workers add no signal.
"""

import asyncio

from fake_engine import FakeDb
from harness import stack


async def test_a_freeze_pauses_the_run_and_a_resume_continues_it() -> None:
    db = FakeDb(behaviors={"scope": ["ok", "freeze"]})  # the 2nd re-resolution finds the freeze
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        await asyncio.sleep(0.5)  # the workflow is waiting, not failing
        assert db.failure_reason == "tenant_suspended" and not db.terminal
        assert (await handle.describe()).status.name == "RUNNING"
        assert db.count("fail_run") == 0
        db.frozen = False  # reactivation: the API re-resolves, sets the row, then raises resume
        await s.resume(handle)
        assert (await handle.result())["status"] == "complete"
        assert db.failure_reason is None and db.count("fail_run") == 0


async def test_a_pause_does_not_overwrite_the_freeze_reason_with_a_quota_one() -> None:
    db = FakeDb(behaviors={"scope": ["ok", "freeze"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        await asyncio.sleep(0.5)
        assert db.failure_reason == "tenant_suspended"  # not quota_exhausted
        assert (
            db.count("suspend_for_quota") == 0
        )  # the engine edge is not called: already suspended
        db.frozen = False
        await s.resume(handle)
        await handle.result()


async def test_a_freeze_longer_than_30_days_fails_the_run_tenant_suspended() -> None:
    db = FakeDb(behaviors={"scope": ["ok", "freeze"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        result = await handle.result()  # no resume: 30 days pass on the test server's clock
        assert result["status"] == "failed" and result["failure_reason"] == "tenant_suspended"
        assert db.failed_from == "suspended" and db.failure_reason == "tenant_suspended"


async def test_an_empty_scope_with_a_running_row_still_ends_scope_revoked() -> None:
    db = FakeDb(behaviors={"scope": ["ok", "scope"]})  # a revoked grant, not a freeze
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        result = await handle.result()
        assert result["status"] == "failed" and result["failure_reason"] == "scope_revoked"


async def test_an_extraction_run_paused_for_a_freeze_waits_and_resumes() -> None:
    """The API pauses every `generating` run, extraction included (sibling `freeze.py`)."""
    from uuid import uuid4

    from fake_engine import make_input

    db = FakeDb(behaviors={"scope": ["freeze"]})
    async with stack(db, queue="llm-extraction") as s:
        h = await s.client.start_workflow(
            "ExtractionWorkflow",
            make_input(kind="extraction", outline_gate=False),
            id=str(uuid4()),
            task_queue="llm-extraction",
        )
        await s.wait_status("suspended")
        await asyncio.sleep(0.5)
        assert db.failure_reason == "tenant_suspended" and db.count("fail_run") == 0
        assert db.count("suspend_for_quota") == 0  # the row was the pause, not a quota
        db.frozen = False
        await s.resume(h)
        assert (await h.result())["status"] == "complete"
