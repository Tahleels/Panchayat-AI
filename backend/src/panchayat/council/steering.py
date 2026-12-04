"""Human-interjection steering (the orchestrator side of voice barge-in).

* ``SteeringChannel.submit`` queues an interjection. With ``urgency='redirect'`` it also cancels every
  specialist turn currently in flight, so the active debate round ends within milliseconds.
* Each specialist turn runs inside ``channel.turn_scope()``. A cancellation triggered by a barge-in is
  converted into a ``Superseded`` result (the round completes normally with partial turns). Any other
  cancellation propagates.
* The Moderator node drains pending interjections into the Blackboard at the next graph step, which is
  how the user's constraint ends up in ``session.state`` without writing state from outside the runner.

We don't spawn tasks (ADK requires ``ctx.run_node`` to be awaited inline). We cancel the worker's own
task and ``uncancel()`` it, the same mechanism ``asyncio.timeout`` uses.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from panchayat.contracts.council import Interjection


class Superseded(Exception):
    """Raised inside a turn scope when a barge-in cancels the turn."""


class SteeringChannel:
    def __init__(self) -> None:
        self._pending: list[Interjection] = []
        self._inflight: set[asyncio.Task] = set()
        self._superseding: set[asyncio.Task] = set()
        self.redirect_generation = 0
        self._wake = asyncio.Event()

    # ------------------------------------------------------------ producer side (voice / text API)
    def submit(self, interjection: Interjection) -> int:
        self._pending.append(interjection)
        self._wake.set()
        cancelled = 0
        if interjection.urgency == "redirect":
            self.redirect_generation += 1
            for task in list(self._inflight):
                if not task.done():
                    self._superseding.add(task)
                    task.cancel(msg="panchayat:barge-in")
                    cancelled += 1
        return cancelled

    # ------------------------------------------------------------ consumer side (Moderator node)
    def drain(self) -> list[Interjection]:
        items, self._pending = self._pending, []
        self._wake.clear()
        return items

    @property
    def has_pending(self) -> bool:
        return bool(self._pending)

    # ------------------------------------------------------------ specialist turns
    @asynccontextmanager
    async def turn_scope(self) -> AsyncIterator[None]:
        task = asyncio.current_task()
        assert task is not None
        self._inflight.add(task)
        try:
            yield
        except asyncio.CancelledError:
            if task in self._superseding:
                self._superseding.discard(task)
                task.uncancel()
                raise Superseded() from None
            raise
        finally:
            self._inflight.discard(task)
            self._superseding.discard(task)
