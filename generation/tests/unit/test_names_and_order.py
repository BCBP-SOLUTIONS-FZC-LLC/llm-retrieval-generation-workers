"""Names never change (WV-2), cancellation is not an error (WA-15), re-resolve comes first (WA-2)."""

import asyncio

import pytest
from fake_engine import FakeDb, FakeEngineApi, make_input
from llm_models import workers as w
from llm_retrieval_generation_workers.activities.generation import GenerationActivities
from llm_retrieval_generation_workers.types import FactsRequest, RunRequest
from llm_retrieval_generation_workers.workflows import (
    ExtractionWorkflow,
    GenerationWorkflow,
    SectionWorkflow,
)
from temporalio import workflow
from temporalio.testing import ActivityEnvironment


def test_workflow_signal_and_activity_names_are_the_published_ones() -> None:
    names = {
        GenerationWorkflow: w.WORKFLOW_GENERATION,
        SectionWorkflow: w.WORKFLOW_SECTION,
        ExtractionWorkflow: w.WORKFLOW_EXTRACTION,
    }
    for cls, name in names.items():
        assert workflow._Definition.must_from_class(cls).name == name
    signals = set(workflow._Definition.must_from_class(GenerationWorkflow).signals)
    assert {w.SIGNAL_APPROVE, w.SIGNAL_REVISE, w.SIGNAL_CANCEL, w.SIGNAL_RESUME} <= signals
    activities = {
        getattr(m, "__temporal_activity_definition").name
        for n in dir(GenerationActivities)
        if hasattr(m := getattr(GenerationActivities, n), "__temporal_activity_definition")
    }
    assert {
        "outline", "write_section", "capture_facts", "coherence_pass", "run_extraction",
        "run_state", "check_scope", "begin_stage", "fail_run",
    } <= activities  # fmt: skip


async def test_a_cancelled_activity_is_not_turned_into_a_failure() -> None:
    db = FakeDb(status="generating")
    api = FakeEngineApi(db)

    async def hang(ctx):  # noqa: ANN001, ANN202
        await asyncio.sleep(60)

    api.reresolve = hang  # type: ignore[method-assign]
    task = asyncio.ensure_future(
        ActivityEnvironment().run(
            GenerationActivities(api).run_extraction, RunRequest(make_input())
        )
    )
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_scope_is_re_resolved_before_any_read() -> None:
    db = FakeDb(status="generating")
    db.add_sections([("1", "intro", True), ("2", "scope", False)])
    for s in db.sections:
        s.update(state="complete", version=True)
    raw = make_input(outline_gate=False)
    acts = GenerationActivities(FakeEngineApi(db))
    await ActivityEnvironment().run(acts.coherence_pass, RunRequest(raw))
    await ActivityEnvironment().run(acts.capture_facts, FactsRequest(raw, (db.sections[0]["id"],)))
    order = list(db.calls)
    assert order.index("reresolve") < min(
        i for i, n in enumerate(order) if n.startswith("call_model")
    )
