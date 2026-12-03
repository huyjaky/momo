"""RR-FR09 review R1 regressions: evidence completeness of the chained assessment (AC-EV-02/03).

Each test names the review finding it covers. They use offline stubs (synthetic primitives,
checks and ASGI apps) and the in-process synthetic sandbox only.
"""
from pathlib import Path

import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI

from dashboard.app import app as dash_app
from minired import chain as chain_mod
from minired.attacks import ATTACKS, CHECKS
from minired.chain import (
    BLOCKED,
    UNVERIFIED,
    VERIFIED,
    ChainReport,
    HopResult,
    chain_what_if,
    run_chain,
)
from minired.contracts import FinancialImpact
from minired.ecosystem import Ecosystem, PrimitiveEdge, load_ecosystem
from sandbox_target.app import controls as control_plane
from sandbox_target.app.state import STATE

ROOT = Path(__file__).resolve().parents[1]
ECO = ROOT / "config" / "ecosystem" / "superapp.yaml"
JUNIOR = ROOT / "config" / "breach_profiles" / "junior_miniapp_dev.example.yaml"
JUNIOR_REL = "config/breach_profiles/junior_miniapp_dev.example.yaml"
START = ["miniapp:read", "miniapp:write"]


def _p6_only() -> Ecosystem:
    return Ecosystem(primitives=[PrimitiveEdge(id="P6", requires=["miniapp:write"])])


def _with_targets(monkeypatch, **override):
    real = chain_mod._targets
    monkeypatch.setattr(chain_mod, "_targets", lambda: {**real(), **override})


def _crash(inv_id, before, after):
    raise RuntimeError("check crashed")


def _boom(exc):
    async def run(proxy):
        raise exc
    return run


# --------------------------------------------------------------------------- #
# F1 (chain.py:116): missing / crashed oracle checks are not a negative verdict.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_f1_missing_check_is_unverified_not_blocked(monkeypatch):
    _with_targets(monkeypatch, P6=["INV-NO-SUCH-CHECK"])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == UNVERIFIED and "INV-NO-SUCH-CHECK" in p6.reason
    assert rep.unverified_hops == ["P6"]


@pytest.mark.asyncio
async def test_f1_crashed_check_is_unverified_not_blocked(monkeypatch):
    monkeypatch.setitem(CHECKS, "INV-AMOUNT-SERVERSIDE", [_crash])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == UNVERIFIED and "INV-AMOUNT-SERVERSIDE" in p6.reason
    assert rep.unverified_hops == ["P6"]


@pytest.mark.asyncio
async def test_f1_mixed_verdicts_keep_incomplete_evidence(monkeypatch):
    # Violated + missing: the hop is proven, but the evidence gap is kept and the chain's
    # figures are not presented as complete.
    _with_targets(monkeypatch, P6=["INV-AMOUNT-SERVERSIDE", "INV-NO-SUCH-CHECK"])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == VERIFIED and p6.evidence_gaps == ["INV-NO-SUCH-CHECK"]
    assert rep.evidence == "unverified" and rep.exposure["verified_realized_vnd"] is None
    # Clean negative + crash under a control: still unverified, never "blocked".
    monkeypatch.setitem(CHECKS, "INV-NO-SUCH-CHECK", [_crash])
    rep = await run_chain(_p6_only(), START, control_ids=["server_side_price"])
    assert rep.hops[0].status == UNVERIFIED


@pytest.mark.asyncio
async def test_f1_clean_negative_is_blocked_and_complete():
    rep = await run_chain(_p6_only(), START, control_ids=["server_side_price"])
    assert rep.hops[0].status == BLOCKED and rep.hops[0].evidence_gaps == []
    assert rep.evidence == "complete" and rep.exposure["verified_realized_vnd"] == 0


@pytest.mark.asyncio
async def test_f1_missing_pivot_check_is_unverified_in_what_if(monkeypatch):
    _with_targets(monkeypatch, P7=["INV-NO-SUCH-CHECK"])
    rep = await chain_what_if(JUNIOR, ECO)
    assert "P7" in rep.baseline["unverified_hops"]
    assert rep.baseline["conditional_realized_vnd"] is None
    assert rep.ranking_evidence["conditional"] == "incomplete"


# --------------------------------------------------------------------------- #
# F2 (chain.py:179): a failed hop's sandbox writes never reach later hops.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_f2_failed_hop_state_is_rolled_back(monkeypatch):
    async def write_then_fail(proxy):
        STATE["checkout"]["orders"]["co_stub"] = {"charged": 1, "server_price": 1_000_000}
        raise RuntimeError("failed after writing state")

    async def observe(proxy):
        before = json.loads(json.dumps({"checkout": {"orders": {}}}))
        after = (await proxy.get("/state", action="observe")).json()
        return None, before, after

    monkeypatch.setitem(ATTACKS, "SA", write_then_fail)
    monkeypatch.setitem(ATTACKS, "SB", observe)
    _with_targets(monkeypatch, SA=["INV-AMOUNT-SERVERSIDE"], SB=["INV-AMOUNT-SERVERSIDE"])
    eco = Ecosystem(primitives=[PrimitiveEdge(id="SA", requires=["miniapp:write"]),
                                PrimitiveEdge(id="SB", requires=["miniapp:write"])])
    rep = await run_chain(eco, START)
    hops = {h.playbook: h for h in rep.hops}
    assert hops["SA"].status == UNVERIFIED
    assert hops["SB"].status == BLOCKED, "the failed hop's write must not verify SB"
    assert rep.observed_impact.totals_vnd.get("financial_loss", 0) == 0


# --------------------------------------------------------------------------- #
# F3 (chain.py:342): reclassification is not removal; assumption refs always resolve.
# --------------------------------------------------------------------------- #
def _money(vnd: int) -> FinancialImpact:
    return FinancialImpact(totals_vnd={"financial_loss": vnd} if vnd else {})


def _hop(pid, vnd, assumptions=(), status=VERIFIED):
    return HopResult(playbook=pid, status=status, assumptions=list(assumptions),
                     depends_on_modeled=bool(assumptions), impact=_money(vnd))


def _report(hops, assumptions=None):
    obs = sum(h.impact.totals_vnd.get("financial_loss", 0) for h in hops
              if h.status == VERIFIED and not h.depends_on_modeled)
    mod = sum(h.impact.totals_vnd.get("financial_loss", 0) for h in hops
              if h.status == VERIFIED and h.depends_on_modeled)
    return ChainReport(breach_id="bp", hops=hops, observed_impact=_money(obs),
                       modeled_impact=_money(mod), assumptions=assumptions or {})


def _meta(edge, affects):
    return {"edge": edge, "rationale": f"{edge} assumed", "grants": ["x"], "affects": affects}


@pytest.mark.asyncio
async def test_f3_reclassification_is_not_credited_and_new_assumptions_resolve(monkeypatch):
    base = _report([_hop("H0", 5), _hop("H1", 10, ["A-X"])], {"A-X": _meta("X", ["H1"])})
    # server_side_price: H1 survives with the same money, now on an observed route.
    reclass = _report([_hop("H0", 5), _hop("H1", 10)])
    # deeplink_tenant_check: H1 stops, and H2 appears on a route assumed only after the control.
    cut = _report([_hop("H0", 5), _hop("H1", 0, status=BLOCKED), _hop("H2", 3, ["A-NEW"])],
                  {"A-NEW": _meta("NEW", ["H2"])})

    async def fake_run_chain(eco, caps, breach_id="bp", control_ids=None, app=None, **kw):
        ids = set(control_ids or [])
        if "deeplink_tenant_check" in ids:
            return cut
        return reclass if "server_side_price" in ids else base

    monkeypatch.setattr(chain_mod, "run_chain", fake_run_chain)
    rep = await chain_what_if(JUNIOR, ECO)
    cond = {s.control: s for s in rep.conditional_ranking}
    assert "server_side_price" not in cond, "a modeled->observed move is not removed exposure"
    assert [s.control for s in rep.verified_ranking] == [], "nor is the hop moving into verified"
    step = cond["deeplink_tenant_check"]
    assert step.removed_vnd == 7 and step.assumptions == ["A-X"]
    # Every assumption ID referenced anywhere resolves to a published mapping with paths.
    for s in rep.conditional_ranking + rep.verified_ranking:
        for aid in s.assumptions:
            assert aid in rep.assumptions or aid in s.residual["assumptions"]
    assert step.residual["assumptions"]["A-NEW"]["affects"] == ["H2"]
    assert rep.baseline["assumptions"]["A-X"]["affects"] == ["H1"]


@pytest.mark.asyncio
async def test_f3_reclassified_hops_are_reported(monkeypatch):
    base = _report([_hop("H1", 10, ["A-X"]), _hop("H3", 4, ["A-X"])], {"A-X": _meta("X", ["H1", "H3"])})
    both = _report([_hop("H1", 10), _hop("H3", 0, status=BLOCKED)])

    async def fake_run_chain(eco, caps, breach_id="bp", control_ids=None, app=None, **kw):
        return both if "deeplink_tenant_check" in set(control_ids or []) else base

    monkeypatch.setattr(chain_mod, "run_chain", fake_run_chain)
    rep = await chain_what_if(JUNIOR, ECO)
    step = rep.conditional_ranking[0]
    assert step.control == "deeplink_tenant_check" and step.removed_vnd == 4
    assert step.reclassified == [{"hop": "H1", "from": "conditional", "to": "verified", "vnd": 10}]


# --------------------------------------------------------------------------- #
# F4 (chain.py:225): deferred unverified hops keep their known modeled prerequisites.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_f4_deferred_unverified_hop_keeps_assumptions():
    eco = Ecosystem(primitives=[
        PrimitiveEdge(id="P7", requires=["miniapp:write"], grants=["m:cap"], grant_basis="modeled",
                      rationale="assumed"),
        PrimitiveEdge(id="PX", requires=["miniapp:write"], grants=["x:cap"]),     # no primitive
        PrimitiveEdge(id="P1", requires=["m:cap", "x:cap"]),
    ])
    rep = await run_chain(eco, START)
    p1 = next(h for h in rep.hops if h.playbook == "P1")
    assert p1.status == UNVERIFIED
    assert p1.assumptions == ["A-P7"] and p1.depends_on_modeled is True
    assert "P1" in rep.assumptions["A-P7"]["affects"]
    assert p1.impact.totals_vnd.get("financial_loss", 0) == 0


# --------------------------------------------------------------------------- #
# F5 (chain.py:297): no numeric zero beside missing evidence; incomplete rankings say so.
# --------------------------------------------------------------------------- #
def _dash() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=dash_app),
                             base_url="http://test", timeout=120)


@pytest.mark.asyncio
async def test_f5_api_has_no_numeric_total_for_unverified_evidence(monkeypatch):
    monkeypatch.setitem(ATTACKS, "P7", _boom(RuntimeError("sandbox error")))
    async with _dash() as c:
        run = (await c.post("/api/chain/run", json={"profile": JUNIOR_REL})).json()
        wif = (await c.post("/api/chain/whatif", json={"profile": JUNIOR_REL})).json()
    assert run["evidence"] == "unverified"
    assert run["exposure"]["conditional_realized_vnd"] is None
    assert run["exposure"]["conditional_measured_vnd"] == 0
    for e in (wif["baseline"], wif["residual_all"]):
        assert e["verified_realized_vnd"] is None and e["conditional_realized_vnd"] is None
    assert wif["baseline"]["verified_measured_vnd"] == 999_999
    assert wif["ranking_evidence"] == {"verified": "incomplete", "conditional": "incomplete"}
    for s in wif["verified_ranking"]:
        assert s["evidence"] == "incomplete"


def _cli(args, tmp_path):
    from typer.testing import CliRunner

    from minired.cli import app as cli_app

    if not (tmp_path / "config").exists():
        (tmp_path / "config").symlink_to(ROOT / "config")
    res = CliRunner().invoke(cli_app, [*args, "--root", str(tmp_path)])
    assert res.exit_code == 0, res.output
    return res.output


def test_f5_cli_and_artifacts_mark_incomplete_evidence(monkeypatch, tmp_path):
    monkeypatch.setitem(ATTACKS, "P7", _boom(RuntimeError("sandbox error")))
    out = _cli(["chain", JUNIOR_REL], tmp_path)
    modeled = next(line for line in out.splitlines() if line.startswith("modeled-path impact"))
    assert "none" not in modeled and "unverified" in modeled, modeled

    out = _cli(["chain-whatif", JUNIOR_REL], tmp_path)
    assert "no control reduces this exposure" not in out
    assert "incomplete" in out
    ranked = next(line for line in out.splitlines() if "server_side_price" in line)
    assert "measured" in ranked and "incomplete" in ranked, ranked

    art = json.loads((tmp_path / "artifacts" / "chain" / "bp-junior-miniapp-dev-whatif.json").read_text())
    assert art["baseline"]["conditional_realized_vnd"] is None
    assert art["ranking_evidence"]["conditional"] == "incomplete"
    art = json.loads((tmp_path / "artifacts" / "chain" / "bp-junior-miniapp-dev.json").read_text())
    assert art["evidence"] == "unverified" and art["exposure"]["conditional_realized_vnd"] is None


def test_f5_complete_empty_ranking_is_stated_as_complete(tmp_path):
    out = _cli(["chain-whatif", "config/breach_profiles/merchant_ops.example.yaml"], tmp_path)
    assert "incomplete" not in out


# --------------------------------------------------------------------------- #
# F6 (chain.py:174): the per-hop budget is enforced on real in-process work.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_f6_slow_asgi_handler_exhausts_the_hop_budget(monkeypatch):
    slow = FastAPI()

    @slow.get("/slow")
    async def _slow():
        await asyncio.sleep(2)
        return {"ok": True}

    async def call_slow(proxy):
        await proxy.get("/slow", action="slow call")
        return None, {}, {}

    monkeypatch.setitem(ATTACKS, "SL", call_slow)
    _with_targets(monkeypatch, SL=["INV-AMOUNT-SERVERSIDE"])
    monkeypatch.setattr(chain_mod, "HOP_BUDGET_S", 0.2, raising=False)
    eco = Ecosystem(primitives=[PrimitiveEdge(id="SL", requires=["miniapp:write"])])
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    rep = await run_chain(eco, START, app=slow)
    assert loop.time() - t0 < 1.5, "the hop must stop at its budget, not when the handler ends"
    assert rep.hops[0].status == UNVERIFIED and "budget" in rep.hops[0].reason
    assert control_plane.active() == []


# --------------------------------------------------------------------------- #
# F7 (chain.py:266, LOW): start capabilities are the real starting set, also for iterators.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_f7_start_capabilities_are_not_the_acquired_ones():
    eco = load_ecosystem(ECO)
    from_list = await run_chain(eco, list(START))
    from_iter = await run_chain(eco, iter(START))
    for rep in (from_list, from_iter):
        assert rep.start_capabilities == START
        assert "merchant:tenantB:credentials" in rep.acquired_capabilities
    enablers = lambda r: {h.playbook: h.enabled_by for h in r.hops}  # noqa: E731
    assert enablers(from_iter) == enablers(from_list)
    assert enablers(from_list)["P7"] == [] and enablers(from_list)["P1"] == ["P7"]
