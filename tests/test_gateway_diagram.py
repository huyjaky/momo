"""Gateway forwards to microservices, traces every hop, and the Mermaid views use those spans."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from minired.chain import run_chain_from_profile
from sandbox_target.app import services
from sandbox_target.app.main import app

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_gateway_routes_to_owning_service_and_traces():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        await c.post("/admin/reset")
        r = await c.post("/wallet/topup", json={"amount": 5}, headers={"X-RedTeam-Session-ID": "GW-T1"})
        assert r.status_code == 200 and r.headers["x-served-by"] == "wallet-svc"
        assert (await c.post("/nope", json={})).status_code == 404
        assert (await c.get("/wallet/topup")).status_code == 405      # owning service's 405
    [span] = services.spans(["GW-T1"])
    assert (span.service, span.store, span.status) == ("wallet-svc", "ledger-db", 200)


@pytest.mark.asyncio
async def test_chain_report_carries_mermaid_from_real_spans():
    rep = await run_chain_from_profile(
        ROOT / "config/breach_profiles/junior_miniapp_dev.example.yaml",
        ROOT / "config/ecosystem/superapp.yaml")
    verified = [h for h in rep.hops if h.status == "verified"]
    assert verified and all(h.trace for h in verified)
    seq = rep.sequence_mermaid
    assert seq.startswith("sequenceDiagram") and "participant miniapp_registry_svc" in seq
    assert seq.count("rect ") == len([h for h in rep.hops if h.status != "unreachable"])
    assert "class miniapp_registry_svc verified" in rep.topology_mermaid
