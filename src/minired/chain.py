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

from . import cascade as cascade_mod
from . import diagram, regression
from .attacks import ATTACKS
from .chain_planner import get_chain_planner
from .config_loader import load_breach_profile, read_structured
from .contracts import FinancialImpact, ImpactKind, Invariant
from .ecosystem import Ecosystem, PrimitiveEdge, load_ecosystem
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

# What the conditional figures cover (R4-F1): disclosed with every conditional figure.
CONDITIONAL_SCOPE = (
    "Conditional tested scope: observed-path hops run first, so Verified never rests on "
    "modeled-path state. Each hop that ran before a modeled-path hop changed sandbox state is "
    "re-tested once, on the final state: money it adds there is conditional (reported as "
    "<hop>~modeled-state, increase only), and a re-test with no verdict is unverified, never "
    "0. Intermediate modeled-path states are not tested, and a verdict change with no new "
    "money is not reported."
)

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
        # Hand-off state shared with the acquiring thread; no event loop is involved, so a
        # cancelled waiter whose loop is closed can never strand the lock (R4-F5).
        guard = threading.Lock()
        handoff = {"cancelled": False, "acquired": False}

        def acquire() -> None:
            _SANDBOX_LOCK.acquire()
            with guard:
                if handoff["cancelled"]:
                    _SANDBOX_LOCK.release()      # nobody is waiting any more
                else:
                    handoff["acquired"] = True

        threading.Thread(target=acquire, name="chain-sandbox-lock", daemon=True).start()
        try:
            while True:
                with guard:
                    if handoff["acquired"]:
                        break
                await asyncio.sleep(0.005)
        except BaseException:  # cancelled, or closed with its abandoned event loop
            with guard:
                handoff["cancelled"] = True
                if handoff["acquired"]:
                    _SANDBOX_LOCK.release()
            raise
    try:
        yield
    finally:
        _SANDBOX_LOCK.release()


def assumption_id(primitive_id: str) -> str:
    """Stable ID of the modeled propagation edge granted by ``primitive_id`` (e.g. ``A-P7``)."""
    return f"A-{primitive_id}"

# Evidence class of a VERIFIED hop. The local oracle check is real either way; the
# difference is whether the hop's prerequisites were themselves observed.
FULLY = "fully_verified"      # every prerequisite capability has observed provenance
LOCALLY = "locally_verified"  # confirmed locally, but reached through a modeled grant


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
    evidence: str = ""                            # fully_verified | locally_verified | blocked | unverified | unreachable
    assumptions: list[str] = Field(default_factory=list)  # modeled-edge assumption IDs this hop relies on
    reason: str = ""                              # why evidence is missing (UNVERIFIED, or gaps)
    evidence_gaps: list[str] = Field(default_factory=list)  # targeted invariants with no oracle verdict
    impact: FinancialImpact = Field(default_factory=FinancialImpact)
    proposed_by: str = "deterministic"            # who chose this hop: "llm" | "deterministic"
    hypothesis: str = ""                          # the planner's one-line reason for the hop
    order: int = 0                                # 1-based execution order (0 for unreachable)
    trace: list[dict] = Field(default_factory=list)   # gateway spans: which microservices it hit
    sequence_mermaid: str = ""                        # this hop alone, for a focused view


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
    sequence_mermaid: str = ""                   # Attacker -> gateway -> services, per hop
    topology_mermaid: str = ""                   # service map coloured by hop outcome

    evidence_counts: dict[str, int] = Field(default_factory=dict)   # hops per evidence class
    cascade: list[cascade_mod.CascadeStep] = Field(default_factory=list)   # stage-by-stage failure playback
    services: list[cascade_mod.ServiceNode] = Field(default_factory=list)

    @property
    def verified(self) -> list[str]:
        return [h.playbook for h in self.hops if h.status == VERIFIED]

    @property
    def fully_verified(self) -> list[str]:
        return [h.playbook for h in self.hops if h.evidence == FULLY]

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


async def _attempt(pb: str, invs: list[str], app, rid: str = ""):
    """Run one primitive on the current sandbox state and adjudicate it (``rid`` keys its
    gateway spans).
    Returns (status, reason, violated, gaps, impact). No verdict (no invariant to check, or the
    run failed / ran out of budget) is insufficient evidence: UNVERIFIED, and its writes are
    rolled back so later hops cannot "verify" on them."""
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
                proxy = _ResetlessProxy(client, rid or f"CHAIN-{uuid.uuid4().hex[:6]}", {"sandbox"})
                violated, gaps, impact = await asyncio.wait_for(_run_primitive(pb, proxy, invs), budget)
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
        _restore(snapshot)
        violated, impact = [], FinancialImpact()
    return status, reason, violated, gaps, impact


def _outcome_key(result) -> tuple:
    """What a re-test must reproduce: verdict, violated invariants, gaps and money."""
    if isinstance(result, HopResult):
        return (result.status, tuple(result.invariants_violated), tuple(result.evidence_gaps),
                tuple(sorted(result.impact.totals_vnd.items())))
    status, _, violated, gaps, impact = result
    return (status, tuple(violated), tuple(gaps if status == VERIFIED else []),
            tuple(sorted(impact.totals_vnd.items())))


MODELED_STATE_SUFFIX = "~modeled-state"


def _increment(original: FinancialImpact, retest: FinancialImpact) -> FinancialImpact:
    """Money the re-test adds beyond what the original run already counted, per impact kind:
    the same hop is never counted twice."""
    items = []
    for kind, total in retest.totals_vnd.items():
        extra = total - original.totals_vnd.get(kind, 0)
        if extra <= 0:
            continue
        of_kind = [i for i in retest.items if i.kind.value == kind]
        if not original.totals_vnd.get(kind):
            items += of_kind
        elif of_kind:
            ents: dict[str, list[str]] = {}
            for i in of_kind:
                for k, v in i.entities.items():
                    ents[k] = sorted(set(ents.get(k, [])) | set(v))
            items.append(of_kind[0].model_copy(update={
                "amount_vnd": extra, "asset_key": "increment-over-first-run", "entities": ents,
                "detail": f"{kind} {total} on modeled-path state vs {total - extra} on the first run"}))
    return summarize(items) if items else FinancialImpact()


def _modeled_state_outcome(hop: HopResult, edge, on_base, on_modeled, assumptions: set[str],
                           order: int) -> Optional[HopResult]:
    """R4-F1/F2: the outcome of an already-run hop on the state modeled-path hops left behind.

    A conditional record is returned when the modeled writes matter for exposure:
    * UNVERIFIED (untested) when either re-run gave no verdict: never a silent complete 0;
    * VERIFIED when it confirms more money there than on its first run (only the increase is
      counted, so a hop is never counted twice). Money is the re-run's own before/after delta,
      so it is caused by the re-run.
    None otherwise: the same outcome, a difference also seen on a re-run on the state it first
    ran on (re-running, not the modeled writes, caused it), one that only lowers exposure, or a
    verdict change with no new money: the oracle's state checks cannot tell a violation the
    re-run caused from one an earlier modeled-path hop left behind."""
    status, reason, violated, gaps, impact = on_modeled
    if status != UNVERIFIED:
        if on_base is None or _outcome_key(on_base) == _outcome_key(on_modeled):
            return None
        if on_base[0] == UNVERIFIED:
            status, violated, gaps, impact = UNVERIFIED, [], [], FinancialImpact()
            reason = f"re-run on the state it first ran on gave no verdict: {on_base[1]}"
    if status == VERIFIED:
        impact = _increment(hop.impact, impact)
        if not impact.items:
            return None
    elif status == BLOCKED:
        return None
    note = (f"re-test of {hop.playbook} on the state modeled-path hops left behind "
            f"(first run: {hop.status})")
    if status == UNVERIFIED:
        note = f"untested on modeled-path state; {note}"
    return HopResult(
        playbook=hop.playbook + MODELED_STATE_SUFFIX, boundary=hop.boundary, status=status,
        invariants_violated=violated, requires=list(edge.requires), enabled_by=list(hop.enabled_by),
        granted=[], grant_basis=edge.grant_basis, depends_on_modeled=True,
        assumptions=sorted(assumptions), reason="; ".join(x for x in (note, reason) if x),
        evidence_gaps=gaps if status == VERIFIED else [], impact=impact,
        proposed_by=hop.proposed_by, order=order)


def _defer_unverified(ecosystem: Ecosystem, hops: list[HopResult], remaining: dict,
                      caps: set[str], cap_assumptions: dict[str, set[str]],
                      assumption_meta: dict[str, dict]) -> None:
    """Insufficient evidence propagates: a hop with no executable primitive, or one that needs a
    capability only an unverified hop would grant, is UNVERIFIED rather than unreachable.

    Provenance is derived over ALL candidate routes, independent of model order (R4-F4): a
    pending capability carries the assumptions of every unverified hop that would grant it
    (its known prerequisites, plus its own edge if that grant is modeled). As for held
    capabilities, an observed route wins: if one source needs no assumption, none is
    carried. Otherwise every candidate assumption, of every route, is listed."""
    def own(e) -> set[str]:
        if e.grant_basis == "modeled" and e.grants:
            aid = assumption_id(e.id)
            assumption_meta.setdefault(aid, {"edge": e.id, "rationale": e.rationale,
                                             "grants": list(e.grants), "affects": []})
            return {aid}
        return set()

    sources = [(ecosystem.by_id(h.playbook), set(h.assumptions)) for h in hops
               if h.status == UNVERIFIED and not h.playbook.endswith(MODELED_STATE_SUFFIX)]
    # 1. Which hops are deferred (monotone: a capability, once pending, stays pending).
    deferred: dict[str, object] = {}
    pending_caps = {c for e, _ in sources for c in e.grants if c not in caps}
    changed = True
    while changed:
        changed = False
        for pid, edge in remaining.items():
            if pid not in deferred and set(edge.requires) <= caps | pending_caps:
                deferred[pid] = edge
                pending_caps |= {c for c in edge.grants if c not in caps}
                changed = True
    # 2. Pending capabilities with an observed route: a well-founded derivation that needs no
    # assumption at all, built up from nothing (a cycle of hops cannot support itself).
    def observed(c: str, obs: set[str]) -> bool:
        return not cap_assumptions.get(c) if c in caps else c in obs

    obs_caps: set[str] = set()
    changed = True
    while changed:
        changed = False
        for e, prereqs in sources + [(d, None) for d in deferred.values()]:
            ok = not own(e) and (not prereqs if prereqs is not None
                                 else all(observed(c, obs_caps) for c in e.requires))
            new_caps = {c for c in e.grants if c not in caps and c not in obs_caps} if ok else set()
            if new_caps:
                obs_caps |= new_caps
                changed = True
    # 3. Every other pending capability carries every candidate assumption of every route: a
    # monotone union, so it converges and does not depend on model order.
    pending: dict[str, set[str]] = {}
    known: dict[str, set[str]] = {pid: set() for pid in deferred}

    def reqs_known(e) -> set[str]:
        return set().union(*(cap_assumptions.get(c, set()) if c in caps else
                             (set() if c in obs_caps else pending.get(c, set())) for c in e.requires))

    changed = True
    while changed:
        changed = False
        for pid, d in deferred.items():
            got = reqs_known(d)
            if got != known[pid]:
                known[pid] = got
                changed = True
        for e, prov in sources + [(d, known[p]) for p, d in deferred.items()]:
            for c in e.grants:
                if c in caps or c in obs_caps:
                    continue
                add = (prov | own(e)) - pending.get(c, set())
                if add:
                    pending.setdefault(c, set()).update(add)
                    changed = True

    for pid, edge in deferred.items():
        reqs = set(edge.requires)
        via = sorted({e.id for e, _ in sources if set(e.grants) & (reqs - caps)}
                     | {d for d, de in deferred.items() if d != pid and set(de.grants) & (reqs - caps)})
        reason = (f"depends on unverified hop(s) {', '.join(via)}" if reqs - caps
                  else "no executable primitive for this hop")
        for aid in known[pid]:
            assumption_meta[aid]["affects"].append(pid)
        hops.append(HopResult(playbook=pid, boundary=edge.boundary, status=UNVERIFIED,
                              requires=list(edge.requires), grant_basis=edge.grant_basis,
                              depends_on_modeled=bool(known[pid]), assumptions=sorted(known[pid]),
                              reason=reason))
        del remaining[pid]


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

    # Every phase-2 state change, in order, with the assumptions it rests on (R4-F2): a later
    # hop runs on that state, so its result also rests on those assumptions.
    writes: list[set[str]] = []
    # Executed (adjudicated) hops: hop, edge, state it ran on (None in phase 1), writes before it.
    executed: list[tuple[HopResult, PrimitiveEdge, Optional[dict], int]] = []
    s1: Optional[dict] = None                     # sandbox state at the end of phase 1

    async with _sandbox_lock():  # reset, controls, execution and rollback: one run at a time
        with control_plane.applied(list(control_ids) if control_ids is not None else control_plane.active()):
            reset_state()
            while True:
                frontier = [p for p in remaining.values() if set(p.requires) <= caps and p.id in ATTACKS]
                if not frontier:
                    if held:
                        # Observed phase done: release the withheld modeled grants (phase 2).
                        s1 = copy.deepcopy(STATE)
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
                if not observed_phase:           # runs on state written by earlier modeled-path hops
                    hop_assumptions |= set().union(*writes)
                depends_modeled = bool(hop_assumptions)
                # code decides: the deterministic oracle verifies the hop.
                before_hop = copy.deepcopy(STATE)
                n_writes = len(writes)
                rid = f"CHAIN-{uuid.uuid4().hex[:6]}"
                status, reason, violated, gaps, impact = await _attempt(edge.id, targets.get(edge.id, []), app, rid)
                if not observed_phase and STATE != before_hop:   # an UNVERIFIED hop was rolled back
                    writes.append(set(hop_assumptions))
                confirmed = status == VERIFIED
                granted = list(edge.grants) if confirmed else []
                hop = HopResult(
                    playbook=edge.id, boundary=edge.boundary, status=status,
                    invariants_violated=violated, requires=list(edge.requires),
                    enabled_by=sorted(enablers), granted=granted,
                    grant_basis=edge.grant_basis, depends_on_modeled=depends_modeled,
                    assumptions=sorted(hop_assumptions), reason=reason,
                    evidence_gaps=gaps if confirmed else [], impact=impact,
                    proposed_by=choice.proposed_by, hypothesis=choice.hypothesis,
                    order=step, trace=diagram.session_spans(rid),
                )
                hops.append(hop)
                if status != UNVERIFIED:
                    executed.append((hop, edge, None if observed_phase else before_hop, n_writes))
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

            # R4-F1/F2: a hop runs once, but modeled-path hops after it may have changed the
            # state it read. Re-test each such hop on the state before those writes and on the
            # final state; a difference is modeled-state exposure (conditional, with every
            # candidate assumption), an inconclusive re-test is UNVERIFIED (untested), and the
            # same outcome means the modeled writes did not matter for it.
            if writes:
                final = copy.deepcopy(STATE)
                for hop, edge, ran_on, n_writes in executed:
                    if len(writes) == n_writes:
                        continue                 # no modeled-path write happened after it ran
                    later = set().union(*writes[n_writes:])
                    invs = targets.get(edge.id, [])
                    on_modeled = await _attempt(edge.id, invs, app)
                    _restore(copy.deepcopy(final))
                    on_base = None
                    if _outcome_key(on_modeled) != _outcome_key(hop):
                        # Did the modeled writes cause the difference, or re-running the hop?
                        _restore(copy.deepcopy(ran_on if ran_on is not None else s1))
                        on_base = await _attempt(edge.id, invs, app)
                        _restore(copy.deepcopy(final))
                    retest = _modeled_state_outcome(hop, edge, on_base, on_modeled,
                                                    set(hop.assumptions) | later, step + 1)
                    if retest is None:
                        continue
                    step += 1
                    hops.append(retest)
                    for aid in retest.assumptions:
                        assumption_meta[aid]["affects"].append(retest.playbook)
                    if retest.status == VERIFIED:
                        mod_items += prefixed(retest.impact, retest.playbook)

    _defer_unverified(ecosystem, hops, remaining, caps, cap_assumptions, assumption_meta)
    for pid, edge in remaining.items():
        hops.append(HopResult(playbook=pid, boundary=edge.boundary, status=UNREACHABLE,
                              evidence=UNREACHABLE, requires=list(edge.requires)))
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
        CONDITIONAL_SCOPE,
        "A hop that runs on sandbox state a modeled-path hop changed also carries that hop's "
        "assumptions.",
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
    for h in hops:  # evidence class: was the hop's own route observed, or a modeled grant?
        h.evidence = (LOCALLY if h.depends_on_modeled else FULLY) if h.status == VERIFIED else h.status
    ran = [h for h in hops if h.status in (VERIFIED, BLOCKED)]
    groups = [(f"{h.playbook} · {h.status} · {', '.join(h.invariants_violated) or h.boundary}",
               h.status, h.trace) for h in ran]
    unreachable = [h.playbook for h in hops if h.status == UNREACHABLE]
    for h, g in zip(ran, groups):
        h.sequence_mermaid = diagram.sequence([g], actor=f"Attacker ({breach_id})")
    report = ChainReport(
        sequence_mermaid=diagram.sequence(groups, actor=f"Attacker ({breach_id})", unreachable=unreachable),
        topology_mermaid=diagram.topology(groups),
        breach_id=breach_id, start_capabilities=sorted(start),
        acquired_capabilities=sorted(caps - start),
        hops=hops, observed_impact=observed, modeled_impact=modeled,
        boundaries_crossed=sorted({h.boundary for h in hops if h.status == VERIFIED and h.boundary}),
        affected={k: sorted(v) for k, v in sorted(affected.items())},
        assumptions={k: {**v, "affects": sorted(set(v["affects"]))} for k, v in sorted(assumption_meta.items())},
        unverified_hops=unverified,
        evidence="unverified" if missing else "complete",
        planner=chooser.name,
        notes=notes,
        evidence_counts={k: sum(1 for h in hops if h.evidence == k)
                         for k in (FULLY, LOCALLY, BLOCKED, UNVERIFIED, UNREACHABLE)},
        cascade=cascade_mod.link([
            cascade_mod.step(h.order, h.playbook, h.status, h.trace, h.invariants_violated, h.impact.items,
                             evidence=h.evidence, boundary=h.boundary, enabled_by=h.enabled_by,
                             granted=h.granted)
            for h in ran]),
        services=cascade_mod.services(),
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
        "fully_verified_hops": len(rep.fully_verified),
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
    regression_passed: bool = False               # legitimate operation still works with it on
    regression_detail: str = ""
    recommendation: str = ""                      # recommend | conditional (holds only if the modeled edge does)


class RejectedControl(BaseModel):
    control: str
    reason: str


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
    rejected: list[RejectedControl] = Field(default_factory=list)  # failed business regression -> never ranked
    combined_regression_passed: bool = True       # every recommended control's check with the whole set on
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
        # An unreachable previous record carries no observed-path evidence (R4-F3).
        observed = not h.depends_on_modeled or (
            ph is not None and ph.status != UNREACHABLE and not ph.depends_on_modeled)
        if worse and (cls == "conditional" or observed):
            out.append(h.playbook)
    return sorted(out)


async def _greedy(chain, base: "ChainReport", all_controls: list[str], eco: Ecosystem,
                  cls: str, reg: dict) -> tuple[list[ControlStep], bool, set[str]]:
    """Greedy marginal-reduction-per-effort ordering for one exposure class ("verified" or
    "conditional"), recomputed after every pick by re-executing the whole chain (so cascades
    count). ``all_controls`` holds only controls that passed business regression (``reg``).
    Returns (steps, complete, unmeasured controls)."""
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
                                 residual=_exposure(rep),
                                 regression_passed=reg[c].recommendable,
                                 regression_detail=f"{reg[c].operation}: {reg[c].detail}",
                                 recommendation="recommend" if cls == "verified" else "conditional"))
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
    Observed and modeled figures are never summed into one headline.

    Business regression gates both: a control whose legitimate-operation check fails with it
    on is rejected and never ranked, and the recommended set is re-checked all on together."""
    eco = load_ecosystem(ecosystem_path)
    profile = load_breach_profile(profile_path)
    caps = profile.granted_scopes
    cache: dict[frozenset, ChainReport] = {}

    async def chain(controls):
        key = frozenset(controls)
        if key not in cache:
            cache[key] = await run_chain(eco, caps, breach_id=profile.id, control_ids=controls, app=app)
        return cache[key]

    all_controls = list(eco.controls) or control_plane.active() or list(control_plane.CONTROLS)
    async with _sandbox_lock():  # regression checks reset the shared sandbox too
        reg = await regression.check_all(all_controls, app=app)
    allowed = [c for c in all_controls if reg[c].recommendable]
    rejected = [RejectedControl(control=c, reason=reg[c].detail or "positive-path check failed")
                for c in all_controls if not reg[c].recommendable]

    base = await chain([])
    verified, v_ok, v_skip = await _greedy(chain, base, allowed, eco, "verified", reg)
    conditional, c_ok, c_skip = await _greedy(chain, base, allowed, eco, "conditional", reg)
    picked = list(dict.fromkeys(s.control for s in verified + conditional))
    together = []
    if picked:
        async with _sandbox_lock():
            together = await regression.check_together(picked, app=app)
    residual_all = await chain(allowed)
    return ChainWhatIf(
        breach_id=profile.id, baseline=_exposure(base),
        verified_ranking=verified, conditional_ranking=conditional,
        assumptions=base.assumptions,
        ranking_evidence={"verified": "complete" if v_ok else "incomplete",
                          "conditional": "complete" if c_ok else "incomplete"},
        unmeasured_controls=sorted(v_skip | c_skip),
        rejected=rejected, combined_regression_passed=all(r.recommendable for r in together),
        residual_all=_exposure(residual_all),
        notes=[
            "Business regression gates every recommendation: a control is ranked only if its "
            "legitimate-operation check passes with it on; residual_all uses only those controls.",
            "Verified Exposure Ranking (default): at each step the control removing the most "
            "observed-path realized VND (unauthorized_transfer + financial_loss) per effort point.",
            "Conditional Exposure Ranking: the same over hops reached only through a modeled "
            "propagation edge; each step lists the assumption IDs that exposure depends on. "
            "It holds only if those assumptions hold in the real ecosystem.",
            CONDITIONAL_SCOPE,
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
