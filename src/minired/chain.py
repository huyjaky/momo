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
UNVERIFIED = "unverified"    # insufficient evidence: no oracle verdict (error, no invariant,
                             # no executable primitive) or it needs a capability only such a hop grants

# A blocked / unreachable hop or a zero residual is never an absolute claim (AC-EV-03).
SCOPE_CAVEAT = "within the tested model, scope and budget"


def assumption_id(primitive_id: str) -> str:
    """Stable ID of the modeled propagation edge granted by ``primitive_id`` (e.g. ``A-P7``)."""
    return f"A-{primitive_id}"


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
    assumptions: list[str] = Field(default_factory=list)  # modeled-edge assumption IDs this hop relies on
    reason: str = ""                              # why a hop is UNVERIFIED (insufficient evidence)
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
    # assumption ID -> {edge, rationale, grants, affects}: every modeled propagation edge that
    # was actually used, and the hops whose reachability depends on it (FR-09 / AC-EV-02).
    assumptions: dict[str, dict] = Field(default_factory=dict)
    # Hops with insufficient evidence (AC-EV-03). When non-empty, every exposure figure of this
    # chain is a lower bound and is reported as "unverified", never as zero.
    unverified_hops: list[str] = Field(default_factory=list)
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
    # capability -> assumption IDs in its provenance (empty set = observed all the way)
    cap_assumptions: dict[str, set[str]] = {c: set() for c in caps}
    assumption_meta: dict[str, dict] = {}
    remaining = {p.id: p for p in ecosystem.primitives}
    hops: list[HopResult] = []
    obs_items, mod_items = [], []
    step = 0

    with control_plane.applied(list(control_ids) if control_ids is not None else control_plane.active()):
        reset_state()
        while True:
            frontier = [p for p in remaining.values() if set(p.requires) <= caps and p.id in ATTACKS]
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
            hop_assumptions = set().union(*(cap_assumptions.get(c, set()) for c in edge.requires))
            depends_modeled = bool(hop_assumptions)
            # code decides: the deterministic oracle verifies the hop. No verdict (no invariant
            # to check, or the run failed / ran out of budget) is insufficient evidence.
            invs = targets.get(edge.id, [])
            status, reason, violated, impact = UNVERIFIED, "", [], FinancialImpact()
            if not invs:
                reason = "no oracle invariant targeted by this primitive"
            else:
                try:
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url="http://sandbox", timeout=10) as client:
                        proxy = _ResetlessProxy(client, f"CHAIN-{uuid.uuid4().hex[:6]}", {"sandbox"})
                        confirmed, violated, impact = await _run_primitive(edge.id, proxy, invs)
                    status = VERIFIED if confirmed else BLOCKED
                except Exception as exc:  # noqa: BLE001 - any failure means no verdict, not "blocked"
                    reason = f"primitive run failed: {type(exc).__name__}: {exc}"
            confirmed = status == VERIFIED
            granted = list(edge.grants) if confirmed else []
            hops.append(HopResult(
                playbook=edge.id, boundary=edge.boundary, status=status,
                invariants_violated=violated, requires=list(edge.requires),
                enabled_by=sorted(enablers), granted=granted,
                grant_basis=edge.grant_basis, depends_on_modeled=depends_modeled,
                assumptions=sorted(hop_assumptions), reason=reason, impact=impact,
                proposed_by=choice.proposed_by, hypothesis=choice.hypothesis,
                order=step,
            ))
            if confirmed:  # only oracle-verified money enters an exposure figure
                bucket = mod_items if depends_modeled else obs_items
                bucket += prefixed(impact, edge.id)
            for aid in hop_assumptions:
                assumption_meta[aid]["affects"].append(edge.id)
            if confirmed:
                provenance = set(hop_assumptions)
                if edge.grant_basis == "modeled" and edge.grants:
                    aid = assumption_id(edge.id)
                    provenance.add(aid)
                    assumption_meta.setdefault(aid, {"edge": edge.id, "rationale": edge.rationale,
                                                     "grants": list(edge.grants), "affects": []})
                for cap in edge.grants:
                    # An observed basis wins: a capability already held without assumptions,
                    # or newly granted without any, stays/becomes observed.
                    if cap not in caps or (cap_assumptions.get(cap) and not provenance):
                        cap_assumptions[cap] = set(provenance)
                caps |= set(edge.grants)

    # Insufficient evidence propagates: a hop with no executable primitive, or one that needs a
    # capability only an unverified hop would grant, is UNVERIFIED rather than unreachable.
    pending = {c for h in hops if h.status == UNVERIFIED for c in ecosystem.by_id(h.playbook).grants} - caps
    changed = True
    while changed:
        changed = False
        for pid, edge in list(remaining.items()):
            reqs = set(edge.requires)
            if not reqs <= caps | pending:
                continue
            via = sorted(h.playbook for h in hops if h.status == UNVERIFIED
                         and set(ecosystem.by_id(h.playbook).grants) & (reqs - caps))
            reason = (f"depends on unverified hop(s) {', '.join(via)}" if reqs - caps
                      else "no executable primitive for this hop")
            hops.append(HopResult(playbook=pid, boundary=edge.boundary, status=UNVERIFIED,
                                  requires=list(edge.requires), grant_basis=edge.grant_basis,
                                  reason=reason))
            pending |= set(edge.grants) - caps
            del remaining[pid]
            changed = True
    for pid, edge in remaining.items():
        hops.append(HopResult(playbook=pid, boundary=edge.boundary, status=UNREACHABLE,
                              requires=list(edge.requires)))
    # Verified/blocked hops keep their execution order (the path the planner drove);
    # unreachable hops trail, by id.
    hops.sort(key=lambda h: ({VERIFIED: 0, BLOCKED: 1, UNVERIFIED: 2, UNREACHABLE: 3}[h.status],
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
        "Only oracle-verified hops contribute money. Blocked or unreachable means "
        f"{SCOPE_CAVEAT} only, not that the path is impossible.",
    ]
    unverified = sorted(h.playbook for h in hops if h.status == UNVERIFIED)
    if unverified:
        notes.append(f"Insufficient evidence for {', '.join(unverified)} (status unverified): "
                     "every exposure figure of this chain is a lower bound, not a complete total.")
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
        assumptions={k: {**v, "affects": sorted(v["affects"])} for k, v in sorted(assumption_meta.items())},
        unverified_hops=unverified,
        planner=chooser.name,
        notes=notes,
    )


REALIZED = (ImpactKind.UNAUTHORIZED_TRANSFER.value, ImpactKind.FINANCIAL_LOSS.value)


def _verified_vnd(rep: "ChainReport") -> int:
    """Verified exposure: realized VND on observed-path hops only (money-moved kinds)."""
    return sum(rep.observed_impact.totals_vnd.get(k, 0) for k in REALIZED)


def _conditional_vnd(rep: "ChainReport") -> int:
    """Conditional exposure: realized VND on hops reached only through a modeled edge."""
    return sum(rep.modeled_impact.totals_vnd.get(k, 0) for k in REALIZED)


def _exposure(rep: "ChainReport") -> dict:
    """Compact exposure vector for reporting a control's effect. Verified (observed-path) and
    conditional (modeled-path) figures are kept apart and never summed (FR-09).

    ``evidence`` is ``"complete"`` or ``"unverified"`` (AC-EV-03): with any unverified hop the
    VND figures are lower bounds, and a figure of 0 must be shown as unverified, not zero."""
    return {
        "evidence": "unverified" if rep.unverified_hops else "complete",
        "unverified_hops": list(rep.unverified_hops),
        "verified_hops": len(rep.verified),
        "observed_vnd": {k: v for k, v in rep.observed_impact.totals_vnd.items() if v},
        "modeled_vnd": {k: v for k, v in rep.modeled_impact.totals_vnd.items() if v},
        "verified_realized_vnd": _verified_vnd(rep),
        "conditional_realized_vnd": _conditional_vnd(rep),
        "assumptions": sorted(rep.assumptions),
    }


class ControlStep(BaseModel):
    control: str
    effort: int
    removed_vnd: int                              # vs the step before it, in this ranking's metric
    hops_blocked: list[str] = Field(default_factory=list)   # verified before this step, not after
    assumptions: list[str] = Field(default_factory=list)    # conditional ranking: assumptions the removed exposure rests on
    residual: dict = Field(default_factory=dict)  # exposure with this control added to the set


class ChainWhatIf(BaseModel):
    breach_id: str
    baseline: dict
    # Verified Exposure Ranking (default): greedy over observed-path realized VND only.
    verified_ranking: list[ControlStep] = Field(default_factory=list)
    # Conditional Exposure Ranking: greedy over modeled-path realized VND, with assumption IDs.
    conditional_ranking: list[ControlStep] = Field(default_factory=list)
    assumptions: dict[str, dict] = Field(default_factory=dict)   # from the baseline chain
    residual_all: dict = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


async def _greedy(chain, base: "ChainReport", all_controls: list[str], eco: Ecosystem,
                  metric, conditional: bool) -> list[ControlStep]:
    """Greedy marginal-reduction-per-effort ordering for one exposure metric, recomputed
    after every pick by re-executing the whole chain (so cascades count)."""
    chosen: list[str] = []
    prev = base
    steps: list[ControlStep] = []
    while metric(prev) > 0:
        best = None
        for c in (c for c in all_controls if c not in chosen):
            rep = await chain(chosen + [c])
            if set(rep.unverified_hops) - set(prev.unverified_hops):
                continue  # exposure that vanished for lack of evidence is not credited to a control
            removed = metric(prev) - metric(rep)
            key = (removed / max(1, eco.effort(c)), removed, len(prev.verified) - len(rep.verified))
            if removed > 0 and (best is None or key > best[0]):
                best = (key, c, rep, removed)
        if best is None:
            break
        _, c, rep, removed = best
        blocked = sorted(set(prev.verified) - set(rep.verified))
        # The removed conditional exposure came from the hops this control stopped verifying.
        used = sorted({a for h in prev.hops if h.playbook in blocked for a in h.assumptions}) \
            if conditional else []
        steps.append(ControlStep(control=c, effort=eco.effort(c), removed_vnd=removed,
                                 hops_blocked=blocked, assumptions=used, residual=_exposure(rep)))
        chosen.append(c)
        prev = rep
    return steps


async def chain_what_if(
    profile_path: str | Path,
    ecosystem_path: str | Path,
    app=None,
) -> ChainWhatIf:
    """Two greedy remediation orderings on the CHAINED scenario (FR-09):

    * **Verified Exposure Ranking** (default): controls ordered by observed-path realized VND
      removed per effort point.
    * **Conditional Exposure Ranking**: the same over modeled-path realized VND, each step
      naming the modeled-edge assumptions that exposure rests on.

    Each candidate is measured by re-executing the whole chain, so a control that blocks an
    early hop is credited for the downstream hops that become unreachable (the cascade).
    Observed and modeled figures are never summed into one headline."""
    eco = load_ecosystem(ecosystem_path)
    profile = load_breach_profile(profile_path)
    caps = profile.granted_scopes
    cache: dict[frozenset, ChainReport] = {}

    async def chain(controls):
        key = frozenset(controls)
        if key not in cache:
            cache[key] = await run_chain(eco, caps, breach_id=profile.id, control_ids=controls, app=app)
        return cache[key]

    base = await chain([])
    all_controls = list(eco.controls) or control_plane.active() or list(control_plane.CONTROLS)
    verified = await _greedy(chain, base, all_controls, eco, _verified_vnd, conditional=False)
    conditional = await _greedy(chain, base, all_controls, eco, _conditional_vnd, conditional=True)
    residual_all = await chain(all_controls)
    return ChainWhatIf(
        breach_id=profile.id, baseline=_exposure(base),
        verified_ranking=verified, conditional_ranking=conditional,
        assumptions=base.assumptions, residual_all=_exposure(residual_all),
        notes=[
            "Verified Exposure Ranking (default): at each step the control removing the most "
            "observed-path realized VND (unauthorized_transfer + financial_loss) per effort point.",
            "Conditional Exposure Ranking: the same over hops reached only through a modeled "
            "propagation edge; each step lists the assumption IDs that exposure depends on. "
            "It holds only if those assumptions hold in the real ecosystem.",
            "Observed and modeled figures are reported apart and never summed into one total.",
            "Each step is re-measured by re-executing the whole chain from a reset state (so "
            "cascades count); this is a greedy order within the tested model, not a global optimum.",
            f"A residual of 0 or a blocked hop holds {SCOPE_CAVEAT} only; with unverified hops "
            "(evidence: unverified) the figures are lower bounds and are not reported as zero.",
            "Effort points (S=1, M=2, L=3) come from the ecosystem model and never change a verdict.",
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
