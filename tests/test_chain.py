"""Cross-system chained assessment + chained what-if self-checks (offline, in-process).

Covers §4.1-4.4 of the repositioning: capability propagation (a hop is reachable only
once an earlier verified hop grants its scopes), observed vs modeled impact attribution,
the reset-less chain proxy, and the cascade-aware greedy remediation ordering.
"""
import asyncio
from pathlib import Path

import httpx
import pytest

from dashboard.app import app as dash_app
from minired.chain import (
    UNREACHABLE,
    VERIFIED,
    chain_what_if,
    run_chain,
    run_chain_from_profile,
)
from minired.ecosystem import load_ecosystem
from sandbox_target.app import controls as control_plane

ROOT = Path(__file__).resolve().parents[1]
ECO = ROOT / "config" / "ecosystem" / "superapp.yaml"
JUNIOR = ROOT / "config" / "breach_profiles" / "junior_miniapp_dev.example.yaml"
MERCHANT = ROOT / "config" / "breach_profiles" / "merchant_ops.example.yaml"


def test_ecosystem_model_loads_and_scores_effort():
    eco = load_ecosystem(ECO)
    assert {p.id for p in eco.primitives} == {f"P{i}" for i in range(1, 10)}
    assert eco.effort("deeplink_tenant_check") == 1   # S
    assert eco.effort("refund_idempotency_lock") == 2  # M


@pytest.mark.asyncio
async def test_junior_dev_chain_unlocks_everything_via_p7():
    rep = await run_chain_from_profile(JUNIOR, ECO)
    assert set(rep.verified) == {f"P{i}" for i in range(1, 10)}, "full chain should verify"
    hops = {h.playbook: h for h in rep.hops}
    # P7 is the pivot: reachable from the dev's own scopes, grants the merchant credentials.
    assert hops["P7"].enabled_by == [] and "merchant:tenantB:credentials" in hops["P7"].granted
    # Hops that only become reachable through P7's modeled grant are flagged + attributed modeled.
    assert hops["P1"].depends_on_modeled and "P7" in hops["P1"].enabled_by
    assert hops["P6"].depends_on_modeled is False, "P6 needs only the dev's own scope"
    assert rep.observed_impact.totals_vnd["financial_loss"] == 999_999   # P6, observed path
    assert rep.modeled_impact.totals_vnd["unauthorized_transfer"] == 50_000  # P1, modeled path
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_merchant_ops_chain_cannot_reach_miniapp_hops():
    rep = await run_chain_from_profile(MERCHANT, ECO)
    status = {h.playbook: h.status for h in rep.hops}
    assert status["P5"] == VERIFIED and status["P1"] == VERIFIED   # merchant-cred hops
    assert status["P7"] == UNREACHABLE and status["P6"] == UNREACHABLE, "no mini-app scopes"


@pytest.mark.asyncio
async def test_blocking_p7_cascades_through_the_modeled_chain():
    full = await run_chain_from_profile(JUNIOR, ECO)
    gated = await run_chain(load_ecosystem(ECO),
                            ["miniapp:read", "miniapp:write"], breach_id="bp",
                            control_ids=["deeplink_tenant_check"])
    # With P7 blocked, every hop that needed its granted credentials is now unreachable.
    assert len(gated.verified) < len(full.verified)
    status = {h.playbook: h.status for h in gated.hops}
    assert status["P7"] != VERIFIED
    for pb in ("P1", "P4", "P5", "P9"):
        assert status[pb] == UNREACHABLE, f"{pb} should be unreachable once P7 is blocked"
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_chain_what_if_is_cascade_and_effort_aware():
    rep = await chain_what_if(JUNIOR, ECO)
    assert rep.baseline["verified_hops"] == 9
    controls = [s.control for s in rep.greedy]
    assert "deeplink_tenant_check" in controls, "the cascade control must be chosen"
    cascade = next(s for s in rep.greedy if s.control == "deeplink_tenant_check")
    assert len(cascade.hops_blocked) >= 4, "blocking P7 should block several downstream hops"
    assert rep.residual_all["realized_vnd"] == 0
    assert control_plane.active() == []


def _dash() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=dash_app),
                             base_url="http://test", timeout=120)


@pytest.mark.asyncio
async def test_dashboard_chain_endpoints():
    async with _dash() as c:
        profs = await c.get("/api/chain/profiles")
        run = await c.post("/api/chain/run", json={"profile": "config/breach_profiles/merchant_ops.example.yaml"})
        bad = await c.post("/api/chain/run", json={"profile": "config/breach_profiles/../../etc/passwd"})
    assert profs.status_code == 200 and any(p["id"] == "bp-merchant-ops-tenantB" for p in profs.json())
    assert run.status_code == 200, run.text
    body = run.json()
    assert body["breach_id"] == "bp-merchant-ops-tenantB"
    verified = [h["playbook"] for h in body["hops"] if h["status"] == VERIFIED]
    assert "P5" in verified, "merchant-ops chain should verify the webhook-forgery hop"
    assert bad.status_code == 400, "path traversal must be rejected"
