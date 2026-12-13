"""The patch-marker registry and the retention rule (LLD §5.5, WV-1..WV-4).

Any change to the order or number of commands in a workflow uses ``workflow.patched("<id>")`` so
old histories replay unchanged. Add its id here with the date, use
the id in the workflow with ``workflow.patched``, and remove both only when ``retention_days``
have passed since the build that introduced it was fully rolled out (WV-4).
"""

from __future__ import annotations

from dataclasses import dataclass

from llm_retrieval_generation_workers import tuning


@dataclass(frozen=True, slots=True)
class Patch:
    """One marker in use."""

    id: str
    workflow: str
    introduced: str
    """ISO date of the build that first emitted it."""
    reason: str


PATCHES: tuple[Patch, ...] = (
    Patch(
        "slots-released-tombstones",
        "TenantSlots",
        "2026-12-13",
        "a released or withdrawn request id is remembered and never granted later",
    ),
    Patch(
        "slot-request-id-per-run",
        "SectionWorkflow",
        "2026-12-13",
        "the slot request id carries the run id, so a re-run is not refused by a tombstone",
    ),
    Patch(
        "slot-release-shielded",
        "SectionWorkflow",
        "2026-12-13",
        "a cancel while release_slot retries no longer cancels the release",
    ),
)


def retention_days() -> int:
    """A marker stays until no older run can be open (WV-4): gate + suspension + run."""
    return tuning.REVIEW_GATE_DAYS + tuning.SUSPEND_MAX_DAYS + -(-tuning.RUN_MAX_SECONDS // 86_400)
