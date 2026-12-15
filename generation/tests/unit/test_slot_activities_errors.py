"""The slot activities never let a client error (it names the workflow id, so a tenant id) leave."""

import pytest
from llm_retrieval_generation_workers.activities.slots import SlotActivities
from llm_retrieval_generation_workers.types import SlotAcquire
from temporalio.exceptions import ApplicationError, TemporalError
from temporalio.service import RPCError, RPCStatusCode

TENANT = "tenant-secret-1"


class _Broken:
    async def start_update_with_start_workflow(self, *a: object, **k: object) -> None:
        raise RuntimeError(f"update on slots:llm-generation:{TENANT} failed")


async def test_a_client_error_leaves_as_a_fixed_retryable_error() -> None:
    req = SlotAcquire({"tenant_id": TENANT}, "llm-generation", "req-1")
    with pytest.raises(ApplicationError) as info:
        await SlotActivities(_Broken()).acquire_slot(req)  # type: ignore[arg-type]
    err = info.value
    assert err.type == "Internal" and not err.non_retryable
    assert TENANT not in str(err) and err.__cause__ is None  # no chained cause reaches history


@pytest.mark.parametrize("tenant", ["", "a b", "x" * 65, "../etc", None])
async def test_an_odd_tenant_id_is_refused_not_pooled_into_a_shared_bucket(tenant: object) -> None:
    req = SlotAcquire({"tenant_id": tenant}, "llm-generation", "req-1")
    for call in (SlotActivities(_Broken()).acquire_slot, SlotActivities(_Broken()).release_slot):
        with pytest.raises(ApplicationError) as info:
            await call(req)  # type: ignore[arg-type]
        assert info.value.type == "Internal" and info.value.non_retryable


class _Handle:
    def __init__(self, exc: Exception | None = None, found: bool = True) -> None:
        self._exc, self._found = exc, found

    async def execute_update(self, *a: object, **k: object) -> bool:
        if self._exc:
            raise self._exc
        return self._found


class _Client:
    def __init__(self, handle: _Handle) -> None:
        self._handle = handle

    def get_workflow_handle(self, _id: str) -> _Handle:
        return self._handle


def _release(handle: _Handle) -> object:
    req = SlotAcquire({"tenant_id": TENANT}, "llm-generation", "req-1")
    return SlotActivities(_Client(handle)).release_slot(req)  # type: ignore[arg-type]


async def test_a_failed_release_raises_a_retryable_error_so_temporal_retries() -> None:
    """OV-003: it used to answer ok=False and the lease of a finished section stayed to the reaper."""
    for exc in (
        RPCError(f"slots:llm-generation:{TENANT}", RPCStatusCode.DEADLINE_EXCEEDED, b""),
        TemporalError("boom"),
        RuntimeError(f"update on slots:llm-generation:{TENANT} failed"),
    ):
        with pytest.raises(ApplicationError) as info:
            await _release(_Handle(exc))  # type: ignore[misc]
        err = info.value
        assert err.type == "Internal" and not err.non_retryable
        assert TENANT not in str(err) and err.__cause__ is None


async def test_a_failed_slot_call_logs_the_rpc_status_not_the_text(monkeypatch) -> None:  # noqa: ANN001
    from llm_retrieval_generation_workers.activities import slots

    seen: list[tuple[str, dict[str, object]]] = []
    monkeypatch.setattr(slots.log, "warning", lambda event, **kw: seen.append((event, kw)))
    exc = RPCError(f"slots:llm-generation:{TENANT}", RPCStatusCode.DEADLINE_EXCEEDED, b"")
    with pytest.raises(ApplicationError):
        await _release(_Handle(exc))  # type: ignore[misc]
    assert seen == [
        (
            "slot_activity_failed",
            {
                "activity": "release_slot",
                "error_class": "RPCError",
                "rpc_status": "DEADLINE_EXCEEDED",
            },
        )
    ]
    assert TENANT not in str(seen)


async def test_a_missing_slots_entity_means_nothing_is_held() -> None:
    gone = RPCError("workflow not found", RPCStatusCode.NOT_FOUND, b"")
    assert (await _release(_Handle(gone))).ok is False  # type: ignore[misc, attr-defined]
    assert (await _release(_Handle(found=True))).ok is True  # type: ignore[misc, attr-defined]
