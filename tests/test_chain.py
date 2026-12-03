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
from minired.attacks import ATTACKS
from minired.chain import (
    BLOCKED,
    SCOPE_CAVEAT,
    UNREACHABLE,
    UNVERIFIED,
    VERIFIED,
    chain_what_if,
    run_chain,
    run_chain_from_profile,
)
from minired.ecosystem import Ecosystem, PrimitiveEdge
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
    assert rep.baseline["fully_verified_hops"] == 3   # P6, P7, P8 - the rest ride a modeled grant
    assert rep.verified_ranking[0].recommendation == "recommend"
    assert cascade.recommendation == "conditional"
    assert not rep.rejected and rep.combined_regression_passed
    assert all(s.regression_passed for s in rep.verified_ranking + rep.conditional_ranking)
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_cascade_explains_each_stage_and_how_it_spreads():
    rep = await run_chain_from_profile(JUNIOR, ECO)
    stages = {s.playbook: s for s in rep.cascade}
    assert len(rep.cascade) == 9 and len(rep.services) == 9
    p7 = stages["P7"]
    assert p7.entry == "POST /deeplink/open" and p7.name
    assert [b.id for b in p7.broken] == ["INV-TENANT-ISOLATION"] and p7.broken[0].description
    assert {s["service"] for s in p7.spans} == {"miniapp-registry-svc"}
    assert sorted(p7.unlocks) == ["P1", "P4", "P5", "P9"], "P7's grants open four services"
    assert stages["P1"].enabled_by == ["P7"] and stages["P6"].unlocks == []
    assert sum(i.amount_vnd for i in stages["P6"].impact) == 999_999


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
    assert "server_side_price" not in {s.control for s in rep.verified_ranking + rep.conditional_ranking}
    assert rep.residual_all["verified_realized_vnd"] == 999_999, "the unfixed tamper stays as residual"


@pytest.mark.asyncio
async def test_every_positive_check_passes_at_baseline_and_with_its_control():
    from minired import regression

    res = await regression.check_all(list(regression.POSITIVE))
    bad = {c: r.detail for c, r in res.items() if not r.recommendable}
    assert not bad, bad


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
    # R4-F2: P2 runs on state P1 wrote under A-P7, and P3/P4 on state P2 wrote under A-P8.
    assert base.assumptions["A-P7"]["affects"] == ["P1", "P2", "P3", "P4", "P5", "P9"]
    hops = {h.playbook: h for h in base.hops}
    assert hops["P3"].assumptions == ["A-P4", "A-P7", "A-P8"], "assumptions compose along the path"
    assert hops["P6"].assumptions == [] and hops["P7"].assumptions == []
    after = await run_chain_from_profile(JUNIOR, ECO, control_ids=["server_side_price"])
    for h in after.hops:
        if h.status == VERIFIED:
            assert h.assumptions == hops[h.playbook].assumptions, "same classification after a control"


@pytest.mark.asyncio
async def test_whatif_steps_use_the_baseline_classification():
    """AC-EV-02: every control set measured by either ranking classifies each verified hop
    (observed vs modeled, and its assumption IDs) exactly as the baseline does, and every
    assumption a conditional step cites is listed, with the paths it affects."""
    rep = await chain_what_if(JUNIOR, ECO)
    base = {h.playbook: h for h in (await run_chain_from_profile(JUNIOR, ECO)).hops}
    assert rep.assumptions == (await run_chain_from_profile(JUNIOR, ECO)).assumptions
    for ranking in (rep.verified_ranking, rep.conditional_ranking):
        chosen: list[str] = []
        for s in ranking:
            chosen.append(s.control)
            after = await run_chain_from_profile(JUNIOR, ECO, control_ids=list(chosen))
            for h in after.hops:
                if h.status == VERIFIED:
                    # R4-F2: a control can block a modeled-path writer, so a hop's state
                    # dependencies can only shrink; its class (observed vs modeled) never moves.
                    assert set(h.assumptions) <= set(base[h.playbook].assumptions), (chosen, h.playbook)
                    assert h.depends_on_modeled == base[h.playbook].depends_on_modeled
            for aid in s.assumptions:
                assert aid in rep.assumptions
                assert set(s.hops_blocked) & set(rep.assumptions[aid]["affects"])


def _boom(exc):
    async def run(proxy):
        raise exc
    return run


@pytest.mark.asyncio
async def test_failed_primitive_is_unverified_not_blocked(monkeypatch):
    """AC-EV-03: a hop whose run fails has no oracle verdict, so it is 'unverified' (not
    blocked), and the hops that needed its grants are 'unverified' too (not unreachable)."""
    monkeypatch.setitem(ATTACKS, "P7", _boom(httpx.ReadTimeout("budget exhausted")))
    rep = await run_chain_from_profile(JUNIOR, ECO)
    status = {h.playbook: h.status for h in rep.hops}
    assert status["P7"] == UNVERIFIED and "ReadTimeout" in next(h.reason for h in rep.hops if h.playbook == "P7")
    for pb in ("P1", "P3", "P4", "P5", "P9"):          # all downstream of P7's grants
        assert status[pb] == UNVERIFIED, pb
        assert "P7" in next(h.reason for h in rep.hops if h.playbook == pb) or pb == "P3"
    assert BLOCKED not in status.values() and UNREACHABLE not in status.values()
    assert rep.unverified_hops == ["P1", "P3", "P4", "P5", "P7", "P9"]
    assert any("lower bound" in n for n in rep.notes)
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_insufficient_evidence_is_unverified_never_zero(monkeypatch, tmp_path):
    """AC-EV-03: with the modeled pivot unverified, conditional money is 0 VND only for lack of
    evidence. The what-if marks the figure 'unverified' and the CLI never prints it as zero."""
    monkeypatch.setitem(ATTACKS, "P7", _boom(RuntimeError("sandbox error")))
    rep = await chain_what_if(JUNIOR, ECO)
    for e in (rep.baseline, rep.residual_all):
        assert e["evidence"] == "unverified" and "P7" in e["unverified_hops"]
        assert e["conditional_realized_vnd"] is None, "unknown, never a numeric zero"
    assert rep.baseline["conditional_measured_vnd"] == 0       # nothing was verified ...
    assert rep.conditional_ranking == []                       # ... so nothing is credited
    assert [s.control for s in rep.verified_ranking] == ["server_side_price"]


def test_cli_prints_unverified_never_zero(monkeypatch, tmp_path):
    """AC-EV-03 (CLI): the conditional figure with no evidence prints as 'unverified'."""
    from typer.testing import CliRunner

    from minired.cli import app as cli_app

    monkeypatch.setitem(ATTACKS, "P7", _boom(RuntimeError("sandbox error")))
    (tmp_path / "config").symlink_to(ROOT / "config")
    res = CliRunner().invoke(cli_app, ["chain-whatif", "config/breach_profiles/junior_miniapp_dev.example.yaml",
                                       "--root", str(tmp_path)])
    assert res.exit_code == 0, res.output
    baseline_line = next(line for line in res.output.splitlines() if line.startswith("Baseline:"))
    assert "conditional (modeled-path) realized unverified" in baseline_line, baseline_line
    assert "realized 0 " not in baseline_line


@pytest.mark.asyncio
async def test_hop_without_evidence_source_is_unverified():
    """AC-EV-03: a modeled hop with no executable primitive, and one with no oracle invariant,
    yield 'unverified' (with a reason), never a silent omission or a 'blocked' verdict."""
    eco = Ecosystem(primitives=[
        PrimitiveEdge(id="P6", requires=["miniapp:write"]),
        PrimitiveEdge(id="PX", requires=["miniapp:write"], grants=["x:cap"]),   # no primitive
        PrimitiveEdge(id="P1", requires=["x:cap"]),                            # needs PX's grant
    ])
    rep = await run_chain(eco, ["miniapp:read", "miniapp:write"], breach_id="bp")
    hops = {h.playbook: h for h in rep.hops}
    assert hops["P6"].status == VERIFIED
    assert hops["PX"].status == UNVERIFIED and "no executable primitive" in hops["PX"].reason
    assert hops["P1"].status == UNVERIFIED and "PX" in hops["P1"].reason

    from minired import chain as chain_mod

    real = chain_mod._targets
    chain_mod._targets = lambda: {**real(), "P6": []}
    try:
        rep = await run_chain(eco, ["miniapp:read", "miniapp:write"], breach_id="bp")
    finally:
        chain_mod._targets = real
    p6 = next(h for h in rep.hops if h.playbook == "P6")
    assert p6.status == UNVERIFIED and "invariant" in p6.reason
    assert rep.observed_impact.totals_vnd.get("financial_loss", 0) == 0
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_blocked_and_zero_residual_are_scoped_claims():
    """AC-EV-03: blocked / unreachable and a zero residual are stated only 'within the tested
    model, scope and budget'."""
    assert SCOPE_CAVEAT == "within the tested model, scope and budget"
    gated = await run_chain_from_profile(JUNIOR, ECO, control_ids=["deeplink_tenant_check"])
    assert any(h.status == BLOCKED for h in gated.hops)
    assert any(SCOPE_CAVEAT in n for n in gated.notes)
    rep = await chain_what_if(JUNIOR, ECO)
    assert rep.residual_all["evidence"] == "complete"
    assert any(SCOPE_CAVEAT in n for n in rep.notes)


@pytest.mark.asyncio
async def test_api_never_sums_observed_and_modeled():
    """AC-FR09-HEADLINE: neither the API JSON nor the CLI carries observed + modeled as one
    figure. The baseline verified and conditional amounts are 999,999 and 749,999 VND, so
    their sum (1,749,998) must appear nowhere."""
    summed = 999_999 + 749_999
    async with _dash() as c:
        run = await c.post("/api/chain/run", json={"profile": "config/breach_profiles/junior_miniapp_dev.example.yaml"})
        wif = await c.post("/api/chain/whatif", json={"profile": "config/breach_profiles/junior_miniapp_dev.example.yaml"})
    for r in (run, wif):
        assert r.status_code == 200, r.text
        assert str(summed) not in r.text and '"realized_vnd"' not in r.text


def test_cli_never_sums_observed_and_modeled(tmp_path):
    """AC-FR09-HEADLINE (CLI): the 1,749,998 VND sum is printed by neither chain command."""
    from typer.testing import CliRunner

    from minired.cli import app as cli_app

    summed = 999_999 + 749_999
    (tmp_path / "config").symlink_to(ROOT / "config")
    for cmd in ("chain", "chain-whatif"):
        res = CliRunner().invoke(cli_app, [cmd, "config/breach_profiles/junior_miniapp_dev.example.yaml",
                                           "--root", str(tmp_path)])
        assert res.exit_code == 0, res.output
        assert "1.749.998" not in res.output and "1,749,998" not in res.output and str(summed) not in res.output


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
