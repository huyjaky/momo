"""Shared async in-process pub/sub for the synthetic targets (DRY).

Both synthetic targets (:mod:`momo_sim.events` and :mod:`sandbox_target.app.events`)
publish every state mutation to a module-level :class:`EventBus` singleton; a monitor
/ red-team reads the live feed via ``BUS.subscribe()`` (an async generator) and/or the
capped append-only ``BUS.log``. This is the single EventBus implementation — each target
keeps its own ``BUS`` singleton and its own :class:`Event` subclass (domain fields).
NOT a real system — every value is fake.
"""
from __future__ import annotations

import asyncio

from pydantic import BaseModel


class Event(BaseModel):
    """Base realtime event. Each target subclasses this with its own domain fields."""


class EventBus:
    """Async in-process pub/sub with a capped append-only log.

    ``publish`` is sync (called from the state helpers / middleware on the app event
    loop, the only place a subscriber queue exists) so ``put_nowait`` is loop-safe; a
    slow subscriber's bounded queue drops on overflow rather than stalling the app.
    """

    def __init__(self, log_cap: int = 1000, sub_max: int = 1000) -> None:
        self.subscribers: set[asyncio.Queue] = set()
        self.log: list[Event] = []
        self._log_cap = log_cap
        self._sub_max = sub_max

    def publish(self, event: Event) -> None:
        self.log.append(event)
        if len(self.log) > self._log_cap:
            del self.log[0]
        for q in list(self.subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                pass  # slow monitor: drop this event rather than stall producers

    async def subscribe(self):
        q: asyncio.Queue = asyncio.Queue(maxsize=self._sub_max)
        self.subscribers.add(q)
        try:
            while True:
                yield await q.get()
        finally:
            self.subscribers.discard(q)
