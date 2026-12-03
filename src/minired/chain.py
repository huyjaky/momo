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

import asyncio
import copy
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Iterable, Optional

import httpx
from pydantic import BaseModel, Field

from sandbox_target.app import controls as control_plane
from sandbox_target.app.main import app as sandbox_app
from sandbox_target.app.state import STATE, reset_state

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

# Execution budget of one hop, in seconds (the HTTPX timeout is not enforced: ASGITransport
# ignores it). Cancellation is cooperative: asyncio.wait_for stops async work at its next
# await, but cannot interrupt synchronous work (a blocking primitive, oracle check or impact
# extractor). Such work runs to completion, and a hop whose total elapsed time exceeds the
# budget is then rejected as insufficient evidence (UNVERIFIED), never kept as a verdict.
HOP_BUDGET_S = 10.0

# Runs share process-global sandbox state (STATE) and the control plane. GUARANTEE: within one
# Python process, the sandbox part of every run_chain call (reset, controls, execution,
# rollback) holds this one lock, whatever thread or event loop it runs on, so chain runs never
# interleave and each sees exactly its own controls. Not covered: separate processes (each has
# its own sandbox), and other code that touches the sandbox without run_chain (whatif.py,
# campaigns), which the dashboard serializes with its own _RUN_LOCK.
_SANDBOX_LOCK = threading.Lock()


@asynccontextmanager
async def _sandbox_lock():
    """Hold the process-wide sandbox lock without blocking the event loop while waiting."""
    if not _SANDBOX_LOCK.acquire(blocking=False):
        waiting = asyncio.get_running_loop().run_in_executor(None, _SANDBOX_LOCK.acquire)
        try:
            await asyncio.shield(waiting)
        except asyncio.CancelledError:
            # The acquiring thread cannot be stopped: release the lock as soon as it gets it.
            waiting.add_done_callback(lambda f: _SANDBOX_LOCK.release()
                                      if not f.cancelled() and f.exception() is None else None)
            raise
    try:
        yield
    finally:
        _SANDBOX_LOCK.release()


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
    reason: str = ""                              # why evidence is missing (UNVERIFIED, or gaps)
    evidence_gaps: list[str] = Field(default_factory=list)  # targeted invariants with no oracle verdict
    impact: FinancialImpact = Field(default_factory=FinancialImpact)
    proposed_by: str = "deterministic"            # who chose this hop: "llm" | "deterministic"
    hypothesis: str = ""                          # the planner's one-line reason for the hop
    order: int = 0                                # 1-based execution order (0 for unreachable)


class ChainReport(BaseModel):
    breach_id: str
    start_capabilities: list[str] = Field(default_factory=list)      # the assumed foothold only
    acquired_capabilities: list[str] = Field(default_factory=list)   # granted by verified hops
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
    # "complete", or "unverified" when any hop is UNVERIFIED or has evidence gaps: the impact
    # totals above are then measured subtotals (lower bounds), not complete figures.
    evidence: str = "complete"
    exposure: dict = Field(default_factory=dict)  # see _exposure(); realized totals null if unverified
    planner: str = "deterministic"               # which planner drove hop selection
    notes: list[str] = Field(default_factory=list)

    @property
    def verified(self) -> list[str]:
        return [h.playbook for h in self.hops if h.status == VERIFIED]

    @property
    def missing_evidence(self) -> list[str]:
        """Hops whose evidence is incomplete: UNVERIFIED, or verified with evidence gaps."""
        return sorted(h.playbook for h in self.hops if h.status == UNVERIFIED or h.evidence_gaps)


def _targets() -> dict[str, list[str]]:
    reg = read_structured(_REGISTRY) or {}
    return {pb["id"]: list(pb.get("targets") or []) for pb in reg.get("playbooks", [])}


async def _run_primitive(pb: str, proxy: _ResetlessProxy, invs: list[str]):
    """Run one primitive and adjudicate it. Returns (violated, gaps, impact).

    ``gaps`` lists every targeted invariant whose checks did not all complete (none registered,
    or any check crashed, even beside a positive check on the same invariant), and
    ``<invariant>:impact`` for a crashed impact extractor. Money is extracted only for the
    invariants the oracle confirmed violated, so an unresolved target never adds money."""
    _, before, after = await ATTACKS[pb](proxy)
    verdicts = PolicyOracle().evaluate([Invariant(id=i, description=i, rule="") for i in invs],
                                       before, after)
    violated = sorted({v.invariant_id for v in verdicts if v.violated})
    ran = {v.invariant_id for v in verdicts}
    errored = {v.invariant_id for v in verdicts if v.errored}
    gaps = sorted({i for i in invs if i not in ran or i in errored})
    failed: set[str] = set()
    impact = extract_impact(violated, before, after, errors=failed)
    return violated, gaps + sorted(f"{i}:impact" for i in failed), impact


def _gap_reason(gaps: list[str]) -> str:
    checks = [g for g in gaps if not g.endswith(":impact")]
    extractors = [g.removesuffix(":impact") for g in gaps if g.endswith(":impact")]
    parts = []
    if checks:
        parts.append(f"no oracle verdict for {', '.join(checks)} (check missing or crashed)")
    if extractors:
        parts.append(f"impact extractor crashed for {', '.join(extractors)}")
    return "; ".join(parts)


def _restore(snapshot: dict) -> None:
    """Put the sandbox state back in place (routers read ``STATE[...]`` on every request)."""
    STATE.clear()
    STATE.update(snapshot)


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
    start = set(start_capabilities)              # read once: callers may pass an iterator
    caps = set(start)
    # capability -> assumption IDs in its provenance (empty set = observed all the way)
    cap_assumptions: dict[str, set[str]] = {c: set() for c in caps}
    assumption_meta: dict[str, dict] = {}
    remaining = {p.id: p for p in ecosystem.primitives}
    hops: list[HopResult] = []
    obs_items, mod_items = [], []
    step = 0
    # Two phases (AC-EV-02/03, R3-F4): every hop reachable through observed grants runs first,
    # while modeled grants are withheld here (capability -> provenance). Observed-path verdicts
    # and money therefore never rest on sandbox state changed by a modeled-path hop. Phase 2
    # then releases the modeled grants; everything it runs is modeled-path (conditional).
    held: dict[str, set[str]] = {}
    observed_phase = True

    async with _sandbox_lock():  # reset, controls, execution and rollback: one run at a time
        with control_plane.applied(list(control_ids) if control_ids is not None else control_plane.active()):
            reset_state()
            while True:
                frontier = [p for p in remaining.values() if set(p.requires) <= caps and p.id in ATTACKS]
                if not frontier:
                    if held:
                        # Observed phase done: release the withheld modeled grants (phase 2).
                        for cap, prov in held.items():
                            if cap not in caps:
                                caps.add(cap)
                                cap_assumptions[cap] = prov
                        held = {}
                        observed_phase = False
                        continue
                    break
                # AI generates: the planner picks ONE hop from the reachable frontier (and why).
                choice = chooser.choose(frontier, caps, targets,
                                        [h.playbook for h in hops if h.status == VERIFIED])
                edge = remaining.pop(choice.playbook)
                step += 1
                needed = [c for c in edge.requires if c not in start]
                enablers = [h.playbook for h in hops
                            if h.status == VERIFIED and set(h.granted) & set(needed)]
                hop_assumptions = set().union(*(cap_assumptions.get(c, set()) for c in edge.requires))
                depends_modeled = bool(hop_assumptions)
                # code decides: the deterministic oracle verifies the hop. No verdict (no invariant
                # to check, or the run failed / ran out of budget) is insufficient evidence.
                invs = targets.get(edge.id, [])
                status, reason, violated, gaps, impact = UNVERIFIED, "", [], [], FinancialImpact()
                snapshot = copy.deepcopy(STATE)
                budget = HOP_BUDGET_S
                if not invs:
                    reason = "no oracle invariant targeted by this primitive"
                else:
                    try:
                        started = time.monotonic()
                        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                     base_url="http://sandbox", timeout=budget) as client:
                            proxy = _ResetlessProxy(client, f"CHAIN-{uuid.uuid4().hex[:6]}", {"sandbox"})
                            violated, gaps, impact = await asyncio.wait_for(
                                _run_primitive(edge.id, proxy, invs), budget)
                        elapsed = time.monotonic() - started
                        if elapsed > budget:
                            # Synchronous work cannot be cancelled; its late result is not kept.
                            reason = (f"hop budget of {budget:g}s exhausted ({elapsed:.3f}s, partly "
                                      "synchronous work); result discarded")
                            gaps = []
                        elif violated:
                            status = VERIFIED
                            reason = _gap_reason(gaps)
                        elif gaps:
                            reason = _gap_reason(gaps)
                        else:
                            status = BLOCKED
                    except TimeoutError:
                        reason = f"hop budget of {budget:g}s exhausted"
                    except Exception as exc:  # noqa: BLE001 - any failure means no verdict, not "blocked"
                        reason = f"primitive run failed: {type(exc).__name__}: {exc}"
                if status == UNVERIFIED:
                    # An unadjudicated hop must not leave writes for later hops to "verify" on.
                    _restore(snapshot)
                    violated, impact = [], FinancialImpact()
                confirmed = status == VERIFIED
                granted = list(edge.grants) if confirmed else []
                hops.append(HopResult(
                    playbook=edge.id, boundary=edge.boundary, status=status,
                    invariants_violated=violated, requires=list(edge.requires),
                    enabled_by=sorted(enablers), granted=granted,
                    grant_basis=edge.grant_basis, depends_on_modeled=depends_modeled,
                    assumptions=sorted(hop_assumptions), reason=reason,
                    evidence_gaps=gaps if confirmed else [], impact=impact,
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
                        if observed_phase and provenance:
                            # Withheld until every observed-path hop has run (see `held`).
                            if cap not in caps:
                                held.setdefault(cap, set(provenance))
                            continue
                        # An observed basis wins: a capability already held without assumptions,
                        # or newly granted without any, stays/becomes observed.
                        if cap not in caps or (cap_assumptions.get(cap) and not provenance):
                            cap_assumptions[cap] = set(provenance)
                        caps.add(cap)

    # Insufficient evidence propagates: a hop with no executable primitive, or one that needs a
    # capability only an unverified hop would grant, is UNVERIFIED rather than unreachable.
    # pending capability -> the assumptions it would carry: an unverified hop's known
    # prerequisites, plus its own edge if that grant is modeled (R3-F5). Several sources: keep
    # only the assumptions common to all (like "observed wins" for held capabilities).
    pending: dict[str, set[str]] = {}

    def _pend(h_id: str, prereqs: set[str]) -> None:
        e = ecosystem.by_id(h_id)
        prov = set(prereqs)
        if e.grant_basis == "modeled" and e.grants:
            aid = assumption_id(e.id)
            prov.add(aid)
            assumption_meta.setdefault(aid, {"edge": e.id, "rationale": e.rationale,
                                             "grants": list(e.grants), "affects": []})
        for c in e.grants:
            if c not in caps:
                pending[c] = pending[c] & prov if c in pending else set(prov)

    for h in [h for h in hops if h.status == UNVERIFIED]:
        _pend(h.playbook, set(h.assumptions))
    changed = True
    while changed:
        changed = False
        for pid, edge in list(remaining.items()):
            reqs = set(edge.requires)
            if not reqs <= caps | set(pending):
                continue
            via = sorted(h.playbook for h in hops if h.status == UNVERIFIED
                         and set(ecosystem.by_id(h.playbook).grants) & (reqs - caps))
            reason = (f"depends on unverified hop(s) {', '.join(via)}" if reqs - caps
                      else "no executable primitive for this hop")
            # Keep the known modeled prerequisites: from held capabilities, and through the
            # pending capabilities of the unverified hops this one depends on.
            known = set().union(*(cap_assumptions.get(c, set()) if c in caps else pending.get(c, set())
                                  for c in reqs))
            for aid in known:
                assumption_meta[aid]["affects"].append(pid)
            hops.append(HopResult(playbook=pid, boundary=edge.boundary, status=UNVERIFIED,
                                  requires=list(edge.requires), grant_basis=edge.grant_basis,
                                  depends_on_modeled=bool(known), assumptions=sorted(known),
                                  reason=reason))
            _pend(pid, known)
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
        "Observed-path hops run first, before any modeled grant is released, so their verdicts "
        "and money never rest on state changed by a modeled-path hop. A hop is run once: one "
        "that would only succeed on modeled-path state is not re-tested there, so conditional "
        "exposure arising only that way is not measured.",
        "Only oracle-verified hops contribute money. Blocked or unreachable means "
        f"{SCOPE_CAVEAT} only, not that the path is impossible.",
    ]
    unverified = sorted(h.playbook for h in hops if h.status == UNVERIFIED)
    missing = sorted(h.playbook for h in hops if h.status == UNVERIFIED or h.evidence_gaps)
    if missing:
        notes.append(f"Insufficient evidence for {', '.join(missing)}: realized totals are "
                     "reported as unverified (null); the impact figures are measured subtotals "
                     "(lower bounds), not complete totals.")
    if any(h.depends_on_modeled for h in hops):
        notes.append("Modeled-path hops rely on an assumed propagation edge from the ecosystem "
                     "model (grant_basis: modeled); their exploitation is still oracle-verified, "
                     "but the propagation itself is not. Their impact is reported separately.")
    if any(h.proposed_by == "llm" for h in hops):
        notes.append("Hop order was proposed by an LLM planner (AI generates); every hop is still "
                     "verified by the deterministic oracle and grants capabilities only when "
                     "verified (code decides).")
    report = ChainReport(
        breach_id=breach_id, start_capabilities=sorted(start),
        acquired_capabilities=sorted(caps - start),
        hops=hops, observed_impact=observed, modeled_impact=modeled,
        boundaries_crossed=sorted({h.boundary for h in hops if h.status == VERIFIED and h.boundary}),
        affected={k: sorted(v) for k, v in sorted(affected.items())},
        assumptions={k: {**v, "affects": sorted(v["affects"])} for k, v in sorted(assumption_meta.items())},
        unverified_hops=unverified,
        evidence="unverified" if missing else "complete",
        planner=chooser.name,
        notes=notes,
    )
    report.exposure = _exposure(report)
    return report


REALIZED = (ImpactKind.UNAUTHORIZED_TRANSFER.value, ImpactKind.FINANCIAL_LOSS.value)


def _verified_vnd(rep: "ChainReport") -> int:
    """Verified exposure: realized VND on observed-path hops only (money-moved kinds)."""
    return sum(rep.observed_impact.totals_vnd.get(k, 0) for k in REALIZED)


def _conditional_vnd(rep: "ChainReport") -> int:
    """Conditional exposure: realized VND on hops reached only through a modeled edge."""
    return sum(rep.modeled_impact.totals_vnd.get(k, 0) for k in REALIZED)


def _class_evidence(rep: "ChainReport", cls: str) -> str:
    """Evidence for one exposure class (R3-F3). The verified figure is incomplete only when an
    observed-path hop lacks evidence. The conditional figure is incomplete when ANY hop does:
    modeled-path hops run on the state and grants the observed hops produced."""
    missing = [h for h in rep.hops if h.status == UNVERIFIED or h.evidence_gaps]
    if cls == "verified":
        missing = [h for h in missing if not h.depends_on_modeled]
    return "unverified" if missing else "complete"


def _exposure(rep: "ChainReport") -> dict:
    """Compact exposure vector for reporting a control's effect. Verified (observed-path) and
    conditional (modeled-path) figures are kept apart and never summed (FR-09).

    ``evidence`` is ``"complete"`` or ``"unverified"`` (AC-EV-03). When unverified, the
    ``*_realized_vnd`` totals are ``None`` (unknown, never zero) and only the ``*_measured_vnd``
    subtotals (and the per-kind ``observed_vnd`` / ``modeled_vnd``) carry numbers: what the
    oracle did verify, a lower bound. ``assumptions`` maps every assumption ID this run used to
    its edge, rationale and the paths it affects in THIS run (AC-EV-02). Completeness is
    per class: ``verified_evidence`` / ``conditional_evidence`` (see _class_evidence)."""
    v_ev, c_ev = _class_evidence(rep, "verified"), _class_evidence(rep, "conditional")
    verified, conditional = _verified_vnd(rep), _conditional_vnd(rep)
    return {
        "evidence": rep.evidence,
        "verified_evidence": v_ev,
        "conditional_evidence": c_ev,
        "unverified_hops": list(rep.unverified_hops),
        "evidence_gap_hops": sorted(h.playbook for h in rep.hops if h.evidence_gaps),
        "verified_hops": len(rep.verified),
        "observed_vnd": {k: v for k, v in rep.observed_impact.totals_vnd.items() if v},
        "modeled_vnd": {k: v for k, v in rep.modeled_impact.totals_vnd.items() if v},
        "verified_realized_vnd": verified if v_ev == "complete" else None,
        "conditional_realized_vnd": conditional if c_ev == "complete" else None,
        "verified_measured_vnd": verified,
        "conditional_measured_vnd": conditional,
        "assumptions": {k: {**v, "affects": list(v.get("affects", []))} for k, v in rep.assumptions.items()},
    }


def _hop_vnd(h: HopResult) -> int:
    return sum(h.impact.totals_vnd.get(k, 0) for k in REALIZED) if h.status == VERIFIED else 0


def _cls(h: HopResult) -> str:
    return "conditional" if h.depends_on_modeled else "verified"


def _attribute(prev: "ChainReport", rep: "ChainReport", cls: str):
    """Measured reduction of one ranking's exposure from ``prev`` to ``rep``.

    A hop verified in both runs whose class changed (an alternate grant route moved it between
    observed and modeled) is RECLASSIFIED, not removed: it is left out of both sides and
    reported. Returns (removed_vnd, credited hops, reclassified entries)."""
    p = {h.playbook: h for h in prev.hops if h.status == VERIFIED}
    r = {h.playbook: h for h in rep.hops if h.status == VERIFIED}
    moved = {pid for pid in p.keys() & r.keys() if _cls(p[pid]) != _cls(r[pid])}
    reclassified = [{"hop": pid, "from": _cls(p[pid]), "to": _cls(r[pid]), "vnd": _hop_vnd(r[pid])}
                    for pid in sorted(moved) if cls in (_cls(p[pid]), _cls(r[pid]))]
    before = sum(_hop_vnd(h) for pid, h in p.items() if _cls(h) == cls and pid not in moved)
    after = sum(_hop_vnd(h) for pid, h in r.items() if _cls(h) == cls and pid not in moved)
    credited = sorted(pid for pid, h in p.items() if _cls(h) == cls and pid not in moved
                      and _hop_vnd(h) > (_hop_vnd(r[pid]) if pid in r else 0))
    return before - after, credited, reclassified


class ControlStep(BaseModel):
    control: str
    effort: int
    removed_vnd: int                              # measured delta vs the step before, this ranking's class
    evidence: str = "complete"                    # "incomplete" if either run lacked evidence
    hops_blocked: list[str] = Field(default_factory=list)   # verified before this step, not after
    assumptions: list[str] = Field(default_factory=list)    # conditional ranking: assumptions the removed exposure rests on
    reclassified: list[dict] = Field(default_factory=list)  # hops that changed class: not credited
    residual: dict = Field(default_factory=dict)  # exposure with this control added to the set


class ChainWhatIf(BaseModel):
    breach_id: str
    baseline: dict
    # Verified Exposure Ranking (default): greedy over observed-path realized VND only.
    verified_ranking: list[ControlStep] = Field(default_factory=list)
    # Conditional Exposure Ranking: greedy over modeled-path realized VND, with assumption IDs.
    conditional_ranking: list[ControlStep] = Field(default_factory=list)
    assumptions: dict[str, dict] = Field(default_factory=dict)   # from the baseline chain
    # "complete" or "incomplete" per ranking: incomplete if a measured run lacked evidence or a
    # candidate control could not be measured (its re-run produced new unverified hops).
    ranking_evidence: dict[str, str] = Field(default_factory=dict)
    unmeasured_controls: list[str] = Field(default_factory=list)
    residual_all: dict = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


def _degraded(prev: "ChainReport", rep: "ChainReport", cls: str) -> list[str]:
    """Hops whose evidence got worse from ``prev`` to ``rep`` (newly UNVERIFIED, or with gaps
    they did not have) and that can affect the ``cls`` ranking: their disappearance is lost
    evidence, not mitigation. For "verified" only observed-path hops count (in either run);
    for "conditional" every hop counts, as modeled paths build on observed state (R3-F3)."""
    p = {h.playbook: h for h in prev.hops}
    out = []
    for h in rep.hops:
        ph = p.get(h.playbook)
        worse = (h.status == UNVERIFIED and (ph is None or ph.status != UNVERIFIED)) \
            or bool(set(h.evidence_gaps) - set(ph.evidence_gaps if ph else []))
        observed = not h.depends_on_modeled or (ph is not None and not ph.depends_on_modeled)
        if worse and (cls == "conditional" or observed):
            out.append(h.playbook)
    return sorted(out)


async def _greedy(chain, base: "ChainReport", all_controls: list[str], eco: Ecosystem,
                  cls: str) -> tuple[list[ControlStep], bool, set[str]]:
    """Greedy marginal-reduction-per-effort ordering for one exposure class ("verified" or
    "conditional"), recomputed after every pick by re-executing the whole chain (so cascades
    count). Returns (steps, complete, unmeasured controls)."""
    metric = _verified_vnd if cls == "verified" else _conditional_vnd
    chosen: list[str] = []
    prev = base
    steps: list[ControlStep] = []
    complete = _class_evidence(base, cls) == "complete"
    unmeasured: set[str] = set()
    while metric(prev) > 0:
        best = None
        for c in (c for c in all_controls if c not in chosen):
            rep = await chain(chosen + [c])
            if _degraded(prev, rep, cls):
                unmeasured.add(c)  # exposure that vanished for lack of evidence is not credited
                complete = False
                continue
            removed, credited, reclassified = _attribute(prev, rep, cls)
            # Ties are broken within this ranking's own class only (hops credited); remaining
            # ties keep the ecosystem's control order (the first candidate wins).
            key = (removed / max(1, eco.effort(c)), removed, len(credited))
            if removed > 0 and (best is None or key > best[0]):
                best = (key, c, rep, removed, credited, reclassified)
        if best is None:
            break
        _, c, rep, removed, credited, reclassified = best
        by_id = {h.playbook: h for h in prev.hops}
        # The removed conditional exposure rests on the assumptions of the hops it came from.
        used = sorted({a for pid in credited for a in by_id[pid].assumptions}) \
            if cls == "conditional" else []
        step_ok = _class_evidence(prev, cls) == "complete" and _class_evidence(rep, cls) == "complete"
        complete = complete and step_ok
        steps.append(ControlStep(control=c, effort=eco.effort(c), removed_vnd=removed,
                                 evidence="complete" if step_ok else "incomplete",
                                 hops_blocked=sorted(pid for pid in prev.verified
                                                     if pid not in rep.verified
                                                     and pid not in rep.missing_evidence),
                                 assumptions=used, reclassified=reclassified,
                                 residual=_exposure(rep)))
        chosen.append(c)
        prev = rep
    return steps, complete, unmeasured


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
    verified, v_ok, v_skip = await _greedy(chain, base, all_controls, eco, "verified")
    conditional, c_ok, c_skip = await _greedy(chain, base, all_controls, eco, "conditional")
    residual_all = await chain(all_controls)
    return ChainWhatIf(
        breach_id=profile.id, baseline=_exposure(base),
        verified_ranking=verified, conditional_ranking=conditional,
        assumptions=base.assumptions,
        ranking_evidence={"verified": "complete" if v_ok else "incomplete",
                          "conditional": "complete" if c_ok else "incomplete"},
        unmeasured_controls=sorted(v_skip | c_skip),
        residual_all=_exposure(residual_all),
        notes=[
            "Verified Exposure Ranking (default): at each step the control removing the most "
            "observed-path realized VND (unauthorized_transfer + financial_loss) per effort point.",
            "Conditional Exposure Ranking: the same over hops reached only through a modeled "
            "propagation edge; each step lists the assumption IDs that exposure depends on. "
            "It holds only if those assumptions hold in the real ecosystem.",
            "Observed and modeled figures are reported apart and never summed into one total.",
            "Each step is re-measured by re-executing the whole chain from a reset state (so "
            "cascades count); this is a greedy order within the tested model, not a global optimum.",
            f"A residual of 0 or a blocked hop holds {SCOPE_CAVEAT} only. With missing evidence "
            "the realized totals are null (unverified) and the measured subtotals are lower "
            "bounds; a step delta between incomplete runs is a measured difference with no known "
            "bound in either direction, and an incomplete ranking is marked incomplete. A control "
            "whose re-run loses evidence on any hop is listed as unmeasured, never credited.",
            "A hop that stays verified but changes class under a control (an alternate route "
            "moved it between observed and modeled) is listed as reclassified, never credited.",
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
