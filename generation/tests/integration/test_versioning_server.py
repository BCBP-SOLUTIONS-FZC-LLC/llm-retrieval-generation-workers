"""WV-5 and WV-6 on a real dev server: one Worker Deployment per queue, pinned vs auto-upgrade."""

import uuid

import pytest
from harness import make_current
from llm_retrieval_generation_workers.versioning.deployment import deployment_config
from llm_retrieval_generation_workers.workflows import (
    ExtractionWorkflow,
    GenerationWorkflow,
    SectionWorkflow,
    TenantSlots,
)
from temporalio import workflow
from temporalio.api.common.v1 import WorkflowExecution
from temporalio.api.enums.v1 import VersioningBehavior as ApiBehavior
from temporalio.api.workflowservice.v1 import (
    DescribeWorkerDeploymentRequest,
    DescribeWorkflowExecutionRequest,
)
from temporalio.common import VersioningBehavior
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

QUEUE, BUILD = "llm-generation", "img-1"


def test_the_real_workflows_declare_the_behaviour_the_lld_says() -> None:
    """LLD §5.5 (LW-12): the long-lived parent and the slots workflow auto-upgrade, the rest are pinned."""
    behaviour = {
        cls: workflow._Definition.must_from_class(cls).versioning_behavior
        for cls in (GenerationWorkflow, TenantSlots, SectionWorkflow, ExtractionWorkflow)
    }
    assert behaviour == {
        GenerationWorkflow: VersioningBehavior.AUTO_UPGRADE,
        TenantSlots: VersioningBehavior.AUTO_UPGRADE,
        SectionWorkflow: VersioningBehavior.PINNED,
        ExtractionWorkflow: VersioningBehavior.PINNED,
    }


@workflow.defn(name="PinnedProbe", versioning_behavior=VersioningBehavior.PINNED)
class PinnedProbe:
    @workflow.run
    async def run(self) -> str:
        return "ok"


@workflow.defn(name="AutoProbe", versioning_behavior=VersioningBehavior.AUTO_UPGRADE)
class AutoProbe:
    @workflow.run
    async def run(self) -> str:
        return "ok"


@pytest.mark.integration
async def test_the_deployment_is_the_queue_and_the_build_is_the_image_tag() -> None:
    env = await WorkflowEnvironment.start_local()
    c = env.client
    try:
        async with Worker(
            c,
            task_queue=QUEUE,
            workflows=[PinnedProbe, AutoProbe],
            deployment_config=deployment_config(QUEUE, BUILD),
            workflow_runner=UnsandboxedWorkflowRunner(),  # the probes live in a test module
        ):
            await make_current(c, QUEUE, BUILD)
            seen = {}
            for name in ("PinnedProbe", "AutoProbe"):
                h = await c.start_workflow(name, id=str(uuid.uuid4()), task_queue=QUEUE)
                await h.result()
                raw = await c.workflow_service.describe_workflow_execution(
                    DescribeWorkflowExecutionRequest(
                        namespace=c.namespace, execution=WorkflowExecution(workflow_id=h.id)
                    )
                )
                vi = raw.workflow_execution_info.versioning_info
                seen[name] = (
                    ApiBehavior.Name(vi.behavior),
                    vi.deployment_version.deployment_name,
                    vi.deployment_version.build_id,
                )
            assert seen["PinnedProbe"] == ("VERSIONING_BEHAVIOR_PINNED", QUEUE, BUILD)
            assert seen["AutoProbe"] == ("VERSIONING_BEHAVIOR_AUTO_UPGRADE", QUEUE, BUILD)
            info = (
                await c.workflow_service.describe_worker_deployment(
                    DescribeWorkerDeploymentRequest(namespace=c.namespace, deployment_name=QUEUE)
                )
            ).worker_deployment_info
            assert info.routing_config.current_deployment_version.build_id == BUILD
    finally:
        await env.shutdown()
