"""Small edges that no larger test reaches: settings checks, bad inputs and fall-backs."""

import asyncio
import re
from types import SimpleNamespace
from typing import Any

import pytest
from fake_engine import FakeDb, FakeEngineApi
from llm_retrieval_generation_workers import tuning, worker
from llm_retrieval_generation_workers.activities import engine_api
from llm_retrieval_generation_workers.activities._guard import code_for
from llm_retrieval_generation_workers.activities.slots import SlotActivities
from llm_retrieval_generation_workers.codec.payload_codec import StaticKeyProvider
from llm_retrieval_generation_workers.config import Settings
from llm_retrieval_generation_workers.observability import app_metrics as am
from llm_retrieval_generation_workers.operator.commands import Operator, list_live_runs
from llm_retrieval_generation_workers.queues import Tier, tier_of_queue
from llm_retrieval_generation_workers.types import SlotAcquire
from prometheus_client import generate_latest
from pydantic import ValidationError
from temporalio.service import RPCError, RPCStatusCode


def make(**kw: object) -> Settings:
    return Settings(worker_kind="generation", worker_tier="standard", **kw)  # type: ignore[arg-type]


# -- settings: every cross-check refuses a bad combination ------------------------------------------
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("ACTIVITY_START_TO_CLOSE_SECONDS", 1),  # not above twice the heartbeat
        ("TENANT_SLOT_LEASE_SECONDS", 1),  # does not cover every attempt of a section
        ("FANOUT_MAX_PER_DOCUMENT", 999),  # above the per-tenant bound
        ("POISON_THRESHOLD_PERCENT", 0),
        ("WAIT_RECONCILE_SECONDS", 86_401),
    ],
)
def test_a_tuning_value_that_breaks_a_cross_check_is_refused(
    monkeypatch: pytest.MonkeyPatch, name: str, value: int
) -> None:
    monkeypatch.setattr(tuning, name, value)
    with pytest.raises(ValidationError):
        make()


def test_the_shutdown_grace_must_cover_one_activity() -> None:
    with pytest.raises(ValidationError):
        make(worker_shutdown_grace_seconds=1)


def test_the_tenant_bound_must_not_exceed_the_global_bound() -> None:
    with pytest.raises(ValidationError):
        make(fanout_max_global=1)


# -- queues, codec keys, error classes -------------------------------------------------------------
def test_the_tier_of_a_queue_name() -> None:
    assert tier_of_queue("llm-extraction-strict-control") is Tier.STRICT
    assert tier_of_queue("llm-generation-enterprise") is Tier.ENTERPRISE
    assert tier_of_queue("llm-generation") is Tier.STANDARD


def test_the_current_key_must_exist() -> None:
    with pytest.raises(KeyError):
        StaticKeyProvider({"a": b"k" * 32}, "missing")


def test_a_database_driver_error_is_a_retryable_store_failure() -> None:
    boom = type("PostgresError", (Exception,), {"__module__": "asyncpg.exceptions"})
    assert code_for(FakeEngineApi(FakeDb()), boom()) == ("StoreUnwritable", False)  # type: ignore[arg-type]


# -- slot activities: a timeout is "not granted", a cancel passes through ---------------------------
class _Raises:
    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    async def start_update_with_start_workflow(self, *a: object, **k: object) -> None:
        raise self.exc


async def test_a_slot_wait_that_times_out_answers_not_granted() -> None:
    req = SlotAcquire({"tenant_id": "t-1"}, "llm-generation", "req-1")
    lease = await SlotActivities(_Raises(TimeoutError())).acquire_slot(req)  # type: ignore[arg-type]
    assert lease.granted is False


async def test_a_cancelled_slot_wait_is_not_swallowed() -> None:
    req = SlotAcquire({"tenant_id": "t-1"}, "llm-generation", "req-1")
    with pytest.raises(asyncio.CancelledError):
        await SlotActivities(_Raises(asyncio.CancelledError())).acquire_slot(req)  # type: ignore[arg-type]


# -- operator listing: unregistered search attributes fall back to nothing --------------------------
class _NoAttributes:
    def list_workflows(self, *a: object, **k: object) -> Any:
        raise RPCError("unregistered search attribute", RPCStatusCode.INVALID_ARGUMENT, b"")


class _Lists:
    def list_workflows(self, query: str, limit: int) -> Any:
        async def gen() -> Any:
            wf = SimpleNamespace(id="w-1", workflow_type="GenerationWorkflow", status=None)
            yield wf

        self.query = query
        return gen()


async def test_listing_returns_the_live_runs_and_names_them_in_the_audit_record() -> None:
    client = _Lists()
    rows, audit = await list_live_runs(client, Operator("op", "T-1"), kind="document")  # type: ignore[arg-type]
    assert [(r.workflow_id, r.status) for r in rows] == [("w-1", "UNKNOWN")]
    assert "RunKind = 'document'" in client.query and audit.workflow_ids == ("w-1",)


async def test_listing_without_registered_attributes_returns_nothing() -> None:
    rows, audit = await list_live_runs(_NoAttributes(), Operator("op", "T-1"), tenant_id="t-1")  # type: ignore[arg-type]
    assert rows == [] and audit.command


# -- entry point and engine build -------------------------------------------------------------------
def test_main_runs_the_worker_with_the_environment_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[object] = []

    async def fake_run(settings: object) -> None:
        seen.append(settings)

    monkeypatch.setattr(worker, "run", fake_run)
    monkeypatch.setattr(worker, "Settings", lambda: "settings")
    worker.main()
    assert seen == ["settings"]


async def test_the_engine_is_built_with_its_metrics_off(monkeypatch: pytest.MonkeyPatch) -> None:
    got: dict[str, Any] = {}

    async def fake_build(settings: Any) -> Any:
        got["metrics"] = settings.enable_metrics
        return SimpleNamespace(services="services")

    monkeypatch.setattr(engine_api.engine, "build_engine", fake_build)
    api, built = await engine_api.build_rag_engine()
    assert got == {"metrics": False} and built.services == "services" and api.services == "services"


# -- the certificate gauge reads the file at each scrape --------------------------------------------
def test_an_unreadable_certificate_reads_as_zero_seconds(app_registry, tmp_path) -> None:  # noqa: ANN001
    metrics = am.app_metrics()
    metrics.watch_certificate(str(tmp_path / "missing.crt"))
    metrics.watch_certificate(str(tmp_path / "again.crt"))  # a second call registers nothing
    text = generate_latest(app_registry).decode()
    assert re.search(
        r"^llm_retrieval_generation_workers_client_certificate_expiry_seconds\{.*\} 0\.0$",
        text,
        re.M,
    )


# -- workflow helpers --------------------------------------------------------------------------------
def test_a_timestamp_with_no_zone_is_read_as_utc_and_an_empty_one_as_none() -> None:
    from llm_retrieval_generation_workers.workflows._common import error_type, parse_time

    assert parse_time(None) is None and parse_time("") is None
    assert parse_time("2026-11-30T10:00:00").tzinfo is not None  # type: ignore[union-attr]
    assert error_type(RuntimeError("no application error in the chain")) == "Internal"


def test_a_signal_payload_with_a_bad_version_counts_as_none() -> None:
    from llm_retrieval_generation_workers.workflows.generation_workflow import _version

    assert _version({"outline_version": 3}) == 3
    assert _version({"outline_version": "x"}) == -1 and _version({"outline_version": None}) == -1


def test_the_base_run_has_no_pending_signal() -> None:
    from llm_retrieval_generation_workers.workflows._common import RunWorkflowBase

    assert RunWorkflowBase()._pending() is False
