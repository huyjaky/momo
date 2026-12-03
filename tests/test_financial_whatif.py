"""Financial exposure + verified what-if self-checks (offline, in-process sandbox).

Covers the P0 repositioning slice: observed VND impact per primitive (delta-aware,
deduplicated, kinds never merged), a blast-radius report derived from findings rather
than literals, the admin-only control plane, and the what-if runner's re-execution.
"""
import asyncio
from pathlib import Path

import httpx
import pytest

from dashboard.app import app as dash_app
from minired.analyzer import BlastRadiusAnalyzer
from minired.attacks import ATTACKS, IMPACTS
from minired.config_loader import read_structured
from minired.contracts import (
    AttackStep,
    CampaignConfig,
    CompromisedState,
    ImpactItem,
    ImpactKind,
)
from minired.financial import extract_impact, fmt_vnd, summarize
from minired.orchestrator import CampaignOrchestrator
from minired.proxy import SafetyProxy, to_curl
from minired.whatif import run_scenario, what_if
from sandbox_target.app import controls as control_plane
from sandbox_target.app.main import app as sandbox_app

ROOT = Path(__file__).resolve().parents[1]


async def _run(pb: str):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=sandbox_app),
                                 base_url="http://t") as c:
        _, before, after = await ATTACKS[pb](SafetyProxy(c, "RT-test", {"t"}))
    return before, after


@pytest.mark.asyncio
@pytest.mark.parametrize("pb, kind, vnd", [
    ("P1", ImpactKind.UNAUTHORIZED_TRANSFER, 50_000),      # refunded 100k on a 50k order
    ("P6", ImpactKind.FINANCIAL_LOSS, 999_999),             # charged 1 for a 1,000,000 item
    ("P5", ImpactKind.FINANCIAL_LOSS, 499_999),             # settled 1 for a 500,000 order
    ("P9", ImpactKind.LOCKED_FUNDS, 1_000_000),             # holds lock the whole balance
    ("P4", ImpactKind.POTENTIAL_EXPOSURE, 18_000_000),      # limit 20M over a 2M tier cap
])
async def test_observed_impact_per_primitive(pb, kind, vnd):
    before, after = await _run(pb)
    fi = extract_impact(list(IMPACTS), before, after)
    assert fi.totals_vnd[kind.value] == vnd
    others = {k: v for k, v in fi.totals_vnd.items() if k != kind.value}
    assert not any(others.values()), f"{pb} leaked into other kinds: {others}"


@pytest.mark.asyncio
async def test_data_exposure_names_the_victim_tenant():
    before, after = await _run("P7")
    fi = extract_impact(list(IMPACTS), before, after)
    assert [i.kind for i in fi.items] == [ImpactKind.DATA_EXPOSURE]
    assert fi.affected["tenants"] == ["tenantB"]


@pytest.mark.asyncio
async def test_impact_is_a_delta_not_leftover_state():
    _, after = await _run("P6")
    assert extract_impact(list(IMPACTS), after, after).items == [], \
        "a breach already present before the run must not be credited to it"


def test_summarize_dedupes_by_asset_and_keeps_kinds_apart():
    a = ImpactItem(kind=ImpactKind.FINANCIAL_LOSS, amount_vnd=10, asset_key="o1", invariant_id="X")
    b = a.model_copy(update={"amount_vnd": 30})
    c = ImpactItem(kind=ImpactKind.LOCKED_FUNDS, amount_vnd=5, asset_key="o1", invariant_id="Y")
    fi = summarize([a, b, c])
    assert fi.totals_vnd[ImpactKind.FINANCIAL_LOSS.value] == 30      # same asset counted once
    assert fi.totals_vnd[ImpactKind.LOCKED_FUNDS.value] == 5         # never merged into loss
    assert fmt_vnd(1_699_998) == "1.699.998 VND"


def _campaign(name: str):
    cfg = CampaignConfig.model_validate(read_structured(ROOT / "config" / "campaigns" / name))
    return asyncio.run(CampaignOrchestrator().run_async(cfg, root=ROOT)).findings[0]


def test_campaign_finding_carries_impact_and_declared_severity():
    f = _campaign("p9_holds.yaml")
    assert f.verdict.value == "CONFIRMED"
    assert f.severity.value == "high", "severity must come from invariants.yaml, not a constant"
    assert f.financial_impact.totals_vnd["locked_funds"] == 1_000_000


def test_blast_radius_is_derived_not_literal():
    f = _campaign("p7_deeplink.yaml")
    rep = BlastRadiusAnalyzer().analyze(CompromisedState(breach_id="bp", identity={}), [f])
    assert rep.broken_boundaries == ["host app <-> mini-app (deeplink resolver)"]
    assert "refund settlement" not in rep.financial_flows_at_risk
    assert rep.financial_flows_at_risk == []                         # data leak, no money flow
    assert rep.exposed_data and "tenantB" in rep.exposed_data[0]


def test_control_plane_is_not_reachable_over_http():
    paths = [getattr(r, "path", "") for r in sandbox_app.routes]
    assert not [p for p in paths if "control" in p], "controls must not be an HTTP surface"

    async def probe():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=sandbox_app),
                                     base_url="http://t") as c:
            return (await c.post("/control", json={"enable": ["server_side_price"]})).status_code

    assert asyncio.run(probe()) in (404, 405)
    assert control_plane.active() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("cid", sorted(control_plane.CONTROLS))
async def test_each_control_blocks_its_primitive(cid):
    pb = control_plane.CONTROLS[cid]["playbook"]
    with control_plane.applied([cid]):
        run = await run_scenario([pb])
    assert run.confirmed == [], f"{cid} should stop {pb}"
    assert not any(run.impact.totals_vnd.values())
    assert control_plane.active() == [], "applied() must restore the previous control set"


@pytest.mark.asyncio
async def test_what_if_ranks_by_verified_reduction_and_reports_residual():
    rep = await what_if(["P1", "P6"])
    assert rep.baseline.confirmed == ["P1", "P6"]
    assert [c.control for c in rep.controls] == ["server_side_price", "refund_idempotency_lock"]
    top = rep.controls[0]
    assert top.reduction_vnd["financial_loss"] == 999_999 and top.paths_blocked == ["P6"]
    assert rep.combined.confirmed == [] and not any(rep.combined.impact.totals_vnd.values())
    assert all(c.regression_passed for c in rep.controls) and rep.rejected == []
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_what_if_rejects_a_control_that_breaks_a_legitimate_operation(monkeypatch):
    from minired import regression

    op, check = regression.POSITIVE["server_side_price"]

    async def fails_when_on(c):
        if control_plane.enabled("server_side_price"):
            return False, "honest checkout rejected"
        return await check(c)

    monkeypatch.setitem(regression.POSITIVE, "server_side_price", (op, fails_when_on))
    rep = await what_if(["P1", "P6"])
    assert rep.rejected == ["server_side_price"]
    # Biggest reduction, but it breaks checkout: ranked last and kept out of the combined run.
    assert [c.control for c in rep.controls] == ["refund_idempotency_lock", "server_side_price"]
    assert rep.combined.confirmed == ["P6"]


def test_unknown_control_is_rejected():
    with pytest.raises(KeyError):
        control_plane.set_controls(["no_such_control"])


def test_curl_survives_single_quotes():
    step = AttackStep(seq=1, actor="a", action="x", target="http://t/a", redteam_id="r",
                      request={"method": "POST", "url": "http://t/a", "headers": {},
                               "json": {"note": "it's"}})
    assert "it'\\''s" in to_curl(step)


def _dash() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=dash_app),
                             base_url="http://test", timeout=60)


@pytest.mark.asyncio
async def test_dashboard_serializes_concurrent_runs():
    body = {"campaign": "config/campaigns/refund_race.yaml"}
    async with _dash() as c:
        r1, r2 = await asyncio.gather(c.post("/api/run", json=body), c.post("/api/run", json=body))
    for r in (r1, r2):
        assert r.status_code == 200, r.text
        f = r.json()["findings"][0]
        assert f["verdict"] == "CONFIRMED"
        # Interleaved runs would share one order and break the per-run amounts.
        assert f["financial_impact"]["totals_vnd"]["unauthorized_transfer"] == 50_000


@pytest.mark.asyncio
async def test_dashboard_whatif_endpoint():
    async with _dash() as c:
        ok = await c.post("/api/whatif", json={"playbooks": ["P9"]})
        bad = await c.post("/api/whatif", json={"controls": ["nope"]})
    assert ok.status_code == 200, ok.text
    assert ok.json()["controls"][0]["control"] == "hold_cap_and_authz"
    assert bad.status_code == 400
