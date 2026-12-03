"""RR-FR09 review R4 regressions (AC-EV-02/03, FR-09). Each test names its finding and
reproduces the reviewer's probe. Offline stubs and the in-process synthetic sandbox only."""
from pathlib import Path

import asyncio
import itertools
import threading
import time

import pytest

from minired import chain as chain_mod
from minired.attacks import ATTACKS, CHECKS, IMPACTS
from minired.chain import (
    BLOCKED,
    UNREACHABLE,
    UNVERIFIED,
    VERIFIED,
    ChainReport,
    HopResult,
    chain_what_if,
    run_chain,
)
from minired.contracts import FinancialImpact, ImpactItem, ImpactKind, PolicyVerdict
from minired.ecosystem import Ecosystem, PrimitiveEdge
from sandbox_target.app import controls as control_plane
from sandbox_target.app.state import STATE

ROOT = Path(__file__).resolve().parents[1]
ECO = ROOT / "config" / "ecosystem" / "superapp.yaml"
JUNIOR = ROOT / "config" / "breach_profiles" / "junior_miniapp_dev.example.yaml"
START = ["miniapp:read", "miniapp:write"]


def _with_targets(monkeypatch, **override):
    real = chain_mod._targets
    monkeypatch.setattr(chain_mod, "_targets", lambda: {**real(), **override})


def _always(inv_id, before, after):
    return PolicyVerdict(invariant_id=inv_id, violated=True)


async def _noop(proxy):
    return None, {}, {}


async def _write_marker(proxy):          # a modeled-path hop that writes reset-managed state
    STATE["wallet"]["balance"] = 7
    return None, {}, {}


async def _reads_marker(proxy):          # needs no new capability; its money rides on the marker
    return None, {"cx": {"lost": 0}}, {"cx": {"lost": STATE["wallet"]["balance"]}}


def _marker_check(inv_id, before, after):
    return PolicyVerdict(invariant_id=inv_id, violated=after["cx"]["lost"] > 0)


def _marker_money(inv_id, state):
    lost = state.get("cx", {}).get("lost", 0)
    return [ImpactItem(kind=ImpactKind.FINANCIAL_LOSS, amount_vnd=lost, asset_key="c1",
                       invariant_id=inv_id)] if lost else []


def _install(monkeypatch, reader=_reads_marker):
    for pid, fn in (("SA", _noop), ("SZ", _noop), ("SB", _write_marker), ("SC", reader)):
        monkeypatch.setitem(ATTACKS, pid, fn)
    monkeypatch.setitem(CHECKS, "INV-OK", [_always])
    monkeypatch.setitem(CHECKS, "INV-SC", [_marker_check])
    monkeypatch.setitem(IMPACTS, "INV-SC", [_marker_money])
    _with_targets(monkeypatch, SA=["INV-OK"], SZ=["INV-OK"], SB=["INV-OK"], SC=["INV-SC"])


def _modeled(pid, requires, grants):
    return PrimitiveEdge(id=pid, requires=requires, grants=grants, grant_basis="modeled",
                         rationale=f"{pid} assumed")


# --------------------------------------------------------------------------- #
# F1 (chain.py:252; R3-F4): an outcome skipped by two-phase execution is measured on
# modeled-path state, or surfaced as untested/unverified -- never a complete 0.
# --------------------------------------------------------------------------- #
STATE_ONLY = [_modeled("SA", ["miniapp:write"], ["m:cap"]),
              PrimitiveEdge(id="SB", requires=["m:cap"]),
              PrimitiveEdge(id="SC", requires=["miniapp:write"])]


@pytest.mark.asyncio
async def test_r4_f1_modeled_state_outcome_is_measured_as_conditional(monkeypatch):
    _install(monkeypatch)
    for controls in ([], ["server_side_price"]):          # baseline and a post-control run
        rep = await run_chain(Ecosystem(primitives=STATE_ONLY), START, control_ids=controls)
        assert rep.exposure["verified_realized_vnd"] == 0, "Verified stays zero"
        hops = {h.playbook: h for h in rep.hops}
        assert hops["SC"].status == BLOCKED and not hops["SC"].depends_on_modeled
        retest = hops["SC~modeled-state"]
        assert retest.status == VERIFIED and retest.depends_on_modeled
        assert retest.assumptions == ["A-SA"] and "SC~modeled-state" in rep.assumptions["A-SA"]["affects"]
        assert rep.exposure["conditional_realized_vnd"] == 7, "the traced modeled delta"
        assert rep.exposure["conditional_evidence"] == "complete"


@pytest.mark.asyncio
async def test_r4_f1_untestable_modeled_state_outcome_is_unverified(monkeypatch):
    async def fails_on_modeled_state(proxy):
        if STATE["wallet"]["balance"] == 7:
            raise RuntimeError("cannot run on modeled-path state")
        return await _reads_marker(proxy)

    _install(monkeypatch, reader=fails_on_modeled_state)
    rep = await run_chain(Ecosystem(primitives=STATE_ONLY), START)
    hops = {h.playbook: h for h in rep.hops}
    assert hops["SC~modeled-state"].status == UNVERIFIED
    assert hops["SC~modeled-state"].assumptions == ["A-SA"]
    assert rep.exposure["conditional_evidence"] == "unverified"
    assert rep.exposure["conditional_realized_vnd"] is None, "untested, never a complete 0"
    assert rep.exposure["verified_realized_vnd"] == 0, "Verified results stay independent"


# --------------------------------------------------------------------------- #
# F2 (chain.py:257): state written by one modeled-grant hop is a dependency of later hops.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r4_f2_state_dependency_between_modeled_hops_is_traced(monkeypatch):
    _install(monkeypatch)
    eco = [_modeled("SA", ["miniapp:write"], ["a:cap"]), _modeled("SZ", ["miniapp:write"], ["z:cap"]),
           PrimitiveEdge(id="SB", requires=["a:cap"]), PrimitiveEdge(id="SC", requires=["z:cap"])]
    rep = await run_chain(Ecosystem(primitives=eco), START)
    sc = next(h for h in rep.hops if h.playbook == "SC")
    assert sc.status == VERIFIED and sc.impact.totals_vnd.get("financial_loss") == 7
    assert sc.assumptions == ["A-SA", "A-SZ"], "C's money also rests on the hop A-SA enabled"
    assert "SC" in rep.assumptions["A-SA"]["affects"]
    without_b = await run_chain(Ecosystem(primitives=[eco[0], eco[1], eco[3]]), START)
    assert next(h for h in without_b.hops if h.playbook == "SC").status == BLOCKED
    assert without_b.exposure["conditional_realized_vnd"] == 0


# --------------------------------------------------------------------------- #
# F3 (chain.py:549; R2-F5, R3-F3): an unreachable->modeled transition does not decide
# Verified-ranking membership.
# --------------------------------------------------------------------------- #
def _money(vnd):
    return FinancialImpact(totals_vnd={"financial_loss": vnd} if vnd else {})


def _report(hops):
    v = [h for h in hops if h.status == VERIFIED]
    rep = ChainReport(
        breach_id="bp", hops=hops,
        observed_impact=_money(sum(h.impact.totals_vnd.get("financial_loss", 0) for h in v if not h.depends_on_modeled)),
        modeled_impact=_money(sum(h.impact.totals_vnd.get("financial_loss", 0) for h in v if h.depends_on_modeled)),
        assumptions={"A-M": {"edge": "M", "rationale": "m", "grants": ["x"], "affects": ["M"]}},
        unverified_hops=sorted(h.playbook for h in hops if h.status == UNVERIFIED),
        evidence="unverified" if any(h.status == UNVERIFIED for h in hops) else "complete")
    rep.exposure = chain_mod._exposure(rep)
    return rep


@pytest.mark.asyncio
async def test_r4_f3_unreachable_to_modeled_transition_keeps_verified_step(monkeypatch):
    base = _report([HopResult(playbook="O", status=VERIFIED, impact=_money(123)),
                    HopResult(playbook="M", status=UNREACHABLE)])
    out = {}
    for m_status in (VERIFIED, UNVERIFIED):
        after = _report([HopResult(playbook="O", status=BLOCKED),
                         HopResult(playbook="M", status=m_status, assumptions=["A-M"], depends_on_modeled=True)])

        async def fake(eco, caps, breach_id="bp", control_ids=None, app=None, after=after, **kw):
            return after if "server_side_price" in set(control_ids or []) else base

        monkeypatch.setattr(chain_mod, "run_chain", fake)
        out[m_status] = await chain_what_if(JUNIOR, ECO)
    for st, rep in out.items():
        assert [(s.control, s.removed_vnd, s.evidence) for s in rep.verified_ranking] == \
            [("server_side_price", 123, "complete")], st
        assert "server_side_price" not in rep.unmeasured_controls or st == UNVERIFIED
    # The modeled uncertainty stays visible where it belongs: the step's conditional residual.
    step = out[UNVERIFIED].verified_ranking[0]
    assert step.residual["conditional_evidence"] == "unverified"
    assert step.residual["conditional_realized_vnd"] is None


# --------------------------------------------------------------------------- #
# F4 (chain.py:349; R1-F4, R3-F5): alternative modeled routes, independent of order.
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_r4_f4_alternative_modeled_routes_are_order_independent():
    entries = [_modeled("QU", ["miniapp:write"], ["x:cap"]), _modeled("QV", ["miniapp:write"], ["x:cap"]),
               PrimitiveEdge(id="QD", requires=["x:cap"])]          # none executable
    for perm in itertools.permutations(entries):
        rep = await run_chain(Ecosystem(primitives=list(perm)), START)
        down = next(h for h in rep.hops if h.playbook == "QD")
        order = [e.id for e in perm]
        assert down.status == UNVERIFIED, order
        assert down.depends_on_modeled and down.assumptions == ["A-QU", "A-QV"], (order, down.assumptions)
        assert "QD" in rep.assumptions["A-QU"]["affects"] and "QD" in rep.assumptions["A-QV"]["affects"], order


# --------------------------------------------------------------------------- #
# F5 (chain.py:85): a cancelled waiter whose loop is closed does not strand the lock.
# --------------------------------------------------------------------------- #
def test_r4_f5_cancelled_waiter_with_closed_loop_does_not_leak_the_lock():
    lock = chain_mod._SANDBOX_LOCK
    assert lock.acquire(timeout=5)                       # the "holder"
    loop = asyncio.new_event_loop()
    try:
        async def waiter():
            async with chain_mod._sandbox_lock():
                pass

        task = loop.create_task(waiter())
        loop.run_until_complete(asyncio.sleep(0.05))     # the waiter is now blocked in the executor
        task.cancel()
        loop.run_until_complete(asyncio.gather(task, return_exceptions=True))
    finally:
        loop.close()                                     # waiter's loop gone before the holder exits
        lock.release()
    time.sleep(0.3)                                      # let the waiter's thread take the lock first
    assert lock.acquire(timeout=3), "process lock stranded by the cancelled waiter"
    lock.release()
    rep = asyncio.run(asyncio.wait_for(
        run_chain(Ecosystem(primitives=[PrimitiveEdge(id="P6", requires=["miniapp:write"])]), START), 10))
    assert rep.hops[0].status == VERIFIED
    assert control_plane.active() == []


# --------------------------------------------------------------------------- #
# Sibling probes: each R4 finding as a class of defect (ordering, cycles, partial failure).
# --------------------------------------------------------------------------- #
F2_ECO = [_modeled("SA", ["miniapp:write"], ["a:cap"]), _modeled("SZ", ["miniapp:write"], ["z:cap"]),
          PrimitiveEdge(id="SB", requires=["a:cap"]), PrimitiveEdge(id="SC", requires=["z:cap"])]


@pytest.mark.asyncio
async def test_r4_f2_state_dependency_is_traced_in_every_order(monkeypatch):
    _install(monkeypatch)
    for perm in itertools.permutations(F2_ECO):
        order = [e.id for e in perm]
        rep = await run_chain(Ecosystem(primitives=list(perm)), START)
        assert rep.exposure["conditional_realized_vnd"] == 7, order
        assert rep.exposure["verified_realized_vnd"] == 0, order
        money = [h for h in rep.hops if h.status == VERIFIED and h.impact.totals_vnd.get("financial_loss")]
        assert len(money) == 1 and money[0].playbook.startswith("SC"), order
        assert money[0].assumptions == ["A-SA", "A-SZ"], (order, money[0].assumptions)
        assert money[0].playbook in rep.assumptions["A-SA"]["affects"], order


@pytest.mark.asyncio
async def test_r4_f2_failed_writer_leaves_no_dependency_and_no_money(monkeypatch):
    async def writes_then_fails(proxy):
        STATE["wallet"]["balance"] = 7
        raise RuntimeError("SB failed after writing")

    _install(monkeypatch)
    monkeypatch.setitem(ATTACKS, "SB", writes_then_fails)
    rep = await run_chain(Ecosystem(primitives=F2_ECO), START)
    hops = {h.playbook: h for h in rep.hops}
    assert hops["SB"].status == UNVERIFIED
    assert hops["SC"].status == BLOCKED and hops["SC"].assumptions == ["A-SZ"], "SB's write was rolled back"
    assert rep.exposure["conditional_realized_vnd"] is None, "SB has no verdict: conditional incomplete"
    assert rep.exposure["conditional_measured_vnd"] == 0


@pytest.mark.asyncio
async def test_r4_f1_only_the_increase_on_modeled_state_is_counted(monkeypatch):
    async def five_plus_marker(proxy):
        return None, {"cx": {"lost": 0}}, {"cx": {"lost": 5 + STATE["wallet"]["balance"]}}

    _install(monkeypatch, reader=five_plus_marker)
    rep = await run_chain(Ecosystem(primitives=STATE_ONLY), START)
    hops = {h.playbook: h for h in rep.hops}
    assert hops["SC"].status == VERIFIED and not hops["SC"].depends_on_modeled
    assert rep.exposure["verified_realized_vnd"] == 5, "the observed first run stays Verified"
    assert hops["SC~modeled-state"].impact.totals_vnd["financial_loss"] == 7, "12 on modeled state, 5 already counted"
    assert rep.exposure["conditional_realized_vnd"] == 7


@pytest.mark.asyncio
async def test_r4_f4_cyclic_routes_are_stable_and_keep_every_candidate():
    entries = [_modeled("QR", ["miniapp:write"], ["x:cap"]),   # root route, modeled
               _modeled("QV", ["x:cap"], ["y:cap"]),           # x -> y, modeled
               PrimitiveEdge(id="QU", requires=["y:cap"], grants=["x:cap"]),  # y -> x: a cycle
               PrimitiveEdge(id="QD", requires=["y:cap"])]
    seen = set()
    for perm in itertools.permutations(entries):
        rep = await run_chain(Ecosystem(primitives=list(perm)), START)
        hops = {h.playbook: h for h in rep.hops}
        seen.add(tuple((p, tuple(hops[p].assumptions), hops[p].depends_on_modeled) for p in sorted(hops)))
        assert hops["QD"].status == UNVERIFIED and hops["QD"].depends_on_modeled
        assert {"A-QR", "A-QV"} <= set(hops["QD"].assumptions)
    assert len(seen) == 1, "classification must not depend on model order"


@pytest.mark.asyncio
async def test_r4_f4_an_observed_route_wins_in_every_order():
    entries = [PrimitiveEdge(id="QO", requires=["miniapp:write"], grants=["x:cap"]),  # observed route
               _modeled("QV", ["miniapp:write"], ["x:cap"]),
               PrimitiveEdge(id="QD", requires=["x:cap"])]
    for perm in itertools.permutations(entries):
        rep = await run_chain(Ecosystem(primitives=list(perm)), START)
        down = next(h for h in rep.hops if h.playbook == "QD")
        assert down.status == UNVERIFIED and down.assumptions == [] and not down.depends_on_modeled, \
            [e.id for e in perm]


@pytest.mark.asyncio
async def test_r4_f1_tested_scope_is_disclosed_with_conditional_figures(monkeypatch):
    import re

    _install(monkeypatch)
    rep = await run_chain(Ecosystem(primitives=STATE_ONLY), START)
    assert chain_mod.CONDITIONAL_SCOPE in rep.notes
    assert not any("is not re-tested there" in n for n in rep.notes), "the stale R3 note is gone"
    base = _report([HopResult(playbook="O", status=VERIFIED, impact=_money(123))])

    async def fake(eco, caps, breach_id="bp", control_ids=None, app=None, **kw):
        return base

    monkeypatch.setattr(chain_mod, "run_chain", fake)
    assert chain_mod.CONDITIONAL_SCOPE in (await chain_what_if(JUNIOR, ECO)).notes
    ts = (ROOT / "web" / "lib" / "api.ts").read_text(encoding="utf-8")
    body = re.search(r"export const CONDITIONAL_SCOPE =(.*?);\n", ts, re.S).group(1)
    assert "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', body)) == chain_mod.CONDITIONAL_SCOPE
    page = (ROOT / "web" / "app" / "chain" / "page.tsx").read_text(encoding="utf-8")
    assert page.count("{CONDITIONAL_SCOPE}") >= 2, "hop panel and what-if residual"


def test_r4_f1_cli_shows_the_untested_outcome_and_the_scope(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    from minired.cli import app as cli_app

    async def fails_on_modeled_state(proxy):
        if STATE["wallet"]["balance"] == 7:
            raise RuntimeError("cannot run on modeled-path state")
        return await _reads_marker(proxy)

    _install(monkeypatch, reader=fails_on_modeled_state)
    rep = asyncio.run(run_chain(Ecosystem(primitives=STATE_ONLY), START))

    async def from_profile(*a, **kw):
        return rep

    monkeypatch.setattr(chain_mod, "run_chain_from_profile", from_profile)
    res = CliRunner().invoke(cli_app, ["chain", "x.yaml", "--root", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "[unverified ] SC~modeled-state" in res.output and "untested on modeled-path state" in res.output
    line = next(ln for ln in res.output.splitlines() if ln.startswith("modeled-path impact"))
    assert "no money measured (unverified" in line, line
    assert chain_mod.CONDITIONAL_SCOPE in res.output


@pytest.mark.asyncio
async def test_r4_f4_a_self_supporting_cycle_is_not_an_observed_route():
    entries = [_modeled("QR", ["miniapp:write"], ["x:cap"]),                  # the only real root
               PrimitiveEdge(id="QU", requires=["y:cap"], grants=["x:cap"]),  # y -> x, observed edge
               PrimitiveEdge(id="QW", requires=["x:cap"], grants=["y:cap"]),  # x -> y, observed edge
               PrimitiveEdge(id="QD", requires=["y:cap"])]
    for perm in itertools.permutations(entries):
        rep = await run_chain(Ecosystem(primitives=list(perm)), START)
        hops = {h.playbook: h for h in rep.hops}
        for pid in ("QU", "QW", "QD"):
            assert hops[pid].assumptions == ["A-QR"] and hops[pid].depends_on_modeled, \
                ([e.id for e in perm], pid, hops[pid].assumptions)
