"""What-if remediation runner — verified, single-control counterfactual replay.

1. **Baseline:** run every primitive of the scenario with all controls off, and record the
   oracle verdicts plus the observed financial impact.
2. **Per control:** enable exactly ONE control through the sandbox control plane
   (``sandbox_target.app.controls``, unreachable over HTTP) and re-run the SAME scenario.
3. **Combined:** enable every evaluated control together. The result is the residual exposure.

The reduction a control earns is measured by re-execution plus the deterministic oracle,
never estimated, and never decided by an LLM.

Honest scope: a "scenario" here is the set of primitives (P1–P9) a breach profile can
run. Each primitive resets the sandbox, so they are NOT chained into one multi-hop path,
and each control fixes exactly one seeded vulnerability. That makes the ranking a
demonstration of the measurement method on synthetic data, not an optimisation result.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional

import httpx
from pydantic import BaseModel, Field

from sandbox_target.app import controls as control_plane
from sandbox_target.app.main import app as sandbox_app

from .attacks import ATTACKS
from .config_loader import read_structured
from .contracts import FinancialImpact, ImpactKind, Invariant
from .financial import extract_impact, prefixed, summarize
from .oracle import PolicyOracle
from .proxy import SafetyProxy
from . import regression

_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY = _ROOT / "config" / "playbooks" / "registry.yaml"

REALIZED = (ImpactKind.UNAUTHORIZED_TRANSFER.value, ImpactKind.FINANCIAL_LOSS.value)


class PrimitiveResult(BaseModel):
    playbook: str
    confirmed: bool                       # a targeted invariant broke (oracle verdict)
    invariants_violated: list[str] = Field(default_factory=list)
    totals_vnd: dict[str, int] = Field(default_factory=dict)


class ScenarioRun(BaseModel):
    controls: list[str] = Field(default_factory=list)
    primitives: list[PrimitiveResult] = Field(default_factory=list)
    impact: FinancialImpact = Field(default_factory=FinancialImpact)

    @property
    def confirmed(self) -> list[str]:
        return [p.playbook for p in self.primitives if p.confirmed]


class ControlResult(BaseModel):
    control: str
    fixes_playbook: str
    description: str
    exposure_vnd: dict[str, int]          # totals with this control on
    reduction_vnd: dict[str, int]         # baseline - exposure, per kind (never summed across kinds)
    paths_blocked: list[str]              # primitives confirmed at baseline, not with this control
    data_exposures_removed: int
    regression_passed: bool = False       # its legitimate-operation check still passes with it on
    regression_detail: str = ""


class WhatIfReport(BaseModel):
    scenario: list[str]
    baseline: ScenarioRun
    controls: list[ControlResult]         # ranked: regression-passing first, then realized VND removed …
    combined: ScenarioRun                 # every regression-passing control on -> residual exposure
    rejected: list[str] = Field(default_factory=list)   # failed business regression: never recommended
    notes: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


def _targets() -> dict[str, list[str]]:
    reg = read_structured(_REGISTRY) or {}
    return {pb["id"]: list(pb.get("targets") or []) for pb in reg.get("playbooks", [])}


async def run_scenario(playbooks: Iterable[str], app=None) -> ScenarioRun:
    """Run each primitive once against the in-process sandbox; collect verdicts + impact."""
    targets = _targets()
    app = app or sandbox_app
    results, items = [], []
    for pb in playbooks:
        invs = targets.get(pb, [])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url="http://sandbox", timeout=10) as client:
            proxy = SafetyProxy(client, f"WHATIF-{uuid.uuid4().hex[:6]}", {"sandbox"})
            _, before, after = await ATTACKS[pb](proxy)
        verdicts = PolicyOracle().evaluate(
            [Invariant(id=i, description=i, rule="") for i in invs], before, after)
        violated = sorted({v.invariant_id for v in verdicts if v.violated})
        impact = extract_impact(invs, before, after)
        items += prefixed(impact, pb)
        results.append(PrimitiveResult(playbook=pb, confirmed=bool(violated),
                                       invariants_violated=violated, totals_vnd=impact.totals_vnd))
    return ScenarioRun(controls=control_plane.active(), primitives=results, impact=summarize(items))


def _data_exposures(run: ScenarioRun) -> int:
    return sum(1 for i in run.impact.items if i.kind == ImpactKind.DATA_EXPOSURE)


def _rank_key(c: ControlResult):
    r = c.reduction_vnd
    return (not c.regression_passed, -sum(r.get(k, 0) for k in REALIZED), -r.get(ImpactKind.LOCKED_FUNDS.value, 0),
            -r.get(ImpactKind.POTENTIAL_EXPOSURE.value, 0), -len(c.paths_blocked),
            -c.data_exposures_removed, c.control)


async def what_if(playbooks: Optional[Iterable[str]] = None,
                  control_ids: Optional[Iterable[str]] = None, app=None) -> WhatIfReport:
    """Baseline, then one re-run per control, then all controls together (residual)."""
    scenario = sorted(playbooks or ATTACKS)
    unknown = [p for p in scenario if p not in ATTACKS]
    if unknown:
        raise ValueError(f"no executor for playbook(s): {unknown}")
    ids = list(control_ids) if control_ids is not None else [
        cid for cid, meta in control_plane.CONTROLS.items() if meta["playbook"] in scenario]

    with control_plane.applied([]):
        baseline = await run_scenario(scenario, app)
    base_tot, base_conf = baseline.impact.totals_vnd, set(baseline.confirmed)

    reg = await regression.check_all(ids, app=app)
    ranked = []
    for cid in ids:
        with control_plane.applied([cid]):
            run = await run_scenario(scenario, app)
        meta = control_plane.CONTROLS[cid]
        ranked.append(ControlResult(
            control=cid, fixes_playbook=meta["playbook"], description=meta["description"],
            exposure_vnd=run.impact.totals_vnd,
            reduction_vnd={k: base_tot.get(k, 0) - run.impact.totals_vnd.get(k, 0) for k in base_tot},
            paths_blocked=sorted(base_conf - set(run.confirmed)),
            data_exposures_removed=_data_exposures(baseline) - _data_exposures(run),
            regression_passed=reg[cid].recommendable,
            regression_detail=f"{reg[cid].operation}: {reg[cid].detail}",
        ))
    ranked.sort(key=_rank_key)
    allowed = [c.control for c in ranked if c.regression_passed]

    with control_plane.applied(allowed):
        combined = await run_scenario(scenario, app)

    return WhatIfReport(
        scenario=scenario, baseline=baseline, controls=ranked, combined=combined,
        rejected=[c.control for c in ranked if not c.regression_passed],
        notes=[
            "Business regression gates every recommendation: a control whose legitimate-operation "
            "check fails is ranked last, listed in 'rejected', and left out of the combined run.",
            "Synthetic sandbox with seeded vulnerabilities; amounts are observed in the sandbox, "
            "not production losses.",
            "Primitives run independently (each resets the sandbox); they are not chained.",
            "Each control fixes one seeded vulnerability; ranking orders realized VND removed "
            "(unauthorized_transfer + financial_loss), then locked funds, then potential exposure.",
            "Impact kinds are reported separately and never summed into one loss figure.",
        ],
    )
