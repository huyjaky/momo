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
    await bm.assess_baseline(c)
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
    jc = ctx(JUNIOR)
    await bm.assess_baseline(jc)
    junior = (await bm.GraphChokepointStrategy().prioritise(jc)).order
    assert junior[0] == "deeplink_tenant_check"          # P7 cuts 6 of 9 per 1 effort point
    mc = ctx(MERCHANT)
    await bm.assess_baseline(mc)
    merchant = (await bm.GraphChokepointStrategy().prioritise(mc)).order
    assert merchant[0] == "kyc_stepup_authz"              # P4 cuts P4 + P3 per 1 effort point
    assert sorted(junior) == sorted(ctx().controls)


# ---- strategy interface ----------------------------------------------------- #
class _ReverseStrategy:
    name = "test-reverse"
    inputs = {"ranking_inputs": ["control ids only"]}

    async def prioritise(self, c):
        return bm.Ranking(order=sorted(c.controls, reverse=True))


class _BrokenStrategy:
    name = "test-broken"
    inputs = {}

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
            assert r["effort_spent"] <= r["budget_cap"]
            assert r["effort_spent"] == sum(effort[c] for c in r["selected_controls"])
            assert r["selected_controls"] == bm.select_within_budget(arm["ranking"], effort, r["budget_cap"])
            assert r["legitimate_flow_pass_rate"] == "not measured"
            assert set(r["residual"]) >= {"observed_vnd", "conditional_vnd", "verified_hops"}
            assert r["run_id"].startswith(doc["run_id"])
    # graph: kyc_stepup_authz blocks P4 and the P3 it enables (merchant-ops chain)
    graph = next(a for a in sc["strategies"] if a["strategy"] == "graph-chokepoint")
    assert graph["results"][0]["hops_blocked"] == {"observed": ["P4"], "conditional": ["P3"]}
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


# ---- correction cycle 1 (RR-R07-R1 findings) --------------------------------- #
from minired.chain import ChainReport, HopResult  # noqa: E402


def _hop(pid, enabled_by=(), modeled=False, grant_basis="observed"):
    return HopResult(playbook=pid, status="verified", enabled_by=list(enabled_by),
                     depends_on_modeled=modeled, grant_basis=grant_basis)


def test_f1_paths_differ_from_hops_on_a_converging_fixture():
    base = ChainReport(breach_id="x", hops=[_hop("A"), _hop("B"), _hop("X", ["A", "B"])])
    res = ChainReport(breach_id="x", hops=[_hop("A"), _hop("X", ["A"])])
    assert bm.verified_paths(base) == {"A": "observed", "A>X": "observed",
                                       "B": "observed", "B>X": "observed"}
    out = bm.blocked(bm.exposure(base), bm.exposure(res))
    assert out["hops_blocked"]["observed"] == ["B"]                 # X is still reached...
    assert out["paths_blocked"]["observed"] == ["B", "B>X"]         # ...but one route into it is lost
    cond = ChainReport(breach_id="x", hops=[_hop("A", grant_basis="modeled"), _hop("X", ["A"], True)])
    assert bm.verified_paths(cond) == {"A": "observed", "A>X": "conditional"}


@pytest.mark.asyncio
async def test_f2_severity_ranks_controls_for_verified_findings_first():
    m = ctx(MERCHANT)
    await bm.assess_baseline(m)
    order = (await bm.SeverityStrategy().prioritise(m)).order
    assert order[:5] == ["promo_atomic_claim", "refund_idempotency_lock", "webhook_signature",
                         "kyc_stepup_authz", "hold_cap_and_authz"]
    assert bm.select_within_budget(order, m.effort, 1) == ["kyc_stepup_authz"]
    assert bm.select_within_budget(order, m.effort, 2) == ["promo_atomic_claim"]


def test_f3_every_arm_declares_complete_structured_inputs():
    for name in ("severity", "graph-chokepoint", "redradius-chain-whatif", "redradius-whatif"):
        inp = bm.STRATEGIES[name].inputs
        assert set(inp) == {"ranking_inputs", "sandbox_replay", "scenario_scoped", "evaluator_overlap"}
    for name in ("redradius-chain-whatif", "redradius-whatif"):
        assert any("registry invariant targets" in x for x in bm.STRATEGIES[name].inputs["ranking_inputs"])
    assert bm.STRATEGIES["redradius-whatif"].inputs["scenario_scoped"] is False
    assert any("every registered primitive" in x
               for x in bm.STRATEGIES["redradius-whatif"].inputs["ranking_inputs"])


def test_f4_dominance_includes_data_exposure_counts():
    money = {k: 0 for k in bm.MONEY_KINDS}
    a = {"observed_vnd": money, "conditional_vnd": money,
         "observed_data_exposure_items": 0, "conditional_data_exposure_items": 0}
    b = {**a, "observed_data_exposure_items": 2}
    assert bm._dominates(a, b) and not bm._dominates(b, a)
    assert "data_exposure 2" in bm._fmt(b, "observed")


@pytest.mark.asyncio
async def test_f5_f6_summary_rows_use_recorded_cap_and_show_spend():
    doc = await bm.run_benchmark({**CONFIG, "budgets": [3, 1], "strategies": ["severity"]})
    assert doc["budget_caps"] == [1, 3]
    arm = doc["scenarios"][0]["strategies"][0]
    by_cap = {r["budget_cap"]: r for r in arm["results"]}
    rows = [ln.split(" | ") for ln in bm.render_summary(doc).splitlines()
            if ln.startswith("| ") and " | severity | " in ln and ln[2].isdigit()]
    assert len(rows) == 2
    md = bm.render_summary(doc)
    assert "1 synthetic scenario(s)" in md and "Two synthetic" not in md   # from the data
    assert doc["limitations"][0].startswith("Pilot: 1 synthetic scenario(s)")
    assert "Blocked paths differ from blocked hops in" in md
    for row in rows:
        cap, spent, selected = int(row[0].strip("| ")), int(row[1]), row[3]
        assert spent == by_cap[cap]["effort_spent"]
        assert selected == (", ".join(by_cap[cap]["selected_controls"]) or "-")


@pytest.mark.asyncio
async def test_f7_overlapping_and_concurrent_counters_are_isolated_and_restore():
    import asyncio
    calls = []

    async def stub(*a, **kw):
        calls.append(1)

    ATTACKS["PTEST"] = stub
    try:
        a = bm.count_executions(); ca = a.__enter__()
        b = bm.count_executions(); cb = b.__enter__()
        await ATTACKS["PTEST"]()
        a.__exit__(None, None, None)
        await ATTACKS["PTEST"]()
        b.__exit__(None, None, None)
        assert (ca["n"], cb["n"]) == (1, 2)
        assert ATTACKS["PTEST"] is stub

        async def worker(k):
            with bm.count_executions() as c:
                for _ in range(k):
                    await ATTACKS["PTEST"]()
                    await asyncio.sleep(0)
                return c["n"]
        assert await asyncio.gather(worker(2), worker(5)) == [2, 5]
        assert ATTACKS["PTEST"] is stub
    finally:
        ATTACKS.pop("PTEST", None)


class _MutatingStrategy:
    name = "test-mutating"
    inputs = {"ranking_inputs": ["context (and it tries to change it)"]}

    async def prioritise(self, c):
        c.effort = {k: 0 for k in c.effort}
        c.start_capabilities.clear()
        return bm.Ranking(order=list(c.controls))


@pytest.mark.asyncio
async def test_f7_a_plugin_cannot_change_shared_budget_or_evaluator_inputs():
    bm.register_strategy(_MutatingStrategy)
    try:
        doc = await bm.run_benchmark({**CONFIG, "strategies": ["test-mutating", "severity"]})
    finally:
        bm.STRATEGIES.pop("test-mutating", None)
    effort = doc["shared_conditions"]["effort_points"]
    for arm in doc["scenarios"][0]["strategies"]:
        for r in arm["results"]:
            assert sum(effort[c] for c in r["selected_controls"]) <= r["budget_cap"]
    assert doc["scenarios"][0]["start_capabilities"]

