"""Cross-system chained assessment + chained what-if self-checks (offline, in-process).

Covers §4.1-4.4 of the repositioning: capability propagation (a hop is reachable only
once an earlier verified hop grants its scopes), observed vs modeled impact attribution,
the reset-less chain proxy, and the cascade-aware greedy remediation ordering.
"""
import asyncio
from pathlib import Path

import re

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
from minired.chain_planner import DeterministicChainPlanner, LLMChainPlanner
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
    assert rep.baseline["fully_verified_hops"] == 3   # P6, P7, P8 — the rest ride a modeled grant
    # Observed money (P6 tamper, 999,999) and conditional money are ranked separately.
    assert [s.control for s in rep.observed] == ["server_side_price"]
    assert rep.observed[0].removed_vnd == 999_999 and rep.observed[0].recommendation == "recommend"
    top = rep.conditional[0]
    assert top.control == "deeplink_tenant_check", "the cascade control leads the conditional ranking"
    assert top.recommendation == "conditional" and len(top.hops_blocked) >= 4
    assert not rep.rejected and rep.combined_regression_passed
    assert all(s.regression_passed for s in rep.observed + rep.conditional)
    assert rep.residual_all["observed_realized_vnd"] == rep.residual_all["conditional_realized_vnd"] == 0
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_hop_evidence_separates_fully_and_locally_verified():
    rep = await run_chain_from_profile(JUNIOR, ECO)
    ev = {h.playbook: h.evidence for h in rep.hops}
    fully = ("P6", "P7", "P8")   # reachable from the dev's own scopes
    assert all(ev[p] == "fully_verified" for p in fully)
    assert all(ev[p] == "locally_verified" for p in ev if p not in fully)
    assert rep.evidence_counts["fully_verified"] == 3


@pytest.mark.asyncio
async def test_control_failing_business_regression_is_never_ranked(monkeypatch):
    from minired import regression

    op, check = regression.POSITIVE["server_side_price"]

    async def fails_when_on(c):  # valid at baseline, breaks honest checkout once the control is on
        if control_plane.enabled("server_side_price"):
            return False, "honest checkout rejected"
        return await check(c)

    monkeypatch.setitem(regression.POSITIVE, "server_side_price", (op, fails_when_on))
    rep = await chain_what_if(JUNIOR, ECO)
    assert [x.control for x in rep.rejected] == ["server_side_price"]
    assert "server_side_price" not in {s.control for s in rep.observed + rep.conditional}
    assert rep.residual_all["observed_realized_vnd"] == 999_999, "the unfixed tamper stays as residual"


@pytest.mark.asyncio
async def test_every_positive_check_passes_at_baseline_and_with_its_control():
    from minired import regression

    res = await regression.check_all(list(regression.POSITIVE))
    bad = {c: r.detail for c, r in res.items() if not r.recommendable}
    assert not bad, bad


class _PivotFirstLLM:
    """Offline mock planner LLM: parses the frontier out of the prompt and picks the hop
    that grants the most capabilities (pivot-first), proving the LLM reorders selection."""

    def complete(self, system, messages, **kw):
        prompt = messages[-1]["content"]
        best, best_n = None, -1
        for m in re.finditer(r"id=(P\d)\b.*?grants=(\[[^\]]*\]|\S+)", prompt):
            pid, grants = m.group(1), m.group(2)
            n = 0 if grants in ("[]", "None") else grants.count(":") + grants.count(",") + 1
            if n > best_n:
                best, best_n = pid, n
        return f'{{"playbook": "{best}", "hypothesis": "{best} grants the most reach"}}'


class _JunkLLM:
    def complete(self, system, messages, **kw):
        return "sorry, I can't do that"


@pytest.mark.asyncio
async def test_llm_planner_drives_hop_order_oracle_still_verifies():
    eco = load_ecosystem(ECO)
    rep = await run_chain(eco, ["miniapp:read", "miniapp:write"], breach_id="bp",
                          planner="llm", llm=_PivotFirstLLM())
    assert rep.planner == "llm"
    assert set(rep.verified) == {f"P{i}" for i in range(1, 10)}, "same verified set — oracle unchanged"
    verified_in_order = [h for h in rep.hops if h.status == VERIFIED]
    # The LLM is handed {P6,P7,P8} first and must pick the pivot P7 (3 grants) before cashing out.
    assert verified_in_order[0].playbook == "P7"
    assert verified_in_order[0].proposed_by == "llm" and verified_in_order[0].order == 1
    assert verified_in_order[0].hypothesis, "the planner's reason is recorded"


@pytest.mark.asyncio
async def test_llm_planner_falls_back_to_deterministic_on_junk():
    eco = load_ecosystem(ECO)
    rep = await run_chain(eco, ["miniapp:read", "miniapp:write"], breach_id="bp",
                          planner="llm", llm=_JunkLLM())
    # A useless LLM never crashes the chain and never gets credited: every hop falls back.
    assert set(rep.verified) == {f"P{i}" for i in range(1, 10)}
    assert all(h.proposed_by == "deterministic" for h in rep.hops)


def test_planner_picks_only_from_the_reachable_frontier():
    eco = load_ecosystem(ECO)
    frontier = [e for e in eco.primitives if e.id in ("P6", "P7", "P8")]
    choice = LLMChainPlanner(llm=_PivotFirstLLM()).choose(
        frontier, {"miniapp:read", "miniapp:write"}, {}, [])
    assert choice.playbook in {"P6", "P7", "P8"} and choice.proposed_by == "llm"
    det = DeterministicChainPlanner().choose(frontier, set(), {}, [])
    assert det.playbook == "P6" and det.proposed_by == "deterministic"  # lowest id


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
