"""Realtime event stream for the MoMo-sim target (synthetic).

Every state mutation publishes an :class:`Event` to the module-level singleton
``BUS``. A monitor/red-team subscribes to the live feed via ``BUS.subscribe()``
(an async generator) and/or reads the capped append-only ``BUS.log``. The EventBus
implementation is shared (:mod:`minired.eventbus`); only the domain ``Event`` fields
live here. NOT a real system — every value is fake.
"""
from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from pydantic import Field

from minired.eventbus import Event as _Event, EventBus


class Event(_Event):
    id: str = Field(default_factory=lambda: uuid4().hex)
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    kind: str                      # topup | order | refund | transfer | promo_claim | kyc_upgrade
    actor: str                     # user id
    payload: dict = Field(default_factory=dict)


BUS = EventBus()
