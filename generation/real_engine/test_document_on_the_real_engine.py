"""A whole document through Temporal, over the REAL engine's writes, real Postgres and real S3.

``GenerationWorkflow`` runs from the first stage to ``complete`` on a Temporal dev server (real clock):
the outline, three sections as child workflows, the facts, the coherence pass, the document version and
the completion, each written by the engine's own functions as the non-superuser ``rag_activity`` login
under RLS. The artefact text is in the S3 emulator, the events are in the outbox.

**What stands in, and why.** Two things need a service this harness cannot run, and each is replaced at the
workers' own port (``RagEngineApi``), never inside the engine:

* the model (``call_model``) and the verifier (``verify``): the Gateway's drafting and judging. The text is
  fixed; the verification result is the engine's own ``VerificationResult`` type, so the engine's write path
  validates it.
* the Gateway's HTTP interface for what retrieval needs (embeddings, rerank, tokenize, the query refiner's chat
  call) is a small stub (``infra.GatewayStub``); the engine's own client calls it.

**Real, not stubbed:** scope (``reresolve``) is the engine's resolver over seeded ``collections`` and
``index_generations`` rows and an IAM membership stub; retrieval (``retrieve``) is the engine's pipeline over
a real Qdrant (cluster mode, custom sharding) and Ingestion's chunk table, seeded by ``seeding.seed_corpus``;
each section's ``retrieval_sets`` and ``retrieval_set_chunks`` rows are the engine's own.

Everything else is real too: the pack (Tender stub over HTTP, the engine's resolver and codec), the prompt
composer, the section graph, every write, the outbox, the object store.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from decimal import Decimal
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
import rag.engine as engine
from conftest import Stack
from llm_retrieval_generation_workers.activities.build import build_activities
from llm_retrieval_generation_workers.activities.engine_api import RagEngineApi
from llm_retrieval_generation_workers.queues import control_queue
from llm_retrieval_generation_workers.versioning.deployment import deployment_config
from llm_retrieval_generation_workers.workflows import WORKFLOWS
from rag.application.verification.verify import ClaimResult, VerificationResult
from rag.domain.shared.enums import ClaimOutcome, CompletenessVerdict, EvidenceTier
from rag.domain.verification.completeness import Completeness
from rag.domain.verification.scoring import Disposition
from seeding import seed_corpus
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from test_adapter_on_the_real_engine import events, row, seed_run
from test_workflow_on_the_real_engine import BUILD_ID, QUEUE, _make_current

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="module")]

DRAFT = "The contractor shall deliver the works in 18 months. Contract value is 100."


class HybridApi(RagEngineApi):
    """The real engine, except the model and the verifier (see the module docstring)."""

    refuse_quota = False
    """When set, a drafting call is refused for quota, as the Gateway's ``429`` would be."""

    async def call_model(
        self,
        ctx: Any,
        task: str,
        prompt: Any,
        *,
        section_ref: str,
        attempt: int,
        deadline_seconds: float,
    ) -> Any:
        if task == "extract":
            state = await self.run_state(ctx)
            ids = [s.section_id for s in state.section_refs]
            if section_ref == "facts":
                text = json.dumps(
                    {"facts": [{"key": "contract_value", "value": "100", "section": ids[0]}]}
                )
            else:  # the coherence pass: every written section states the same value
                text = json.dumps({"values": {i: {"contract_value": "100"} for i in ids}})
        else:
            if self.refuse_quota:
                raise engine.QuotaRefused
            text = DRAFT
        return SimpleNamespace(
            text=text, model="mp-1", serving_tier="primary", prompt_tokens=10, completion_tokens=20
        )

    async def verify(
        self,
        ctx: Any,
        request: Any,
        *,
        prompt: Any,
        deadline_seconds: float,
        section_ref: str,
        attempt: int,
    ) -> Any:
        return VerificationResult(
            claims=(ClaimResult(1, ClaimOutcome.SUPPORTED, ("v1:1",), (), 1),),
            supported=1,
            unsupported=0,
            miscited=0,
            gaps=0,
            tiers_run=(1,),
            score=Decimal("1.000"),
            tier=EvidenceTier.SUPPORTED,
            completeness=Completeness(CompletenessVerdict.COMPLETE, 1, 1, ()),
            disposition=Disposition.SURFACE_FLAGGED,
            judge_model_profile_id="judge-small",
        )


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def hybrid(scoped_api: RagEngineApi) -> AsyncIterator[HybridApi]:
    yield HybridApi(scoped_api.services)


async def seed_document_run(stack: Stack, tenant: UUID) -> tuple[dict[str, Any], UUID, UUID]:
    """An ungated run, and the corpus (collection, generation, chunks, vectors) its scope resolves to."""
    winput, run_id, art = await seed_run(stack, tenant)
    await seed_corpus(stack, tenant, UUID(str(winput["tender_id"])))
    return winput, run_id, art


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def temporal(hybrid: HybridApi) -> AsyncIterator[Client]:
    env = await WorkflowEnvironment.start_local()
    work, control = build_activities(hybrid, env.client)
    extra = {"deployment_config": deployment_config(QUEUE, BUILD_ID)}
    try:
        async with (
            Worker(
                env.client,
                task_queue=QUEUE,
                workflows=WORKFLOWS,
                activities=work,
                max_concurrent_activities=8,
                **extra,
            ),
            Worker(
                env.client,
                task_queue=control_queue(QUEUE),
                activities=control,
                max_concurrent_activities=16,
                **extra,
            ),
        ):
            await _make_current(env.client)
            yield env.client
    finally:
        await env.shutdown()


async def test_d1_a_document_runs_from_the_outline_to_complete_on_real_writes(
    stack: Stack, temporal: Client
) -> None:
    """The whole path. The run row, the sections, the facts, the document version, the artefact and the
    outbox all say ``complete`` and agree with the workflow's result."""
    tenant = uuid4()
    winput, run_id, art = await seed_document_run(stack, tenant)  # ungated: no approval wait
    handle = await temporal.start_workflow(
        "GenerationWorkflow", winput, id=f"doc-{art}", task_queue=QUEUE
    )
    result = await asyncio.wait_for(handle.result(), 180)
    assert result["status"] == "complete", result

    stored = await row(
        stack,
        "SELECT status::text, failure_reason::text FROM generation_runs WHERE id = $1",
        run_id,
    )
    assert stored is not None and (stored["status"], stored["failure_reason"]) == ("complete", None)
    conn = await stack.admin()
    try:
        sections = await conn.fetch(
            "SELECT state::text FROM artefact_sections WHERE artefact_id = $1", art
        )
        art_status = await conn.fetchval("SELECT status::text FROM artefacts WHERE id = $1", art)
        facts = await conn.fetchval(
            "SELECT count(*) FROM document_facts WHERE artefact_id = $1", art
        )
        versions = await conn.fetchval(
            "SELECT count(*) FROM artefact_versions WHERE artefact_id = $1", art
        )
        sets = await conn.fetch(
            "SELECT id, verdict::text AS verdict FROM retrieval_sets WHERE artefact_id = $1", art
        )
        retrieved = await conn.fetch(
            "SELECT DISTINCT chunk_id FROM retrieval_set_chunks WHERE retrieval_set_id = ANY($1)",
            [r["id"] for r in sets],
        )
        maps = await conn.fetch(
            "SELECT v.citation_map FROM artefact_section_versions v "
            "JOIN artefact_sections s ON s.id = v.section_id WHERE s.artefact_id = $1",
            art,
        )
    finally:
        await conn.close()
    # retrieval ran for real: one recorded set per section, each sufficient, over the seeded chunks
    assert len(sets) >= 3 and {r["verdict"] for r in sets} == {"sufficient"}
    assert {r["chunk_id"] for r in retrieved} == {"v1:1", "v1:2"}
    assert "/v1/embeddings" in {
        p for p, _ in stack.gateway.seen
    }  # the dense half embedded the query
    # LLM-FE-Q2: each section version stored the final attempt's prompt refs, c-NN to a seeded chunk
    stored_maps = [json.loads(m["citation_map"]) for m in maps]
    assert len(stored_maps) == 3 and all(stored_maps)
    for m in stored_maps:
        assert all(k.startswith("c-") for k in m) and set(m.values()) <= {"v1:1", "v1:2"}
    assert [s["state"] for s in sections] == ["complete"] * 3  # the pack's three skeleton sections
    assert art_status == "complete"
    assert facts and facts >= 1  # the foundation section's fact
    assert versions == 1  # one document version was minted
    emitted = await events(stack, art)
    assert emitted.count("GenerationCompleted") == 1 and "GenerationFailed" not in emitted
    # no readable text in Temporal's history: identifiers and counts only (WS-6)
    history = str((await handle.fetch_history()).events)
    assert DRAFT not in history and "Contract value" not in history


async def test_d2_a_second_workflow_for_a_complete_run_writes_nothing(
    stack: Stack, temporal: Client
) -> None:
    """Where the row is already terminal a second workflow ends on it and writes nothing (WB-6): the same
    document is not written twice, and no second ``GenerationCompleted`` leaves the outbox."""
    winput, run_id, art = await seed_document_run(stack, uuid4())
    first = await temporal.start_workflow(
        "GenerationWorkflow", winput, id=f"doc2-{art}", task_queue=QUEUE
    )
    assert (await asyncio.wait_for(first.result(), 180))["status"] == "complete"
    before = await events(stack, art)
    second = await temporal.start_workflow(
        "GenerationWorkflow", winput, id=f"doc2b-{art}", task_queue=QUEUE
    )
    result = await asyncio.wait_for(second.result(), 60)
    assert result["status"] == "complete"  # the row is already terminal: nothing is written again
    assert await events(stack, art) == before
    stored = await row(stack, "SELECT status::text FROM generation_runs WHERE id = $1", run_id)
    assert stored is not None and stored["status"] == "complete"


async def test_d3_a_quota_refusal_suspends_the_real_row_and_a_restore_completes_the_run(
    stack: Stack, hybrid: HybridApi, temporal: Client
) -> None:
    """The Gateway refuses for quota: ``suspend_for_quota`` writes the real row ``suspended`` with
    ``quota_exhausted`` and the progress event; the workflow waits. The quota-restored consumer (the
    API's) sets the row ``generating`` and signals ``resume``; the run then completes."""
    winput, run_id, art = await seed_document_run(stack, uuid4())
    hybrid.refuse_quota = True
    try:
        handle = await temporal.start_workflow(
            "GenerationWorkflow", winput, id=f"quota-{art}", task_queue=QUEUE
        )
        async with asyncio.timeout(90):
            while True:
                stored = await row(
                    stack,
                    "SELECT status::text AS s, failure_reason::text AS r, suspended_at "
                    "FROM generation_runs WHERE id = $1",
                    run_id,
                )
                if stored is not None and stored["s"] == "suspended":
                    break
                await asyncio.sleep(0.2)
        assert stored["r"] == "quota_exhausted" and stored["suspended_at"] is not None
        assert (await handle.describe()).status.name == "RUNNING"  # waiting, not failed
        hybrid.refuse_quota = False
        conn = await stack.admin()
        try:  # what the API's quota-restored consumer does, then the signal
            await conn.execute(
                "UPDATE generation_runs SET status = 'generating'::run_status, "
                "failure_reason = NULL, suspended_at = NULL WHERE id = $1",
                run_id,
            )
        finally:
            await conn.close()
        await handle.signal("resume")
        result = await asyncio.wait_for(handle.result(), 180)
    finally:
        hybrid.refuse_quota = False
    assert result["status"] == "complete", result
    emitted = await events(stack, art)
    assert emitted.count("GenerationCompleted") == 1 and "GenerationFailed" not in emitted
