"""What IAM and the Domain Profile Service say (engine 1.3.x) and what the run does about it.

``TenantAccessSuspended`` can arrive while the run's row still says ``generating``: IAM's cache
lives up to 330 s, before a freeze and again after a reactivation. The step waits it out with a
backoff (``tuning.TENANT_ACCESS_GRACE_SECONDS``), then the run fails ``tenant_suspended``. The other
errors end the run at once (terminal) or are retried by the activity policy (outage).
"""

from fake_engine import FakeDb
from harness import stack
from llm_retrieval_generation_workers import tuning


async def _end(db: FakeDb) -> dict[str, object]:
    async with stack(db) as s:
        handle, _ = await s.start(outline_gate=False)
        result: dict[str, object] = await handle.result()
        return result


async def test_a_stale_suspended_answer_at_the_start_is_waited_out() -> None:
    db = FakeDb(behaviors={"scope": ["iam_suspended", "iam_suspended"]})  # the 3rd answer is ok
    result = await _end(db)
    assert result["status"] == "complete"
    assert db.count("fail_run") == 0 and db.count("reresolve") >= 3


async def test_a_stale_suspended_answer_in_a_section_is_waited_out() -> None:
    db = FakeDb(behaviors={"scope": ["ok", "iam_suspended"]})  # the first section is told, then ok
    result = await _end(db)
    assert result["status"] == "complete" and db.count("fail_run") == 0


async def test_a_suspended_answer_that_never_clears_fails_the_run_tenant_suspended() -> None:
    db = FakeDb(behaviors={"scope": ["iam_suspended"] * 200})
    result = await _end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "tenant_suspended"
    assert db.failure_reason == "tenant_suspended"
    # asked again with a growing gap, not in a tight loop: far fewer asks than seconds in the bound
    assert 3 < db.count("reresolve") < tuning.TENANT_ACCESS_GRACE_SECONDS // 10


async def test_a_suspended_answer_that_never_clears_in_a_section_fails_the_run() -> None:
    db = FakeDb(behaviors={"scope": ["ok"] + ["iam_suspended"] * 200})
    result = await _end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "tenant_suspended"


async def test_an_inactive_tenant_ends_the_run_at_once() -> None:
    db = FakeDb(behaviors={"scope": ["inactive"]})
    result = await _end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "scope_revoked"
    assert db.count("reresolve") == 1  # not retried


async def test_a_read_only_tenant_ends_the_run_at_once() -> None:
    db = FakeDb(behaviors={"scope": ["read_only"]})
    result = await _end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "scope_revoked"
    assert db.count("reresolve") == 1


async def test_iam_refusing_us_is_a_fault_and_is_not_retried() -> None:
    db = FakeDb(behaviors={"scope": ["iam_refused"]})
    result = await _end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "internal"
    assert db.count("reresolve") == 1


async def test_an_iam_outage_is_retried_and_never_read_as_not_a_member() -> None:
    db = FakeDb(behaviors={"scope": ["iam_unavailable", "iam_unavailable"]})
    result = await _end(db)
    assert result["status"] == "complete"  # the third attempt answered
    assert db.count("reresolve") >= 3 and db.count("fail_run") == 0


async def test_a_profile_outage_is_retried_never_a_default_profile() -> None:
    db = FakeDb(behaviors={"pack": ["profile_unavailable", "profile_unavailable"]})
    result = await _end(db)
    assert result["status"] == "complete" and db.count("fail_run") == 0


async def test_a_missing_profile_version_is_terminal_and_not_retried() -> None:
    db = FakeDb(behaviors={"pack": ["profile_missing"]})
    result = await _end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "internal"
    assert db.count("load_pack") == 1


async def _extract_end(db: FakeDb) -> dict[str, object]:
    from uuid import uuid4

    from fake_engine import make_input

    async with stack(db, queue="llm-extraction") as s:
        h = await s.client.start_workflow(
            "ExtractionWorkflow",
            make_input(kind="extraction", outline_gate=False),
            id=str(uuid4()),
            task_queue="llm-extraction",
        )
        result: dict[str, object] = await h.result()
        return result


async def test_a_stale_suspended_answer_in_an_extraction_is_waited_out() -> None:
    db = FakeDb(behaviors={"scope": ["iam_suspended", "iam_suspended"]})
    result = await _extract_end(db)
    assert result["status"] == "complete" and db.count("fail_run") == 0


async def test_an_extraction_suspended_answer_that_never_clears_fails_tenant_suspended() -> None:
    db = FakeDb(behaviors={"scope": ["iam_suspended"] * 200})
    result = await _extract_end(db)
    assert result["status"] == "failed" and result["failure_reason"] == "tenant_suspended"
