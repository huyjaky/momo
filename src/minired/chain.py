"""Cross-system chained assessment (§4.1–4.3) — propagate ONE compromise across
trust boundaries, verify each hop, and aggregate the financial blast radius.

Unlike a single primitive (which resets the sandbox), a chain resets ONCE and then runs
its primitives in capability order on the same lived-in target: a hop becomes reachable
only when its required capabilities are already held or were GRANTED by an earlier
*verified* hop. Each hop's verdict is the deterministic Policy Oracle; its financial
impact is the before/after delta of that hop alone (so the money is attributed to the
hop that caused it, not the whole chain).

Honest scope:
* Propagation edges come from the ecosystem model. A ``modeled`` grant (e.g. "the leaked
  merchant payload carries ops credentials") is an assumption: the exploitation is still
  executed and oracle-verified, but any hop reached only through a modeled grant is
  flagged ``depends_on_modeled`` and its impact is reported separately as *modeled-path*.
* Primitives still do not share a single attack payload; they are composed by capability,
  which is weaker than a hand-crafted multi-stage exploit. This demonstrates verified
  reachability, not autonomous discovery.
"""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Iterable, Optional

import httpx
from pydantic import BaseModel, Field

from sandbox_target.app import controls as control_plane
from sandbox_target.app.main import app as sandbox_app
from sandbox_target.app.state import reset_state

from .attacks import ATTACKS
from .chain_planner import get_chain_planner
from .config_loader import load_breach_profile, read_structured
from .contracts import FinancialImpact, ImpactKind, Invariant
from .ecosystem import Ecosystem, load_ecosystem
from .financial import extract_impact, prefixed, summarize
from .oracle import PolicyOracle
from .proxy import SafetyProxy

_ROOT = Path(__file__).resolve().parents[2]
_REGISTRY = _ROOT / "config" / "playbooks" / "registry.yaml"

# Hop reachability / outcome, most-advanced first.
VERIFIED = "verified"        # reachable, executed, oracle CONFIRMED
BLOCKED = "blocked"          # reachable, executed, oracle did NOT confirm (a control stopped it)
UNREACHABLE = "unreachable"  # required capabilities were never obtained


class _ResetlessProxy(SafetyProxy):
    """A chain resets the sandbox once; a primitive's own ``POST /admin/reset`` must then
    be a no-op so earlier hops' state survives. Every other request is unchanged."""

    async def request(self, method: str, path: str, json=None, actor: str = "attacker", action: str = ""):
        if method == "POST" and path.rstrip("/") == "/admin/reset":
            return httpx.Response(200, json={"ok": True, "skipped": "chain"})
        return await super().request(method, path, json=json, actor=actor, action=action)


class HopResult(BaseModel):
    playbook: str
    boundary: str = ""
    status: str                                   # VERIFIED | BLOCKED | UNREACHABLE
    invariants_violated: list[str] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    enabled_by: list[str] = Field(default_factory=list)   # prior verified hops that supplied caps
    granted: list[str] = Field(default_factory=list)
    grant_basis: str = "observed"
    depends_on_modeled: bool = False
    impact: FinancialImpact = Field(default_factory=FinancialImpact)
    proposed_by: str = "deterministic"            # who chose this hop: "llm" | "deterministic"
    hypothesis: str = ""                          # the planner's one-line reason for the hop
    order: int = 0                                # 1-based execution order (0 for unreachable)


class ChainReport(BaseModel):
    breach_id: str
    start_capabilities: list[str] = Field(default_factory=list)
    hops: list[HopResult] = Field(default_factory=list)
    observed_impact: FinancialImpact = Field(default_factory=FinancialImpact)   # observed-path hops
    modeled_impact: FinancialImpact = Field(default_factory=FinancialImpact)    # modeled-path hops
    boundaries_crossed: list[str] = Field(default_factory=list)
    affected: dict[str, list[str]] = Field(default_factory=dict)
    planner: str = "deterministic"               # which planner drove hop selection
    notes: list[str] = Field(default_factory=list)

    @property
    def verified(self) -> list[str]:
        return [h.playbook for h in self.hops if h.status == VERIFIED]


def _targets() -> dict[str, list[str]]:
    reg = read_structured(_REGISTRY) or {}
    return {pb["id"]: list(pb.get("targets") or []) for pb in reg.get("playbooks", [])}


async def _run_primitive(pb: str, proxy: _ResetlessProxy, invs: list[str]):
    _, before, after = await ATTACKS[pb](proxy)
    verdicts = PolicyOracle().evaluate([Invariant(id=i, description=i, rule="") for i in invs],
                                       before, after)
    violated = sorted({v.invariant_id for v in verdicts if v.violated})
    impact = extract_impact(invs, before, after)
    return bool(violated), violated, impact


async def run_chain(
    ecosystem: Ecosystem,
    start_capabilities: Iterable[str],
    breach_id: str = "chain",
    control_ids: Optional[Iterable[str]] = None,
    app=None,
    planner: Optional[str] = None,
    llm=None,
) -> ChainReport:
    """Reset once, then propagate: at each step a planner picks the next reachable primitive,
    the oracle verifies it, and only a verified hop grants new capabilities. ``planner="llm"``
    lets an LLM choose the order (AI generates), the oracle still adjudicates (code decides);
    the default planner is deterministic. Returns the chained blast-radius report."""
    app = app or sandbox_app
    chooser = get_chain_planner(planner, llm=llm)
    targets = _targets()
    caps = set(start_capabilities)
    tainted: set[str] = set()                    # capabilities whose provenance includes a modeled grant
    remaining = {p.id: p for p in ecosystem.primitives if p.id in ATTACKS}
    hops: list[HopResult] = []
    obs_items, mod_items = [], []
    step = 0

    with control_plane.applied(list(control_ids) if control_ids is not None else control_plane.active()):
        reset_state()
        while True:
            frontier = [p for p in remaining.values() if set(p.requires) <= caps]
            if not frontier:
                break
            # AI generates: the planner picks ONE hop from the reachable frontier (and why).
            choice = chooser.choose(frontier, caps, targets,
                                    [h.playbook for h in hops if h.status == VERIFIED])
            edge = remaining.pop(choice.playbook)
            step += 1
            needed = [c for c in edge.requires if c not in start_capabilities]
            enablers = [h.playbook for h in hops
                        if h.status == VERIFIED and set(h.granted) & set(needed)]
            depends_modeled = any(c in tainted for c in edge.requires)
            # code decides: the deterministic oracle verifies the hop.
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url="http://sandbox", timeout=10) as client:
                proxy = _ResetlessProxy(client, f"CHAIN-{uuid.uuid4().hex[:6]}", {"sandbox"})
                confirmed, violated, impact = await _run_primitive(edge.id, proxy, targets.get(edge.id, []))
            granted = list(edge.grants) if confirmed else []
            hops.append(HopResult(
                playbook=edge.id, boundary=edge.boundary,
                status=VERIFIED if confirmed else BLOCKED,
                invariants_violated=violated, requires=list(edge.requires),
                enabled_by=sorted(enablers), granted=granted,
                grant_basis=edge.grant_basis, depends_on_modeled=depends_modeled,
                impact=impact, proposed_by=choice.proposed_by, hypothesis=choice.hypothesis,
                order=step,
            ))
            bucket = mod_items if depends_modeled else obs_items
            bucket += prefixed(impact, edge.id)
            if confirmed:
                caps |= set(edge.grants)
                if edge.grant_basis == "modeled" or depends_modeled:
                    tainted |= set(edge.grants)

    for pid, edge in remaining.items():
        hops.append(HopResult(playbook=pid, boundary=edge.boundary, status=UNREACHABLE,
                              requires=list(edge.requires)))
    # Verified/blocked hops keep their execution order (the path the planner drove);
    # unreachable hops trail, by id.
    hops.sort(key=lambda h: ({VERIFIED: 0, BLOCKED: 1, UNREACHABLE: 2}[h.status],
                             h.order or 999, h.playbook))

    observed, modeled = summarize(obs_items), summarize(mod_items)
    affected: dict[str, set[str]] = {}
    for fi in (observed, modeled):
        for cat, names in fi.affected.items():
            affected.setdefault(cat, set()).update(names)
    notes = [
        "Synthetic sandbox, seeded vulnerabilities; amounts are observed in the sandbox, "
        "not production losses.",
        "A hop is verified by the deterministic Policy Oracle; only a verified hop propagates "
        "its capabilities to later hops.",
        "Impact kinds are reported separately and never summed into one loss figure.",
    ]
    if any(h.depends_on_modeled for h in hops):
        notes.append("Modeled-path hops rely on an assumed propagation edge from the ecosystem "
                     "model (grant_basis: modeled); their exploitation is still oracle-verified, "
                     "but the propagation itself is not. Their impact is reported separately.")
    if any(h.proposed_by == "llm" for h in hops):
        notes.append("Hop order was proposed by an LLM planner (AI generates); every hop is still "
                     "verified by the deterministic oracle and grants capabilities only when "
                     "verified (code decides).")
    return ChainReport(
        breach_id=breach_id, start_capabilities=sorted(caps),
        hops=hops, observed_impact=observed, modeled_impact=modeled,
        boundaries_crossed=sorted({h.boundary for h in hops if h.status == VERIFIED and h.boundary}),
        affected={k: sorted(v) for k, v in sorted(affected.items())},
        planner=chooser.name,
        notes=notes,
    )


REALIZED = (ImpactKind.UNAUTHORIZED_TRANSFER.value, ImpactKind.FINANCIAL_LOSS.value)


def _realized(rep: "ChainReport") -> int:
    """Realized VND reachable in this chain: observed + modeled, over the money-moved kinds."""
    return sum(rep.observed_impact.totals_vnd.get(k, 0) + rep.modeled_impact.totals_vnd.get(k, 0)
               for k in REALIZED)


def _exposure(rep: "ChainReport") -> dict:
    """Compact exposure vector for reporting a control's effect."""
    return {
        "verified_hops": len(rep.verified),
        "observed_vnd": {k: v for k, v in rep.observed_impact.totals_vnd.items() if v},
        "modeled_vnd": {k: v for k, v in rep.modeled_impact.totals_vnd.items() if v},
        "realized_vnd": _realized(rep),
    }


class ControlStep(BaseModel):
    control: str
    effort: int
    realized_removed_vnd: int                     # vs the step before it (cumulative greedy)
    hops_blocked: list[str] = Field(default_factory=list)   # verified before this step, not after
    residual: dict = Field(default_factory=dict)  # exposure with this control added to the set


class ChainWhatIf(BaseModel):
    breach_id: str
    baseline: dict
    greedy: list[ControlStep] = Field(default_factory=list)   # controls added best-per-effort first
    residual_all: dict = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


async def chain_what_if(
    profile_path: str | Path,
    ecosystem_path: str | Path,
    app=None,
) -> ChainWhatIf:
    """Greedy remediation ordering on the CHAINED scenario: at each step enable the control
    that removes the most realized VND per effort point (re-executing the whole chain, so a
    control that blocks an early hop gets credit for the downstream hops that then become
    unreachable — the cascade). Stop when no realized exposure remains, or no control helps."""
    eco = load_ecosystem(ecosystem_path)
    profile = load_breach_profile(profile_path)
    caps = profile.granted_scopes

    async def chain(controls):
        return await run_chain(eco, caps, breach_id=profile.id, control_ids=controls, app=app)

    base = await chain([])
    all_controls = list(eco.controls) or control_plane.active() or list(control_plane.CONTROLS)
    chosen: list[str] = []
    prev = base
    greedy: list[ControlStep] = []

    while True:
        candidates = [c for c in all_controls if c not in chosen]
        best = None
        for c in candidates:
            rep = await chain(chosen + [c])
            removed = _realized(prev) - _realized(rep)
            score = removed / max(1, eco.effort(c))
            key = (score, removed, len(prev.verified) - len(rep.verified))
            if removed > 0 and (best is None or key > best[0]):
                best = (key, c, rep, removed)
        if best is None:
            break
        _, c, rep, removed = best
        blocked = sorted(set(prev.verified) - set(rep.verified))
        greedy.append(ControlStep(control=c, effort=eco.effort(c),
                                  realized_removed_vnd=removed, hops_blocked=blocked,
                                  residual=_exposure(rep)))
        chosen.append(c)
        prev = rep
        if _realized(rep) == 0:
            break

    residual_all = await chain(all_controls)
    return ChainWhatIf(
        breach_id=profile.id, baseline=_exposure(base), greedy=greedy,
        residual_all=_exposure(residual_all),
        notes=[
            "Greedy order: at each step the control removing the most realized VND per effort "
            "point, measured by re-executing the whole chain (so cascades count).",
            "Realized VND = unauthorized_transfer + financial_loss, over observed AND modeled "
            "paths; observed and modeled totals are also reported separately per step.",
            "Effort points (S=1, M=2, L=3) come from the ecosystem model and never change a verdict.",
            "Each control still fixes one seeded vulnerability; the cascade comes from capability "
            "propagation, not from one control fixing several bugs.",
        ],
    )


async def run_chain_from_profile(
    profile_path: str | Path,
    ecosystem_path: str | Path,
    control_ids: Optional[Iterable[str]] = None,
    app=None,
    planner: Optional[str] = None,
    llm=None,
) -> ChainReport:
    profile = load_breach_profile(profile_path)
    eco = load_ecosystem(ecosystem_path)
    return await run_chain(eco, profile.granted_scopes, breach_id=profile.id,
                           control_ids=control_ids, app=app, planner=planner, llm=llm)
