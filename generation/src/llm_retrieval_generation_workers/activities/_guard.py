"""The one place an engine error becomes a Temporal result or failure (LLD §4.4, WA-6, WS-11).

``run_activity`` opens ``run_scope`` first (WA-1), runs the body, and maps what comes out:

* ``RunGone`` and ``RunTerminal`` are *results* (a flag), counted, never raised (P0-6, WB-6).
* ``QuotaRefused`` is a *result* where the activity can suspend (WA-17).
* ``ScopeRevoked`` and ``TenantAccessSuspended`` are the same kind of result where the activity is
  ``pausable`` and the run's row says the API paused it for a tenant freeze (``suspended`` with
  ``tenant_suspended``): the API commits that row before it freezes the collections, so the row is
  the truth (WW-1, H-4). IAM can answer "suspended" while the row still says ``generating`` (its
  cache lives up to 330 s, before and after a freeze): then ``TenantAccessSuspended`` is raised and
  the workflow waits it out (``tuning.TENANT_ACCESS_GRACE_SECONDS``).
* everything else becomes ``ApplicationError(type=<code>, message=<fixed text>)`` with **no
  details and no chaining** (``from None``), so engine exception text never reaches history.

``asyncio.CancelledError`` is a ``BaseException`` and passes through untouched (WA-15).
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from temporalio.exceptions import ApplicationError

from llm_retrieval_generation_workers import errors, shedding
from llm_retrieval_generation_workers.activities.engine_api import (
    ERRORS,
    EngineApiGap,
    PackOutlineMissing,
)
from llm_retrieval_generation_workers.activities.heartbeat import heartbeating
from llm_retrieval_generation_workers.activities.ports import Ctx, EngineApi
from llm_retrieval_generation_workers.observability.app_metrics import AppMetrics, app_metrics

# The activities that call the Gateway: the load shedder counts their attempts (§12.4, LW-17).
# Not ``outline``: it makes no model call (LW-9), so counting it would dilute the refusal share.
GATEWAY_ACTIVITIES = frozenset(
    {"write_section", "capture_facts", "coherence_pass", "run_extraction"}
)

# An exception from one of these modules is a store failure (retryable). The same modules are
# blocked from import by ``tests/unit/test_architecture.py``, whose list must contain every entry.
_STORE_MODULES = (
    "asyncpg",
    "psycopg",
    "psycopg2",
    "psycopg_pool",
    "aiopg",
    "sqlalchemy",
    "databases",
    "pgcommon",
    "boto3",
    "botocore",
    "aioboto3",
    "aiobotocore",
    "eventcommon",
)


def code_for(api: EngineApi, exc: Exception) -> tuple[str, bool]:
    """``(error type, non_retryable)`` for an exception, per the §4.4 table."""
    mapped = api.translate(exc)
    if isinstance(mapped, ERRORS.ScopeRevoked):
        return errors.ERR_SCOPE_REVOKED, True
    if isinstance(mapped, ERRORS.TenantAccessSuspended):
        return errors.ERR_TENANT_SUSPENDED, True
    if isinstance(mapped, ERRORS.TenantInactive):
        return errors.ERR_TENANT_INACTIVE, True
    if isinstance(mapped, ERRORS.TenantReadOnly):
        return errors.ERR_TENANT_READ_ONLY, True
    if isinstance(mapped, ERRORS.IamRefused):
        return errors.ERR_IAM_REFUSED, True  # a contract or configuration fault: alert, no retry
    if isinstance(mapped, ERRORS.IamUnavailable):
        return errors.ERR_IAM_UNAVAILABLE, False  # never read as "not a member"
    if isinstance(mapped, ERRORS.ProfileVersionNotFound):
        return errors.ERR_PROFILE_NOT_FOUND, True  # a published version is never removed: alert
    if isinstance(mapped, ERRORS.ProfileUnavailable):
        return errors.ERR_PROFILE_UNAVAILABLE, False  # a Tender outage is a retry, never a default
    if isinstance(mapped, ERRORS.ResidencyRefused):
        return errors.ERR_RESIDENCY, True
    if isinstance(mapped, ERRORS.SchemaViolation):
        return errors.ERR_SCHEMA, True
    if isinstance(mapped, ERRORS.NothingToMint):
        return errors.ERR_NOTHING_TO_MINT, True
    if isinstance(mapped, ERRORS.InferenceUnavailable):
        return errors.ERR_INFERENCE, False
    if isinstance(mapped, EngineApiGap | PackOutlineMissing):
        return errors.ERR_INTERNAL, True
    if isinstance(mapped, ERRORS.ContentIntegrityFailure):
        # engine 1.4.0: a digest mismatch or a reference outside the tenant prefix. A retry cannot
        # fix it, so it is non-retryable. It subclasses ``ContentUnavailable``: keep it first.
        return errors.ERR_INTERNAL, True
    if isinstance(mapped, ERRORS.ContentCheckFailed | ERRORS.ProfileInvalid):
        # engine 1.7.0 prompt screening: a layer matched the profile's content policy, or a rule
        # does not compile. Both are terminal (never a pass, never a retry); no text is carried.
        return errors.ERR_INTERNAL, True
    if isinstance(mapped, ERRORS.ContentUnavailable):
        # A failed read of a section's text (``load_section_text``). The engine turns every read
        # failure into this one error, a transient store or database blip included, so it is
        # retryable: the activity's bounded attempts (3, ``tuning.ACTIVITY_MAX_ATTEMPTS``) ride
        # out a blip, and a permanent fault (a digest mismatch) ends as a recorded ``internal``
        # failure (ADR-0003: the section fails and the run follows the usual rules). Not an
        # ``Internal`` fall-through by accident: this is a decision, pinned by a test.
        return errors.ERR_INTERNAL, False
    if type(mapped).__module__.split(".")[0] in _STORE_MODULES:
        return errors.ERR_STORE, False
    return errors.ERR_INTERNAL, False


async def _paused_for_freeze(api: EngineApi, run_input: dict[str, Any]) -> bool:
    """Say whether the run's row shows the API paused it for a tenant freeze.

    A failed read is a retryable store failure, not an answer: guessing ``scope_revoked`` would end
    a paused run on a database blip.
    """
    try:
        async with api.scope(run_input) as ctx:
            state = await api.run_state(ctx)
    except Exception:  # noqa: BLE001 - mapped below as a retryable store failure, content-free
        raise safe_error(errors.ERR_STORE, non_retryable=False) from None
    return bool(state.status == "suspended" and state.failure_reason == "tenant_suspended")


def safe_error(code: str, *, non_retryable: bool) -> ApplicationError:
    """A content-free failure: fixed message, no details (WS-11)."""
    return ApplicationError(errors.FIXED_MESSAGES[code], type=code, non_retryable=non_retryable)


async def run_activity[R](
    api: EngineApi,
    metrics: AppMetrics,
    name: str,
    run_input: dict[str, Any],
    body: Callable[[Ctx], Awaitable[R]],
    *,
    gone: R,
    terminal: R,
    quota: R | None = None,
    pausable: bool = False,
    beat: tuple[str | int, ...] | None = None,
) -> R:
    """Run ``body`` in the run's scope with heartbeats (if ``beat``) and the §4.4 mapping."""
    started = time.monotonic()
    box = shedding.begin_attempt()
    try:
        async with api.scope(run_input) as ctx:
            if beat is None:
                answer = await body(ctx)
            else:
                async with heartbeating(*beat):
                    answer = await body(ctx)
        if name in GATEWAY_ACTIVITIES and box[0]:  # the Gateway answered (§12.4)
            shedding.record(str(run_input.get("tenant_id", "")), refused=False)
        return answer
    except Exception as exc:
        try:
            mapped = api.translate(exc)
        except Exception:  # noqa: BLE001 - a failing translator must not leak the original text
            metrics.activity_failed(name, errors.ERR_INTERNAL)
            raise safe_error(errors.ERR_INTERNAL, non_retryable=False) from None
        if isinstance(mapped, ERRORS.RunGone):
            metrics.gone(name)
            return gone
        if isinstance(mapped, ERRORS.RunTerminal):
            return terminal
        if isinstance(mapped, ERRORS.QuotaRefused) and quota is not None:
            if name in GATEWAY_ACTIVITIES:
                shedding.record(str(run_input.get("tenant_id", "")), refused=True)
            return quota
        if (
            pausable
            and quota is not None
            and isinstance(mapped, ERRORS.ScopeRevoked | ERRORS.TenantAccessSuspended)
            and await _paused_for_freeze(api, run_input)
        ):
            return quota
        if name in GATEWAY_ACTIVITIES and box[0]:  # reached the Gateway, failed for another reason
            shedding.record(str(run_input.get("tenant_id", "")), refused=False)
        code, non_retryable = code_for(api, exc)
        metrics.activity_failed(name, code)
        raise safe_error(code, non_retryable=non_retryable) from None
    finally:
        metrics.activity(name, time.monotonic() - started)


def activity_metrics() -> AppMetrics:
    """The process's activity-side instruments, on fastapicommon (labels are bounded, WS-7)."""
    return app_metrics()
