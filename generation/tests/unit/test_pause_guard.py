"""``run_activity`` and a tenant freeze: the row decides, and a failed read is not an answer."""

import pytest
from fake_engine import FakeDb, FakeEngineApi, ScopeRevoked, make_input
from llm_retrieval_generation_workers.activities._guard import run_activity
from temporalio.exceptions import ApplicationError

PAUSED = "paused"


class _Metrics:
    """The three counters the guard touches."""

    def activity(self, *_: object) -> None: ...
    def activity_failed(self, *_: object) -> None: ...
    def gone(self, *_: object) -> None: ...


async def _revoked(_ctx: object) -> str:
    raise ScopeRevoked


async def _run(db: FakeDb, *, pausable: bool = True) -> str:
    return await run_activity(
        FakeEngineApi(db),
        _Metrics(),
        "t",
        make_input(),
        _revoked,
        gone="gone",
        terminal="terminal",
        quota=PAUSED,
        pausable=pausable,
    )


async def test_a_frozen_row_makes_an_empty_scope_a_pause() -> None:
    db = FakeDb()
    db.freeze()
    assert await _run(db) == PAUSED


async def test_a_running_row_leaves_an_empty_scope_a_scope_revoked_failure() -> None:
    with pytest.raises(ApplicationError) as info:
        await _run(FakeDb(status="generating"))
    assert info.value.type == "ScopeRevoked" and info.value.non_retryable


async def test_a_quota_suspended_row_is_not_a_freeze() -> None:
    db = FakeDb(status="suspended", failure_reason="quota_exhausted")
    with pytest.raises(ApplicationError) as info:
        await _run(db)
    assert info.value.type == "ScopeRevoked"


async def test_an_activity_that_is_not_pausable_never_pauses() -> None:
    db = FakeDb()
    db.freeze()
    with pytest.raises(ApplicationError):
        await _run(db, pausable=False)


async def test_a_failed_row_read_is_a_retryable_store_failure_not_a_guess() -> None:
    db = FakeDb(status="generating")
    api = FakeEngineApi(db)

    async def down(_ctx: object) -> object:
        raise RuntimeError("database unreachable")

    api.run_state = down  # type: ignore[method-assign]
    with pytest.raises(ApplicationError) as info:
        await run_activity(
            api,
            _Metrics(),
            "t",
            make_input(),
            _revoked,
            gone="g",
            terminal="t",
            quota=PAUSED,
            pausable=True,
        )
    assert info.value.type == "StoreUnwritable" and not info.value.non_retryable
