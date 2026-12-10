"""``ExtractionWorkflow`` through Temporal on the REAL engine: scope, retrieval, extraction and its writes.

``run_extraction`` (W-6) runs the engine's own code: it re-resolves scope, runs the retrieval pipeline over
real Qdrant and the chunk table, composes the prompt, calls the Gateway's ``extract`` task, validates the
answer against the pack's schema, verifies it (tier 1), and writes the artefact version. Only the Gateway is
a stub (``infra.GatewayStub`` answers ``extract`` with schema-valid JSON citing the retrieved chunk).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from conftest import PRINCIPAL, Stack
from llm_retrieval_generation_workers.activities.build import build_activities
from llm_retrieval_generation_workers.activities.engine_api import RagEngineApi
from llm_retrieval_generation_workers.queues import control_queue
from llm_retrieval_generation_workers.versioning.deployment import deployment_config
from llm_retrieval_generation_workers.workflows import WORKFLOWS
from rag.domain.workflows.input import ScopeSeed, WorkflowInput
from seeding import seed_corpus
from temporalio.client import Client
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from test_adapter_on_the_real_engine import events, row
from test_workflow_on_the_real_engine import BUILD_ID, QUEUE, _make_current

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="module")]

SCHEMA_REF = "tender_summary"


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def temporal(scoped_api: RagEngineApi) -> AsyncIterator[Client]:
    env = await WorkflowEnvironment.start_local()
    work, control = build_activities(scoped_api, env.client)
    extra = {"deployment_config": deployment_config(QUEUE, BUILD_ID)}
    try:
        async with (
            Worker(env.client, task_queue=QUEUE, workflows=WORKFLOWS, activities=work, **extra),
            Worker(
                env.client,
                task_queue=control_queue(QUEUE),
                activities=control,
                **extra,
            ),
        ):
            await _make_current(env.client)
            yield env.client
    finally:
        await env.shutdown()


async def seed_extraction_run(stack: Stack, tenant: UUID) -> tuple[dict[str, Any], UUID, UUID]:
    """What the API's R-4 admission writes for an extraction: shell, run and the one section; plus the corpus."""
    run_id, art, tender = uuid4(), uuid4(), uuid4()
    winput = WorkflowInput(
        tenant_id=tenant,
        principal_id=PRINCIPAL,
        artefact_id=art,
        generation_run_id=run_id,
        capability="extract",
        requested_mode="assistance",
        plan="standard",
        residency_mode="standard",
        domain="construction",  # engine 1.3.x reads the profile for it
        domain_profile_version="dp-1",
        language_pack_version="lp-1",
        scope_seed=ScopeSeed(tender),
        tender_id=tender,
        correlation_id="corr-x",
        kind="extraction",
        extras={"schema_ref": SCHEMA_REF},
    ).to_dict()
    conn = await stack.admin()
    try:
        await conn.execute(
            "INSERT INTO artefacts (id, tenant_id, tender_id, kind, capability, created_by, status) "
            "VALUES ($1, $2, $3, 'extraction', 'extract', $4, 'pending'::artefact_status)",
            art, tenant, tender, PRINCIPAL,
        )  # fmt: skip
        await conn.execute(
            "INSERT INTO generation_runs (id, artefact_id, tenant_id, tender_id, principal_id, "
            "origin, workflow_id, run_input, requested_mode, effective_mode, eligibility_state, "
            "domain_profile_version, language_pack_version, status) "
            "VALUES ($1, $2, $3, $4, $5, 'original'::artefact_origin, $6, $7::jsonb, 'assistance', "
            "'assistance', 'GENERATABLE', 'dp-1', 'lp-1', 'pending'::run_status)",
            run_id, art, tenant, tender, PRINCIPAL, f"wf-{art}", json.dumps(winput),
        )  # fmt: skip
        await conn.execute(
            "INSERT INTO artefact_sections (artefact_id, tenant_id, section_type, ordinal) "
            "VALUES ($1, $2, $3, 1)",
            art, tenant, SCHEMA_REF,
        )  # fmt: skip
    finally:
        await conn.close()
    await seed_corpus(stack, tenant, tender)
    return winput, run_id, art


async def test_x1_an_extraction_runs_to_complete_on_real_retrieval_and_writes(
    stack: Stack, temporal: Client
) -> None:
    """Scope, retrieval, the model call, schema validation, verification and the artefact version are the
    engine's; the extracted field cites a chunk the retrieval really returned, and the value is in its text."""
    assert stack.gateway is not None
    stack.gateway.extract_reply = {
        "fields": {"contract_value": {"value": "100", "chunk_ids": ["c-01"]}}
    }
    winput, run_id, art = await seed_extraction_run(stack, uuid4())
    handle = await temporal.start_workflow(
        "ExtractionWorkflow", winput, id=f"ext-{art}", task_queue=QUEUE
    )
    result = await asyncio.wait_for(handle.result(), 120)
    assert result["status"] == "complete", result
    stored = await row(
        stack,
        "SELECT status::text, failure_reason::text FROM generation_runs WHERE id = $1",
        run_id,
    )
    assert stored is not None and (stored["status"], stored["failure_reason"]) == ("complete", None)
    conn = await stack.admin()
    try:
        sets = await conn.fetch("SELECT id FROM retrieval_sets WHERE artefact_id = $1", art)
        chunks = await conn.fetch(
            "SELECT chunk_id FROM retrieval_set_chunks WHERE retrieval_set_id = ANY($1)",
            [r["id"] for r in sets],
        )
        versions = await conn.fetchval(
            "SELECT count(*) FROM artefact_versions WHERE artefact_id = $1", art
        )
    finally:
        await conn.close()
    assert len(sets) == 1 and {c["chunk_id"] for c in chunks} == {"v1:1", "v1:2"}
    assert versions == 1
    assert ("/v1/chat/completions", "extract") in stack.gateway.seen
    assert "GenerationFailed" not in await events(stack, art)


async def test_x2_an_answer_outside_the_schema_fails_the_run_schema_violation(
    stack: Stack, temporal: Client
) -> None:
    """The engine validates the model's JSON against the pack's schema: an unknown field is non-retryable
    and closes the run ``schema_violation``; no artefact version is written."""
    assert stack.gateway is not None
    stack.gateway.extract_reply = {"fields": {"not_in_the_schema": {"value": "1"}}}
    winput, run_id, art = await seed_extraction_run(stack, uuid4())
    handle = await temporal.start_workflow(
        "ExtractionWorkflow", winput, id=f"ext-bad-{art}", task_queue=QUEUE
    )
    result = await asyncio.wait_for(handle.result(), 120)
    assert result["status"] == "failed" and result["failure_reason"] == "schema_violation", result
    stored = await row(
        stack,
        "SELECT status::text AS s, failure_reason::text AS r FROM generation_runs WHERE id = $1",
        run_id,
    )
    assert stored is not None and (stored["s"], stored["r"]) == ("failed", "schema_violation")
    versions = await row(
        stack, "SELECT count(*) AS n FROM artefact_versions WHERE artefact_id = $1", art
    )
    assert versions is not None and versions["n"] == 0
