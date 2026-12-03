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
    controls = [s.control for s in rep.conditional_ranking]
    assert "deeplink_tenant_check" in controls, "the cascade control must be chosen"
    cascade = next(s for s in rep.conditional_ranking if s.control == "deeplink_tenant_check")
    assert len(cascade.hops_blocked) >= 4, "blocking P7 should block several downstream hops"
    assert "A-P7" in cascade.assumptions, "conditional exposure names the assumption it rests on"
    assert rep.residual_all["verified_realized_vnd"] == 0
    assert rep.residual_all["conditional_realized_vnd"] == 0
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_modeled_dependency_not_counted_in_verified_ranking():
    """AC-EV-01: exposure reached only through a modeled edge never enters the Verified ranking."""
    rep = await chain_what_if(JUNIOR, ECO)
    base = rep.baseline
    # Baseline: observed-path P6 loss is verified; P1/P3/... money via the modeled P7 edge is not.
    assert base["verified_realized_vnd"] == 999_999
    assert base["conditional_realized_vnd"] == 749_999
    assert "realized_vnd" not in base, "observed and modeled are never summed into one headline"
    verified = [s.control for s in rep.verified_ranking]
    assert verified == ["server_side_price"], verified
    assert "deeplink_tenant_check" not in verified, "a control that only removes modeled exposure"
    assert all(s.assumptions == [] for s in rep.verified_ranking)
    assert sum(s.removed_vnd for s in rep.verified_ranking) == base["verified_realized_vnd"]
    assert sum(s.removed_vnd for s in rep.conditional_ranking) == base["conditional_realized_vnd"]


@pytest.mark.asyncio
async def test_assumptions_trace_to_affected_paths():
    """AC-EV-02: each assumption lists the hops it affects; baseline and post-control runs
    classify the same way."""
    base = await run_chain_from_profile(JUNIOR, ECO)
    assert set(base.assumptions) == {"A-P4", "A-P7", "A-P8"}
    for h in base.hops:
        assert h.depends_on_modeled == bool(h.assumptions)
        for aid in h.assumptions:
            assert h.playbook in base.assumptions[aid]["affects"]
    assert base.assumptions["A-P7"]["affects"] == ["P1", "P3", "P4", "P5", "P9"]
    hops = {h.playbook: h for h in base.hops}
    assert hops["P3"].assumptions == ["A-P4", "A-P7"], "assumptions compose along the path"
    assert hops["P6"].assumptions == [] and hops["P7"].assumptions == []
    after = await run_chain_from_profile(JUNIOR, ECO, control_ids=["server_side_price"])
    for h in after.hops:
        if h.status == VERIFIED:
            assert h.assumptions == hops[h.playbook].assumptions, "same classification after a control"


def test_cli_chain_whatif_prints_both_rankings(tmp_path):
    from typer.testing import CliRunner

    from minired.cli import app as cli_app

    (tmp_path / "config").symlink_to(ROOT / "config")   # artifacts land in tmp_path, not the repo
    res = CliRunner().invoke(cli_app, ["chain-whatif", "config/breach_profiles/junior_miniapp_dev.example.yaml",
                                       "--root", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "Verified Exposure Ranking" in res.output and "Conditional Exposure Ranking" in res.output
    assert "never summed" in res.output and "A-P7" in res.output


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
