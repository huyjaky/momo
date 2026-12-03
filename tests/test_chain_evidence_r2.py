"""RR-FR09 review R2 regressions (AC-EV-01/02/03, FR-09). Each test names its finding and
reproduces the reviewer's probe where possible. Offline stubs and the in-process sandbox only."""
from pathlib import Path

import asyncio
import time

import pytest

from minired import chain as chain_mod
from minired.attacks import ATTACKS, CHECKS, IMPACTS
from minired.chain import (
    BLOCKED,
    UNVERIFIED,
    VERIFIED,
    ChainReport,
    HopResult,
    chain_what_if,
    run_chain,
    run_chain_from_profile,
)
from minired.contracts import FinancialImpact, ImpactItem, ImpactKind, PolicyVerdict
from minired.ecosystem import Ecosystem, PrimitiveEdge
from sandbox_target.app import controls as control_plane

ROOT = Path(__file__).resolve().parents[1]
ECO = ROOT / "config" / "ecosystem" / "superapp.yaml"
JUNIOR = ROOT / "config" / "breach_profiles" / "junior_miniapp_dev.example.yaml"
JUNIOR_REL = "config/breach_profiles/junior_miniapp_dev.example.yaml"
START = ["miniapp:read", "miniapp:write"]
INV = "INV-AMOUNT-SERVERSIDE"


def _p6_only() -> Ecosystem:
    return Ecosystem(primitives=[PrimitiveEdge(id="P6", requires=["miniapp:write"])])


def _with_targets(monkeypatch, **override):
    real = chain_mod._targets
    monkeypatch.setattr(chain_mod, "_targets", lambda: {**real(), **override})


def _crash(*args):
    raise RuntimeError("crashed")


# --------------------------------------------------------------------------- #
# F1: a positive check must not hide a crashed check on the SAME invariant.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r2_f1_positive_and_crashed_check_on_same_invariant(monkeypatch):
    monkeypatch.setitem(CHECKS, INV, [*CHECKS[INV], _crash])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == VERIFIED, "the positive verdict is kept"
    assert INV in p6.evidence_gaps, "the same-invariant crash is kept as a gap"
    assert rep.evidence == "unverified"
    assert rep.exposure["verified_realized_vnd"] is None
    assert rep.exposure["conditional_realized_vnd"] is None


# --------------------------------------------------------------------------- #
# F2: a crashed extractor is an evidence gap; money needs a supporting oracle verdict.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r2_f2_crashed_impact_extractor_is_not_a_complete_zero(monkeypatch):
    monkeypatch.setitem(IMPACTS, INV, [_crash])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == VERIFIED
    assert f"{INV}:impact" in p6.evidence_gaps and "extractor" in p6.reason
    assert rep.evidence == "unverified" and rep.exposure["verified_realized_vnd"] is None


@pytest.mark.asyncio
async def test_r2_f2_money_of_an_unresolved_target_is_not_attributed(monkeypatch):
    def leak(inv_id, state):  # money visible only through the unresolved target
        orders = state.get("checkout", {}).get("orders", {})
        return [ImpactItem(kind=ImpactKind.UNAUTHORIZED_TRANSFER, amount_vnd=123, asset_key=f"x:{o}",
                           invariant_id=inv_id) for o in orders]

    monkeypatch.setitem(CHECKS, "INV-X-UNRESOLVED", [_crash])
    monkeypatch.setitem(IMPACTS, "INV-X-UNRESOLVED", [leak])
    _with_targets(monkeypatch, P6=[INV, "INV-X-UNRESOLVED"])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == VERIFIED and "INV-X-UNRESOLVED" in p6.evidence_gaps
    assert rep.observed_impact.totals_vnd.get("unauthorized_transfer", 0) == 0, "unsupported money leaked"
    assert rep.exposure["verified_measured_vnd"] == 999_999        # P6's own, oracle-supported
    assert rep.exposure["verified_realized_vnd"] is None


# --------------------------------------------------------------------------- #
# F3: overlapping runs with different controls match sequential runs.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r2_f3_overlapping_runs_do_not_share_controls_or_state(monkeypatch):
    real = ATTACKS["P6"]

    async def yielding_p6(proxy):
        await asyncio.sleep(0.05)       # let the other run start (and switch controls) meanwhile
        return await real(proxy)

    monkeypatch.setitem(ATTACKS, "P6", yielding_p6)
    open_, gated = await asyncio.gather(
        run_chain(_p6_only(), START, control_ids=[]),
        run_chain(_p6_only(), START, control_ids=["server_side_price"]),
    )
    assert open_.hops[0].status == VERIFIED, "no controls: P6 must verify"
    assert gated.hops[0].status == BLOCKED, "server_side_price on: P6 must be blocked"
    assert control_plane.active() == []


@pytest.mark.asyncio
async def test_r2_f3_overlapping_what_if_and_run_match_sequential():
    seq_w = await chain_what_if(JUNIOR, ECO)
    seq_r = await run_chain_from_profile(JUNIOR, ECO, control_ids=["deeplink_tenant_check"])
    w, r = await asyncio.gather(chain_what_if(JUNIOR, ECO),
                                run_chain_from_profile(JUNIOR, ECO, control_ids=["deeplink_tenant_check"]))
    assert w.model_dump() == seq_w.model_dump()
    assert [(h.playbook, h.status) for h in r.hops] == [(h.playbook, h.status) for h in seq_r.hops]
    assert r.exposure == seq_r.exposure
    assert control_plane.active() == []


# --------------------------------------------------------------------------- #
# F4 / F5: attribution with crafted chain results (fake run_chain).
# --------------------------------------------------------------------------- #
def _money(vnd: int) -> FinancialImpact:
    return FinancialImpact(totals_vnd={"financial_loss": vnd} if vnd else {})


def _hop(pid, vnd=0, assumptions=(), status=VERIFIED, gaps=()):
    return HopResult(playbook=pid, status=status, assumptions=list(assumptions),
                     depends_on_modeled=bool(assumptions), impact=_money(vnd), evidence_gaps=list(gaps))


def _report(hops, assumptions=None):
    v = [h for h in hops if h.status == VERIFIED]
    obs = sum(h.impact.totals_vnd.get("financial_loss", 0) for h in v if not h.depends_on_modeled)
    mod = sum(h.impact.totals_vnd.get("financial_loss", 0) for h in v if h.depends_on_modeled)
    missing = any(h.status == UNVERIFIED or h.evidence_gaps for h in hops)
    rep = ChainReport(breach_id="bp", hops=hops, observed_impact=_money(obs), modeled_impact=_money(mod),
                      assumptions=assumptions or {},
                      unverified_hops=sorted(h.playbook for h in hops if h.status == UNVERIFIED),
                      evidence="unverified" if missing else "complete")
    rep.exposure = chain_mod._exposure(rep)
    return rep


def _meta(edge, affects):
    return {"edge": edge, "rationale": f"{edge} assumed", "grants": ["x"], "affects": affects}


def _fake(monkeypatch, pick):
    async def fake_run_chain(eco, caps, breach_id="bp", control_ids=None, app=None, **kw):
        return pick(set(control_ids or []))
    monkeypatch.setattr(chain_mod, "run_chain", fake_run_chain)


@pytest.mark.asyncio
async def test_r2_f4_degraded_evidence_is_not_credited_or_blocked(monkeypatch):
    base = _report([_hop("H", 10, gaps=["INV-A"])])                  # verified, one gap
    lost = _report([_hop("H", 0, status=UNVERIFIED)])                 # control rerun: unverified
    _fake(monkeypatch, lambda ids: lost if "server_side_price" in ids else base)
    rep = await chain_what_if(JUNIOR, ECO)
    for s in rep.verified_ranking:
        assert s.control != "server_side_price", "lost evidence must not count as mitigation"
        assert "H" not in s.hops_blocked
    assert "server_side_price" in rep.unmeasured_controls
    assert rep.ranking_evidence["verified"] == "incomplete"
    assert not any("step deltas are lower-bound" in n for n in rep.notes), "a delta of incomplete runs has no bound"


@pytest.mark.asyncio
async def test_r2_f5_verified_tie_break_ignores_modeled_outcomes(monkeypatch):
    # deeplink_tenant_check and server_side_price both cost S=1 and each remove 10 VND observed.
    base = _report([_hop("O1", 10), _hop("O2", 10), _hop("M1", 5, ["A-M"])], {"A-M": _meta("M", ["M1"])})

    def pick(ids, modeled_cut):
        hops = [_hop("O1", 0 if "deeplink_tenant_check" in ids else 10, status=BLOCKED
                     if "deeplink_tenant_check" in ids else VERIFIED),
                _hop("O2", 0 if "server_side_price" in ids else 10, status=BLOCKED
                     if "server_side_price" in ids else VERIFIED)]
        cut = modeled_cut and "server_side_price" in ids
        hops.append(_hop("M1", 0 if cut else 5, ["A-M"], status=BLOCKED if cut else VERIFIED))
        return _report(hops, {"A-M": _meta("M", ["M1"])})

    orders = []
    for modeled_cut in (False, True):
        _fake(monkeypatch, lambda ids, m=modeled_cut: base if not ids else pick(ids, m))
        rep = await chain_what_if(JUNIOR, ECO)
        orders.append([s.control for s in rep.verified_ranking])
    assert orders[0] == orders[1], f"modeled outcome changed the Verified order: {orders}"
    assert orders[0][0] == "deeplink_tenant_check"   # stable: first in the ecosystem's control order


# --------------------------------------------------------------------------- #
# F6: every displayed residual shows its own run's assumptions and affected paths.
# --------------------------------------------------------------------------- #
def test_r2_f6_cli_shows_each_runs_assumption_mapping(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from minired.cli import app as cli_app

    base = _report([_hop("H1", 10, ["A-X"])], {"A-X": _meta("X", ["H1"])})
    step = _report([_hop("H1", 0, status=BLOCKED), _hop("H2", 4, ["A-X"])], {"A-X": _meta("X", ["H2"])})
    every = _report([_hop("H1", 0, status=BLOCKED), _hop("H2", 0, status=BLOCKED), _hop("H3", 4, ["A-Y"])],
                    {"A-Y": _meta("Y", ["H3"])})
    n_controls = len(chain_mod.load_ecosystem(ECO).controls)

    def pick(ids):
        if len(ids) == n_controls:
            return every
        return step if "deeplink_tenant_check" in ids else base

    _fake(monkeypatch, pick)
    (tmp_path / "config").symlink_to(ROOT / "config")
    res = CliRunner().invoke(cli_app, ["chain-whatif", JUNIOR_REL, "--root", str(tmp_path)])
    assert res.exit_code == 0, res.output
    lines = res.output.splitlines()
    base_i = next(i for i, l in enumerate(lines) if l.startswith("Baseline:"))
    assert "A-X -> H1" in lines[base_i + 1], lines[base_i + 1]
    step_i = next(i for i, l in enumerate(lines) if "deeplink_tenant_check" in l and "removes" in l)
    assert "A-X -> H2" in "\n".join(lines[step_i + 1:step_i + 3]), lines[step_i:step_i + 3]
    res_i = next(i for i, l in enumerate(lines) if l.startswith("Residual with all controls"))
    assert "A-Y -> H3" in lines[res_i + 1], lines[res_i + 1]


# --------------------------------------------------------------------------- #
# F8: synchronous over-budget work is not a definitive result.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r2_f8_synchronous_primitive_over_budget_is_unverified(monkeypatch):
    real = ATTACKS["P6"]

    async def blocking_p6(proxy):
        result = await real(proxy)
        time.sleep(0.1)                 # sync work after the last await: wait_for cannot interrupt it
        return result

    monkeypatch.setitem(ATTACKS, "P6", blocking_p6)
    monkeypatch.setattr(chain_mod, "HOP_BUDGET_S", 0.02)
    rep = await run_chain(_p6_only(), START, control_ids=["server_side_price"])
    assert rep.hops[0].status == UNVERIFIED and "budget" in rep.hops[0].reason
    assert rep.evidence == "unverified"


@pytest.mark.asyncio
async def test_r2_f8_synchronous_check_over_budget_is_unverified(monkeypatch):
    def slow_check(inv_id, before, after):
        time.sleep(0.1)
        return PolicyVerdict(invariant_id=inv_id, violated=False)

    monkeypatch.setitem(CHECKS, INV, [slow_check])
    monkeypatch.setattr(chain_mod, "HOP_BUDGET_S", 0.05)
    rep = await run_chain(_p6_only(), START)
    assert rep.hops[0].status == UNVERIFIED and "budget" in rep.hops[0].reason
    assert control_plane.active() == []
