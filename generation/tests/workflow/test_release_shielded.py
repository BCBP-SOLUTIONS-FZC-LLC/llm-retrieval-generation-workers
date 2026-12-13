"""A cancel that lands while ``release_slot`` retries must not cancel the release (RC-01, LLD 12.2)."""

import asyncio
from uuid import uuid4

from harness import BUILD_ID, make_current  # noqa: F401
from llm_models.workers import WORKFLOW_SECTION, SectionJob, SectionOutcome
from llm_retrieval_generation_workers.types import SlotAcquire, SlotLease, StepResult
from llm_retrieval_generation_workers.versioning.deployment import deployment_config
from llm_retrieval_generation_workers.workflows import SectionWorkflow
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

QUEUE = "llm-generation"


async def test_a_cancel_during_release_retries_does_not_lose_the_release() -> None:
    seen: list[str] = []
    attempts = 0
    open_gate = asyncio.Event()

    @activity.defn(name="acquire_slot")
    async def acquire_slot(req: SlotAcquire) -> SlotLease:
        seen.append(req.request_id)
        return SlotLease(req.request_id, True)

    @activity.defn(name="write_section")
    async def write_section(job: SectionJob) -> SectionOutcome:
        return SectionOutcome(job.section_id, "complete")

    @activity.defn(name="release_slot")
    async def release_slot(req: SlotAcquire) -> StepResult:
        nonlocal attempts
        attempts += 1
        if not open_gate.is_set():
            raise ApplicationError("busy", type="Internal", non_retryable=False)
        seen.append("released")
        return StepResult(ok=True)

    async with await WorkflowEnvironment.start_local() as env:
        async with (
            Worker(
                env.client,
                task_queue=QUEUE,
                workflows=[SectionWorkflow],
                activities=[write_section],
                deployment_config=deployment_config(QUEUE, BUILD_ID),
            ),
            Worker(
                env.client,
                task_queue=f"{QUEUE}-control",
                activities=[acquire_slot, release_slot],
                deployment_config=deployment_config(QUEUE, BUILD_ID),
            ),
        ):
            await make_current(env.client, QUEUE)
            h = await env.client.start_workflow(
                WORKFLOW_SECTION,
                SectionJob("s1", "stage1", {"tenant_id": "t1"}),
                id=f"run:s:s1:stage1-{uuid4().hex[:6]}",
                task_queue=QUEUE,
            )
            while attempts < 2:  # the release is failing and retrying
                await asyncio.sleep(0.2)
            await h.cancel()
            await asyncio.sleep(1)
            open_gate.set()
            await asyncio.wait_for(h.result(), 60)
            assert seen[-1] == "released"  # the release was not cancelled
            assert "#" in seen[0]  # the request id carries the run id
            assert (await h.describe()).status == WorkflowExecutionStatus.COMPLETED
