"""R0.7 benchmark harness self-checks: equal-budget rule, baseline orderings, the pluggable
strategy interface, and the honesty rules of the results (pilot, 'not measured')."""
from pathlib import Path

import pytest

from minired import benchmark as bm
from minired.attacks import ATTACKS
from sandbox_target.app import controls as control_plane

ROOT = Path(__file__).resolve().parents[1]
ECO = ROOT / "config" / "ecosystem" / "superapp.yaml"
INV = ROOT / "config" / "invariants" / "invariants.example.yaml"
JUNIOR = ROOT / "config" / "breach_profiles" / "junior_miniapp_dev.example.yaml"
MERCHANT = ROOT / "config" / "breach_profiles" / "merchant_ops.example.yaml"


def ctx(profile=JUNIOR):
    return bm.build_context(profile, ECO, INV)


# ---- equal-budget rule ------------------------------------------------------ #
def test_budget_rule_takes_in_order_skips_what_does_not_fit_and_never_overspends():
    effort = {"a": 2, "b": 2, "c": 1, "d": 1}
    assert bm.select_within_budget(["a", "b", "c", "d"], effort, 3) == ["a", "c"]
    assert bm.select_within_budget(["c", "a", "b", "d"], effort, 3) == ["c", "a"]
    assert bm.select_within_budget(["a", "b", "c", "d"], effort, 0) == []
    assert bm.select_within_budget(["a", "b", "c", "d"], effort, 99) == ["a", "b", "c", "d"]
    for budget in range(7):
        for order in (["a", "b", "c", "d"], ["d", "c", "b", "a"], ["b", "d", "a", "c"]):
            picked = bm.select_within_budget(order, effort, budget)
            assert sum(effort[c] for c in picked) <= budget


# ---- baseline orderings ----------------------------------------------------- #
@pytest.mark.asyncio
async def test_severity_orders_by_invariant_severity_then_effort_then_id():
    c = ctx()
    order = (await bm.SeverityStrategy().prioritise(c)).order
    sev = [bm.SEVERITY_RANK[c.control_severity[x]] for x in order]
    assert sev == sorted(sev, reverse=True)
    # critical first: server_side_price is the only critical S-effort control
    assert order[0] == "server_side_price"
    assert c.control_severity["deeplink_tenant_check"] == "high"
    crit = [x for x in order if c.control_severity[x] == "critical"]
    assert crit == sorted(crit, key=lambda x: (c.effort[x], x))


def test_static_reachability_uses_only_the_trust_model():
    c = ctx(JUNIOR)
    assert bm.static_reachable(c, set()) == {f"P{i}" for i in range(1, 10)}
    # removing the P7 pivot cuts every hop that needs the merchant credentials it grants
    assert bm.static_reachable(c, {"P7"}) == {"P6", "P8", "P2"}
    m = ctx(MERCHANT)
    assert bm.static_reachable(m, set()) == {"P1", "P3", "P4", "P5", "P9"}


@pytest.mark.asyncio
async def test_graph_chokepoint_picks_the_pivot_first():
    junior = (await bm.GraphChokepointStrategy().prioritise(ctx(JUNIOR))).order
    assert junior[0] == "deeplink_tenant_check"          # P7 cuts 6 of 9 per 1 effort point
    merchant = (await bm.GraphChokepointStrategy().prioritise(ctx(MERCHANT))).order
    assert merchant[0] == "kyc_stepup_authz"              # P4 cuts P4 + P3 per 1 effort point
    assert sorted(junior) == sorted(ctx().controls)


# ---- strategy interface ----------------------------------------------------- #
class _ReverseStrategy:
    name = "test-reverse"
    inputs = ["control ids only"]

    async def prioritise(self, c):
        return bm.Ranking(order=sorted(c.controls, reverse=True))


class _BrokenStrategy:
    name = "test-broken"
    inputs = []

    async def prioritise(self, c):
        return bm.Ranking(order=c.controls[:2])


@pytest.fixture
def registered():
    bm.register_strategy(_ReverseStrategy)
    bm.register_strategy(_BrokenStrategy)
    yield
    bm.STRATEGIES.pop("test-reverse", None)
    bm.STRATEGIES.pop("test-broken", None)


CONFIG = {
    "ecosystem": "config/ecosystem/superapp.yaml",
    "invariants": "config/invariants/invariants.example.yaml",
    "scenarios": ["config/breach_profiles/merchant_ops.example.yaml"],
    "budgets": [1, 3],
}


@pytest.mark.asyncio
async def test_harness_runs_plugged_strategies_at_equal_budget(registered):
    doc = await bm.run_benchmark({**CONFIG, "strategies": ["severity", "graph-chokepoint", "test-reverse"]})
    assert doc["status"] == "pilot"
    sc = doc["scenarios"][0]
    effort = doc["shared_conditions"]["effort_points"]
    for arm in sc["strategies"]:
        assert arm["inputs"], "every strategy documents its inputs"
        for r in arm["results"]:
            assert r["effort_spent"] <= r["budget"]
            assert r["effort_spent"] == sum(effort[c] for c in r["selected_controls"])
            assert r["selected_controls"] == bm.select_within_budget(arm["ranking"], effort, r["budget"])
            assert r["legitimate_flow_pass_rate"] == "not measured"
            assert set(r["residual"]) >= {"observed_vnd", "conditional_vnd", "verified_hops"}
            assert r["run_id"].startswith(doc["run_id"])
    # graph: kyc_stepup_authz blocks P4 and the P3 it enables (merchant-ops chain)
    graph = next(a for a in sc["strategies"] if a["strategy"] == "graph-chokepoint")
    assert graph["results"][0]["paths_blocked"] == ["P3", "P4"]
    assert graph["re_executions"] == 0
    md = bm.render_summary(doc)
    assert "pilot" in md and "not measured" in md
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_harness_rejects_a_ranking_that_is_not_the_shared_control_set(registered):
    with pytest.raises(ValueError, match="shared control set"):
        await bm.run_benchmark({**CONFIG, "strategies": ["test-broken"]})
    with pytest.raises(ValueError, match="unknown strategy"):
        await bm.run_benchmark({**CONFIG, "strategies": ["nope"]})


@pytest.mark.asyncio
async def test_redradius_chain_arm_uses_main_chain_whatif_and_counts_reexecutions():
    c = ctx(MERCHANT)
    before = dict(ATTACKS)
    with bm.count_executions() as n:
        ranking = await bm.RedRadiusChainWhatIfStrategy().prioritise(c)
    assert ranking.order[:3] == ["webhook_signature", "kyc_stepup_authz", "refund_idempotency_lock"]
    assert sorted(ranking.order) == sorted(c.controls)
    assert n["n"] > 0
    assert all(ATTACKS[k] is fn for k, fn in before.items()), "executors restored"
    with bm.count_executions() as n:
        await bm.SeverityStrategy().prioritise(c)
    assert n["n"] == 0
