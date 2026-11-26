"""Self-check: the MoMo-sim target generates its own realtime data.

The test issues NO writes — it only boots the app (which auto-starts the traffic
generator via lifespan), waits, and observes. That the event log grows and
``/telemetry`` changes on its own is the proof the data is self-generated in
realtime, with no pre-scripted scenario.
"""
import asyncio

import httpx

from momo_sim.app import app
from momo_sim.events import BUS


async def test_data_is_self_generated_in_realtime():
    transport = httpx.ASGITransport(app=app)
    # Drive the ASGI lifespan so startup/shutdown (the traffic generator) run;
    # httpx's ASGITransport alone does not trigger lifespan events.
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://sim") as client:
            await asyncio.sleep(0.3)  # let the generator warm up

            log_before = len(BUS.log)
            snap1 = (await client.get("/telemetry")).json()

            await asyncio.sleep(1.2)  # ~1.5s total of self-driven traffic

            log_after = len(BUS.log)
            snap2 = (await client.get("/telemetry")).json()

    # (a) the live event feed grew by several events on its own
    assert log_after - log_before >= 3, f"only {log_after - log_before} events emitted"

    # (b) state evolved between the two reads — no write came from this test
    assert snap2 != snap1, "telemetry did not change — data is not realtime"
    assert len(snap2["ledger"]) > len(snap1["ledger"]), "no new money activity"

    # double-entry integrity: the ledger always nets to zero
    assert sum(e["amount"] for e in snap2["ledger"]) == 0
