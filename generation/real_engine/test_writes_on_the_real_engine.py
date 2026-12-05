"""Every engine write the workers make, on real Postgres as ``rag_activity``, and its idempotency.

LLD WB-8 (a write repeated by a retried activity changes nothing the second time) and WB-9 (every
engine write runs as ``rag_activity`` on a real database). Each test calls the adapter's write twice
and reads the tables back as the owner. The writes covered: the outline (gated and not), the section
edges (``begin_section``, ``save_section``, ``save_section_gap``, ``fail_section``), the facts, the
coherence verdict, the checkpoint, the document version, the completion, the suspension for quota and
the failure. A terminal run takes none of them (WB-6): the last test.
"""

from __future__ import annotations

from uuid import UUID, uuid4

import pytest
from conftest import CAPABILITY, Stack
from rag.engine import RunTerminal
from test_adapter_on_the_real_engine import draft, events, retrieval_set, row, seed_run

pytestmark = [pytest.mark.integration, pytest.mark.asyncio(loop_scope="module")]


async def _outlined(stack: Stack, *, gated: bool = False) -> tuple[dict, UUID, UUID, list[UUID]]:  # type: ignore[type-arg]
    """A run with its outline saved: ``(run input, run id, artefact id, section ids)``."""
    tenant = uuid4()
    winput, run_id, art = await seed_run(stack, tenant, gated=gated)
    async with stack.api.scope(winput) as ctx:
        entries = stack.api.outline_entries(await stack.api.load_pack(ctx), CAPABILITY)
        # a gated run builds its outline first; an ungated one is already in its first stage (RUN-7)
        await stack.api.begin_stage(ctx, "outline" if gated else "stage1")
        saved = await stack.api.save_outline(ctx, entries, gated=gated)
    return winput, run_id, art, [UUID(i) for i in saved.section_ids]


async def _count(stack: Stack, sql: str, *args: object) -> int:
    found = await row(stack, sql, *args)
    assert found is not None
    return int(found[0])


async def test_w_outline_saved_twice_is_one_outline(stack: Stack) -> None:
    winput, run_id, art, ids = await _outlined(stack)
    async with stack.api.scope(winput) as ctx:
        entries = stack.api.outline_entries(await stack.api.load_pack(ctx), CAPABILITY)
        again = await stack.api.save_outline(ctx, entries, gated=False)
    assert [UUID(i) for i in again.section_ids] == ids  # the same sections, no duplicates
    assert (
        await _count(stack, "SELECT count(*) FROM artefact_sections WHERE artefact_id = $1", art)
        == 3
    )


async def test_w_a_gated_outline_waits_for_approval(stack: Stack) -> None:
    winput, run_id, art, _ = await _outlined(stack, gated=True)
    stored = await row(
        stack,
        "SELECT status::text AS s, outline_state::text AS o FROM generation_runs WHERE id = $1",
        run_id,
    )
    assert stored is not None and (stored["s"], stored["o"]) == (
        "awaiting_outline_approval",
        "ready",
    )


async def test_w_begin_section_and_save_section_are_idempotent(stack: Stack) -> None:
    winput, run_id, art, ids = await _outlined(stack)
    rset = await retrieval_set(stack, winput_tenant(winput), art)
    async with stack.api.scope(winput) as ctx:
        assert await stack.api.begin_section(ctx, ids[0]) is True
        # a section already ``generating`` is "proceed": a retried activity takes over
        assert await stack.api.begin_section(ctx, ids[0]) is True
        first = await stack.api.save_section(ctx, ids[0], draft(stack.api, rset))
        second = await stack.api.save_section(ctx, ids[0], draft(stack.api, rset))
    assert first.state == "complete" and second.state == "complete"
    assert second.skipped_terminal and second.version_id is None  # the repeat wrote nothing
    async with stack.api.scope(winput) as ctx:  # this run wrote it: a restarted workflow skips it
        assert await stack.api.begin_section(ctx, ids[0]) is False
    assert (
        await _count(
            stack, "SELECT count(*) FROM artefact_section_versions WHERE section_id = $1", ids[0]
        )
        == 1
    )


async def test_w_a_gap_and_a_failure_are_idempotent(stack: Stack) -> None:
    winput, run_id, art, ids = await _outlined(stack)
    async with stack.api.scope(winput) as ctx:
        await stack.api.begin_section(ctx, ids[1])
        await stack.api.begin_section(ctx, ids[2])
        gap = stack.api.gap_draft(reason="insufficient_evidence")
        one = await stack.api.save_section_gap(ctx, ids[1], gap)
        two = await stack.api.save_section_gap(ctx, ids[1], gap)
        failed = await stack.api.fail_section(ctx, ids[2], "internal")
        failed_again = await stack.api.fail_section(ctx, ids[2], "internal")
    assert one.state == two.state == "gap"
    assert failed.state == failed_again.state == "failed"
    states = await row(
        stack,
        "SELECT array_agg(state::text ORDER BY ordinal) AS s FROM artefact_sections WHERE artefact_id = $1",
        art,
    )
    assert states is not None and list(states["s"]) == ["pending", "gap", "failed"]


async def test_w_facts_and_conflicts_do_not_pile_up_and_a_checkpoint_is_an_append(
    stack: Stack,
) -> None:
    """Facts supersede (DF-2); a conflict already open on the same section, key and values is not
    written again; the checkpoint is **not** idempotent by design: each attempt of an activity
    records its own inspection row (names, timings, counts), so a retry adds one (WB-8 exempts it)."""
    winput, run_id, art, ids = await _outlined(stack)
    rset = await retrieval_set(stack, winput_tenant(winput), art)
    async with stack.api.scope(winput) as ctx:
        for sid in ids[:2]:
            await stack.api.begin_section(ctx, sid)
        # engine 1.5.0: ``save_section`` deletes the section's checkpoint rows, so the append is
        # shown before it (the workers write a checkpoint only for a section that does not complete)
        nodes = [("retrieve", 12, 0), ("draft", 340, 30)]
        await stack.api.record_checkpoint(ctx, ids[0], "act-1", nodes)
        await stack.api.record_checkpoint(ctx, ids[0], "act-1", nodes)
        assert (
            await _count(
                stack, "SELECT count(*) FROM graph_checkpoints WHERE section_id = $1", ids[0]
            )
            == 2
        )
        for sid in ids[:2]:
            await stack.api.save_section(ctx, sid, draft(stack.api, rset))
        fact = stack.api.fact_draft(fact_key="contract_value", value="100", section_id=ids[0])
        await stack.api.record_facts(ctx, [fact])
        await stack.api.record_facts(ctx, [fact])
        clash = stack.api.conflict_draft(
            section_id=ids[1],
            fact_key="contract_value",
            established_value="100",
            other_value="200",
            established_by_section_id=ids[0],
        )
        await stack.api.record_coherence(ctx, "conflicted", [clash])
        await stack.api.record_coherence(ctx, "conflicted", [clash])
    assert (
        await _count(
            stack,
            "SELECT count(*) FROM document_facts WHERE artefact_id = $1"
            " AND fact_key = 'contract_value' AND superseded_at IS NULL",
            art,
        )
        == 1
    )
    assert (
        await _count(stack, "SELECT count(*) FROM fact_conflicts WHERE artefact_id = $1", art) == 1
    )
    verdict = await row(
        stack, "SELECT coherence::text AS c FROM generation_runs WHERE id = $1", run_id
    )
    assert verdict is not None and verdict["c"] == "conflicted"
    assert (  # the completion deleted them (WA-13)
        await _count(stack, "SELECT count(*) FROM graph_checkpoints WHERE section_id = $1", ids[0])
        == 0
    )


async def test_w_the_document_version_and_the_completion_are_idempotent(stack: Stack) -> None:
    winput, run_id, art, ids = await _outlined(stack)
    rset = await retrieval_set(stack, winput_tenant(winput), art)
    async with stack.api.scope(winput) as ctx:
        await stack.api.begin_stage(ctx, "stage1")
        for sid in ids:
            await stack.api.begin_section(ctx, sid)
            await stack.api.save_section(ctx, sid, draft(stack.api, rset))
        first = await stack.api.mint_document_version(ctx)
        second = await stack.api.mint_document_version(ctx)
        assert first.version_id == second.version_id  # one version per run
        assert await stack.api.complete_run(ctx, first) is True
        assert (
            await stack.api.complete_run(ctx, first) is False
        )  # already complete: nothing written
    assert (
        await _count(stack, "SELECT count(*) FROM artefact_versions WHERE artefact_id = $1", art)
        == 1
    )
    assert (await events(stack, art)).count("GenerationCompleted") == 1


async def test_w_suspending_for_quota_twice_writes_one_suspension(stack: Stack) -> None:
    winput, run_id, art = await seed_run(stack, uuid4(), status="generating")
    async with stack.api.scope(winput) as ctx:
        assert await stack.api.suspend_for_quota(ctx) is True
        assert await stack.api.suspend_for_quota(ctx) is False
    stored = await row(
        stack,
        "SELECT status::text AS s, failure_reason::text AS r FROM generation_runs WHERE id = $1",
        run_id,
    )
    assert stored is not None and (stored["s"], stored["r"]) == ("suspended", "quota_exhausted")


def _engine_publishes_generation_suspended() -> bool:
    """The pin is `engine-v1.5.0`, which predates the event (API LLD rev 2.186); skip until re-pinned."""
    try:
        from rag.application.events import contracts
    except ImportError:  # no engine wheel at all
        return False
    return hasattr(contracts, "GENERATION_SUSPENDED")


@pytest.mark.skipif(
    not _engine_publishes_generation_suspended(),
    reason="the pinned engine predates GenerationSuspended; re-pin to a tag that carries it",
)
async def test_w_suspending_for_quota_publishes_one_generation_suspended_with_recipients(
    stack: Stack,
) -> None:
    winput, run_id, art = await seed_run(stack, uuid4(), status="generating")
    async with stack.api.scope(winput) as ctx:
        assert await stack.api.suspend_for_quota(ctx) is True
        assert await stack.api.suspend_for_quota(ctx) is False  # a repeat publishes nothing
    seen = await events(stack, art)
    assert seen.count("GenerationSuspended") == 1
    assert seen.count("GenerationProgressed") >= 1  # the progress frame still goes out
    conn = await stack.admin()
    try:
        payload = await conn.fetchval(
            "SELECT payload::text FROM outbox_events WHERE event_type = 'GenerationSuspended' "
            "AND payload::text LIKE $1",
            f"%{art}%",
        )
    finally:
        await conn.close()
    assert '"reason": "quota_exhausted"' in payload or '"reason":"quota_exhausted"' in payload
    assert str(run_id) in payload  # identifiers only: the generation id, no content


async def test_w_a_terminal_run_takes_no_further_write(stack: Stack) -> None:
    """WB-6: after the run has ended (the API's cancel, a purge, our own failure) a later write raises
    ``RunTerminal`` or reports nothing written; no row changes and no second event is published."""
    winput, run_id, art, ids = await _outlined(stack)
    rset = await retrieval_set(stack, winput_tenant(winput), art)
    async with stack.api.scope(winput) as ctx:
        assert await stack.api.fail_run(ctx, "internal", "outline") is True
        before = await events(stack, art)
        late = await stack.api.save_section(ctx, ids[0], draft(stack.api, rset))
        assert late.skipped_terminal and late.version_id is None  # nothing written
        assert await stack.api.suspend_for_quota(ctx) is False
        assert await stack.api.fail_run(ctx, "internal", None) is False
    assert await events(stack, art) == before


def winput_tenant(winput: dict) -> UUID:  # type: ignore[type-arg]
    return UUID(winput["tenant_id"])


async def test_w_one_tenants_writes_cannot_touch_anothers_rows(stack: Stack) -> None:
    """WS-1 beyond the read: tenant A's activity names tenant B's section and every write refuses
    (``RunGone``: the row is invisible under RLS), and B's rows are untouched."""
    from rag.engine import RunGone

    winput_a, _, _ = await seed_run(stack, uuid4())
    _, _, art_b, ids_b = await _outlined(stack)  # another tenant's run and sections
    rset = await retrieval_set(stack, uuid4(), art_b)
    async with stack.api.scope(winput_a) as ctx:
        for call in (
            stack.api.begin_section(ctx, ids_b[0]),
            stack.api.save_section_gap(ctx, ids_b[0], stack.api.gap_draft(reason="x")),
            stack.api.fail_section(ctx, ids_b[0], "internal"),
            stack.api.save_section(ctx, ids_b[0], draft(stack.api, rset)),
        ):
            with pytest.raises(RunGone):
                await call
    states = await row(
        stack,
        "SELECT array_agg(state::text) AS s FROM artefact_sections WHERE artefact_id = $1",
        art_b,
    )
    assert states is not None and set(states["s"]) == {"pending"}  # nothing of B's changed


async def test_w_load_facts_returns_the_current_facts_only_and_refuses_a_terminal_run(
    stack: Stack,
) -> None:
    """Engine 1.5.0: current facts, superseded ones excluded, no text in the run's history."""
    winput, _, art, ids = await _outlined(stack)
    async with stack.api.scope(winput) as ctx:
        await stack.api.record_facts(
            ctx, [stack.api.fact_draft(fact_key="contract_value", value="100", section_id=ids[0])]
        )
        await stack.api.record_facts(
            ctx, [stack.api.fact_draft(fact_key="contract_value", value="150", section_id=ids[0])]
        )
        facts = await stack.api.load_facts(ctx)
        assert [(f.fact_key, f.value) for f in facts] == [("contract_value", "150")]
        await stack.api.fail_run(ctx, "internal", None)
        with pytest.raises(RunTerminal):
            await stack.api.load_facts(ctx)
