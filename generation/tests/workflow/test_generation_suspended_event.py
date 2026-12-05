"""``GenerationSuspended`` (Notification's C-LLM-2): published by the engine's ``suspend_for_quota``.

The workers add no event code. These tests pin what the workflow must do so that exactly one event
leaves per suspension: call the edge once however many sections were refused, never on a freeze
pause, not on resume, and again for a second suspension. The fake engine publishes it where the
real one does (the suspend transaction); the real engine is covered in ``real_engine``.
"""

import asyncio

import pytest
from fake_engine import FakeDb
from harness import stack


def _suspended(db: FakeDb) -> int:
    return db.events.count("GenerationSuspended")


@pytest.mark.parametrize("phase", ["2", "facts", "coherence"])
async def test_a_quota_refusal_in_any_phase_publishes_one_event_and_resume_none(
    phase: str,
) -> None:
    db = FakeDb(behaviors={phase: ["quota"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        assert _suspended(db) == 1 and db.count("suspend_for_quota") == 1
        await s.resume(handle)
        assert (await handle.result())["status"] == "complete"
    assert _suspended(db) == 1  # resuming and completing published no second one


async def test_the_event_follows_the_state_write_and_precedes_completion() -> None:
    db = FakeDb(behaviors={"2": ["quota"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        await s.resume(handle)
        await handle.result()
    order = [
        e for e in db.events if e in ("suspended", "GenerationSuspended", "GenerationCompleted")
    ]
    assert order == ["suspended", "GenerationSuspended", "GenerationCompleted"]


async def test_two_refused_sections_still_suspend_once() -> None:
    """Both in-flight sections hit the quota; the parent calls the edge once, so one event."""
    db = FakeDb(behaviors={"2": ["quota"], "3": ["quota"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        assert db.count("suspend_for_quota") == 1 and _suspended(db) == 1
        await s.resume(handle)
        assert (await handle.result())["status"] == "complete"


async def test_a_second_quota_suspension_after_a_resume_publishes_a_second_event() -> None:
    db = FakeDb(behaviors={"2": ["quota", "quota"]})  # refused again on the retry after resume
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        assert _suspended(db) == 1
        await s.resume(handle)
        deadline = asyncio.get_running_loop().time() + 30
        while _suspended(db) < 2:
            assert asyncio.get_running_loop().time() < deadline, "no second suspension"
            await asyncio.sleep(0.1)
        await s.wait_status("suspended")
        await s.resume(handle)
        assert (await handle.result())["status"] == "complete"
    assert _suspended(db) == 2 and db.count("suspend_for_quota") == 2


async def test_a_suspension_that_times_out_has_one_suspended_and_one_failed_event() -> None:
    db = FakeDb(behaviors={"2": ["quota"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        result = await handle.result()  # no resume: 30 days pass on the test server's clock
    assert result["status"] == "failed" and result["failure_reason"] == "quota_exhausted"
    assert _suspended(db) == 1 and db.events.count("GenerationFailed") == 1
    assert db.events.index("GenerationSuspended") < db.events.index("GenerationFailed")


async def test_a_tenant_freeze_pause_is_not_a_quota_suspension_and_publishes_none() -> None:
    db = FakeDb(behaviors={"scope": ["ok", "freeze"]})
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        await asyncio.sleep(0.5)
        assert db.failure_reason == "tenant_suspended" and _suspended(db) == 0
        db.frozen = False
        await s.resume(handle)
        await handle.result()
    assert _suspended(db) == 0


async def test_a_run_that_never_hits_the_quota_publishes_none() -> None:
    db = FakeDb()
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        assert (await handle.result())["status"] == "complete"
    assert _suspended(db) == 0 and db.count("suspend_for_quota") == 0


async def test_a_suspend_call_on_a_run_that_is_not_generating_publishes_nothing() -> None:
    """The edge's own guard (the engine returns ``False``): the fake mirrors it."""
    db = FakeDb(status="failed", failure_reason="internal")
    from fake_engine import FakeEngineApi

    api = FakeEngineApi(db)
    async with api.scope(__import__("fake_engine").make_input()) as ctx:
        assert await api.suspend_for_quota(ctx) is False
    assert _suspended(db) == 0
