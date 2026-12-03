"""Business-value benchmark of control-prioritisation strategies (roadmap R0.7, R1 §9.2).

Question: with the SAME control set, effort budget cap, initial state, scenario and
evidence policy, which prioritisation strategy leaves the least residual exposure?

Harness, per scenario (a breach profile run as a chain over the ecosystem trust model):

0. one shared assessment (a no-control chain run) produces the scenario's findings, which
   every strategy may read: this is the common scenario evidence;
1. every strategy produces an ordering of the control set (``Strategy.prioritise``), from
   a private copy of the scenario context so a plug-in cannot change the shared inputs;
2. one shared rule, :func:`select_within_budget`, turns each ordering into the set of
   controls that fits the effort budget cap, identically for every strategy;
3. one shared evaluator re-executes the chain with exactly that set enabled and records
   the residual exposure. The evaluator never depends on which strategy chose the set.

Strategies are pluggable (:data:`STRATEGIES`): the FR-09 verified ranking or an FR-11
regression-gated ranking can be registered later without changing the harness.

Honest scope: synthetic sandbox, seeded vulnerabilities, few scenarios. Results are a
PILOT, not evidence of general or market-wide superiority. Metrics that need the FR-11
business-regression gate are reported as ``not measured``.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import subprocess
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional, Protocol

from pydantic import BaseModel, Field

from sandbox_target.app import controls as control_plane

from . import chain as chain_mod
from .attacks import ATTACKS
from .chain import ChainReport, chain_what_if, run_chain
from .config_loader import load_breach_profile, load_invariants, read_structured
from .contracts import ImpactKind
from .ecosystem import Ecosystem, load_ecosystem
from .financial import prefixed, summarize
from .whatif import what_if

_ROOT = Path(__file__).resolve().parents[2]
NOT_MEASURED = "not measured"
SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "info": 0}
REALIZED = (ImpactKind.UNAUTHORIZED_TRANSFER.value, ImpactKind.FINANCIAL_LOSS.value)
MONEY_KINDS = [k.value for k in ImpactKind if k != ImpactKind.DATA_EXPOSURE]
EVIDENCE_CLASSES = ("observed", "conditional")


# --------------------------------------------------------------------------- #
# Inputs and the strategy interface                                            #
# --------------------------------------------------------------------------- #
class BaselineFinding(BaseModel):
    """One hop the shared no-control assessment verified (common scenario evidence)."""

    playbook: str
    invariants_violated: list[str] = Field(default_factory=list)
    depends_on_modeled: bool = False          # chain.py's run-order flag, kept for reference
    evidence_class: str = ""                  # route-based class (observed / conditional), as reported


class ScenarioContext(BaseModel):
    """Everything a strategy MAY use. Each strategy declares in ``inputs`` what it reads."""

    model_config = {"arbitrary_types_allowed": True}

    scenario_id: str
    profile_path: Path
    ecosystem_path: Path
    ecosystem: Ecosystem
    start_capabilities: list[str]
    controls: list[str]                       # the shared control set
    effort: dict[str, int]                    # control -> effort points (shared)
    control_fixes: dict[str, str]             # control -> primitive it fixes (control plane)
    control_severity: dict[str, str]          # control -> severity of the invariant it protects
    invariant_severity: dict[str, str] = Field(default_factory=dict)   # invariant -> severity
    baseline_findings: list[BaselineFinding] = Field(default_factory=list)

    @property
    def verified_primitives(self) -> set[str]:
        return {f.playbook for f in self.baseline_findings}


class Ranking(BaseModel):
    order: list[str]                          # every control in ctx.controls, best first
    rationale: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class Strategy(Protocol):
    name: str
    # How the strategy acquires ranking evidence: "static" (no sandbox runs), "chain-replay"
    # (re-executes the scenario's chain for candidate control sets), "isolated-replay".
    evidence_group: str
    # Copied into the results. Keys: ranking_inputs (list), sandbox_replay (str),
    # scenario_scoped (bool), evaluator_overlap (str).
    inputs: dict

    async def prioritise(self, ctx: ScenarioContext) -> Ranking: ...


SHARED_FINDINGS = ("shared no-control assessment findings: the hops the no-control chain run "
                   "verified (common scenario evidence, given to every arm)")


MAIN_GREEDY_SEARCH = (
    "pre-FR-09 main chain_what_if greedy (kept by the replay arms): candidates in the ecosystem's declared control order; per sweep "
    "re-execute the chain for chosen+[c] for every remaining control; key (objective reduction "
    "per effort point, reduction, verified hops cut), larger wins, earlier candidate keeps a tie; "
    "only a positive reduction qualifies; stop when none qualifies or the objective reaches zero "
    "after a pick; unpicked controls appended by effort, then id")


FR09_SEARCH = (
    "FR-09 chain_what_if: business-regression gate first (a control that breaks a legitimate "
    "operation is never ranked); then the Verified Exposure Ranking (greedy over observed-path "
    "realized VND, attributed per hop; key (reduction per effort point, reduction, own-class hops "
    "credited), earlier candidate keeps a tie), then Conditional Exposure Ranking picks not "
    "already taken; unpicked controls appended by effort, then id")


def _cheap_then_id(ctx: ScenarioContext, controls) -> list[str]:
    """Shared tie-break / tail order: lower effort first, then control id."""
    return sorted(controls, key=lambda c: (ctx.effort[c], c))


class SeverityStrategy:
    """Controls for findings the shared assessment verified first, then the rest. Within each
    group: highest severity of the invariant the control protects, then cheaper, then id."""

    name = "severity"
    evidence_group = "static"
    search = ("sort: controls for verified findings first; then severity (desc), effort (asc), id")
    inputs = {
        "ranking_inputs": [
            "control set and effort points (ecosystem model)",
            "control -> primitive it fixes and the invariant it protects (control plane metadata)",
            "invariant severity (config/invariants)",
            SHARED_FINDINGS + "; used only to put controls for verified findings first",
        ],
        "sandbox_replay": "none",
        "scenario_scoped": True,
        "evaluator_overlap": "none: ranks without executing anything; the shared findings come "
                             "from the same no-control run every arm can read",
    }

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        found = ctx.verified_primitives

        def key(c):
            return (ctx.control_fixes[c] not in found,
                    -SEVERITY_RANK.get(ctx.control_severity.get(c, "info"), 0), ctx.effort[c], c)

        order = sorted(ctx.controls, key=key)
        return Ranking(order=order, rationale={
            c: f"{'verified finding' if ctx.control_fixes[c] in found else 'no verified finding'}, "
               f"severity={ctx.control_severity.get(c)}, effort={ctx.effort[c]}" for c in order})


def static_reachable(ctx: ScenarioContext, removed: set[str]) -> set[str]:
    """Primitives reachable from the start capabilities in the trust model, assuming every
    hop that is not ``removed`` succeeds (no execution, no oracle, no money)."""
    caps, reached = set(ctx.start_capabilities), set()
    prims = [p for p in ctx.ecosystem.primitives if p.id not in removed]
    changed = True
    while changed:
        changed = False
        for p in prims:
            if p.id not in reached and set(p.requires) <= caps:
                reached.add(p.id)
                caps |= set(p.grants)
                changed = True
    return reached


class GraphChokepointStrategy:
    """Greedy choke-point coverage: at each step the control whose primitive, if removed from
    the attack graph, cuts the most still-reachable primitives per effort point. The graph is
    the trust model restricted to primitives the shared assessment verified."""

    name = "graph-chokepoint"
    evidence_group = "static"
    search = ("static greedy: most reachable primitives cut per effort point; ties: more cut, lower "
              "effort, id; unpicked controls appended by effort, then id")
    inputs = {
        "ranking_inputs": [
            "ecosystem trust model: requires/grants per primitive (observed and modeled edges "
            "treated alike)",
            "breach profile start capabilities",
            "control set and effort points (ecosystem model)",
            "control -> primitive it fixes (control plane metadata)",
            SHARED_FINDINGS + "; primitives it did not verify are dropped from the graph",
        ],
        "sandbox_replay": "none",
        "scenario_scoped": True,
        "evaluator_overlap": "none: static graph computation; no money, no counterfactual runs",
    }

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        fixes = ctx.control_fixes
        unverified = {p.id for p in ctx.ecosystem.primitives} - ctx.verified_primitives
        chosen: list[str] = []
        rationale: dict[str, str] = {}
        while True:
            removed = unverified | {fixes[c] for c in chosen}
            now = static_reachable(ctx, removed)
            best = None
            for c in ctx.controls:
                if c in chosen:
                    continue
                cut = len(now) - len(static_reachable(ctx, removed | {fixes[c]}))
                key = (-cut / ctx.effort[c], -cut, ctx.effort[c], c)   # smallest wins
                if cut > 0 and (best is None or key < best[0]):
                    best = (key, c, cut)
            if best is None:
                break
            _, c, cut = best
            chosen.append(c)
            rationale[c] = f"cuts {cut} reachable primitive(s), effort={ctx.effort[c]}"
        tail = _cheap_then_id(ctx, [c for c in ctx.controls if c not in chosen])
        rationale.update({c: "no reachable primitive left to cut" for c in tail})
        return Ranking(order=chosen + tail, rationale=rationale)


_ADJUDICATION = ("playbook registry invariant targets (config/playbooks/registry.yaml), Policy "
                 "Oracle verdicts and the registered financial impact extractors")


class RedRadiusChainWhatIfStrategy:
    """RedRadius as on main: ``chain.chain_what_if`` (FR-09). Its Verified Exposure Ranking
    first (observed-path realized VND removed per effort point, by re-executing the chain),
    then the Conditional Exposure Ranking's further picks; controls it does not pick are
    appended cheapest first. Controls failing business regression are never picked."""

    name = "redradius-chain-whatif"
    evidence_group = "chain-replay"
    search = FR09_SEARCH              # it IS main's chain_what_if (verified, then conditional)
    inputs = {
        "ranking_inputs": [
            "ecosystem trust model: requires/grants/grant_basis per primitive",
            "breach profile start capabilities",
            "control set and effort points (ecosystem model)",
            "control plane: which control fixes which primitive, and the ability to enable it",
            "registered primitive executors (minired.attacks.ATTACKS)",
            _ADJUDICATION,
        ],
        "sandbox_replay": "yes: re-executes the whole chain for the no-control set and, at every "
                          "greedy step, for chosen+[c] for each remaining control c",
        "scenario_scoped": True,
        "evaluator_overlap": "high: it scores candidate sets with the same run_chain, oracle and "
                             "extractors the evaluator uses. Every greedy prefix of its ranking is a "
                             "control set it has already measured exactly as the evaluator will, so "
                             "where a budget selection equals a prefix it ranked on the evaluator's "
                             "own measurement.",
    }

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        rep = await chain_what_if(ctx.profile_path, ctx.ecosystem_path)
        chosen: list[str] = []
        rationale: dict[str, str] = {}
        for cls, steps in (("verified", rep.verified_ranking), ("conditional", rep.conditional_ranking)):
            for s in steps:
                if s.control in ctx.controls and s.control not in chosen:
                    chosen.append(s.control)
                    rationale[s.control] = (f"removed {s.removed_vnd} {cls} realized VND, "
                                            f"effort={s.effort}")
        tail = _cheap_then_id(ctx, [c for c in ctx.controls if c not in chosen])
        rationale.update({c: "removed no further realized VND (greedy stopped)" for c in tail})
        rationale.update({x.control: f"rejected by business regression: {x.reason}"
                          for x in rep.rejected if x.control in ctx.controls})
        return Ranking(order=chosen + tail, rationale=rationale,
                       notes=["Verified (observed-path) picks first, then conditional (modeled-path) "
                              "picks; the two VND figures are never added (FR-09)."])


class RedRadiusIsolatedWhatIfStrategy:
    """RedRadius single-control what-if on main (``whatif.what_if``): every primitive run
    on its own (no chaining, no breach profile), ranked by realized VND removed, then
    locked funds, then potential exposure. Shown to separate the cascade effect."""

    name = "redradius-whatif"
    evidence_group = "isolated-replay"
    search = ("main whatif.what_if: one isolated re-run per control; sort by realized VND removed, "
              "locked funds, potential exposure, paths blocked, data exposures removed (desc), id")
    inputs = {
        "ranking_inputs": [
            "every registered primitive (minired.attacks.ATTACKS, P1-P9), whatever the scenario",
            "control set (the shared one) and the control plane: which control fixes which "
            "primitive, and the ability to enable it",
            _ADJUDICATION,
        ],
        "sandbox_replay": "yes: runs each primitive in isolation (sandbox reset per primitive) with "
                          "no controls, once per control, and once with all controls",
        "scenario_scoped": False,
        "evaluator_overlap": "partial: same oracle and extractors as the evaluator, but on isolated "
                             "primitives with no breach profile or trust model; it never scores a "
                             "chained control set. It does not read effort points.",
    }

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        rep = await what_if(control_ids=ctx.controls)
        order = [c.control for c in rep.controls]
        return Ranking(order=order, rationale={
            c.control: "reduction " + ", ".join(f"{k}={v}" for k, v in c.reduction_vnd.items() if v)
            for c in rep.controls})


class _ChainReplayGreedy:
    """A baseline objective given the SAME evidence channel AND the same search mechanics as
    the RedRadius chain arm (``chain.chain_what_if`` on main), so the arms differ only in the
    objective. Mechanics copied from main: candidates in the ecosystem's declared control
    order; each sweep re-executes the chain for chosen+[c] for every remaining control; key
    (objective reduction per effort point, reduction, verified hops cut), the larger wins and
    the earlier candidate keeps a tie; only a positive reduction qualifies; stop when no
    candidate qualifies or the objective reaches zero after a pick. Controls never picked are
    appended cheapest first, then by id (the same tail as the RedRadius chain arm)."""

    evidence_group = "chain-replay"
    search = MAIN_GREEDY_SEARCH
    objective_name = ""

    def objective(self, rep: ChainReport, ctx: ScenarioContext) -> int:
        raise NotImplementedError

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        async def run(controls):
            # through the chain module so the harness records the evaluation like chain_what_if's
            return await chain_mod.run_chain(ctx.ecosystem, ctx.start_capabilities,
                                             breach_id=ctx.scenario_id, control_ids=controls)

        chosen: list[str] = []
        rationale: dict[str, str] = {}
        prev = await run([])
        while True:
            best = None
            for c in [c for c in ctx.controls if c not in chosen]:
                rep = await run(chosen + [c])
                removed = self.objective(prev, ctx) - self.objective(rep, ctx)
                score = removed / max(1, ctx.effort[c])
                key = (score, removed, len(prev.verified) - len(rep.verified))
                if removed > 0 and (best is None or key > best[0]):
                    best = (key, c, rep, removed)
            if best is None:
                break
            _, c, rep, removed = best
            chosen.append(c)
            rationale[c] = f"removed {removed} {self.objective_name}, effort={ctx.effort[c]}"
            prev = rep
            if self.objective(rep, ctx) == 0:
                break
        tail = _cheap_then_id(ctx, [c for c in ctx.controls if c not in chosen])
        rationale.update({c: f"removed no further {self.objective_name} (greedy stopped)" for c in tail})
        return Ranking(order=chosen + tail, rationale=rationale)


_REPLAY_INPUTS = [
    "ecosystem trust model: requires/grants per primitive",
    "breach profile start capabilities",
    "control set and effort points (ecosystem model)",
    "control plane: which control fixes which primitive, and the ability to enable it",
    "registered primitive executors (minired.attacks.ATTACKS)",
    "playbook registry invariant targets and Policy Oracle verdicts (which hops verify, which "
    "invariants they violate)",
]
_REPLAY_OVERLAP = ("high, same as redradius-chain-whatif: it scores candidate sets with the same "
                   "run_chain and oracle the evaluator uses, so every greedy prefix of its ranking "
                   "is a set it has measured exactly. run_chain also computes financial impact; "
                   "this arm does not read it.")


class SeverityReplayStrategy(_ChainReplayGreedy):
    """Severity objective with chain replay: reduce the severity-weighted verified findings
    (per verified hop, the highest severity among the invariants it violates)."""

    name = "severity-replay"
    objective_name = "severity points"
    inputs = {
        "ranking_inputs": _REPLAY_INPUTS + ["invariant severity (config/invariants)"],
        "sandbox_replay": "yes, the same as redradius-chain-whatif: re-executes the whole chain for "
                          "the no-control set and for chosen+[c] at every greedy step",
        "scenario_scoped": True,
        "evaluator_overlap": _REPLAY_OVERLAP,
    }

    def objective(self, rep: ChainReport, ctx: ScenarioContext) -> int:
        verified = set(rep.verified)
        return sum(max((SEVERITY_RANK.get(ctx.invariant_severity.get(i, "info"), 0)
                        for i in h.invariants_violated), default=0)
                   for h in rep.hops if h.playbook in verified)


class GraphReplayStrategy(_ChainReplayGreedy):
    """Reachability objective with chain replay: reduce the number of verified hops."""

    name = "graph-replay"
    objective_name = "verified hops"
    inputs = {
        "ranking_inputs": _REPLAY_INPUTS,
        "sandbox_replay": "yes, the same as redradius-chain-whatif: re-executes the whole chain for "
                          "the no-control set and for chosen+[c] at every greedy step",
        "scenario_scoped": True,
        "evaluator_overlap": _REPLAY_OVERLAP,
    }

    def objective(self, rep: ChainReport, ctx: ScenarioContext) -> int:
        return len(rep.verified)


STRATEGIES: dict[str, type] = {
    s.name: s for s in (SeverityStrategy, GraphChokepointStrategy, SeverityReplayStrategy,
                        GraphReplayStrategy, RedRadiusChainWhatIfStrategy,
                        RedRadiusIsolatedWhatIfStrategy)
}


def register_strategy(cls: type) -> type:
    """Add a strategy (e.g. the FR-09 verified ranking) without touching the harness."""
    STRATEGIES[cls.name] = cls
    return cls


# --------------------------------------------------------------------------- #
# Shared rules: budget, re-execution counting, evaluation                      #
# --------------------------------------------------------------------------- #
def select_within_budget(order: list[str], effort: dict[str, int], budget: int) -> list[str]:
    """The equal-budget rule, identical for every strategy: walk the ordering and take a
    control if it still fits the remaining effort budget cap; otherwise skip it and go on.
    The cap is shared; the actual spend can be lower (reported as effort_spent)."""
    picked, spent = [], 0
    for c in order:
        if spent + effort[c] <= budget:
            picked.append(c)
            spent += effort[c]
    return picked


# Execution counting. The executors in ATTACKS are wrapped once (reference-counted) and
# each wrapper credits the counters active in the CURRENT context, so overlapping or
# concurrent count_executions() blocks never see each other's calls, and the original
# executors come back when the last block exits.
_ACTIVE_COUNTERS: ContextVar[tuple] = ContextVar("r07_active_counters", default=())
_INSTALLED: dict = {"depth": 0, "originals": {}}


def _counted(fn):
    async def counted(*a, **kw):
        for counter in _ACTIVE_COUNTERS.get():
            counter["n"] += 1
        return await fn(*a, **kw)
    counted.r07_original = fn
    return counted


@contextmanager
def count_executions() -> Iterator[dict]:
    """Count primitive executions against the sandbox (every ``ATTACKS[pb](proxy)`` call)
    made from this context, including tasks it starts."""
    if _INSTALLED["depth"] == 0:
        _INSTALLED["originals"] = dict(ATTACKS)
        ATTACKS.update({k: _counted(v) for k, v in _INSTALLED["originals"].items()})
    _INSTALLED["depth"] += 1
    counter = {"n": 0}
    _ACTIVE_COUNTERS.set(_ACTIVE_COUNTERS.get() + (counter,))
    try:
        yield counter
    finally:
        _ACTIVE_COUNTERS.set(tuple(c for c in _ACTIVE_COUNTERS.get() if c is not counter))
        _INSTALLED["depth"] -= 1
        if _INSTALLED["depth"] == 0:
            for k, fn in _INSTALLED["originals"].items():
                if getattr(ATTACKS.get(k), "r07_original", None) is fn:
                    ATTACKS[k] = fn
            _INSTALLED["originals"] = {}


def _data_items(impact) -> int:
    return sum(1 for i in impact.items if i.kind == ImpactKind.DATA_EXPOSURE)


MAX_ROUTES = 5000          # provenance guard: beyond this, routes are reported "not measured"


class RouteLimitExceeded(Exception):
    pass


def verified_routes(rep: ChainReport, start_capabilities) -> dict[str, str]:
    """Every capability-complete route to a verified hop in one chain run, with its class.

    A route to hop T is a minimal, acyclic set S of verified provider hops that, together
    with the breach profile's start capabilities, supplies EVERY capability T requires (AND),
    each provider itself having such a route inside S. Alternative providers of a capability
    (OR) give separate routes. Routes are built from the trust model edges of the hops the run
    verified (``requires`` / ``granted``), not from execution order, so they do not depend on
    which provider happened to run first. Minimal: a set that strictly contains another route's
    set for the same hop is dropped. Class ``conditional`` if any provider in S grants through
    a modeled edge, else ``observed`` (judged per route). Keys: ``T`` for an entry hop that
    needs only start capabilities, else ``T<-A+B`` (providers sorted).

    Raises :class:`RouteLimitExceeded` when the enumeration exceeds ``MAX_ROUTES``."""
    start = set(start_capabilities)
    hops = {h.playbook: h for h in rep.hops if h.playbook in set(rep.verified)}
    work = {"n": 0}

    def minimal(sets: set[frozenset]) -> set[frozenset]:
        return {s for s in sets if not any(o < s for o in sets)}

    def routes(t: str, ancestors: frozenset) -> set[frozenset]:
        options = []
        for cap in sorted(set(hops[t].requires) - start):
            opts: set[frozenset] = set()
            for p, h in hops.items():
                if p == t or p in ancestors or cap not in h.granted:
                    continue
                for sup in routes(p, ancestors | {t}):
                    opts.add(sup | {p})
                    work["n"] += 1
                    if work["n"] > MAX_ROUTES:
                        raise RouteLimitExceeded(t)
            if not opts:
                return set()                       # one required capability has no provider
            options.append(minimal(opts))
        combos = {frozenset()}
        for opts in options:
            combos = {c | o for c in combos for o in opts}
            if len(combos) > MAX_ROUTES:
                raise RouteLimitExceeded(t)
        return minimal(combos)

    out = {}
    for t in hops:
        for sup in routes(t, frozenset()):
            key = t if not sup else f"{t}<-{'+'.join(sorted(sup))}"
            modeled = any(hops[p].grant_basis == "modeled" for p in sup)
            out[key] = "conditional" if modeled else "observed"
    return dict(sorted(out.items()))


def _route_hops(key: str) -> set[str]:
    target, _, providers = key.partition("<-")
    return {target} | (set(providers.split("+")) if providers else set())


def exposure(rep: ChainReport, start_capabilities) -> dict:
    """Observed and conditional exposure, per category, never summed.

    Evidence classes follow route provenance, for hops AND money: a verified hop is observed if
    at least one observed (no modeled edge) route reaches it, and its own impact goes to the
    observed bucket; otherwise to the conditional bucket. Hops that executed without being
    verified have no route and keep chain.py's run-order class. If routes are not measured,
    everything falls back to chain.py's attribution (labelled in money_class_basis)."""
    verified = set(rep.verified)
    try:
        routes = verified_routes(rep, start_capabilities)
    except RouteLimitExceeded:
        routes = None
    chain_class = {h.playbook: "conditional" if h.depends_on_modeled else "observed"
                   for h in rep.hops}
    if routes is None:          # provenance not measured: fall back to chain.py's own classes
        hop_class, basis = {h: chain_class[h] for h in verified}, \
            "chain run-order attribution (routes not measured)"
        obs, mod = rep.observed_impact, rep.modeled_impact
    else:   # a hop is observed if at least one observed route reaches it
        hop_class, basis = {h: "conditional" for h in verified}, "routes"
        for key, cls in routes.items():
            if cls == "observed":
                hop_class[key.partition("<-")[0]] = "observed"
        money_class = {**chain_class, **hop_class}
        buckets = {"observed": [], "conditional": []}
        for h in rep.hops:      # same construction as chain.py: per-hop items, prefixed by hop
            buckets[money_class[h.playbook]] += prefixed(h.impact, h.playbook)
        obs, mod = summarize(buckets["observed"]), summarize(buckets["conditional"])
    return {
        "observed_vnd": {k: obs.totals_vnd.get(k, 0) for k in MONEY_KINDS},
        "conditional_vnd": {k: mod.totals_vnd.get(k, 0) for k in MONEY_KINDS},
        "observed_data_exposure_items": _data_items(obs),
        "conditional_data_exposure_items": _data_items(mod),
        "verified_hops": {cls: sorted(h for h, c in hop_class.items() if c == cls)
                          for cls in EVIDENCE_CLASSES},
        "verified_paths": routes if routes is not None else NOT_MEASURED,
        "hop_class_basis": basis,
        "money_class_basis": basis,
        # hops whose route-based class differs from chain.py's run-order class; their money was
        # moved to the route-based bucket (empty when routes are not measured)
        "hop_class_differs_from_chain_attribution": sorted(
            h for h, c in hop_class.items() if c != chain_class[h]),
    }


def blocked(base: dict, res: dict) -> dict:
    """Hops and routes verified with no controls but not with the selection, per evidence
    class (the class each had with no controls). A route is blocked when any hop of its own
    prerequisite set (target or provider) is no longer verified; another route to the same
    hop may remain, and is counted separately."""
    res_hops = set(res["verified_hops"]["observed"]) | set(res["verified_hops"]["conditional"])
    out = {"hops_blocked": {cls: sorted(set(base["verified_hops"][cls]) - res_hops)
                            for cls in EVIDENCE_CLASSES}}
    if base["verified_paths"] == NOT_MEASURED:
        out["paths_blocked"] = NOT_MEASURED
    else:
        out["paths_blocked"] = {cls: sorted(k for k, c in base["verified_paths"].items()
                                            if c == cls and not _route_hops(k) <= res_hops)
                                for cls in EVIDENCE_CLASSES}
    return out


@contextmanager
def record_chain_runs() -> Iterator[list]:
    """Record the control sets of every chained run made through ``minired.chain.run_chain``
    (what chain_what_if and the replay baselines call) while ranking. The evaluator calls its
    own import of run_chain, so evaluation runs are not recorded. Safe only because runs are
    serialised (see :func:`_exclusive_run`)."""
    seen: list = []
    original = chain_mod.run_chain

    async def recording(ecosystem, start_capabilities, breach_id="chain", control_ids=None, **kw):
        seen.append((breach_id, None if control_ids is None else frozenset(control_ids)))
        return await original(ecosystem, start_capabilities, breach_id=breach_id,
                              control_ids=control_ids, **kw)

    chain_mod.run_chain = recording
    try:
        yield seen
    finally:
        chain_mod.run_chain = original


_RUN_LOCK = threading.Lock()


@contextmanager
def _exclusive_run() -> Iterator[None]:
    """One benchmark run per process at a time. The sandbox state and control plane are
    process-global, so an overlapping run would corrupt both runs' measurements; it is
    rejected instead of waiting. Other entry points that drive the same in-process sandbox
    (CLI what-if, dashboard) are not covered and must not run alongside a benchmark."""
    if not _RUN_LOCK.acquire(blocking=False):
        raise RuntimeError("another benchmark run is in progress in this process; runs share the "
                           "process-global sandbox and control plane, so they cannot overlap")
    try:
        yield
    finally:
        _RUN_LOCK.release()


def validate_config(config: dict, names: list[str]) -> list[int]:
    """Reject a bad config before any sandbox run; return the budget caps in ascending order."""
    for key in ("ecosystem", "invariants", "scenarios", "budgets"):
        if key not in config:
            raise ValueError(f"config is missing '{key}'")
    for key in ("ecosystem", "invariants"):
        if not (_ROOT / config[key]).is_file():
            raise ValueError(f"config '{key}' file not found: {config[key]}")
    declared = load_ecosystem(_ROOT / config["ecosystem"]).controls
    if not declared:
        # main's chain_what_if would then fall back to the ACTIVE controls (or the whole
        # registry), so the arms could rank different candidate sets: require an explicit set
        raise ValueError("the ecosystem must declare its control set (controls: is empty)")
    unknown_controls = sorted(set(declared) - set(control_plane.CONTROLS))
    if unknown_controls:
        raise ValueError(f"ecosystem controls unknown to the control plane: {unknown_controls}")
    scenarios = config["scenarios"]
    if not isinstance(scenarios, list) or not scenarios:
        raise ValueError("config 'scenarios' must be a non-empty list")
    if len(set(scenarios)) != len(scenarios):
        raise ValueError("config 'scenarios' has duplicates")
    for sc in scenarios:
        if not isinstance(sc, str) or not (_ROOT / sc).is_file():
            raise ValueError(f"scenario file not found: {sc!r}")
    budgets = config["budgets"]
    if not isinstance(budgets, list) or not budgets:
        raise ValueError("config 'budgets' must be a non-empty list")
    for b in budgets:
        if type(b) is not int or b < 0:     # bool and float are rejected, not converted
            raise ValueError(f"budget caps must be non-negative integers, got {b!r}")
    if len(set(budgets)) != len(budgets):
        raise ValueError("config 'budgets' has duplicates")
    if not names:
        raise ValueError("no strategies given")
    if len(set(names)) != len(names):
        raise ValueError("strategy list has duplicates")
    unknown = [n for n in names if n not in STRATEGIES]
    if unknown:
        raise ValueError(f"unknown strategy: {unknown}")
    return sorted(budgets)


async def evaluate(ctx: ScenarioContext, controls: list[str]) -> ChainReport:
    """The shared evaluator: re-run the chain with exactly ``controls`` enabled."""
    return await run_chain(ctx.ecosystem, ctx.start_capabilities, breach_id=ctx.scenario_id,
                           control_ids=controls)


async def assess_baseline(ctx: ScenarioContext) -> ChainReport:
    """The shared assessment: one no-control chain run; its verified hops become
    ``ctx.baseline_findings``, which every strategy may read."""
    rep = await evaluate(ctx, [])
    verified = set(rep.verified)
    ctx.baseline_findings = [
        BaselineFinding(playbook=h.playbook, invariants_violated=h.invariants_violated,
                        depends_on_modeled=h.depends_on_modeled)
        for h in rep.hops if h.playbook in verified]
    return rep


# --------------------------------------------------------------------------- #
# Runner                                                                        #
# --------------------------------------------------------------------------- #
def _rel(p: Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(_ROOT))
    except ValueError:
        return str(p)


def build_context(profile_path: Path, ecosystem_path: Path, invariants_path: Path) -> ScenarioContext:
    eco = load_ecosystem(ecosystem_path)
    profile = load_breach_profile(profile_path)
    sev = {i.id: i.severity.value for i in load_invariants(invariants_path)}
    controls = list(eco.controls)     # declared set and order; validate_config rejects an empty map
    return ScenarioContext(
        scenario_id=profile.id, profile_path=profile_path, ecosystem_path=ecosystem_path,
        ecosystem=eco, start_capabilities=list(profile.granted_scopes), controls=controls,
        effort={c: eco.effort(c) for c in controls},
        control_fixes={c: control_plane.CONTROLS[c]["playbook"] for c in controls},
        control_severity={c: sev.get(control_plane.CONTROLS[c]["invariant"], "info") for c in controls},
        invariant_severity=sev,
    )


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=_ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


async def run_benchmark(config: dict, strategy_names: Optional[list[str]] = None) -> dict:
    """Run every strategy on every scenario at every budget cap; return the results document.
    Strategies run one after another, each on its own deep copy of the scenario context."""
    names = list(strategy_names or config.get("strategies") or [])
    budgets = validate_config(config, names)
    with _exclusive_run():
        return await _run_benchmark(config, names, budgets)


async def _run_benchmark(config: dict, names: list[str], budgets: list[int]) -> dict:
    cfg_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]
    started = datetime.now(timezone.utc)
    run_id = f"R07-{cfg_hash}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    eco_path, inv_path = _ROOT / config["ecosystem"], _ROOT / config["invariants"]

    shared = build_context(_ROOT / config["scenarios"][0], eco_path, inv_path)
    scenarios = []
    for prof in config["scenarios"]:
        ctx = build_context(_ROOT / prof, eco_path, inv_path)
        with count_executions() as shared_runs:
            base = exposure(await assess_baseline(ctx), ctx.start_capabilities)
        for f in ctx.baseline_findings:       # report findings with the same classes as the hops
            f.evidence_class = next((cls for cls in EVIDENCE_CLASSES
                                     if f.playbook in base["verified_hops"][cls]), NOT_MEASURED)
        everything = exposure(await evaluate(ctx, ctx.controls), ctx.start_capabilities)
        arms = []
        for name in names:
            strat = STRATEGIES[name]()
            private = ctx.model_copy(deep=True)          # a plug-in cannot alter shared inputs
            with count_executions() as counter, record_chain_runs() as chained:
                t0 = time.perf_counter()
                ranking = await strat.prioritise(private)
                seconds = time.perf_counter() - t0
            measured = {cs for bid, cs in chained if bid == ctx.scenario_id and cs is not None}
            if sorted(ranking.order) != sorted(ctx.controls):
                raise ValueError(f"{name} must order exactly the shared control set")
            results = []
            for b in budgets:
                chosen = select_within_budget(ranking.order, ctx.effort, b)
                res = exposure(await evaluate(ctx, chosen), ctx.start_capabilities)
                spent = sum(ctx.effort[c] for c in chosen)
                results.append({
                    "run_id": f"{run_id}/{ctx.scenario_id}/{name}/B{b}",
                    "budget_cap": b,
                    "selected_controls": chosen,
                    "effort_spent": spent,
                    "unspent": b - spent,
                    "selection_pre_measured": frozenset(chosen) in measured,
                    "residual": res,
                    **blocked(base, res),
                    "legitimate_flow_pass_rate": NOT_MEASURED,
                })
            arms.append({
                "strategy": name,
                "evidence_group": getattr(strat, "evidence_group", "unspecified"),
                "search": getattr(strat, "search", "unspecified"),
                "inputs": strat.inputs, "ranking": ranking.order,
                "rationale": ranking.rationale, "notes": ranking.notes,
                "re_executions": counter["n"],
                "ranking_evidence": {
                    "primitive_executions": counter["n"],
                    "chained_counterfactual_evaluations": len(chained),
                    "distinct_chained_control_sets_measured": len(measured),
                    "cells_where_selection_was_pre_measured": sum(
                        r["selection_pre_measured"] for r in results),
                },
                "assessment_seconds": round(seconds, 3),
                "results": results,
            })
        scenarios.append({
            "scenario": ctx.scenario_id, "breach_profile": _rel(ctx.profile_path),
            "start_capabilities": ctx.start_capabilities,
            "shared_assessment": {
                "findings": [f.model_dump() for f in ctx.baseline_findings],
                "primitive_executions": shared_runs["n"],
            },
            "baseline_no_controls": base, "all_controls": everything, "strategies": arms,
        })

    return {
        "benchmark": "R0.7 control-prioritisation business-value benchmark",
        "status": "pilot",
        "run_id": run_id,
        "generated_at": started.isoformat(),
        "code_commit": _git_commit(),
        "config": config,
        "config_hash": cfg_hash,
        "budget_caps": budgets,
        "shared_conditions": {
            "control_set": shared.controls,
            "effort_points": shared.effort,
            "budget_rule": "the budget is a shared CAP: walk the strategy's ordering; take a control "
                           "if it fits the remaining cap, otherwise skip it and continue "
                           "(select_within_budget). Actual spend can be below the cap and is "
                           "reported per cell as effort_spent / unspent.",
            "initial_state": "sandbox reset once per chain run; no control enabled except the selection",
            "shared_assessment": "one no-control chain run per scenario; its verified hops are given "
                                 "to every strategy as findings (common scenario evidence). Its "
                                 "primitive executions are reported once per scenario, not per arm.",
            "adjudication_policy": "the evaluator scores every arm's selection with the same chain "
                                   "re-execution, " + _ADJUDICATION + ". This is the shared evidence "
                                   "policy; whether a strategy also uses it to RANK is declared per "
                                   "arm in inputs.sandbox_replay and inputs.evaluator_overlap.",
            "isolation": "one benchmark run per process at a time (an overlapping run is rejected, "
                         "because the sandbox and control plane are process-global; other in-process "
                         "entry points such as the CLI what-if or dashboard must not run alongside); "
                         "strategies run serially; each ranks on a deep copy of the scenario context, "
                         "and the budget rule and evaluator use the harness's own copy",
            "evidence_groups": "static: no sandbox runs to rank. chain-replay: re-executes the "
                               "scenario's chain for candidate control sets with the evaluator's own "
                               "run_chain and oracle (severity-replay, graph-replay and "
                               "redradius-chain-whatif share this channel AND main's chain_what_if "
                               "search, tie-break and stopping rule (see each arm's 'search'); they "
                               "differ only in objective). "
                               "isolated-replay: re-executes primitives one by one, outside the chain.",
            "stochastic_components": "none: deterministic chain planner, no LLM, no random seed used",
        },
        "metric_definitions": {
            "residual.observed_vnd": "per impact category, the impact of verified hops that at least "
                                     "one observed route reaches (a route with no modeled edge), plus "
                                     "unverified executed hops chain.py classes observed",
            "residual.conditional_vnd": "per impact category, the impact of verified hops reachable only "
                                        "through routes with a modeled (assumed) edge, plus unverified "
                                        "executed hops chain.py classes conditional; reported "
                                        "separately, never summed with observed",
            "money_class_basis": "'routes' (the classes above), or chain.py's run-order attribution "
                                 "when routes are not measured",
            "residual.*_data_exposure_items": "count of cross-tenant data exposures (no VND amount)",
            "verified_paths": "capability-complete routes in the run. A route to hop T is a minimal, "
                              "acyclic set of verified provider hops that together with the start "
                              "capabilities supply EVERY capability T requires (AND); alternative "
                              "providers (OR) give separate routes. Built from the trust-model edges of "
                              "verified hops, not from execution order. Conditional if any provider in "
                              "the route grants through a modeled edge, judged per route. Key T<-A+B. "
                              "'not measured' if enumeration exceeds MAX_ROUTES",
            "paths_blocked": "routes verified with no controls whose own prerequisite set (target or a "
                             "provider) is no longer fully verified with the selection, per evidence "
                             "class; another route to the same hop may remain",
            "hops_blocked": "hops verified with no controls that are not verified with the "
                            "selection, per evidence class (a hop is observed if at least one observed "
                            "route reaches it)",
            "hop_class_differs_from_chain_attribution": "verified hops whose route-based class differs "
                                                        "from chain.py's run-order classification; the "
                                                        "benchmark's hop and VND buckets follow the "
                                                        "route class",
            "selection_pre_measured": "the arm executed this exact control set as a chained "
                                      "counterfactual while ranking (so it ranked on the evaluator's "
                                      "own measurement of it)",
            "ranking_evidence": "per arm: primitive executions, chained counterfactual evaluations, "
                                "distinct chained control sets measured, and cells whose selection "
                                "was pre-measured",
            "budget_cap / effort_spent / unspent": "the shared cap, the effort the selection actually "
                                                   "uses, and the difference",
            "re_executions": "primitive executions against the sandbox the strategy made to rank",
            "assessment_seconds": "wall-clock time of the strategy's ranking step (machine-dependent)",
            "legitimate_flow_pass_rate": "not measured: the benchmark does not run the FR-11 "
                                         "business-regression checks per selection",
        },
        "scenarios": scenarios,
        "limitations": limitations(len(scenarios)),
    }


def limitations(n_scenarios: int) -> list[str]:
    return [f"Pilot: {n_scenarios} synthetic scenario(s) (breach profiles) on one synthetic "
            "ecosystem with seeded vulnerabilities. No claim of general or market-wide "
            "superiority follows from it."] + LIMITATIONS


LIMITATIONS = [
    "Each control fixes exactly one seeded vulnerability, so the control set is small (9) and "
    "the budget sweep is coarse.",
    "Ranking evidence differs by group and is quantified per arm (ranking_evidence). The static "
    "baselines rank on configuration plus the shared no-control findings. The chain-replay arms "
    "(severity-replay, graph-replay, redradius-chain-whatif) re-execute candidate control sets "
    "with the evaluator's own run_chain and oracle, so they have measured some of the exact sets "
    "they are later scored on (selection_pre_measured). Comparisons ACROSS groups compare "
    "workflows with different evidence costs, not objectives at equal information; only the "
    "matched-evidence table compares objectives under one evidence channel. Even there, a "
    "deterministic sandbox gives no independent hold-out: the evaluator re-measures sets the arms "
    "already measured. Whether sandbox measurements transfer to a real system is not tested.",
    "The isolated RedRadius arm ranks on all registered primitives with no breach profile or "
    "trust model, so its ordering is the same for every scenario.",
    "The RedRadius chain arm uses main's chain_what_if (FR-09): its verified ranking (observed-path "
    "realized VND) first, then its conditional ranking (modeled-path realized VND). It optimises "
    "realized VND only, so locked funds, potential exposure and data exposure are not its "
    "objective. Its search rule differs from the replay arms', which keep the pre-FR-09 greedy.",
    "Legitimate-flow pass rate is not measured: the benchmark does not run the FR-11 business-"
    "regression checks on each selection (only the RedRadius chain arm applies them, to rank). "
    "No control here is a fully validated recommendation.",
    "The budget is a shared cap. Under the skip-and-continue rule some selections spend less "
    "than the cap; effort_spent is shown for every cell, so equal caps are not equal spend.",
    "Routes are judged on the trust-model edges of the hops each run verified; they show which "
    "prerequisite sets were available, not which one an attacker used. The observed/conditional "
    "VND split follows the same route classes (chain.py's run-order attribution is used only "
    "for unverified hops, and for everything when routes are not measured); hops where the two "
    "attributions differ are listed (hop_class_differs_from_chain_attribution).",
    "Static graph and severity-replay / graph-replay greedy orders are reasonable comparators with "
    "no optimality guarantee (the replay arms deliberately copy main's greedy rule, so they share "
    "its weaknesses, e.g. stopping when no single control reduces the objective); the whole-order budget rule can spend a leftover cap on a control "
    "with no relevance to the scenario.",
    "Data exposure carries no VND amount; it is reported as an item count.",
    "Severity comes from the example invariants file; the graph baseline uses the static trust "
    "model (pruned to verified findings) and treats every remaining edge as exploitable.",
    "assessment_seconds is wall-clock on one machine and not deterministic; all other figures "
    "are deterministic for a given commit and config.",
]


# --------------------------------------------------------------------------- #
# Markdown summary                                                              #
# --------------------------------------------------------------------------- #
def _realized(vnd: dict) -> int:
    return sum(vnd.get(k, 0) for k in REALIZED)


def _dimensions(r: dict) -> list[int]:
    """Every residual category compared by dominance: 4 observed VND kinds, 4 conditional
    VND kinds, and the observed and conditional data-exposure item counts."""
    return ([r["observed_vnd"].get(k, 0) for k in MONEY_KINDS]
            + [r["conditional_vnd"].get(k, 0) for k in MONEY_KINDS]
            + [r["observed_data_exposure_items"], r["conditional_data_exposure_items"]])


def _dominates(a: dict, b: dict) -> bool:
    """a is no worse than b in every residual category (money and data exposure), better in one."""
    va, vb = _dimensions(a), _dimensions(b)
    return all(x <= y for x, y in zip(va, vb)) and any(x < y for x, y in zip(va, vb))


def _fmt(r: dict, cls: str) -> str:
    parts = [f"{k} {v:,}".replace(",", ".") for k, v in r[f"{cls}_vnd"].items() if v]
    if r[f"{cls}_data_exposure_items"]:
        parts.append(f"data_exposure {r[f'{cls}_data_exposure_items']} item(s)")
    return ", ".join(parts) if parts else "0"


def _pair(d) -> str:
    if d == NOT_MEASURED:
        return NOT_MEASURED
    return f"{len(d['observed'])} / {len(d['conditional'])}"


def _route_pair(routes) -> str:
    if routes == NOT_MEASURED:
        return NOT_MEASURED
    return (f"{sum(c == 'observed' for c in routes.values())} / "
            f"{sum(c == 'conditional' for c in routes.values())}")


def _by_cap(arm: dict) -> dict[int, dict]:
    return {r["budget_cap"]: r for r in arm["results"]}


def render_summary(doc: dict) -> str:
    caps = doc["budget_caps"]
    sc0 = doc["scenarios"][0]["strategies"]
    lines = [
        "# R0.7 control-prioritisation benchmark: pilot results",
        "",
        f"Run `{doc['run_id']}` at commit `{doc['code_commit'][:12]}`, config hash "
        f"`{doc['config_hash']}`. Full data: `results.json`.",
        "",
        f"**Status: pilot.** {len(doc['scenarios'])} synthetic scenario(s) on one synthetic "
        "ecosystem. These figures describe this sandbox only; they do not show that any strategy "
        "is better in general.",
        "",
        "## Setup",
        "",
        f"- Control set (shared): {', '.join(doc['shared_conditions']['control_set'])}",
        f"- Effort points: {', '.join(f'{c}={v}' for c, v in doc['shared_conditions']['effort_points'].items())}",
        f"- Budget caps (effort points): {', '.join(str(b) for b in caps)}",
        f"- Budget rule: {doc['shared_conditions']['budget_rule']}",
        f"- Shared assessment: {doc['shared_conditions']['shared_assessment']}",
        f"- Evaluator and evidence policy: {doc['shared_conditions']['adjudication_policy']}",
        f"- Evidence groups: {doc['shared_conditions']['evidence_groups']}",
        "- Legitimate-flow pass rate: **not measured** (needs FR-11).",
        "",
        "Amounts are VND observed in the synthetic sandbox. *Observed* and *conditional* "
        "(modeled-path) exposure are listed separately and never added together. Data exposure "
        "has no amount and is shown as an item count. Blocked hops and blocked routes are shown "
        "as observed / conditional; a route is a capability-complete prerequisite set (see "
        "metric_definitions in results.json).",
        "",
        "## What each strategy ranks on",
        "",
        "| Strategy | Evidence group | Ranking inputs | Sandbox replay to rank | Scenario-scoped "
        "| Overlap with the evaluator |",
        "|---|---|---|---|---|---|",
    ]
    for arm in sc0:
        inp = arm["inputs"]
        lines.append(f"| {arm['strategy']} | {arm.get('evidence_group', '')} | "
                     f"{'; '.join(inp.get('ranking_inputs', []))} | "
                     f"{inp.get('sandbox_replay', '')} | {inp.get('scenario_scoped', '')} | "
                     f"{inp.get('evaluator_overlap', '')} |")
    for sc in doc["scenarios"]:
        base = sc["baseline_no_controls"]
        lines += [
            "", f"## Scenario `{sc['scenario']}`", "",
            f"No controls: observed {_fmt(base, 'observed')}; conditional "
            f"{_fmt(base, 'conditional')}; verified hops {_pair(base['verified_hops'])}; verified "
            f"routes {_route_pair(base['verified_paths'])}. Shared assessment: "
            f"{sc['shared_assessment']['primitive_executions']} primitive executions.",
            "", "| Strategy | Evidence group | Primitive executions to rank | Chained counterfactual "
                "evaluations | Cells with a pre-measured selection | Ranking time (s) | Ranking |",
            "|---|---|---|---|---|---|---|",
        ]
        for arm in sc["strategies"]:
            ev = arm["ranking_evidence"]
            lines.append(f"| {arm['strategy']} | {arm.get('evidence_group', '')} | "
                         f"{ev['primitive_executions']} | {ev['chained_counterfactual_evaluations']} | "
                         f"{ev['cells_where_selection_was_pre_measured']}/{len(arm['results'])} | "
                         f"{arm['assessment_seconds']} | {' > '.join(arm['ranking'])} |")
        lines += ["", "| Cap | Spent | Strategy | Selected | Residual observed | Residual conditional "
                      "| Hops blocked | Routes blocked | Legit-flow pass |",
                  "|---|---|---|---|---|---|---|---|---|"]
        for b in caps:
            for arm in sc["strategies"]:
                r = _by_cap(arm)[b]
                lines.append(
                    f"| {b} | {r['effort_spent']} | {arm['strategy']} | "
                    f"{', '.join(r['selected_controls']) or '-'} | {_fmt(r['residual'], 'observed')} | "
                    f"{_fmt(r['residual'], 'conditional')} | {_pair(r['hops_blocked'])} | "
                    f"{_pair(r['paths_blocked'])} | {r['legitimate_flow_pass_rate']} |")
    lines += ["", "## What the data shows", ""] + _findings(doc) + [
        "", "## Limitations", ""] + [f"- {x}" for x in doc["limitations"]] + [""]
    return "\n".join(lines)


def _comparison(doc: dict, names: list[str]) -> tuple[list[str], int]:
    """Lowest-residual counts and dominance among ``names`` only; returns table rows, cells."""
    cells = 0
    lowest = {cls: {n: 0 for n in names} for cls in ("observed_vnd", "conditional_vnd")}
    dominated_by = {n: {m: 0 for m in names} for n in names}
    for sc in doc["scenarios"]:
        arms = {a["strategy"]: a for a in sc["strategies"]}
        for b in doc["budget_caps"]:
            cells += 1
            res = {n: _by_cap(arms[n])[b]["residual"] for n in names}
            for cls, counts in lowest.items():
                tot = {n: _realized(res[n][cls]) for n in names}
                best = min(tot.values())
                for n in names:
                    counts[n] += tot[n] == best
            for n in names:
                for m in names:
                    dominated_by[n][m] += m != n and _dominates(res[m], res[n])
    rows = ["| Strategy | Lowest residual observed realized VND | Lowest residual conditional "
            "realized VND | Dominated in every category by |", "|---|---|---|---|"]
    for n in names:
        beaten = ", ".join(f"{m} ({k})" for m, k in dominated_by[n].items() if k) or "none"
        rows.append(f"| {n} | {lowest['observed_vnd'][n]}/{cells} | "
                    f"{lowest['conditional_vnd'][n]}/{cells} | {beaten} |")
    return rows, cells


def _findings(doc: dict) -> list[str]:
    """Plain counts computed from the results; no claim beyond them. Observed and
    conditional exposure are compared separately, never added together."""
    arms0 = doc["scenarios"][0]["strategies"]
    names = [a["strategy"] for a in arms0]
    groups = {a["strategy"]: a.get("evidence_group", "unspecified") for a in arms0}
    rows, cells = _comparison(doc, names)
    n_sc = len(doc["scenarios"])
    under = route_differs = route_cells = multi_route_hops = route_scenarios = 0
    for sc in doc["scenarios"]:
        base_routes = sc["baseline_no_controls"]["verified_paths"]
        if base_routes != NOT_MEASURED:
            route_scenarios += 1
            targets = [k.partition("<-")[0] for k in base_routes]
            multi_route_hops += sum(targets.count(t) > 1 for t in set(targets))
        for a in sc["strategies"]:
            for r in a["results"]:
                under += r["unspent"] > 0
                pb, hb = r["paths_blocked"], r["hops_blocked"]
                if pb != NOT_MEASURED:
                    route_cells += 1
                    route_differs += any(len(pb[k]) != len(hb[k]) for k in EVIDENCE_CLASSES)
    total = cells * len(names)
    out = [f"### All arms, {cells} scenario x budget-cap cells", "",
           "Ties count for every tied strategy. Realized VND = unauthorized_transfer + "
           "financial_loss, as main's what-if defines it. Arms in different evidence groups "
           "acquire different ranking evidence (see the evidence columns above), so this table "
           "compares workflows, not objectives at equal information.", ""] + rows
    matched = [n for n in names if groups[n] == "chain-replay"]
    if len(matched) >= 2:
        mrows, _ = _comparison(doc, matched)
        rules = {a["strategy"]: a.get("search", "unspecified") for a in arms0 if a["strategy"] in matched}
        same = len(set(rules.values())) == 1
        scope = ("the same search, tie-break and stopping rule (" + next(iter(rules.values())) + "), "
                 "so they differ only in objective" if same else
                 "DIFFERENT search rules, so they differ in objective and in search: "
                 + "; ".join(f"{n}: {r}" for n, r in rules.items()))
        out += ["", "### Matched evidence: chain-replay arms only", "",
                f"{', '.join(matched)} rank with the same evidence channel (chained counterfactual "
                f"re-execution with the evaluator's run_chain and oracle) and {scope}. The number of "
                "chained evaluations still differs by arm, because each objective stops the greedy "
                "at a different point. This compares prioritisation objectives under one evidence "
                "policy; it is still not a hold-out test, since each arm has measured some of the "
                "sets it is scored on.", ""] + mrows
    out += ["", "### Notes", "",
            "- \"Dominated\" means another strategy, under the same budget cap, left no more "
            "residual in any category (the four observed VND kinds, the four conditional VND kinds, "
            "and the observed and conditional data-exposure item counts) and less in at least one.",
            f"- The cap is shared but spend is not matched: {under} of {total} strategy cells spend "
            "less than the cap (see the Spent column).",
            (f"- Blocked routes differ in count from blocked hops in {route_differs} of the "
             f"{route_cells} strategy cells where routes were measured"
             + (f" ({total - route_cells} of {total} cells: not measured)." if route_cells < total
                else ".")
             + f" In the no-control runs of the {route_scenarios} scenario(s) with measured routes, "
             f"{multi_route_hops} verified hop(s) have more than one route."
             if route_cells else
             "- Blocked routes vs blocked hops: not measured (route enumeration was suppressed in "
             "every cell)."),
            f"- With {n_sc} scenario(s) this is a pilot observation, not a general result."]
    return out


# --------------------------------------------------------------------------- #
# CLI: python -m minired.benchmark --config config/benchmark/r07_pilot.yaml   #
# --------------------------------------------------------------------------- #
def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="config/benchmark/r07_pilot.yaml")
    ap.add_argument("--out", default="docs/benchmarks/r07")
    args = ap.parse_args(argv)
    config = read_structured(_ROOT / args.config)
    doc = asyncio.run(run_benchmark(config))
    out = _ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
                                      encoding="utf-8")
    (out / "SUMMARY.md").write_text(render_summary(doc), encoding="utf-8")
    print(f"{doc['run_id']} -> {_rel(out / 'results.json')}, {_rel(out / 'SUMMARY.md')}")


if __name__ == "__main__":
    main()
