"""``GenerationWorkflow`` on a Temporal dev server, over the REAL ``rag.engine`` and real Postgres.

Real here: Temporal (dev server, real clock), both workers with the deployment config ``worker.py``
uses, the workers' activities and adapter, the engine and its tables (non-superuser ``rag_activity``
login, RLS), the S3 emulator. Stand-ins: Tender (the pack) and IAM (the membership read), both over
HTTP. What cannot run here and why: a section needs retrieval (Qdrant, seeded as the engine's index
writes it) and a model (the Gateway), so a document that completes is not run; the runs below end at
the scope check or the outline, which is where the first real read of the engine's tables is.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import AsyncIterator
from uuid import uuid4

import infra
import pytest
import pytest_asyncio
from conftest import Stack
from llm_retrieval_generation_workers.activities.build import build_activities
from llm_retrieval_generation_workers.activities.engine_api import RagEngineApi
from llm_retrieval_generation_workers.activities.generation import GenerationActivities
from llm_retrieval_generation_workers.queues import control_queue
from llm_retrieval_generation_workers.types import RunRequest
from llm_retrieval_generation_workers.versioning.deployment import deployment_config
from llm_retrieval_generation_workers.workflows import WORKFLOWS
from temporalio.api.workflowservice.v1 import SetWorkerDeploymentCurrentVersionRequest
from temporalio.client import Client
from temporalio.exceptions import ApplicationError
from temporalio.service import RPCError
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Worker
from test_adapter_on_the_real_engine import PRINCIPAL, row, seed_run

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="module")]

QUEUE = "llm-generation"
BUILD_ID = "real-engine-1"


async def _make_current(client: Client) -> None:
    request = SetWorkerDeploymentCurrentVersionRequest(
        namespace=client.namespace,
        deployment_name=QUEUE,
        build_id=BUILD_ID,
        ignore_missing_task_queues=True,
        allow_no_pollers=True,
    )
    async with asyncio.timeout(30):
        while True:
            try:
                await client.workflow_service.set_worker_deployment_current_version(request)
                return
            except RPCError:  # the version is not known to the server yet
                await asyncio.sleep(0.2)


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def iam() -> AsyncIterator[infra.IamStub]:
    stub = infra.IamStub()
    try:
        yield stub
    finally:
        stub.close()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def api(stack: Stack, iam: infra.IamStub) -> AsyncIterator[RagEngineApi]:
    """A second engine for this module, pointed at the IAM stub; the other tests keep theirs.

    The shared stack leaves IAM unreachable, which several of its tests rely on; here the membership
    read must answer, so the engine is built again with ``IAM_BASE_URL`` set. Same databases, same
    workers' builder (``enable_metrics=False``).
    """
    from llm_retrieval_generation_workers.activities.engine_api import build_rag_engine

    patch = pytest.MonkeyPatch()
    patch.setenv("IAM_BASE_URL", iam.url)
    try:
        engine_api, built = await build_rag_engine()
        try:
            yield engine_api
        finally:
            await built.aclose()
    finally:
        patch.undo()


@pytest_asyncio.fixture(scope="module", loop_scope="module")
async def temporal(api: RagEngineApi) -> AsyncIterator[Client]:
    env = await WorkflowEnvironment.start_local()
    work, control = build_activities(api, env.client)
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


async def test_w1_a_principal_with_no_membership_ends_the_run_scope_revoked(
    stack: Stack, iam: infra.IamStub, temporal: Client
) -> None:
    """Temporal, the workers and the real engine agree: IAM says "not a member" (404), the engine's
    scope resolution is empty, the activity ends non-retryable, and ``fail_run`` records
    ``scope_revoked`` on the real row. The workflow's result and the row say the same."""
    winput, run_id, art = await seed_run(stack, uuid4())
    handle = await temporal.start_workflow(
        "GenerationWorkflow", winput, id=f"real-{art}", task_queue=QUEUE
    )
    result = await asyncio.wait_for(handle.result(), 120)
    assert result["status"] == "failed" and result["failure_reason"] == "scope_revoked"
    stored = await row(
        stack,
        "SELECT status::text, failure_reason::text FROM generation_runs WHERE id = $1",
        run_id,
    )
    assert stored is not None
    assert (stored["status"], stored["failure_reason"]) == ("failed", "scope_revoked")
    assert any("/memberships" in path for path in iam.requests)  # the engine re-read IAM


async def test_w2_a_frozen_tenant_pauses_the_run_and_a_resume_continues_it(
    stack: Stack, iam: infra.IamStub, temporal: Client
) -> None:
    """The freeze pause, end to end. The API commits ``suspended``/``tenant_suspended`` first, then
    the collections are frozen, so the run's next re-resolution is empty. Here the membership read is
    held while the row is changed, then answered "not a member" (the empty scope). The activity reads
    the real row, sees the freeze and returns a pause: the workflow waits and the row keeps its
    reason. After a resume (the row says ``generating``) the same empty scope is a plain revocation:
    the run ends ``scope_revoked``."""
    winput, run_id, art = await seed_run(stack, uuid4(), status="generating")
    conn = (
        await stack.admin()
    )  # opened first: the release below must beat the engine's 1 s IAM timeout
    iam.requests.clear()
    iam.hold = threading.Event()
    try:
        handle = await temporal.start_workflow(
            "GenerationWorkflow", winput, id=f"freeze-{art}", task_queue=QUEUE
        )
        async with asyncio.timeout(60):
            while not iam.requests:  # the scope check is waiting on IAM
                await asyncio.sleep(0.05)
        await conn.execute(
            "UPDATE generation_runs SET status = 'suspended'::run_status, "
            "failure_reason = 'tenant_suspended'::run_failure_reason, suspended_at = now() "
            "WHERE id = $1",
            run_id,
        )
    finally:
        iam.hold.set()  # never leave a request blocked
    try:
        async with asyncio.timeout(60):  # proof the pause was decided, not a sleep
            while "suspend_for_quota" not in str((await handle.fetch_history()).events):
                await asyncio.sleep(0.2)
        assert (await handle.describe()).status.name == "RUNNING"  # paused, not ended
        stored = await row(
            stack,
            "SELECT status::text, failure_reason::text FROM generation_runs WHERE id = $1",
            run_id,
        )
        assert stored is not None
        assert (stored["status"], stored["failure_reason"]) == ("suspended", "tenant_suspended")
        await conn.execute(  # the tenant is reactivated: the API resumes the row, then signals
            "UPDATE generation_runs SET status = 'generating'::run_status, failure_reason = NULL, "
            "suspended_at = NULL WHERE id = $1",
            run_id,
        )
    finally:
        await conn.close()
    await handle.signal("resume")
    result = await asyncio.wait_for(handle.result(), 120)
    assert result["status"] == "failed" and result["failure_reason"] == "scope_revoked"


# -- what IAM says, through the real engine, into the workers' error types (engine 1.3.x) ---------------
async def _check_scope(api: RagEngineApi, winput: dict) -> object:  # type: ignore[type-arg]
    return await ActivityEnvironment().run(
        GenerationActivities(api).check_scope, RunRequest(winput)
    )


async def _expect(api: RagEngineApi, winput: dict, error: str) -> ApplicationError:  # type: ignore[type-arg]
    with pytest.raises(ApplicationError) as info:
        await _check_scope(api, winput)
    assert info.value.type == error and info.value.__cause__ is None and not info.value.details
    return info.value


@pytest.fixture
def member(iam: infra.IamStub):  # noqa: ANN201
    """The run's principal is a member the test describes; IAM answers normally afterwards."""
    iam.fail_with = None
    yield lambda body: iam.members.__setitem__(str(PRINCIPAL), body)
    iam.members.clear()
    iam.fail_with = None


async def test_w3_a_suspended_tenant_with_a_running_row_is_tenant_access_suspended(
    stack: Stack, api: RagEngineApi, member
) -> None:  # noqa: ANN001
    """IAM's cache can say "suspended" before the API has paused the run: the row still says
    ``generating``, so the activity raises (non-retryable here; the workflow waits it out)."""
    member(infra.membership("suspended"))
    winput, _, _ = await seed_run(stack, uuid4(), status="generating")
    err = await _expect(api, winput, "TenantAccessSuspended")
    assert err.non_retryable and err.message == "tenant access suspended"


async def test_w4_a_suspended_tenant_with_a_paused_row_returns_the_pause(
    stack: Stack, api: RagEngineApi, member
) -> None:  # noqa: ANN001
    """Once the API has committed ``suspended``/``tenant_suspended``, the same IAM answer is a pause."""
    member(infra.membership("suspended"))
    winput, run_id, _ = await seed_run(stack, uuid4(), status="generating")
    conn = await stack.admin()
    try:
        await conn.execute(
            "UPDATE generation_runs SET status = 'suspended'::run_status, "
            "failure_reason = 'tenant_suspended'::run_failure_reason, suspended_at = now() "
            "WHERE id = $1",
            run_id,
        )
    finally:
        await conn.close()
    result = await _check_scope(api, winput)
    assert getattr(result, "quota_suspended", False) is True


@pytest.mark.parametrize(
    ("status", "read_only", "error"),
    [
        ("trial_expired", False, "TenantInactive"),
        ("offboarded", False, "TenantInactive"),
        ("cancelled", True, "TenantReadOnly"),
    ],
)
async def test_w5_an_inactive_or_read_only_tenant_is_terminal(
    stack: Stack,
    api: RagEngineApi,
    member,
    status: str,
    read_only: bool,
    error: str,  # noqa: ANN001
) -> None:
    member(infra.membership(status, read_only=read_only))
    winput, _, _ = await seed_run(stack, uuid4(), status="generating")
    err = await _expect(api, winput, error)
    assert err.non_retryable


async def test_w6_an_iam_outage_is_retryable_and_a_refusal_is_not(
    stack: Stack,
    iam: infra.IamStub,
    api: RagEngineApi,
    member,  # noqa: ANN001
) -> None:
    member(infra.membership())
    iam.fail_with = 503
    winput, _, _ = await seed_run(stack, uuid4(), status="generating")
    outage = await _expect(api, winput, "IamUnavailable")
    assert not outage.non_retryable  # never read as "not a member"
    iam.fail_with = 403
    winput, _, _ = await seed_run(stack, uuid4(), status="generating")
    refused = await _expect(api, winput, "IamRefused")
    assert refused.non_retryable


async def test_w7_a_healthy_member_passes_the_scope_check_up_to_the_collections(
    stack: Stack,
    api: RagEngineApi,
    member,  # noqa: ANN001
) -> None:
    """The control: an active member of an active tenant is not any of the errors above, so the
    next failure is the scope's own (no collections are seeded here)."""
    member(infra.membership("active"))
    winput, _, _ = await seed_run(stack, uuid4(), status="generating")
    await _expect(api, winput, "ScopeRevoked")
