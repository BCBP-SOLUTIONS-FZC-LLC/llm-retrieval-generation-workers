"""Load shedding by tier (LLD §12.4, LW-17). Process-level; workflows never import this.

When the Gateway keeps answering ``429`` across many tenants (a rate or capacity pattern, not one
tenant's quota), the **standard** queue slows: the worker lowers the activity slots it hands out
in steps and gives them back when the refusals stop, so enterprise and strict runs keep moving.
It never rejects a start: sections wait in the queue (§12.4).

The signal is one record per model-calling activity attempt (``activities/_guard.py``): ``refused``
when the Gateway said ``429`` (``QuotaRefused``), else not. Over the last ``window`` seconds the
shedder counts the calls, the refusals and the **distinct tenants refused**. A step down needs all
four: enough calls to mean something, a refusal share at or above the threshold, refusals from at
least ``min_tenants`` tenants, and those tenants at least ``min_tenant_share`` percent of the
tenants seen (a few tenants over their own quota are not a capacity problem; a 429 does not say
which kind it is, so a Gateway signal would be better). One step is taken per window while that
holds, one given back per window while it does not. The tenants are held as hashes in memory for
one window and never logged or labelled (OBS-2).

``ponytail:`` the unit is an activity attempt, not a Gateway call (an activity makes several), and
the thresholds are starting values (§16) to calibrate on a real Gateway. The slot supplier below is
the SDK's experimental ``CustomSlotSupplier``.

Replay safety: not workflow code. Security: no content, no identifiers kept past one window.
"""

from __future__ import annotations

import asyncio
import contextvars
import threading
import time
from collections import deque
from collections.abc import Callable

from temporalio.worker import (
    CustomSlotSupplier,
    SlotMarkUsedContext,
    SlotPermit,
    SlotReleaseContext,
    SlotReserveContext,
)


class LoadShedder:
    """How many slots of ``base`` a standard queue may use, given the Gateway's recent answers."""

    def __init__(
        self,
        *,
        base: int,
        threshold_percent: int,
        window_seconds: float,
        min_tenants: int = 3,
        min_calls: int = 20,
        min_tenant_share: int = 50,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base = base
        self._threshold = threshold_percent
        self._window = window_seconds
        self._min_tenants = min_tenants
        self._min_calls = min_calls
        self._min_tenant_share = min_tenant_share
        self._clock = clock
        self._events: deque[tuple[float, int, bool]] = deque()
        self._steps = 0
        self._stepped_at = clock()
        self._step_size = max(1, base // 4)  # four steps from full speed to one slot
        self._lock = threading.RLock()  # record (event loop) and steps (scrape thread) meet here

    def record(self, tenant: str, *, refused: bool) -> None:
        """One model-calling activity attempt and whether the Gateway refused it (``429``)."""
        now = self._clock()
        with self._lock:
            self._events.append((now, hash(tenant), refused))
            self._advance(now)

    @property
    def steps(self) -> int:
        """How many steps the queue has slowed (0 is full speed)."""
        with self._lock:
            self._advance(self._clock())
            return self._steps

    def limit(self) -> int:
        """The activity slots to hand out now. Never below one, never above ``base``."""
        return max(1, self._base - self.steps * self._step_size)

    def _under_pressure(self, since: float) -> bool:
        """Whether the window that just ended (events since ``since``) shows a capacity problem."""
        seen = [(t, r) for at, t, r in self._events if at >= since]
        refused = [t for t, r in seen if r]
        tenants = {t for t, _ in seen}
        return (
            len(seen) >= self._min_calls
            and len(refused) * 100 >= self._threshold * len(seen)
            and len(set(refused)) >= self._min_tenants
            # a capacity problem touches most tenants; a few over their quota among many do not
            and len(set(refused)) * 100 >= self._min_tenant_share * len(tenants)
        )

    def _advance(self, now: float) -> None:
        if now - self._stepped_at >= self._window:  # judge the window that just ended, then move on
            if self._under_pressure(self._stepped_at):
                self._steps = min(self._steps + 1, -(-(self._base - 1) // self._step_size))
            elif self._steps:
                self._steps -= 1
            self._stepped_at = now
        while self._events and now - self._events[0][0] > self._window:
            self._events.popleft()


class SheddingSlotSupplier(CustomSlotSupplier):
    """Activity slots up to ``LoadShedder.limit()``, which follows the Gateway's answers."""

    def __init__(self, shedder: LoadShedder, *, poll_seconds: float = 0.25) -> None:
        self._shedder = shedder
        self._poll = poll_seconds
        self._reserved = 0
        self._lock = threading.Lock()  # the SDK may call the sync methods from its own thread

    async def reserve_slot(self, ctx: SlotReserveContext) -> SlotPermit:
        """Wait (without a busy loop) until a slot is under the current limit."""
        while True:
            with self._lock:
                if self._reserved < self._shedder.limit():
                    self._reserved += 1
                    return SlotPermit()
            await asyncio.sleep(self._poll)  # the limit moves with time

    def try_reserve_slot(self, ctx: SlotReserveContext) -> SlotPermit | None:
        """An eager task takes a slot only if one is free now."""
        with self._lock:
            if self._reserved >= self._shedder.limit():
                return None
            self._reserved += 1
            return SlotPermit()

    def mark_slot_used(self, ctx: SlotMarkUsedContext) -> None:
        """Nothing to track: a reserved slot counts whether or not a task is running on it."""

    def release_slot(self, ctx: SlotReleaseContext) -> None:
        """Give the slot back."""
        with self._lock:
            self._reserved = max(0, self._reserved - 1)


# the one shedder of this process: ``worker.py`` installs it on a standard queue; tests their own
_active: LoadShedder | None = None


def install(shedder: LoadShedder | None) -> None:
    """Set (or clear) the process's shedder."""
    global _active  # noqa: PLW0603 - one per process, like the metrics
    _active = shedder


def record(tenant: str, *, refused: bool) -> None:
    """Feed the process's shedder, if there is one (only a standard queue has)."""
    if _active is not None:
        _active.record(tenant, refused=refused)


# Did this activity attempt reach the Gateway? A box, not a flag, so a copied context (a graph node
# run as its own task) still writes to the one the guard reads.
_reached: contextvars.ContextVar[list[bool] | None] = contextvars.ContextVar(
    "gateway_reached", default=None
)


def begin_attempt() -> list[bool]:
    """Start tracking one activity attempt (the guard calls this)."""
    box = [False]
    _reached.set(box)
    return box


def reached_gateway() -> None:
    """Say the Gateway is about to answer (the adapter's model and verify calls call this)."""
    if (box := _reached.get()) is not None:
        box[0] = True
