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
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Optional, Protocol

from pydantic import BaseModel, Field

from sandbox_target.app import controls as control_plane

from .attacks import ATTACKS
from .chain import ChainReport, chain_what_if, run_chain
from .config_loader import load_breach_profile, load_invariants, read_structured
from .contracts import ImpactKind
from .ecosystem import Ecosystem, load_ecosystem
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
    depends_on_modeled: bool = False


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
    # Copied into the results. Keys: ranking_inputs (list), sandbox_replay (str),
    # scenario_scoped (bool), evaluator_overlap (str).
    inputs: dict

    async def prioritise(self, ctx: ScenarioContext) -> Ranking: ...


SHARED_FINDINGS = ("shared no-control assessment findings: the hops the no-control chain run "
                   "verified (common scenario evidence, given to every arm)")


def _cheap_then_id(ctx: ScenarioContext, controls) -> list[str]:
    """Shared tie-break / tail order: lower effort first, then control id."""
    return sorted(controls, key=lambda c: (ctx.effort[c], c))


class SeverityStrategy:
    """Controls for findings the shared assessment verified first, then the rest. Within each
    group: highest severity of the invariant the control protects, then cheaper, then id."""

    name = "severity"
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
    """RedRadius as on main: ``chain.chain_what_if`` greedy order (most realized VND removed
    per effort point, by re-executing the chain). Controls it does not pick are appended
    cheapest first. Swap in the FR-09 verified ranking by registering another strategy."""

    name = "redradius-chain-whatif"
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
        chosen = [s.control for s in rep.greedy if s.control in ctx.controls]
        rationale = {s.control: f"removed {s.realized_removed_vnd} realized VND, effort={s.effort}"
                     for s in rep.greedy}
        tail = _cheap_then_id(ctx, [c for c in ctx.controls if c not in chosen])
        rationale.update({c: "removed no further realized VND (greedy stopped)" for c in tail})
        return Ranking(order=chosen + tail, rationale=rationale,
                       notes=["Realized VND here is observed + modeled paths (main, pre-FR-09)."])


class RedRadiusIsolatedWhatIfStrategy:
    """RedRadius single-control what-if on main (``whatif.what_if``): every primitive run
    on its own (no chaining, no breach profile), ranked by realized VND removed, then
    locked funds, then potential exposure. Shown to separate the cascade effect."""

    name = "redradius-whatif"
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


STRATEGIES: dict[str, type] = {
    s.name: s for s in (SeverityStrategy, GraphChokepointStrategy,
                        RedRadiusChainWhatIfStrategy, RedRadiusIsolatedWhatIfStrategy)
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


def verified_paths(rep: ChainReport) -> dict[str, str]:
    """Every verified attack path in one chain run, with its evidence class.

    A path is a sequence of verified hops that starts at an entry hop (one that needed only
    the breach profile's capabilities) and follows ``enabled_by`` links: each hop was enabled
    by capabilities the previous hop granted in that run. A path ends at any verified hop, so
    two routes into the same hop are two paths. Class ``conditional`` if any hop on it depends
    on a modeled propagation edge or any hop before the last granted through one; otherwise
    ``observed``. Keys are hop ids joined by ``>``."""
    hops = {h.playbook: h for h in rep.hops if h.playbook in set(rep.verified)}
    memo: dict[str, list[tuple[str, ...]]] = {}

    def ending_at(pid: str) -> list[tuple[str, ...]]:
        if pid not in memo:
            preds = [e for e in hops[pid].enabled_by if e in hops]
            memo[pid] = [(pid,)] if not preds else [p + (pid,) for e in preds for p in ending_at(e)]
        return memo[pid]

    out = {}
    for pid in hops:
        for path in ending_at(pid):
            conditional = (any(hops[p].depends_on_modeled for p in path)
                           or any(hops[p].grant_basis == "modeled" for p in path[:-1]))
            out[">".join(path)] = "conditional" if conditional else "observed"
    return dict(sorted(out.items()))


def exposure(rep: ChainReport) -> dict:
    """Observed and conditional (modeled-path) exposure, per category, never summed."""
    obs, mod = rep.observed_impact, rep.modeled_impact
    verified = set(rep.verified)
    return {
        "observed_vnd": {k: obs.totals_vnd.get(k, 0) for k in MONEY_KINDS},
        "conditional_vnd": {k: mod.totals_vnd.get(k, 0) for k in MONEY_KINDS},
        "observed_data_exposure_items": _data_items(obs),
        "conditional_data_exposure_items": _data_items(mod),
        "verified_hops": {
            "observed": sorted(h.playbook for h in rep.hops
                               if h.playbook in verified and not h.depends_on_modeled),
            "conditional": sorted(h.playbook for h in rep.hops
                                  if h.playbook in verified and h.depends_on_modeled),
        },
        "verified_paths": verified_paths(rep),
    }


def blocked(base: dict, res: dict) -> dict:
    """Hops and paths verified with no controls but not with the selection, per evidence
    class (the class each had with no controls)."""
    res_hops = set(res["verified_hops"]["observed"]) | set(res["verified_hops"]["conditional"])
    return {
        "hops_blocked": {cls: sorted(set(base["verified_hops"][cls]) - res_hops)
                         for cls in EVIDENCE_CLASSES},
        "paths_blocked": {cls: sorted(p for p, c in base["verified_paths"].items()
                                      if c == cls and p not in res["verified_paths"])
                          for cls in EVIDENCE_CLASSES},
    }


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
    controls = sorted(eco.controls) or sorted(control_plane.CONTROLS)
    return ScenarioContext(
        scenario_id=profile.id, profile_path=profile_path, ecosystem_path=ecosystem_path,
        ecosystem=eco, start_capabilities=list(profile.granted_scopes), controls=controls,
        effort={c: eco.effort(c) for c in controls},
        control_fixes={c: control_plane.CONTROLS[c]["playbook"] for c in controls},
        control_severity={c: sev.get(control_plane.CONTROLS[c]["invariant"], "info") for c in controls},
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
    names = strategy_names or config["strategies"]
    unknown = [n for n in names if n not in STRATEGIES]
    if unknown:
        raise ValueError(f"unknown strategy: {unknown}")
    budgets = sorted({int(b) for b in config["budgets"]})
    cfg_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]
    started = datetime.now(timezone.utc)
    run_id = f"R07-{cfg_hash}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    eco_path, inv_path = _ROOT / config["ecosystem"], _ROOT / config["invariants"]

    shared = build_context(_ROOT / config["scenarios"][0], eco_path, inv_path)
    scenarios = []
    for prof in config["scenarios"]:
        ctx = build_context(_ROOT / prof, eco_path, inv_path)
        with count_executions() as shared_runs:
            base = exposure(await assess_baseline(ctx))
        everything = exposure(await evaluate(ctx, ctx.controls))
        arms = []
        for name in names:
            strat = STRATEGIES[name]()
            private = ctx.model_copy(deep=True)          # a plug-in cannot alter shared inputs
            with count_executions() as counter:
                t0 = time.perf_counter()
                ranking = await strat.prioritise(private)
                seconds = time.perf_counter() - t0
            if sorted(ranking.order) != sorted(ctx.controls):
                raise ValueError(f"{name} must order exactly the shared control set")
            results = []
            for b in budgets:
                chosen = select_within_budget(ranking.order, ctx.effort, b)
                res = exposure(await evaluate(ctx, chosen))
                spent = sum(ctx.effort[c] for c in chosen)
                results.append({
                    "run_id": f"{run_id}/{ctx.scenario_id}/{name}/B{b}",
                    "budget_cap": b,
                    "selected_controls": chosen,
                    "effort_spent": spent,
                    "unspent": b - spent,
                    "residual": res,
                    **blocked(base, res),
                    "legitimate_flow_pass_rate": NOT_MEASURED,
                })
            arms.append({
                "strategy": name, "inputs": strat.inputs, "ranking": ranking.order,
                "rationale": ranking.rationale, "notes": ranking.notes,
                "re_executions": counter["n"],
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
            "isolation": "strategies run serially; each ranks on a deep copy of the scenario context, "
                         "and the budget rule and evaluator use the harness's own copy",
            "stochastic_components": "none: deterministic chain planner, no LLM, no random seed used",
        },
        "metric_definitions": {
            "residual.observed_vnd": "per impact category, from hops that need no modeled propagation edge",
            "residual.conditional_vnd": "per impact category, from hops that depend on a modeled "
                                        "(assumed) propagation edge; reported separately, never summed",
            "residual.*_data_exposure_items": "count of cross-tenant data exposures (no VND amount)",
            "verified_paths": "attack paths in the run: sequences of verified hops from an entry hop "
                              "(needs only the profile's capabilities) along enabled_by links, ending "
                              "at any verified hop; classed conditional if any hop on it depends on, "
                              "or any earlier hop grants through, a modeled edge",
            "paths_blocked": "verified paths with no controls that are not verified paths with the "
                             "selection, per evidence class (two routes into one hop count twice)",
            "hops_blocked": "hops verified with no controls that are not verified with the "
                            "selection, per evidence class (a hop-level proxy, not a path count)",
            "budget_cap / effort_spent / unspent": "the shared cap, the effort the selection actually "
                                                   "uses, and the difference",
            "re_executions": "primitive executions against the sandbox the strategy made to rank",
            "assessment_seconds": "wall-clock time of the strategy's ranking step (machine-dependent)",
            "legitimate_flow_pass_rate": "needs the FR-11 business-regression gate, not on main: "
                                         "not measured",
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
    "Unequal ranking evidence: the baselines rank on configuration plus the shared no-control "
    "findings; the RedRadius arms also replay the sandbox to measure candidate control sets. "
    "The chain arm replays with the same run_chain, oracle and extractors the evaluator uses, "
    "so it has measured some of the exact sets it is later scored on. Its advantage on residual "
    "realized VND is therefore partly by construction, and this pilot compares workflows with "
    "different evidence costs (re_executions, assessment_seconds), not strategies at equal "
    "ranking information. Whether sandbox measurements transfer to a real system is not tested.",
    "The isolated RedRadius arm ranks on all registered primitives with no breach profile or "
    "trust model, so its ordering is the same for every scenario.",
    "The RedRadius chain arm uses main's chain_what_if, which ranks by realized VND over observed "
    "AND modeled paths (FR-09 verified ranking is not on main). Its greedy optimises realized VND "
    "only, so locked funds, potential exposure and data exposure are not its objective.",
    "Legitimate-flow pass rate needs the FR-11 business-regression gate, which is not on main: "
    "not measured. No control here is a fully validated recommendation.",
    "The budget is a shared cap. Under the skip-and-continue rule some selections spend less "
    "than the cap; effort_spent is shown for every cell, so equal caps are not equal spend.",
    "Paths follow the enabled_by links the chain recorded in that run: a provider hop verified "
    "only after a hop it could have enabled is not counted as a route into it.",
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


def _pair(d: dict) -> str:
    return f"{len(d['observed'])} / {len(d['conditional'])}"


def _by_cap(arm: dict) -> dict[int, dict]:
    return {r["budget_cap"]: r for r in arm["results"]}


def render_summary(doc: dict) -> str:
    caps = doc["budget_caps"]
    lines = [
        "# R0.7 control-prioritisation benchmark: pilot results",
        "",
        f"Run `{doc['run_id']}` at commit `{doc['code_commit'][:12]}`, config hash "
        f"`{doc['config_hash']}`. Full data: `results.json`.",
        "",
        f"**Status: pilot.** {len(doc['scenarios'])} synthetic scenario(s) on one synthetic "
        "ecosystem. These figures "
        "describe this sandbox only; they do not show that any strategy is better in general.",
        "",
        "## Setup",
        "",
        f"- Control set (shared): {', '.join(doc['shared_conditions']['control_set'])}",
        f"- Effort points: {', '.join(f'{c}={v}' for c, v in doc['shared_conditions']['effort_points'].items())}",
        f"- Budget caps (effort points): {', '.join(str(b) for b in caps)}",
        f"- Budget rule: {doc['shared_conditions']['budget_rule']}",
        f"- Shared assessment: {doc['shared_conditions']['shared_assessment']}",
        f"- Evaluator and evidence policy: {doc['shared_conditions']['adjudication_policy']}",
        "- Legitimate-flow pass rate: **not measured** (needs FR-11).",
        "",
        "Amounts are VND observed in the synthetic sandbox. *Observed* and *conditional* "
        "(modeled-path) exposure are listed separately and never added together. Data exposure "
        "has no amount and is shown as an item count. Blocked hops and blocked paths are shown "
        "as observed / conditional.",
        "",
        "## What each strategy ranks on",
        "",
        "| Strategy | Ranking inputs | Sandbox replay to rank | Scenario-scoped | Overlap with the evaluator |",
        "|---|---|---|---|---|",
    ]
    for arm in doc["scenarios"][0]["strategies"]:
        inp = arm["inputs"]
        lines.append(f"| {arm['strategy']} | {'; '.join(inp.get('ranking_inputs', []))} | "
                     f"{inp.get('sandbox_replay', '')} | {inp.get('scenario_scoped', '')} | "
                     f"{inp.get('evaluator_overlap', '')} |")
    for sc in doc["scenarios"]:
        base = sc["baseline_no_controls"]
        lines += [
            "", f"## Scenario `{sc['scenario']}`", "",
            f"No controls: observed {_fmt(base, 'observed')}; conditional "
            f"{_fmt(base, 'conditional')}; verified hops {_pair(base['verified_hops'])}; verified "
            f"paths {sum(c == 'observed' for c in base['verified_paths'].values())} / "
            f"{sum(c == 'conditional' for c in base['verified_paths'].values())}. Shared "
            f"assessment: {sc['shared_assessment']['primitive_executions']} primitive executions.",
            "", "| Strategy | Re-executions to rank | Ranking time (s) | Ranking |", "|---|---|---|---|",
        ]
        for arm in sc["strategies"]:
            lines.append(f"| {arm['strategy']} | {arm['re_executions']} | "
                         f"{arm['assessment_seconds']} | {' > '.join(arm['ranking'])} |")
        lines += ["", "| Cap | Spent | Strategy | Selected | Residual observed | Residual conditional "
                      "| Hops blocked | Paths blocked | Legit-flow pass |",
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


def _findings(doc: dict) -> list[str]:
    """Plain counts computed from the results; no claim beyond them. Observed and
    conditional exposure are compared separately, never added together."""
    names = [a["strategy"] for a in doc["scenarios"][0]["strategies"]]
    cells = under = path_differs = 0
    lowest = {cls: {n: 0 for n in names} for cls in ("observed_vnd", "conditional_vnd")}
    dominated_by = {n: {m: 0 for m in names} for n in names}
    for sc in doc["scenarios"]:
        for b in doc["budget_caps"]:
            cells += 1
            cell = {a["strategy"]: _by_cap(a)[b] for a in sc["strategies"]}
            under += sum(r["unspent"] > 0 for r in cell.values())
            res = {n: r["residual"] for n, r in cell.items()}
            path_differs += sum(len(r["paths_blocked"][k]) != len(r["hops_blocked"][k])
                                for r in cell.values() for k in EVIDENCE_CLASSES) > 0
            for cls, counts in lowest.items():
                tot = {n: _realized(res[n][cls]) for n in names}
                best = min(tot.values())
                for n in names:
                    counts[n] += tot[n] == best
            for n in names:
                for m in names:
                    dominated_by[n][m] += m != n and _dominates(res[m], res[n])
    out = [f"Over {cells} scenario x budget-cap cells (ties count for every tied strategy). "
           "Realized VND = unauthorized_transfer + financial_loss, as main's what-if defines it.", "",
           "| Strategy | Lowest residual observed realized VND | Lowest residual conditional "
           "realized VND | Dominated in every category by |", "|---|---|---|---|"]
    for n in names:
        beaten = ", ".join(f"{m} ({k})" for m, k in dominated_by[n].items() if k) or "none"
        out.append(f"| {n} | {lowest['observed_vnd'][n]}/{cells} | "
                   f"{lowest['conditional_vnd'][n]}/{cells} | {beaten} |")
    out += ["", "\"Dominated\" means another strategy, under the same budget cap, left no more "
            "residual in any category (the four observed VND kinds, the four conditional VND kinds, "
            "and the observed and conditional data-exposure item counts) and less in at least one. "
            f"The cap is shared but spend is not matched: {under} of {cells * len(names)} "
            "strategy cells spend less than the cap (see the Spent column). With "
            f"{len(doc['scenarios'])} scenario(s) this is a pilot observation, not a general result.",
            "", f"Blocked paths differ from blocked hops in {path_differs} of {cells} cells. "
            + ("In this topology every verified hop has a single enabler, so the two counts "
               "coincide here; the path measure only diverges on converging routes (covered by a "
               "test fixture, not by these scenarios)." if path_differs == 0 else "")]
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
