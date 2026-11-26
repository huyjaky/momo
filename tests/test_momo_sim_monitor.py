"""Self-check: the ContinuousMonitor DISCOVERS a realtime invariant breach.

The test never asserts the sandbox's own state. It boots the live MoMo-sim app
(the traffic generator auto-starts via lifespan), starts the monitor as a
background task, then — as adversarial *live* traffic — funds one order through
the normal API and fires a burst of concurrent refunds on it. The assertion is
that the MONITOR caught the breach (INV-REFUND-LE-PAID) purely by observing live
state, proving detection is continuous, not a pre-scripted assert.
"""
import asyncio

import httpx

from momo_sim.app import app
from momo_sim.monitor import ContinuousMonitor


async def test_monitor_discovers_live_refund_race(tmp_path, monkeypatch):
    # Widen the seeded TOCTOU window so the concurrent burst reliably races.
    monkeypatch.setenv("MOMO_SIM_RACE_WINDOW", "0.1")

    stop = asyncio.Event()
    monitor = ContinuousMonitor(artifact_dir=str(tmp_path / "findings"))
    transport = httpx.ASGITransport(app=app)

    async with app.router.lifespan_context(app):  # starts the self-driving traffic generator
        task = asyncio.create_task(monitor.run(stop))
        try:
            await asyncio.sleep(0.1)  # let the monitor subscribe to the live feed
            async with httpx.AsyncClient(transport=transport, base_url="http://sim") as client:
                # Fund an order through the NORMAL endpoints (live API — no state poking).
                await client.post("/wallet/topup", json={"user": "attacker", "amount": 100_000})
                r = await client.post(
                    "/miniapp/mini_shop/order", json={"user": "attacker", "amount": 50_000}
                )
                oid = r.json()["order_id"]

                # Adversarial live traffic: a burst of concurrent refunds on one order.
                await asyncio.gather(
                    *[client.post("/wallet/refund", json={"order_id": oid}) for _ in range(6)],
                    return_exceptions=True,
                )

                # Wait briefly for the monitor to observe the breach via the feed.
                for _ in range(60):
                    if any(f.invariant_violated == "INV-REFUND-LE-PAID" for f in monitor.findings):
                        break
                    await asyncio.sleep(0.05)
        finally:
            stop.set()
            await task  # clean shutdown

    # Assert the MONITOR discovered it — not the sandbox state directly.
    hits = [f for f in monitor.findings if f.invariant_violated == "INV-REFUND-LE-PAID"]
    assert hits, "monitor did not discover the live refund-race breach"
    f = hits[0]
    assert f.verdict.value == "CONFIRMED"
    assert f.evidence.get("offending_orders"), "finding must carry the offending order as evidence"
    assert "triggering_event" in f.evidence, "finding must carry the triggering live event"
