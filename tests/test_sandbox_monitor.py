"""Self-check: the reusable AnomalyMonitor DETECTS the abnormal point on the
deterministic sandbox target.

Boots ``sandbox_target.app.main:app`` in-process (no lifespan — the sandbox is
request-driven), starts an :class:`~minired.monitor.AnomalyMonitor` subscribed to
the sandbox ``BUS``, then fires ONE deterministic single-request case — P6
amount-tamper: a tampered ``amount=1`` on a 1,000,000 "gold" order breaks
INV-AMOUNT-SERVERSIDE in one shot. The assertion is that the MONITOR caught which
invariant broke, purely by observing the live feed + snapshot — detection, not a
pre-scripted assert. Single request, so deterministic (no race).
"""
import asyncio
from pathlib import Path

import httpx
import pytest

from minired.config_loader import load_invariants
from minired.monitor import AnomalyMonitor
from sandbox_target.app.events import BUS
from sandbox_target.app.main import app
from sandbox_target.app.state import reset_state, snapshot

INVARIANTS = Path(__file__).resolve().parents[1] / "config" / "invariants" / "invariants.example.yaml"


@pytest.mark.asyncio
async def test_monitor_detects_amount_tamper(tmp_path):
    reset_state()  # deterministic clean slate
    stop = asyncio.Event()
    monitor = AnomalyMonitor(
        BUS, snapshot, load_invariants(INVARIANTS), artifact_dir=str(tmp_path / "anomalies")
    )
    task = asyncio.create_task(monitor.run(stop))
    transport = httpx.ASGITransport(app=app)
    try:
        await asyncio.sleep(0.05)  # let the monitor subscribe to the live feed
        async with httpx.AsyncClient(transport=transport, base_url="http://sandbox") as client:
            # One deterministic mutating request: tampered amount < server price.
            r = await client.post(
                "/checkout/order", json={"user": "attacker", "product": "gold", "amount": 1}
            )
            assert r.status_code == 200

            # Bounded wait for the monitor to observe the breach via the feed.
            for _ in range(60):
                if monitor.by_invariant("INV-AMOUNT-SERVERSIDE"):
                    break
                await asyncio.sleep(0.05)
    finally:
        stop.set()
        await task  # clean shutdown

    # Assert the MONITOR detected the abnormal point — not the sandbox state directly.
    hits = monitor.by_invariant("INV-AMOUNT-SERVERSIDE")
    assert hits, "monitor did not detect the amount-tamper abnormal point"
    assert monitor.latest().invariant_id == "INV-AMOUNT-SERVERSIDE"
    a = hits[0]
    assert a.evidence.get("undercharged_orders"), "anomaly must carry the offending order as evidence"
    assert a.triggering_event, "anomaly must carry the triggering live event"
    assert a.triggering_event["path"] == "/checkout/order"
    assert a.triggering_event["method"] == "POST"
