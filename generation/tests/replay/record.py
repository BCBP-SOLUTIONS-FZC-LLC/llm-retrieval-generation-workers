"""Record the committed replay histories (LLD §18.2, WV-3). Run by a person: ``make record-histories``.

Until the first deploy these may be re-recorded in the same change as the workflow change, with a
CHANGELOG line. From the first deploy a patch marker is required and these are never re-recorded to
make a failing replay pass. Histories carry identifiers, enums and counts only (WS-6).
"""

import asyncio
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import conftest  # noqa: F401  (installs the fake engine as `rag.engine`, as the suites do)
from fake_engine import FakeDb, make_input
from harness import stack
from history import family
from temporalio.client import WorkflowHistory

OUT = Path(__file__).parent / "histories"


def _save(name: str, history: WorkflowHistory) -> None:
    (OUT / f"{name}--{history.workflow_id.replace(':', '~')}.json").write_text(history.to_json())


async def _extraction(db: FakeDb, name: str, *, then=None) -> None:  # noqa: ANN001
    async with stack(db, queue="llm-extraction") as s:
        h = await s.client.start_workflow(
            "ExtractionWorkflow",
            make_input(kind="extraction", outline_gate=False),
            id=f"{name}-{uuid4().hex[:8]}",
            task_queue="llm-extraction",
        )
        if then:
            await then(s, h)
        await h.result()
        _save(name, await h.fetch_history())


async def main() -> None:
    OUT.mkdir(exist_ok=True)
    for old in OUT.glob("*.json"):
        old.unlink()

    async with stack() as s:  # gated, revised, approved
        h, _ = await s.start()
        await s.wait_status("awaiting_outline_approval")
        await s.revise(h, [("1", "intro"), ("2", "scope")])
        await s.wait_status("awaiting_outline_approval")
        await s.approve(h)
        await h.result()
        _save("document_gated_revised_approved", await h.fetch_history())

    async with stack() as s:  # waiting at the gate for hours, then cancelled
        h, _ = await s.start()
        await s.wait_status("awaiting_outline_approval")
        await s.env.sleep(timedelta(hours=3))
        await s.cancel(h)
        await h.result()
        _save("document_gate_wait_cancelled", await h.fetch_history())

    async with stack(FakeDb(behaviors={"2": ["quota"]})) as s:  # quota suspend, then resume
        h, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        await s.resume(h)
        await h.result()
        _save("document_quota_suspend_resume", await h.fetch_history())

    async with stack(FakeDb(behaviors={"scope": ["ok", "freeze"]})) as s:  # freeze, then resume
        h, _ = await s.start(outline_gate=False)
        await s.wait_status("suspended")
        await asyncio.sleep(0.5)
        s.db.frozen = False
        await s.resume(h)
        await h.result()
        _save("document_freeze_pause_resume", await h.fetch_history())

    async with stack(FakeDb(behaviors={"scope": ["ok", "freeze"]})) as s:  # 30 days frozen
        h, _ = await s.start(outline_gate=False)
        await h.result()
        _save("document_freeze_30_days_fails", await h.fetch_history())

    async with stack(
        FakeDb(behaviors={"1": ["inference"] * 3})
    ) as s:  # a failed foundation section
        h, raw = await s.start(outline_gate=False)
        await h.result()
        for i, hist in enumerate(await family(s.client, h, raw["tenant_id"])):
            _save(f"document_failed_family_{i}", hist)

    await _extraction(FakeDb(), "extraction_complete")

    async def _resume(s, h):  # noqa: ANN001, ANN202
        await s.wait_status("suspended")
        await s.resume(h)

    await _extraction(
        FakeDb(behaviors={"extract": ["quota"]}), "extraction_quota_suspend_resume", then=_resume
    )

    async def _unfreeze(s, h):  # noqa: ANN001, ANN202
        await s.wait_status("suspended")
        s.db.frozen = False
        await s.resume(h)

    await _extraction(
        FakeDb(behaviors={"scope": ["freeze"]}), "extraction_freeze_pause_resume", then=_unfreeze
    )


if __name__ == "__main__":
    asyncio.run(main())
