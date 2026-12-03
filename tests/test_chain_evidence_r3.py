"""RR-FR09 review R3 regressions (AC-EV-01/02/03, FR-09). Each test names its finding and
reproduces the reviewer's probe. Offline stubs and the in-process synthetic sandbox only."""
from pathlib import Path

import asyncio
import threading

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
)
from minired.contracts import FinancialImpact, ImpactItem, ImpactKind, PolicyVerdict
from minired.ecosystem import Ecosystem, PrimitiveEdge
from minired.financial import extract_impact
from sandbox_target.app import controls as control_plane
from sandbox_target.app.state import STATE

ROOT = Path(__file__).resolve().parents[1]
ECO = ROOT / "config" / "ecosystem" / "superapp.yaml"
JUNIOR = ROOT / "config" / "breach_profiles" / "junior_miniapp_dev.example.yaml"
START = ["miniapp:read", "miniapp:write"]
INV = "INV-AMOUNT-SERVERSIDE"


def _p6_only() -> Ecosystem:
    return Ecosystem(primitives=[PrimitiveEdge(id="P6", requires=["miniapp:write"])])


def _with_targets(monkeypatch, **override):
    real = chain_mod._targets
    monkeypatch.setattr(chain_mod, "_targets", lambda: {**real(), **override})


def _item(amount, asset, inv="INV-T"):
    return ImpactItem(kind=ImpactKind.FINANCIAL_LOSS, amount_vnd=amount, asset_key=asset, invariant_id=inv)


def _flaky(fail_on: set[str]):
    """An extractor that sees an UNCHANGED 123 VND asset, but raises on the named snapshots."""
    def fn(inv_id, state):
        if state.get("_which") in fail_on:
            raise RuntimeError(f"extractor crashed on {state.get('_which')}")
        return [_item(123, "unchanged", inv_id)]
    return fn


def _healthy(inv_id, state):
    return [_item(state.get("lost", 0), "moved", inv_id)] if state.get("lost") else []


# --------------------------------------------------------------------------- #
# F1 (financial.py:53; R2-F2): a delta needs BOTH snapshots of the same extractor.
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("fail_on", [{"before"}, {"after"}, {"before", "after"}])
def test_r3_f1_one_sided_extractor_failure_contributes_no_delta(monkeypatch, fail_on):
    monkeypatch.setitem(IMPACTS, "INV-T", [_healthy, _flaky(fail_on)])
    errors: set[str] = set()
    impact = extract_impact(["INV-T"], {"_which": "before"}, {"_which": "after", "lost": 50}, errors=errors)
    assert errors == {"INV-T"}, "the failure is kept as a gap"
    assert impact.totals_vnd.get("financial_loss") == 50, "only the healthy extractor's delta counts"


@pytest.mark.asyncio
async def test_r3_f1_failed_before_read_is_not_credited_in_a_chain(monkeypatch):
    calls = {"n": 0}

    def before_fails(inv_id, state):
        calls["n"] += 1
        if calls["n"] % 2 == 1:                 # extract_impact reads `before` first
            raise RuntimeError("before snapshot unreadable")
        return [_item(123, "unchanged", inv_id)]

    monkeypatch.setitem(IMPACTS, INV, [*IMPACTS[INV], before_fails])
    rep = await run_chain(_p6_only(), START)
    p6 = rep.hops[0]
    assert p6.status == VERIFIED and f"{INV}:impact" in p6.evidence_gaps
    assert rep.exposure["verified_realized_vnd"] is None
    assert rep.exposure["verified_measured_vnd"] == 999_999, "the unchanged 123 VND must not be credited"


# --------------------------------------------------------------------------- #
# F2 (chain.py:69; R2-F3): runs on separate threads / event loops are serialized.
# --------------------------------------------------------------------------- #
def test_r3_f2_runs_on_separate_threads_and_loops_match_sequential(monkeypatch):
    real = ATTACKS["P6"]

    async def yielding_p6(proxy):
        await asyncio.sleep(0.05)          # the other thread's run would switch controls here
        return await real(proxy)

    monkeypatch.setitem(ATTACKS, "P6", yielding_p6)
    barrier = threading.Barrier(2)
    results: dict[str, object] = {}

    def worker(name, controls):
        barrier.wait()
        try:
            results[name] = asyncio.run(run_chain(_p6_only(), START, control_ids=controls))
        except Exception as exc:  # noqa: BLE001
            results[name] = exc

    threads = [threading.Thread(target=worker, args=("open", [])),
               threading.Thread(target=worker, args=("gated", ["server_side_price"]))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert results["open"].hops[0].status == VERIFIED, "no controls: P6 must verify"
    assert results["gated"].hops[0].status == BLOCKED, "server_side_price on: P6 must be blocked"
    assert control_plane.active() == []


# --------------------------------------------------------------------------- #
# F3 (chain.py:497; R2-F5): modeled evidence does not decide Verified-ranking eligibility.
# --------------------------------------------------------------------------- #
def _money(vnd):
    return FinancialImpact(totals_vnd={"financial_loss": vnd} if vnd else {})


def _hop(pid, vnd=0, assumptions=(), status=VERIFIED):
    return HopResult(playbook=pid, status=status, assumptions=list(assumptions),
                     depends_on_modeled=bool(assumptions), impact=_money(vnd))


def _report(hops, assumptions=None):
    v = [h for h in hops if h.status == VERIFIED]
    rep = ChainReport(
        breach_id="bp", hops=hops, assumptions=assumptions or {},
        observed_impact=_money(sum(h.impact.totals_vnd.get("financial_loss", 0) for h in v if not h.depends_on_modeled)),
        modeled_impact=_money(sum(h.impact.totals_vnd.get("financial_loss", 0) for h in v if h.depends_on_modeled)),
        unverified_hops=sorted(h.playbook for h in hops if h.status == UNVERIFIED),
        evidence="unverified" if any(h.status == UNVERIFIED for h in hops) else "complete")
    rep.exposure = chain_mod._exposure(rep)
    return rep


@pytest.mark.asyncio
async def test_r3_f3_modeled_degradation_does_not_veto_a_verified_step(monkeypatch):
    meta = {"A-M": {"edge": "M", "rationale": "m", "grants": ["x"], "affects": ["M1"]}}
    base = _report([_hop("O", 123), _hop("M1", 5, ["A-M"])], meta)
    outcome = {}
    for modeled_status in (VERIFIED, UNVERIFIED):
        after = _report([_hop("O", 0, status=BLOCKED), _hop("M1", 5 if modeled_status == VERIFIED else 0,
                                                             ["A-M"], status=modeled_status)], meta)

        async def fake(eco, caps, breach_id="bp", control_ids=None, app=None, after=after, **kw):
            return after if "server_side_price" in set(control_ids or []) else base

        monkeypatch.setattr(chain_mod, "run_chain", fake)
        outcome[modeled_status] = await chain_what_if(JUNIOR, ECO)
    for st, rep in outcome.items():
        steps = [(s.control, s.removed_vnd) for s in rep.verified_ranking]
        assert steps == [("server_side_price", 123)], (st, steps)
        assert rep.verified_ranking[0].evidence == "complete", st
    # The modeled degradation still marks the CONDITIONAL side incomplete.
    assert outcome[UNVERIFIED].ranking_evidence["conditional"] == "incomplete"
    assert outcome[UNVERIFIED].baseline["verified_realized_vnd"] == 123


# --------------------------------------------------------------------------- #
# F4 (chain.py:235; R1-F4 lineage): money that rides on modeled-path state is not Verified.
# --------------------------------------------------------------------------- #
def _always(violated=True):
    def check(inv_id, before, after):
        return PolicyVerdict(invariant_id=inv_id, violated=violated)
    return check


def _setup_state_probe(monkeypatch):
    async def a(proxy):
        return None, {}, {}

    async def b(proxy):                         # modeled-path hop: changes a reset-managed field
        STATE["wallet"]["balance"] = 7
        return None, {}, {}

    async def c(proxy):                         # needs no new capability; its money rides on B
        return None, {"cx": {"lost": 0}}, {"cx": {"lost": STATE["wallet"]["balance"]}}

    def c_check(inv_id, before, after):
        return PolicyVerdict(invariant_id=inv_id, violated=after["cx"]["lost"] > 0)

    def c_money(inv_id, state):
        lost = state.get("cx", {}).get("lost", 0)
        return [_item(lost, "c1", inv_id)] if lost else []

    for pid, fn in (("SA", a), ("SB", b), ("SC", c)):
        monkeypatch.setitem(ATTACKS, pid, fn)
    monkeypatch.setitem(CHECKS, "INV-SA", [_always()])
    monkeypatch.setitem(CHECKS, "INV-SB", [_always()])
    monkeypatch.setitem(CHECKS, "INV-SC", [c_check])
    monkeypatch.setitem(IMPACTS, "INV-SC", [c_money])
    _with_targets(monkeypatch, SA=["INV-SA"], SB=["INV-SB"], SC=["INV-SC"])


@pytest.mark.asyncio
async def test_r3_f4_state_dependency_on_a_modeled_hop_is_not_verified(monkeypatch):
    _setup_state_probe(monkeypatch)
    eco = Ecosystem(primitives=[
        PrimitiveEdge(id="SA", requires=["miniapp:write"], grants=["m:cap"], grant_basis="modeled",
                      rationale="assumed"),
        PrimitiveEdge(id="SB", requires=["m:cap"]),
        PrimitiveEdge(id="SC", requires=["miniapp:write"]),
    ])
    rep = await run_chain(eco, START)
    hops = {h.playbook: h for h in rep.hops}
    assert hops["SB"].status == VERIFIED and hops["SB"].assumptions == ["A-SA"]
    sc = hops["SC"]
    if sc.status == VERIFIED:   # any money it confirms must be conditional and traceable
        assert sc.depends_on_modeled and "A-SA" in sc.assumptions
    assert rep.exposure["verified_measured_vnd"] == 0, "modeled-state money entered Verified"
    # Without the modeled transition, C has nothing: the Verified answer must agree.
    no_b = await run_chain(Ecosystem(primitives=[eco.primitives[0], eco.primitives[2]]), START)
    assert no_b.exposure["verified_measured_vnd"] == rep.exposure["verified_measured_vnd"] == 0
    assert control_plane.active() == []


# --------------------------------------------------------------------------- #
# F5 (chain.py:314; R1-F4): deferred hops inherit assumptions through failed hops.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r3_f5_deferred_chain_inherits_known_assumptions(monkeypatch):
    async def ok(proxy):
        return None, {}, {}

    async def fail(proxy):
        raise RuntimeError("U failed")

    monkeypatch.setitem(ATTACKS, "SM", ok)
    monkeypatch.setitem(ATTACKS, "SU", fail)
    monkeypatch.setitem(CHECKS, "INV-SM", [_always()])
    _with_targets(monkeypatch, SM=["INV-SM"], SU=["INV-SM"], SD=["INV-SM"])
    eco = Ecosystem(primitives=[
        PrimitiveEdge(id="SM", requires=["miniapp:write"], grants=["m:cap"], grant_basis="modeled",
                      rationale="assumed"),
        PrimitiveEdge(id="SU", requires=["m:cap"], grants=["u:cap"]),
        PrimitiveEdge(id="SD", requires=["u:cap"]),
    ])
    rep = await run_chain(eco, START)
    hops = {h.playbook: h for h in rep.hops}
    assert hops["SU"].status == UNVERIFIED and hops["SU"].assumptions == ["A-SM"]
    assert hops["SD"].status == UNVERIFIED
    assert hops["SD"].assumptions == ["A-SM"] and hops["SD"].depends_on_modeled
    assert rep.assumptions["A-SM"]["affects"] == ["SD", "SU"]
