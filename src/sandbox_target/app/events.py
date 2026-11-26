"""Realtime event feed for the synthetic sandbox target.

Every mutating request publishes an :class:`Event` to the module-level singleton
``BUS`` (from the app middleware), so a monitor / red-team observes the live feed
via ``BUS.subscribe()`` (async generator) or the capped ``BUS.log``. The EventBus
implementation is shared (:mod:`minired.eventbus`); only the domain ``Event`` fields
live here, kept local so the sandbox target stays self-contained (no cross-target
import). NOT a real system — every value is fake.
"""
from __future__ import annotations

from datetime import datetime, timezone

from pydantic import Field

from minired.eventbus import Event as _Event, EventBus


class Event(_Event):
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    kind: str                      # coarse surface, e.g. "checkout" | "kyc" | "wallet"
    path: str                      # request path that mutated state
    method: str                    # HTTP method (a mutating verb)


BUS = EventBus()
