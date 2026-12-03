"""Business-value benchmark of control-prioritisation strategies (roadmap R0.7, R1 §9.2).

Question: with the SAME control set, effort budget, initial state, scenario and evidence
policy, which prioritisation strategy leaves the least residual exposure?

Harness, per scenario (a breach profile run as a chain over the ecosystem trust model):

1. every strategy produces an ordering of the control set (``Strategy.prioritise``);
2. one shared rule, :func:`select_within_budget`, turns each ordering into the set of
   controls that fits the effort budget, identically for every strategy;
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


# --------------------------------------------------------------------------- #
# Inputs and the strategy interface                                            #
# --------------------------------------------------------------------------- #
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
    control_severity: dict[str, str]          # control -> severity of the invariant it protects


class Ranking(BaseModel):
    order: list[str]                          # every control in ctx.controls, best first
    rationale: dict[str, str] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class Strategy(Protocol):
    name: str
    inputs: list[str]                         # documented inputs, copied into the results

    async def prioritise(self, ctx: ScenarioContext) -> Ranking: ...


def _cheap_then_id(ctx: ScenarioContext, controls) -> list[str]:
    """Shared tie-break / tail order: lower effort first, then control id."""
    return sorted(controls, key=lambda c: (ctx.effort[c], c))


class SeverityStrategy:
    """Highest severity of the invariant a control protects first; then cheaper; then id."""

    name = "severity"
    inputs = ["control -> protected invariant (control plane metadata)",
              "invariant severity (config/invariants)", "control effort (ecosystem model)"]

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        order = sorted(ctx.controls, key=lambda c: (
            -SEVERITY_RANK.get(ctx.control_severity.get(c, "info"), 0), ctx.effort[c], c))
        return Ranking(order=order, rationale={c: f"severity={ctx.control_severity.get(c)}, "
                                                  f"effort={ctx.effort[c]}" for c in order})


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
    the static attack graph, cuts the most still-reachable primitives per effort point."""

    name = "graph-chokepoint"
    inputs = ["ecosystem trust model: requires/grants per primitive (all edges, observed and modeled)",
              "breach profile start capabilities", "control -> primitive it fixes (control plane metadata)",
              "control effort (ecosystem model)"]

    async def prioritise(self, ctx: ScenarioContext) -> Ranking:
        fixes = {c: control_plane.CONTROLS[c]["playbook"] for c in ctx.controls}
        chosen: list[str] = []
        rationale: dict[str, str] = {}
        while True:
            removed = {fixes[c] for c in chosen}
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


class RedRadiusChainWhatIfStrategy:
    """RedRadius as on main: ``chain.chain_what_if`` greedy order (most realized VND removed
    per effort point, by re-executing the chain). Controls it does not pick are appended
    cheapest first. Swap in the FR-09 verified ranking by registering another strategy."""

    name = "redradius-chain-whatif"
    inputs = ["ecosystem trust model", "breach profile start capabilities", "control effort",
              "counterfactual re-execution in the synthetic sandbox (oracle verdicts + observed "
              "financial impact), as main's chain_what_if does"]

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
    inputs = ["control -> primitive it fixes (control plane metadata)",
              "counterfactual re-execution of each primitive in isolation in the synthetic sandbox"]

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
    control if it still fits the remaining effort budget; otherwise skip it and go on."""
    picked, spent = [], 0
    for c in order:
        if spent + effort[c] <= budget:
            picked.append(c)
            spent += effort[c]
    return picked


@contextmanager
def count_executions() -> Iterator[dict]:
    """Count primitive executions against the sandbox (every ``ATTACKS[pb](proxy)`` call)."""
    counter = {"n": 0}
    original = dict(ATTACKS)

    def wrap(fn):
        async def counted(*a, **kw):
            counter["n"] += 1
            return await fn(*a, **kw)
        return counted

    ATTACKS.update({k: wrap(v) for k, v in original.items()})
    try:
        yield counter
    finally:
        ATTACKS.update(original)


def _nonzero(totals: dict[str, int]) -> dict[str, int]:
    return {k: v for k, v in totals.items() if v}


def _data_items(impact) -> int:
    return sum(1 for i in impact.items if i.kind == ImpactKind.DATA_EXPOSURE)


def exposure(rep: ChainReport) -> dict:
    """Observed and conditional (modeled-path) exposure, per category, never summed."""
    obs, mod = rep.observed_impact, rep.modeled_impact
    return {
        "observed_vnd": {k.value: obs.totals_vnd.get(k.value, 0) for k in ImpactKind
                         if k != ImpactKind.DATA_EXPOSURE},
        "conditional_vnd": {k.value: mod.totals_vnd.get(k.value, 0) for k in ImpactKind
                            if k != ImpactKind.DATA_EXPOSURE},
        "observed_data_exposure_items": _data_items(obs),
        "conditional_data_exposure_items": _data_items(mod),
        "verified_hops": sorted(rep.verified),
    }


async def evaluate(ctx: ScenarioContext, controls: list[str]) -> ChainReport:
    """The shared evaluator: re-run the chain with exactly ``controls`` enabled."""
    profile = load_breach_profile(ctx.profile_path)
    return await run_chain(ctx.ecosystem, ctx.start_capabilities, breach_id=profile.id,
                           control_ids=controls)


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
        control_severity={c: sev.get(control_plane.CONTROLS[c]["invariant"], "info") for c in controls},
    )


def _git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=_ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


async def run_benchmark(config: dict, strategy_names: Optional[list[str]] = None) -> dict:
    """Run every strategy on every scenario at every budget; return the results document."""
    names = strategy_names or config["strategies"]
    unknown = [n for n in names if n not in STRATEGIES]
    if unknown:
        raise ValueError(f"unknown strategy: {unknown}")
    budgets = sorted(int(b) for b in config["budgets"])
    cfg_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]
    started = datetime.now(timezone.utc)
    run_id = f"R07-{cfg_hash}-{started.strftime('%Y%m%dT%H%M%SZ')}"
    eco_path, inv_path = _ROOT / config["ecosystem"], _ROOT / config["invariants"]

    shared = build_context(_ROOT / config["scenarios"][0], eco_path, inv_path)
    scenarios = []
    for prof in config["scenarios"]:
        ctx = build_context(_ROOT / prof, eco_path, inv_path)
        base = exposure(await evaluate(ctx, []))
        everything = exposure(await evaluate(ctx, ctx.controls))
        arms = []
        for name in names:
            strat = STRATEGIES[name]()
            with count_executions() as counter:
                t0 = time.perf_counter()
                ranking = await strat.prioritise(ctx)
                seconds = time.perf_counter() - t0
            if sorted(ranking.order) != sorted(ctx.controls):
                raise ValueError(f"{name} must order exactly the shared control set")
            results = []
            for b in budgets:
                chosen = select_within_budget(ranking.order, ctx.effort, b)
                res = exposure(await evaluate(ctx, chosen))
                results.append({
                    "run_id": f"{run_id}/{ctx.scenario_id}/{name}/B{b}",
                    "budget": b,
                    "selected_controls": chosen,
                    "effort_spent": sum(ctx.effort[c] for c in chosen),
                    "residual": res,
                    "paths_blocked": sorted(set(base["verified_hops"]) - set(res["verified_hops"])),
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
        "shared_conditions": {
            "control_set": shared.controls,
            "effort_points": shared.effort,
            "budget_rule": "walk the strategy's ordering; take a control if it fits the remaining "
                           "budget, otherwise skip it and continue (select_within_budget)",
            "initial_state": "sandbox reset once per chain run; no control enabled except the selection",
            "evaluator": "the same chain re-execution with the selected controls; Policy Oracle "
                         "verdicts + observed financial impact (evidence policy shared by all arms)",
            "stochastic_components": "none: deterministic chain planner, no LLM, no random seed used",
        },
        "metric_definitions": {
            "residual.observed_vnd": "per impact category, from hops reached only through observed edges",
            "residual.conditional_vnd": "per impact category, from hops that depend on a modeled "
                                        "(assumed) propagation edge; reported separately, never summed",
            "paths_blocked": "hops verified with no controls that are not verified with the selection",
            "re_executions": "primitive executions against the sandbox the strategy made to rank",
            "assessment_seconds": "wall-clock time of the strategy's ranking step (machine-dependent)",
            "legitimate_flow_pass_rate": "needs the FR-11 business-regression gate, not on main: "
                                         "not measured",
        },
        "scenarios": scenarios,
        "limitations": LIMITATIONS,
    }


LIMITATIONS = [
    "Pilot: 2 synthetic scenarios (breach profiles) on one synthetic ecosystem with seeded "
    "vulnerabilities. No claim of general or market-wide superiority follows from it.",
    "Each control fixes exactly one seeded vulnerability, so the control set is small (9) and "
    "the budget sweep is coarse.",
    "The RedRadius arms measure in the same deterministic sandbox and with the same oracle the "
    "evaluator uses. Their advantage on residual realized VND is therefore partly by construction; "
    "the price is shown as re_executions and assessment_seconds. Whether sandbox measurements "
    "transfer to a real system is not tested here.",
    "The RedRadius chain arm uses main's chain_what_if, which ranks by realized VND over observed "
    "AND modeled paths (FR-09 verified ranking is not on main). Its greedy optimises realized VND "
    "only, so locked funds and potential exposure are not its objective.",
    "Legitimate-flow pass rate needs the FR-11 business-regression gate, which is not on main: "
    "not measured. No control here is a fully validated recommendation.",
    "Data exposure carries no VND amount; it is reported as an item count.",
    "Severity comes from the example invariants file; the graph baseline uses the static trust "
    "model and treats every edge as exploitable.",
    "assessment_seconds is wall-clock on one machine and not deterministic; all other figures "
    "are deterministic for a given commit and config.",
]


# --------------------------------------------------------------------------- #
# Markdown summary                                                              #
# --------------------------------------------------------------------------- #
def _realized(vnd: dict) -> int:
    return sum(vnd.get(k, 0) for k in REALIZED)


def _dominates(a: dict, b: dict) -> bool:
    """a is no worse than b in every observed and conditional category, better in one."""
    va = list(a["observed_vnd"].values()) + list(a["conditional_vnd"].values())
    vb = list(b["observed_vnd"].values()) + list(b["conditional_vnd"].values())
    return all(x <= y for x, y in zip(va, vb)) and any(x < y for x, y in zip(va, vb))


def _fmt(vnd: dict) -> str:
    nz = _nonzero(vnd)
    return ", ".join(f"{k} {v:,}".replace(",", ".") for k, v in nz.items()) if nz else "0"


def render_summary(doc: dict) -> str:
    lines = [
        "# R0.7 control-prioritisation benchmark: pilot results",
        "",
        f"Run `{doc['run_id']}` at commit `{doc['code_commit'][:12]}`, config hash "
        f"`{doc['config_hash']}`. Full data: `results.json`.",
        "",
        "**Status: pilot.** Two synthetic scenarios on one synthetic ecosystem. These figures "
        "describe this sandbox only; they do not show that any strategy is better in general.",
        "",
        "## Setup",
        "",
        f"- Control set (shared): {', '.join(doc['shared_conditions']['control_set'])}",
        f"- Effort points: {', '.join(f'{c}={v}' for c, v in doc['shared_conditions']['effort_points'].items())}",
        f"- Budgets (effort points): {', '.join(str(b) for b in doc['config']['budgets'])}",
        f"- Budget rule: {doc['shared_conditions']['budget_rule']}",
        f"- Evaluator: {doc['shared_conditions']['evaluator']}",
        "- Legitimate-flow pass rate: **not measured** (needs FR-11).",
        "",
        "Amounts are VND observed in the synthetic sandbox. *Observed* and *conditional* "
        "(modeled-path) exposure are listed separately and never added together.",
    ]
    for sc in doc["scenarios"]:
        base = sc["baseline_no_controls"]
        lines += [
            "", f"## Scenario `{sc['scenario']}`", "",
            f"No controls: observed {_fmt(base['observed_vnd'])}; conditional "
            f"{_fmt(base['conditional_vnd'])}; {len(base['verified_hops'])} verified hops.",
            "", "| Strategy | Re-executions | Ranking time (s) | Ranking |", "|---|---|---|---|",
        ]
        for arm in sc["strategies"]:
            lines.append(f"| {arm['strategy']} | {arm['re_executions']} | "
                         f"{arm['assessment_seconds']} | {' > '.join(arm['ranking'])} |")
        lines += ["", "| Budget | Strategy | Selected | Residual observed | Residual conditional "
                      "| Paths blocked | Legit-flow pass |", "|---|---|---|---|---|---|---|"]
        for i, b in enumerate(doc["config"]["budgets"]):
            for arm in sc["strategies"]:
                r = arm["results"][i]
                lines.append(
                    f"| {b} | {arm['strategy']} | {', '.join(r['selected_controls']) or '-'} | "
                    f"{_fmt(r['residual']['observed_vnd'])} | {_fmt(r['residual']['conditional_vnd'])} | "
                    f"{len(r['paths_blocked'])} | {r['legitimate_flow_pass_rate']} |")
    lines += ["", "## What the data shows", ""] + _findings(doc) + [
        "", "## Limitations", ""] + [f"- {x}" for x in doc["limitations"]] + [""]
    return "\n".join(lines)


def _findings(doc: dict) -> list[str]:
    """Plain counts computed from the results; no claim beyond them. Observed and
    conditional exposure are compared separately, never added together."""
    names = [a["strategy"] for a in doc["scenarios"][0]["strategies"]]
    cells = 0
    lowest = {cls: {n: 0 for n in names} for cls in ("observed_vnd", "conditional_vnd")}
    dominated_by = {n: {m: 0 for m in names} for n in names}
    for sc in doc["scenarios"]:
        for i, _ in enumerate(doc["config"]["budgets"]):
            cells += 1
            res = {a["strategy"]: a["results"][i]["residual"] for a in sc["strategies"]}
            for cls, counts in lowest.items():
                tot = {n: _realized(res[n][cls]) for n in names}
                best = min(tot.values())
                for n in names:
                    counts[n] += tot[n] == best
            for n in names:
                for m in names:
                    dominated_by[n][m] += m != n and _dominates(res[m], res[n])
    out = [f"Over {cells} scenario x budget cells (ties count for every tied strategy). "
           "Realized VND = unauthorized_transfer + financial_loss, as main's what-if defines it.", "",
           "| Strategy | Lowest residual observed realized VND | Lowest residual conditional "
           "realized VND | Dominated in every category by |", "|---|---|---|---|"]
    for n in names:
        beaten = ", ".join(f"{m} ({k})" for m, k in dominated_by[n].items() if k) or "none"
        out.append(f"| {n} | {lowest['observed_vnd'][n]}/{cells} | "
                   f"{lowest['conditional_vnd'][n]}/{cells} | {beaten} |")
    out += ["", "\"Dominated\" means another strategy left no more exposure in any observed or "
            "conditional category and less in at least one, at the same budget. With two scenarios "
            "this is a pilot observation, not a general result."]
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
