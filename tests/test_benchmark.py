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


def _hop(pid, enabled_by=(), modeled=False, grant_basis="observed", requires=(), grants=()):
    return HopResult(playbook=pid, status="verified", enabled_by=list(enabled_by),
                     depends_on_modeled=modeled, grant_basis=grant_basis,
                     requires=list(requires), granted=list(grants))


def _rep(*hops):
    return ChainReport(breach_id="x", hops=list(hops))


def test_f1_routes_alternative_providers_are_separate_routes():
    # A and B each grant x; X needs x. Blocking B loses one route, X stays reachable.
    base = _rep(_hop("A", requires=["s"], grants=["x"]), _hop("B", requires=["s"], grants=["x"]),
                _hop("X", ["A", "B"], requires=["x"]))
    res = _rep(_hop("A", requires=["s"], grants=["x"]), _hop("X", ["A"], requires=["x"]))
    assert bm.verified_routes(base, ["s"]) == {"A": "observed", "B": "observed",
                                               "X<-A": "observed", "X<-B": "observed"}
    out = bm.blocked(bm.exposure(base, ["s"]), bm.exposure(res, ["s"]))
    assert out["hops_blocked"]["observed"] == ["B"]
    assert out["paths_blocked"]["observed"] == ["B", "X<-B"]


def test_r2_f1_and_prerequisite_is_one_route_not_two():
    # T requires x AND y; A grants x, B grants y: one route needing both (R2-F1 probe).
    base = _rep(_hop("A", requires=["s"], grants=["x"]), _hop("B", requires=["s"], grants=["y"]),
                _hop("T", ["A", "B"], requires=["x", "y"]))
    routes = bm.verified_routes(base, ["s"])
    assert routes == {"A": "observed", "B": "observed", "T<-A+B": "observed"}
    # blocking B breaks T's only complete prerequisite set: the route is blocked
    res = _rep(_hop("A", requires=["s"], grants=["x"]))
    out = bm.blocked(bm.exposure(base, ["s"]), bm.exposure(res, ["s"]))
    assert out["paths_blocked"]["observed"] == ["B", "T<-A+B"]
    assert out["hops_blocked"]["observed"] == ["B", "T"]


def test_r2_f1_mixed_evidence_alternative_providers_are_classed_per_route():
    # A (observed) and M (modeled) both grant x to T: T<-A observed, T<-M conditional,
    # even though chain.py's run order tainted T (depends_on_modeled=True).
    base = _rep(_hop("A", requires=["s"], grants=["x"]),
                _hop("M", requires=["s"], grants=["x"], grant_basis="modeled"),
                _hop("T", ["M", "A"], modeled=True, requires=["x"]))
    assert bm.verified_routes(base, ["s"]) == {"A": "observed", "M": "observed",
                                               "T<-A": "observed", "T<-M": "conditional"}
    exp = bm.exposure(base, ["s"])
    assert "T" in exp["verified_hops"]["observed"]          # an observed route reaches it
    assert exp["hop_class_differs_from_chain_attribution"] == ["T"]


def test_r2_f1_sibling_shapes_cycles_redundant_providers_and_start_caps():
    # cycle B<->C: C needs y from B, B needs x from A or C; routes must stay acyclic and minimal
    rep = _rep(_hop("A", requires=["s"], grants=["x"]), _hop("B", requires=["x"], grants=["y"]),
               _hop("C", requires=["y"], grants=["x"]), _hop("T", requires=["x"]))
    r = bm.verified_routes(rep, ["s"])
    assert r["B<-A"] == "observed" and r["C<-A+B"] == "observed"
    assert "T<-A" in r and "T<-A+B+C" not in r              # non-minimal route via C dropped
    # a provider of both x and y makes one route; the extra provider of y is not minimal
    rep = _rep(_hop("P", requires=["s"], grants=["x", "y"]), _hop("Q", requires=["s"], grants=["y"]),
               _hop("T", requires=["x", "y"]))
    assert {k for k in bm.verified_routes(rep, ["s"]) if k.startswith("T")} == {"T<-P"}
    # a capability already in the start set needs no provider; a missing one gives no route
    rep = _rep(_hop("A", requires=["s"], grants=["x"]), _hop("T", requires=["s", "x", "z"]))
    assert not any(k.startswith("T") for k in bm.verified_routes(rep, ["s"]))
    # an unsatisfiable loop (both verified in a malformed report) yields no route
    rep = _rep(_hop("U", requires=["v"], grants=["w"]), _hop("V", requires=["w"], grants=["v"]))
    assert bm.verified_routes(rep, ["s"]) == {}


def test_r2_f1_route_guard_reports_not_measured(monkeypatch):
    rep = _rep(_hop("A", requires=["s"], grants=["x"]), _hop("B", requires=["s"], grants=["x"]),
               _hop("T", requires=["x"]))
    monkeypatch.setattr(bm, "MAX_ROUTES", 1)
    exp = bm.exposure(rep, ["s"])
    assert exp["verified_paths"] == "not measured"
    assert exp["hop_class_basis"].startswith("chain run-order")
    assert bm.blocked(exp, exp)["paths_blocked"] == "not measured"


@pytest.mark.asyncio
async def test_r2_f1_real_chain_routes_use_capabilities():
    c = ctx(JUNIOR)
    rep = await bm.evaluate(c, [])
    routes = bm.verified_routes(rep, c.start_capabilities)
    assert routes["P3<-P4+P7"] == "conditional"             # P4 needs P7's modeled grant
    assert routes["P2<-P8"] == "conditional"                # P2 needs P8's context AND own scope
    assert routes["P6"] == "observed"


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
    for name in bm.STRATEGIES:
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
    assert "Blocked routes differ in count from blocked hops in" in md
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


# ---- correction cycle 2 (RR-R07-R2 findings) --------------------------------- #
@pytest.mark.asyncio
async def test_r2_f2_matched_evidence_arms_and_quantified_ranking_evidence():
    doc = await bm.run_benchmark({**CONFIG, "budgets": [1, 2],
                                  "strategies": ["severity", "severity-replay", "graph-replay",
                                                 "redradius-chain-whatif"]})
    arms = {a["strategy"]: a for a in doc["scenarios"][0]["strategies"]}
    assert arms["severity"]["evidence_group"] == "static"
    assert arms["severity"]["ranking_evidence"]["chained_counterfactual_evaluations"] == 0
    for n in ("severity-replay", "graph-replay", "redradius-chain-whatif"):
        assert arms[n]["evidence_group"] == "chain-replay"
        ev = arms[n]["ranking_evidence"]
        assert ev["chained_counterfactual_evaluations"] > 0
        assert ev["cells_where_selection_was_pre_measured"] == sum(
            r["selection_pre_measured"] for r in arms[n]["results"])
    # merchant: graph-replay's first pick cuts the most verified hops per effort point
    assert arms["graph-replay"]["ranking"][0] == "kyc_stepup_authz"
    assert not any(r["selection_pre_measured"] for r in arms["severity"]["results"])
    md = bm.render_summary(doc)
    assert "Matched evidence: chain-replay arms only" in md
    assert "Chained counterfactual evaluations" in md


@pytest.mark.asyncio
async def test_r2_f3_overlapping_runs_are_rejected_and_the_survivor_matches_serial():
    import asyncio
    cfg = {**CONFIG, "budgets": [1], "strategies": ["severity"]}
    serial = await bm.run_benchmark(cfg)
    out = await asyncio.gather(bm.run_benchmark(cfg), bm.run_benchmark(cfg), return_exceptions=True)
    errors = [o for o in out if isinstance(o, Exception)]
    docs = [o for o in out if not isinstance(o, Exception)]
    assert len(errors) == 1 and isinstance(errors[0], RuntimeError)
    assert "in progress" in str(errors[0])
    strip = lambda d: [[r["selected_controls"], r["residual"]] for a in d["scenarios"][0]["strategies"]
                       for r in a["results"]]
    assert strip(docs[0]) == strip(serial)
    assert control_plane.active() == []
    # the lock is released after a rejected and after a failed run
    with pytest.raises(ValueError):
        await bm.run_benchmark({**cfg, "strategies": ["nope"]})
    assert strip(await bm.run_benchmark(cfg)) == strip(serial)


@pytest.mark.parametrize("budgets", [[-1], [1.5], [2.0], [True], ["2"], [], [1, 1]])
@pytest.mark.asyncio
async def test_r2_f5_invalid_budgets_are_rejected_before_any_sandbox_run(budgets):
    with bm.count_executions() as n:
        with pytest.raises(ValueError):
            await bm.run_benchmark({**CONFIG, "budgets": budgets, "strategies": ["severity"]})
    assert n["n"] == 0


@pytest.mark.asyncio
async def test_r2_f5_zero_budget_is_accepted_and_other_config_errors_rejected():
    doc = await bm.run_benchmark({**CONFIG, "budgets": [0], "strategies": ["severity"]})
    r = doc["scenarios"][0]["strategies"][0]["results"][0]
    assert (r["budget_cap"], r["effort_spent"], r["selected_controls"]) == (0, 0, [])
    for bad in ({**CONFIG, "scenarios": []}, {**CONFIG, "scenarios": ["nope.yaml"]},
                {k: v for k, v in CONFIG.items() if k != "budgets"},
                {**CONFIG, "strategies": ["severity", "severity"]}):
        with pytest.raises(ValueError):
            await bm.run_benchmark({"strategies": ["severity"], **bad})


def test_r2_f4_readme_states_cap_and_ranking_scope():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    section = readme[readme.index("### Control-prioritisation benchmark"):]
    section = section[:section.index("The engine is")]
    assert "**cap**" in section and "spend less" in section
    assert "all registered primitives, whatever the scenario" in section
    assert "same effort budget" not in section


@pytest.mark.asyncio
async def test_r2_f5_sibling_unknown_ecosystem_control_is_rejected(tmp_path):
    eco = tmp_path / "eco.yaml"
    eco.write_text("name: t\nprimitives: []\ncontrols:\n  not_a_control: {effort: S}\n",
                   encoding="utf-8")
    with pytest.raises(ValueError, match="unknown to the control plane"):
        await bm.run_benchmark({**CONFIG, "ecosystem": str(eco), "strategies": ["severity"]})


# ---- correction cycle 3 (RR-R07-R3 findings) --------------------------------- #
from minired import chain as chain_mod  # noqa: E402
from minired.contracts import FinancialImpact, ImpactItem  # noqa: E402
from minired.financial import summarize  # noqa: E402


class _RealizedReplay(bm._ChainReplayGreedy):
    """main's objective (realized VND, observed + modeled) on the replay mechanics."""
    name = "test-realized-replay"
    objective_name = "realized VND"
    inputs = {}

    def objective(self, rep, ctx):
        return chain_mod._realized(rep)


def _fake_chain(table):
    """run_chain stand-in: control set -> (realized VND, verified hop count)."""
    async def fake(ecosystem, start_capabilities, breach_id="chain", control_ids=None, **kw):
        vnd, hops = table[frozenset(control_ids or [])]
        return ChainReport(breach_id=breach_id,
                           hops=[HopResult(playbook=f"H{i}", status="verified") for i in range(hops)],
                           observed_impact=FinancialImpact(totals_vnd={"financial_loss": vnd}))
    return fake


def _eco(tmp_path, order):
    eco = tmp_path / "eco.yaml"
    eco.write_text("name: t\nprimitives: []\ncontrols:\n"
                   + "".join(f"  {c}: {{effort: S}}\n" for c in order), encoding="utf-8")
    return eco


@pytest.mark.parametrize("order,table,expected", [
    # equal score and reduction; webhook cuts one more hop -> main picks it, not the id-first one
    (["kyc_stepup_authz", "webhook_signature"],
     {frozenset(): (100, 3), frozenset({"kyc_stepup_authz"}): (50, 3),
      frozenset({"webhook_signature"}): (50, 2),
      frozenset({"kyc_stepup_authz", "webhook_signature"}): (0, 1)}, "webhook_signature"),
    # a full tie, declared order reversed -> main keeps the earlier candidate
    (["webhook_signature", "kyc_stepup_authz"],
     {frozenset(): (100, 3), frozenset({"kyc_stepup_authz"}): (50, 3),
      frozenset({"webhook_signature"}): (50, 3),
      frozenset({"kyc_stepup_authz", "webhook_signature"}): (0, 3)}, "webhook_signature"),
])
@pytest.mark.asyncio
async def test_r3_f1_replay_mechanics_match_main_chain_whatif(tmp_path, monkeypatch, order, table,
                                                              expected):
    eco = _eco(tmp_path, order)
    monkeypatch.setattr(chain_mod, "run_chain", _fake_chain(table))
    main = await chain_mod.chain_what_if(MERCHANT, eco)
    c = bm.build_context(MERCHANT, eco, INV)
    assert c.controls == order                           # declared order, as main iterates
    ours = await _RealizedReplay().prioritise(c)
    picked = [s.control for s in main.greedy]
    assert picked[0] == expected
    assert ours.order[:len(picked)] == picked            # same picks, same order, same stop


@pytest.mark.asyncio
async def test_r3_f1_replay_mechanics_match_main_on_the_real_profiles():
    for prof in (JUNIOR, MERCHANT):
        main = await chain_mod.chain_what_if(prof, ECO)
        ours = await _RealizedReplay().prioritise(ctx(prof))
        picked = [s.control for s in main.greedy]
        assert ours.order[:len(picked)] == picked


def _doc(arms, routes="measured"):
    zero = {k: 0 for k in bm.MONEY_KINDS}
    res = {"observed_vnd": zero, "conditional_vnd": zero,
           "observed_data_exposure_items": 0, "conditional_data_exposure_items": 0}
    hb = {"observed": ["P1"], "conditional": []}
    pb = bm.NOT_MEASURED if routes != "measured" else {"observed": ["P1"], "conditional": []}

    def arm(name, group, search, cell_pb):
        return {"strategy": name, "evidence_group": group, "search": search,
                "results": [{"budget_cap": 1, "unspent": 0, "residual": res,
                             "paths_blocked": cell_pb, "hops_blocked": hb}]}
    base = {"verified_paths": bm.NOT_MEASURED if routes == "none" else {"P1": "observed"}}
    pbs = {"measured": [pb] * len(arms), "none": [pb] * len(arms),
           "some": [{"observed": ["P1"], "conditional": []}] + [bm.NOT_MEASURED] * (len(arms) - 1)}[routes]
    return {"budget_caps": [1], "scenarios": [{"baseline_no_controls": base, "strategies": [
        arm(n, g, s_, p) for (n, g, s_), p in zip(arms, pbs)]}]}


def test_r3_f1_matched_wording_follows_the_declared_search_rules():
    same = bm._findings(_doc([("a", "chain-replay", "rule X"), ("b", "chain-replay", "rule X")]))
    assert any("differ only in objective" in ln for ln in same)
    diff = bm._findings(_doc([("a", "chain-replay", "rule X"), ("b", "chain-replay", "rule Y")]))
    assert not any("differ only in objective" in ln for ln in diff)
    assert any("DIFFERENT search rules" in ln and "b: rule Y" in ln for ln in diff)
    for n in ("severity-replay", "graph-replay", "redradius-chain-whatif"):
        assert bm.STRATEGIES[n].search == bm.MAIN_GREEDY_SEARCH


def test_r3_f2_money_follows_the_route_class_not_run_order():
    # A (observed) and M (modeled) both grant x to T; chain.py ran M first, so it tainted T and
    # booked T's loss as modeled. T has an observed route, so its money is observed.
    item = ImpactItem(kind="financial_loss", amount_vnd=100, asset_key="o1", invariant_id="INV")
    t_impact = summarize([item])
    rep = ChainReport(
        breach_id="x",
        hops=[_hop("M", requires=["s"], grants=["x"], grant_basis="modeled"),
              _hop("A", requires=["s"], grants=["x"]),
              HopResult(playbook="T", status="verified", requires=["x"], depends_on_modeled=True,
                        impact=t_impact)],
        modeled_impact=summarize([item.model_copy(update={"asset_key": "T:o1"})]))
    exp = bm.exposure(rep, ["s"])
    assert exp["observed_vnd"]["financial_loss"] == 100
    assert exp["conditional_vnd"]["financial_loss"] == 0
    assert exp["money_class_basis"] == "routes"
    assert exp["hop_class_differs_from_chain_attribution"] == ["T"]
    # only the modeled route: the money stays conditional
    rep2 = ChainReport(breach_id="x", hops=[
        _hop("M", requires=["s"], grants=["x"], grant_basis="modeled"),
        HopResult(playbook="T", status="verified", requires=["x"], depends_on_modeled=True,
                  impact=t_impact)])
    assert bm.exposure(rep2, ["s"])["conditional_vnd"]["financial_loss"] == 100


@pytest.mark.asyncio
async def test_r3_f2_route_money_equals_chain_money_where_the_classes_agree():
    for prof in (JUNIOR, MERCHANT):
        c = ctx(prof)
        rep = await bm.evaluate(c, [])
        exp = bm.exposure(rep, c.start_capabilities)
        assert exp["hop_class_differs_from_chain_attribution"] == []
        for k in bm.MONEY_KINDS:
            assert exp["observed_vnd"][k] == rep.observed_impact.totals_vnd.get(k, 0)
            assert exp["conditional_vnd"][k] == rep.modeled_impact.totals_vnd.get(k, 0)


def test_r3_f3_route_denominator_counts_only_measured_cells():
    arms = [("a", "static", "r"), ("b", "static", "r")]
    none = "\n".join(bm._findings(_doc(arms, routes="none")))
    assert "Blocked routes vs blocked hops: not measured" in none
    assert "Blocked routes differ in count" not in none
    some = "\n".join(bm._findings(_doc(arms, routes="some")))
    assert "in 0 of the 1 strategy cells where routes were measured (1 of 2 cells: not measured)" in some
    full = "\n".join(bm._findings(_doc(arms)))
    assert "in 0 of the 2 strategy cells where routes were measured." in full


@pytest.mark.asyncio
async def test_r3_f4_empty_control_map_is_rejected_and_declared_set_is_used(tmp_path):
    empty = tmp_path / "empty.yaml"
    empty.write_text("name: t\nprimitives: []\ncontrols: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="declare its control set"):
        await bm.run_benchmark({**CONFIG, "ecosystem": str(empty), "strategies": ["severity"]})
    declared = list(bm.load_ecosystem(ECO).controls)
    with control_plane.applied(["deeplink_tenant_check"]):          # an active subset
        doc = await bm.run_benchmark({**CONFIG, "budgets": [1], "strategies": ["severity"]})
        assert control_plane.active() == ["deeplink_tenant_check"]   # restored afterwards
    assert doc["shared_conditions"]["control_set"] == declared
    findings = doc["scenarios"][0]["shared_assessment"]["findings"]
    base_hops = doc["scenarios"][0]["baseline_no_controls"]["verified_hops"]
    assert findings and all(f["playbook"] in base_hops[f["evidence_class"]] for f in findings)
    assert sorted(doc["scenarios"][0]["strategies"][0]["ranking"]) == sorted(declared)
