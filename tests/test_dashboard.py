"""Dashboard self-checks — drive the ASGI app in-process (no live server).

``POST /api/run`` here actually runs the engine end-to-end against the in-process
sandbox target, so a CONFIRMED refund-race finding is proven, not stubbed.
"""
import httpx
import pytest

from dashboard.app import app


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", timeout=30
    )


@pytest.mark.asyncio
async def test_api_campaigns_lists_all():
    async with _client() as c:
        r = await c.get("/api/campaigns")
    assert r.status_code == 200
    data = r.json()
    assert len(data) >= 9, f"expected >= 9 campaigns, got {len(data)}"
    assert any("refund-race" in c["name"] for c in data), "refund-race campaign missing"
    assert any(c["file"].endswith("config/campaigns/refund_race.yaml") for c in data)


@pytest.mark.asyncio
async def test_api_run_refund_race_confirmed():
    async with _client() as c:
        r = await c.post("/api/run", json={"campaign": "config/campaigns/refund_race.yaml"})
    assert r.status_code == 200, r.text
    state = r.json()
    assert state["findings"], "campaign produced no finding"
    f = state["findings"][0]
    assert f["verdict"] == "CONFIRMED", f"expected CONFIRMED, got {f['verdict']}"
    assert f["invariant_violated"] == "INV-REFUND-LE-PAID"
    assert any("/wallet/refund" in c for c in f["poc_curl"]), "PoC must include the refund call"


@pytest.mark.asyncio
async def test_api_run_rejects_unknown_campaign():
    async with _client() as c:
        r = await c.post("/api/run", json={"campaign": "config/invariants/invariants.example.yaml"})
    assert r.status_code == 400
