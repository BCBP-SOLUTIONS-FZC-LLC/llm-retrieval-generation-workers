"""Load shedding by tier (LLD §12.4, LW-17): a standard queue slows while the Gateway keeps refusing
across many tenants, and recovers when it stops. Time is a fake clock; nothing sleeps."""

import asyncio
import inspect

import pytest
from llm_retrieval_generation_workers import shedding, worker
from llm_retrieval_generation_workers.activities import generation
from llm_retrieval_generation_workers.activities._guard import GATEWAY_ACTIVITIES
from llm_retrieval_generation_workers.config import Settings
from llm_retrieval_generation_workers.queues import Kind, Tier
from llm_retrieval_generation_workers.shedding import LoadShedder, SheddingSlotSupplier

WINDOW = 300


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def make(clock: Clock, **over: int) -> LoadShedder:
    args = {
        "base": 8,
        "threshold_percent": 25,
        "window_seconds": WINDOW,
        "min_tenants": 3,
        "min_calls": 20,
    }
    return LoadShedder(**{**args, **over}, clock=clock)  # type: ignore[arg-type]


def traffic(s: LoadShedder, *, ok: int, refused: int, tenants: int) -> None:
    for i in range(refused):
        s.record(f"t{i % tenants}", refused=True)
    for i in range(ok):
        s.record(f"t{i % tenants}", refused=False)  # the same tenants are served too


def test_no_pressure_is_full_speed() -> None:
    clock = Clock()
    s = make(clock)
    traffic(s, ok=100, refused=0, tenants=1)
    clock.now = WINDOW + 1
    assert (s.steps, s.limit()) == (0, 8)


def test_one_tenants_quota_is_not_a_capacity_problem() -> None:
    clock = Clock()
    s = make(clock)
    traffic(s, ok=10, refused=40, tenants=1)  # 80% refused, all one tenant
    clock.now = WINDOW + 1
    assert s.limit() == 8


def test_a_few_tenants_over_quota_among_many_are_not_a_capacity_problem() -> None:
    clock = Clock()
    s = make(clock)
    for i in range(30):
        s.record(f"quiet{i}", refused=False)  # thirty tenants served
    for i in range(10):
        s.record(
            f"over{i % 3}", refused=True
        )  # three of them refused: 25% of calls, 10% of tenants
    clock.now = WINDOW + 1
    assert s.limit() == 8


def test_too_few_calls_mean_nothing() -> None:
    clock = Clock()
    s = make(clock)
    traffic(s, ok=0, refused=5, tenants=5)  # all refused, but 5 calls
    clock.now = WINDOW + 1
    assert s.limit() == 8


def window(clock: Clock, s: LoadShedder, **mix: int) -> None:
    """One window of steady traffic: it arrives mid-window, then the window ends."""
    clock.now += WINDOW * 0.6
    traffic(s, **mix)  # type: ignore[arg-type]
    clock.now += WINDOW * 0.6


def test_refusals_across_tenants_slow_the_queue_a_step_a_window_down_to_one_slot() -> None:
    clock = Clock()
    s = make(clock)
    seen = []
    for _ in range(6):
        window(clock, s, ok=20, refused=20, tenants=5)  # 50% refused, 5 tenants: sustained
        seen.append(s.limit())
    assert seen[:3] == [6, 4, 2]  # 2 slots a step (base 8 // 4)
    assert min(seen) == 1 and seen[-1] == 1  # never zero: a start is never rejected


def test_the_queue_recovers_a_step_at_a_time_once_the_refusals_stop() -> None:
    clock = Clock()
    s = make(clock)
    for _ in range(3):
        window(clock, s, ok=20, refused=20, tenants=5)
    slowed = s.steps
    assert slowed >= 2
    seen = [slowed]
    for _ in range(slowed + 2):
        window(clock, s, ok=30, refused=0, tenants=1)
        seen.append(s.steps)
    # a window is judged when the next call arrives, so the last slow-down can land late: one step
    # at a time either way, and the queue ends at full speed
    assert all(abs(a - b) <= 1 for a, b in zip(seen, seen[1:], strict=False))
    assert seen[-1] == 0 and s.limit() == 8


async def test_the_supplier_hands_out_no_more_slots_than_the_limit() -> None:
    clock = Clock()
    s = make(clock, base=2, min_calls=1, min_tenants=1)
    supplier = SheddingSlotSupplier(s, poll_seconds=0.01)
    a = await supplier.reserve_slot(None)  # type: ignore[arg-type]
    b = await supplier.reserve_slot(None)  # type: ignore[arg-type]
    assert supplier.try_reserve_slot(None) is None  # type: ignore[arg-type]
    third = asyncio.create_task(supplier.reserve_slot(None))  # type: ignore[arg-type]
    await asyncio.sleep(0.05)
    assert not third.done()  # waits, does not fail
    supplier.release_slot(type("R", (), {"permit": a, "slot_info": None})())  # type: ignore[arg-type]
    await asyncio.wait_for(third, 1)
    assert b is not None


async def test_a_lowered_limit_stops_new_slots_but_never_below_one() -> None:
    clock = Clock()
    s = make(clock, base=4, min_calls=1, min_tenants=1)
    supplier = SheddingSlotSupplier(s, poll_seconds=0.01)
    for _ in range(5):
        s.record("t", refused=True)
        clock.now += WINDOW + 1
        s.record("t", refused=True)
    assert s.limit() == 1
    await supplier.reserve_slot(None)  # type: ignore[arg-type]
    assert supplier.try_reserve_slot(None) is None  # type: ignore[arg-type]


def test_the_guard_counts_exactly_the_model_calling_activities() -> None:
    """``GATEWAY_ACTIVITIES`` names real activities, and none of the control or write ones."""
    defined = {
        getattr(m, "__temporal_activity_definition").name
        for _, m in inspect.getmembers(generation.GenerationActivities)
        if hasattr(m, "__temporal_activity_definition")
    }
    assert GATEWAY_ACTIVITIES <= defined
    assert not GATEWAY_ACTIVITIES & {"run_state", "check_scope", "begin_stage", "fail_run"}


def settings(tier: Tier) -> Settings:
    return Settings(worker_kind=Kind.GENERATION, worker_tier=tier)  # type: ignore[call-arg]


@pytest.fixture(autouse=True)
def _clean() -> None:
    shedding.install(None)
    yield
    shedding.install(None)


def test_only_a_standard_queue_sheds_load() -> None:
    standard = worker._slots(settings(Tier.STANDARD))
    assert set(standard) == {"tuner"} and shedding._active is not None
    shedding.install(None)
    for tier in (Tier.ENTERPRISE, Tier.STRICT):
        fixed = worker._slots(settings(tier))
        assert set(fixed) == {"max_concurrent_activities", "max_concurrent_workflow_tasks"}
        assert shedding._active is None  # their slots never move


def test_recording_without_a_shedder_does_nothing() -> None:
    shedding.record("t", refused=True)  # no error: an enterprise or strict queue has none
