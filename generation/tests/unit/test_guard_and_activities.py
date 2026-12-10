"""Error translation (LLD §4.4, WS-11) and the activities against the fake engine (§7)."""

from uuid import UUID, uuid4

import fake_engine as fe
import pytest
from fake_engine import CANARY, FakeDb, FakeEngineApi, make_input
from llm_models.workers import SectionJob
from llm_retrieval_generation_workers import errors
from llm_retrieval_generation_workers.activities.generation import GenerationActivities
from llm_retrieval_generation_workers.types import (
    FactsRequest,
    FailRequest,
    OutlineRequest,
    RunRequest,
    StageRequest,
)
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment


def acts(db: FakeDb) -> GenerationActivities:
    return GenerationActivities(FakeEngineApi(db))


async def run(fn, arg):  # noqa: ANN001, ANN201
    return await ActivityEnvironment().run(fn, arg)


def section_job(db: FakeDb, ref: str, raw: dict) -> SectionJob:  # noqa: ANN001
    return SectionJob(next(s["id"] for s in db.sections if s["ref"] == ref), "stage2", raw)


async def prepared(**kw):  # noqa: ANN003, ANN201
    db, raw = FakeDb(status="generating", **kw), make_input(outline_gate=False)
    db.add_sections([("1", "intro", True), ("2", "scope", False)])
    return db, raw


# -- error translation ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raised", "code", "non_retryable"),
    [
        (fe.ScopeRevoked, errors.ERR_SCOPE_REVOKED, True),
        (fe.ResidencyRefused, errors.ERR_RESIDENCY, True),
        (fe.SchemaViolation, errors.ERR_SCHEMA, True),
        (fe.NothingToMint, errors.ERR_NOTHING_TO_MINT, True),
        (fe.InferenceUnavailable, errors.ERR_INFERENCE, False),
        (RuntimeError, errors.ERR_INTERNAL, False),
    ],
)
async def test_errors_become_fixed_content_free_application_errors(
    raised, code, non_retryable
) -> None:  # noqa: ANN001
    db, raw = await prepared()
    api = FakeEngineApi(db)

    async def boom(ctx):  # noqa: ANN001, ANN202
        raise raised(f"secret {CANARY}") if raised is RuntimeError else raised()

    api.run_state = boom  # type: ignore[method-assign]
    with pytest.raises(ApplicationError) as info:
        await run(GenerationActivities(api).run_state, RunRequest(raw))
    err = info.value
    assert err.type == code and err.non_retryable is non_retryable
    assert err.message == errors.FIXED_MESSAGES[code] and CANARY not in err.message
    assert not err.details and err.__cause__ is None  # no details, no chaining (WS-11)


async def test_run_gone_and_terminal_are_results_not_failures() -> None:
    db, raw = await prepared()
    db.gone = True
    assert (await run(acts(db).run_state, RunRequest(raw))).gone
    assert (await run(acts(db).begin_stage, StageRequest(raw, "stage1"))).gone
    db2, raw2 = await prepared()
    db2.status = "cancelled"
    res = await run(acts(db2).begin_stage, StageRequest(raw2, "stage1"))
    assert res.skipped_terminal and not res.ok


async def test_quota_is_a_result_in_every_model_calling_activity() -> None:
    db, raw = await prepared(behaviors={"facts": ["quota"], "coherence": ["quota"], "1": ["quota"]})
    db.sections[0].update(state="complete", version=True)
    db.sections[1].update(state="complete", version=True)
    assert (
        await run(acts(db).capture_facts, FactsRequest(raw, (db.sections[0]["id"],)))
    ).quota_suspended
    assert (await run(acts(db).coherence_pass, RunRequest(raw))).quota_suspended
    db.sections[0].update(state="pending", version=False)
    out = await run(acts(db).write_section, section_job(db, "1", raw))
    assert out.quota_suspended and not out.skipped_terminal


# -- write_section -------------------------------------------------------------------------------
async def test_write_section_returns_identifiers_only() -> None:
    db, raw = await prepared()
    out = await run(acts(db).write_section, section_job(db, "2", raw))
    assert out.state == "complete" and out.version_id
    assert CANARY not in repr(out)  # WA-4: no text in a result
    assert CANARY in db.content["2"]  # the text went to the engine, not into the result
    # engine 1.5.0 deletes a completed section's checkpoint rows, so none is written for one (WA-13)
    assert db.count("record_checkpoint") == 0


async def test_a_gap_keeps_its_inspection_checkpoint() -> None:
    db, raw = await prepared(behaviors={"retrieve:scope": ["insufficient", "insufficient"]})
    out = await run(acts(db).write_section, section_job(db, "2", raw))
    assert out.state == "gap" and db.count("record_checkpoint") == 1


async def test_write_section_is_idempotent_for_a_section_this_run_wrote() -> None:
    db, raw = await prepared()
    job = section_job(db, "2", raw)
    await run(acts(db).write_section, job)
    calls = db.count("call_model:2")
    again = await run(acts(db).write_section, job)
    assert (
        again.state == "complete" and db.count("call_model:2") == calls
    )  # repeat costs nothing (WA-5)


async def test_write_section_never_writes_a_terminal_run() -> None:
    db, raw = await prepared()
    db.status = "cancelled"
    out = await run(acts(db).write_section, section_job(db, "2", raw))
    assert out.skipped_terminal and db.count("save_section") == 0


async def test_write_section_scope_is_reresolved_first() -> None:
    db, raw = await prepared()
    await run(acts(db).write_section, section_job(db, "2", raw))
    assert db.count("reresolve") >= 1 and db.count("retrieve") >= 1


async def test_a_gap_is_saved_when_evidence_stays_insufficient() -> None:
    db, raw = await prepared(behaviors={"retrieve:scope": ["insufficient", "insufficient"]})
    out = await run(acts(db).write_section, section_job(db, "2", raw))
    assert out.state == "gap" and out.gap_reason == "no_evidence"


async def test_unknown_section_fails_content_free() -> None:
    db, raw = await prepared()
    out = await run(acts(db).write_section, SectionJob(str(UUID(int=9)), "stage2", raw))
    assert out.state == "failed" and out.failure_reason == "internal"


# -- orchestration -------------------------------------------------------------------------------
async def test_outline_from_pack_gated_and_revised() -> None:
    db, raw = FakeDb(), make_input()
    step = await run(acts(db).outline, OutlineRequest(raw))
    assert (
        step.saved and len(step.saved.section_ids) == 3 and db.status == "awaiting_outline_approval"
    )
    db.outline_state = "revising"
    step = await run(acts(db).outline, OutlineRequest(raw, (("1", "intro"), ("7", "price"))))
    assert [s["ref"] for s in db.sections] == ["1", "7"] and db.sections[0]["foundation"] is True


async def test_outline_regeneration_is_never_gated() -> None:
    db, raw = FakeDb(), make_input(origin="regeneration", outline_gate=False)
    step = await run(acts(db).outline, OutlineRequest(raw))
    assert step.saved and db.status == "pending"


async def test_capture_facts_rejects_a_malformed_answer_without_echoing_it() -> None:
    db, raw = await prepared()
    db.sections[0].update(state="complete", version=True)
    api = FakeEngineApi(db)

    async def bad(*a, **k):  # noqa: ANN002, ANN003, ANN202
        return type("A", (), {"text": f"not json {CANARY}"})()

    api.call_model = bad  # type: ignore[method-assign]
    with pytest.raises(ApplicationError) as info:
        await run(
            GenerationActivities(api).capture_facts, FactsRequest(raw, (db.sections[0]["id"],))
        )
    assert info.value.type == errors.ERR_SCHEMA and CANARY not in str(info.value)


async def test_coherence_surfaces_a_conflict_once() -> None:
    db, raw = await prepared(conflict_value="999")
    for s in db.sections:
        s.update(state="complete", version=True)
    step = await run(acts(db).coherence_pass, RunRequest(raw))
    assert step.verdict == "conflicted" and step.conflict_count == 1
    assert db.count("call_model:coherence") == 1  # not retried (WP-16)


async def test_fail_run_is_guarded_and_reports_whether_it_ended_the_run() -> None:
    db, raw = await prepared()
    first = await run(acts(db).fail_run, FailRequest(raw, "internal", "stage1"))
    second = await run(acts(db).fail_run, FailRequest(raw, "internal", "stage1"))
    assert first.ok and not second.ok and db.events.count("GenerationFailed") == 1  # WEV-5


async def test_heartbeats_beat_in_the_background_with_ids_only() -> None:
    import asyncio

    from llm_retrieval_generation_workers.activities.heartbeat import heartbeating

    beats: list[tuple] = []
    env = ActivityEnvironment()
    env.on_heartbeat = lambda *d: beats.append(d)

    async def long_call() -> None:
        async with heartbeating("sec-1", "stage2", interval=0.01):
            await asyncio.sleep(0.12)

    await env.run(long_call)
    assert len(beats) >= 3 and all(b == ("sec-1", "stage2") for b in beats)


async def test_the_guard_feeds_the_load_shedder_only_from_model_calling_activities(
    monkeypatch,  # noqa: ANN001
) -> None:
    """A Gateway answer counts as ok, a quota refusal as refused; `outline` and failures count nothing."""
    from llm_retrieval_generation_workers import shedding

    seen: list[bool] = []
    monkeypatch.setattr(shedding, "record", lambda tenant, *, refused: seen.append(refused))
    db, raw = await prepared()
    await run(acts(db).outline, OutlineRequest(raw))  # no model call (LW-9)
    assert seen == []
    db.sections[0].update(state="complete", version=True)
    await run(acts(db).coherence_pass, RunRequest(raw))  # one section: returns early, no model call
    assert seen == []
    db.sections[1].update(state="complete", version=True)
    await run(acts(db).coherence_pass, RunRequest(raw))
    assert seen == [False]
    db2, raw2 = await prepared(behaviors={"coherence": ["quota"]})
    db2.sections[0].update(state="complete", version=True)
    db2.sections[1].update(state="complete", version=True)
    await run(acts(db2).coherence_pass, RunRequest(raw2))
    assert seen == [False, True]


async def test_a_failing_translator_still_leaves_a_fixed_error() -> None:
    db, raw = await prepared()
    api = FakeEngineApi(db)

    async def boom(ctx):  # noqa: ANN001, ANN202
        raise RuntimeError(CANARY)

    def bad(exc: Exception) -> Exception:
        raise RuntimeError(CANARY)

    api.reresolve = boom  # type: ignore[method-assign]
    api.translate = bad  # type: ignore[method-assign]
    with pytest.raises(ApplicationError) as e:
        await run(GenerationActivities(api).run_extraction, RunRequest(raw))
    assert CANARY not in str(e.value) and e.value.type == errors.ERR_INTERNAL


async def test_stage_2_gets_the_established_facts_and_stage_1_does_not() -> None:
    """Engine 1.5.0: the facts stage 1 recorded reach stage 2's prompt, in memory only."""
    db, raw = await prepared()
    db.facts = [("contract_value", "100")]
    seen: list[str] = []
    api = fe.FakeEngineApi(db)
    orig = api.compose_prompt

    def spy(**kw):  # noqa: ANN003, ANN202
        seen.append(kw["user_context"])
        return orig(**kw)

    api.compose_prompt = spy  # type: ignore[method-assign]
    a = GenerationActivities(api)
    await run(a.write_section, section_job(db, "1", raw))  # stage 2 job (section_job)
    assert any("contract_value: 100" in s for s in seen)
    seen.clear()
    job = section_job(db, "2", raw)
    stage1 = type(job)(job.section_id, "stage1", job.run_input)
    await run(a.write_section, stage1)
    assert seen and all(s == "" for s in seen) and db.count("load_facts") == 1


async def test_a_content_integrity_failure_is_not_retried() -> None:
    from llm_retrieval_generation_workers.activities._guard import code_for

    api = fe.FakeEngineApi(FakeDb())
    assert code_for(api, fe.ContentIntegrityFailure()) == (errors.ERR_INTERNAL, True)
    assert code_for(api, fe.ContentUnavailable()) == (errors.ERR_INTERNAL, False)


async def test_a_prompt_screening_failure_is_not_retried() -> None:
    """Engine 1.7.0: ``ContentCheckFailed`` and ``ProfileInvalid`` are terminal, never a pass."""
    from llm_retrieval_generation_workers.activities._guard import code_for

    api = fe.FakeEngineApi(FakeDb())
    assert code_for(api, fe.ContentCheckFailed("system", "r1")) == (errors.ERR_INTERNAL, True)
    assert code_for(api, fe.ProfileInvalid()) == (errors.ERR_INTERNAL, True)


async def test_a_regeneration_gives_the_refiner_the_established_facts() -> None:
    """Engine 1.6.0: ``refine_instruction`` takes the ``FactView`` ``load_facts`` returns (FC-18)."""
    db, raw = await prepared()
    db.facts = [("contract_value", "100")]
    raw = {**raw, "origin": "regeneration", "base_version_id": str(uuid4())}
    db.sections[0].update(state="complete", version=True)
    await run(acts(db).write_section, section_job(db, "1", raw))
    assert db.refined_with and [(f.fact_key, f.value) for f in db.refined_with[0]] == [
        ("contract_value", "100")
    ]
    assert db.count("load_facts") == 1  # one read serves the refiner and the prompt


async def test_an_original_run_does_not_call_the_refiner() -> None:
    db, raw = await prepared()
    await run(acts(db).write_section, section_job(db, "2", raw))
    assert db.refined_with == []
