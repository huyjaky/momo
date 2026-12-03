"""MiniRed CLI.  Run a campaign:

    python -m minired.cli run config/campaigns/refund_race.yaml
"""
from __future__ import annotations

from pathlib import Path

import typer

from .config_loader import read_structured
from .contracts import CampaignConfig, Verdict
from .orchestrator import CampaignOrchestrator

app = typer.Typer(help="MiniRed — scenario-agnostic AI red-team platform.")


@app.callback()
def _main() -> None:
    """Keep subcommand style even with a single command."""


@app.command()
def run(campaign: str, root: str = "."):
    """Run a campaign config end-to-end and print the finding."""
    cfg = CampaignConfig.model_validate(read_structured(campaign))
    state = CampaignOrchestrator().run(cfg, root=Path(root))
    for f in state.findings:
        typer.echo(f"[{f.verdict.value}] {f.title}  (sev={f.severity.value}, invariant={f.invariant_violated})")
        if f.financial_impact:
            from .financial import fmt_vnd

            for kind, vnd in f.financial_impact.totals_vnd.items():
                if vnd:
                    typer.echo(f"    {kind}: {fmt_vnd(vnd)}  (observed in sandbox)")
            for cat, names in f.financial_impact.affected.items():
                typer.echo(f"    affected {cat}: {', '.join(names)}")
    typer.echo(f"total={len(state.findings)}  artifacts -> {Path(root) / 'artifacts' / cfg.name}")
    if any(f.verdict == Verdict.FAILED for f in state.findings):
        raise typer.Exit(code=1)


@app.command()
def whatif(
    playbooks: str = typer.Option("", help="Comma-separated primitives (default: all), e.g. P1,P6,P9."),
    controls: str = typer.Option("", help="Comma-separated control ids (default: those fixing the scenario)."),
    root: str = ".",
):
    """Baseline exposure, then re-run the scenario once per security control (verified what-if)."""
    import asyncio

    from .financial import fmt_vnd
    from .whatif import what_if

    pbs = [p.strip() for p in playbooks.split(",") if p.strip()] or None
    ctl = [c.strip() for c in controls.split(",") if c.strip()] or None
    rep = asyncio.run(what_if(pbs, ctl))

    def line(totals: dict[str, int]) -> str:
        return ", ".join(f"{k}={fmt_vnd(v)}" for k, v in totals.items() if v) or "none"

    typer.echo(f"Scenario: {', '.join(rep.scenario)}  (synthetic sandbox; amounts observed, not production)")
    typer.echo(f"Baseline: {len(rep.baseline.confirmed)}/{len(rep.scenario)} primitives confirmed | "
               f"{line(rep.baseline.impact.totals_vnd)}")
    typer.echo("Control ranking (each control alone, scenario re-executed):")
    for i, c in enumerate(rep.controls, 1):
        removed = {k: v for k, v in c.reduction_vnd.items() if v}
        typer.echo(f"  {i}. {c.control:<24} fixes {c.fixes_playbook}  removed: {line(removed)}"
                   f"  | paths blocked: {', '.join(c.paths_blocked) or '-'}")
    typer.echo(f"Residual with all {len(rep.controls)} controls: "
               f"{len(rep.combined.confirmed)} confirmed | {line(rep.combined.impact.totals_vnd)}")

    out = Path(root) / "artifacts" / "whatif"
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"artifacts -> {out / 'report.json'}")


_ECO = "config/ecosystem/superapp.yaml"


@app.command()
def chain(
    profile: str = typer.Argument(..., help="Path to a breach_profile YAML."),
    ecosystem: str = typer.Option(_ECO, help="Ecosystem trust model YAML."),
    planner: str = typer.Option("deterministic", help="Hop planner: 'deterministic' or 'llm' "
                                "(LLM proposes the order; the oracle still verifies each hop)."),
    root: str = ".",
):
    """Chained cross-system assessment: propagate one compromise, verify each hop."""
    import asyncio

    from .chain import CONDITIONAL_SCOPE, SCOPE_CAVEAT, run_chain_from_profile
    from .financial import fmt_vnd

    rep = asyncio.run(run_chain_from_profile(Path(root) / profile, Path(root) / ecosystem,
                                             planner=planner))
    typer.echo(f"planner: {rep.planner}")

    def money(totals: dict) -> str:
        return ", ".join(f"{k}={fmt_vnd(v)}" for k, v in totals.items() if v) or "none"

    typer.echo(f"Breach: {rep.breach_id}   verified hops: {', '.join(rep.verified) or '-'}")
    for h in rep.hops:
        flag = " [modeled path]" if h.depends_on_modeled else ""
        by = f"  <- {', '.join(h.enabled_by)}" if h.enabled_by else ""
        gr = f"  grants {', '.join(h.granted)}" if h.granted else ""
        why = f"  ({h.reason})" if h.reason else ""
        typer.echo(f"  [{h.status:11}] {h.playbook} {h.boundary}{by}{gr}{flag}{why}")
    # AC-EV-03: missing evidence is "unverified", never "none" or a complete total. Each line
    # follows its own class's evidence (an observed-path gap also leaves the modeled line open).
    gap = f"unverified: no evidence for {', '.join(rep.missing_evidence)}"

    def shown(totals: dict, evidence: str) -> str:
        if evidence == "complete":
            return money(totals)
        got = ", ".join(f"{k}={fmt_vnd(v)}" for k, v in totals.items() if v)
        return f"measured subtotal {got} ({gap})" if got else f"no money measured ({gap})"

    typer.echo(f"observed-path impact: {shown(rep.observed_impact.totals_vnd, rep.exposure['verified_evidence'])}")
    typer.echo(f"modeled-path impact:  {shown(rep.modeled_impact.totals_vnd, rep.exposure['conditional_evidence'])}"
               "  (assumed propagation)")
    typer.echo(f"  {CONDITIONAL_SCOPE}")
    typer.echo(f"blocked / unreachable hold {SCOPE_CAVEAT} only")
    for cat, names in rep.affected.items():
        typer.echo(f"affected {cat}: {', '.join(names)}")

    out = Path(root) / "artifacts" / "chain"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{rep.breach_id}.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"artifacts -> {out / (rep.breach_id + '.json')}")


@app.command("chain-whatif")
def chain_whatif(
    profile: str = typer.Argument(..., help="Path to a breach_profile YAML."),
    ecosystem: str = typer.Option(_ECO, help="Ecosystem trust model YAML."),
    root: str = ".",
):
    """Verified and conditional remediation rankings on the chained scenario (cascade- and effort-aware)."""
    import asyncio

    from .chain import CONDITIONAL_SCOPE, SCOPE_CAVEAT, chain_what_if
    from .financial import fmt_vnd

    rep = asyncio.run(chain_what_if(Path(root) / profile, Path(root) / ecosystem))

    def fig(e: dict, key: str) -> str:
        # AC-EV-03: with insufficient evidence a total is "unverified", never a bare zero.
        if e[key] is None:
            missing = sorted(set(e["unverified_hops"]) | set(e["evidence_gap_hops"]))
            sub = e[key.replace("_realized_", "_measured_")]
            got = f"measured subtotal {fmt_vnd(sub)}" if sub else "no money measured"
            return f"unverified ({got}; no evidence for {', '.join(missing)})"
        return fmt_vnd(e[key])

    def run_assumptions(e: dict, indent: str) -> None:
        # AC-EV-02: each displayed run lists ITS assumptions and the paths they affect there.
        amap = e.get("assumptions") or {}
        if amap:
            typer.echo(f"{indent}assumptions in this run: " + "; ".join(
                f"{aid} -> {', '.join(a['affects']) or '-'}" for aid, a in amap.items()))

    b = rep.baseline
    typer.echo(f"Breach: {rep.breach_id}")
    typer.echo(f"Baseline: {b['verified_hops']} verified hops | verified (observed-path) realized "
               f"{fig(b, 'verified_realized_vnd')} | conditional (modeled-path) realized "
               f"{fig(b, 'conditional_realized_vnd')}  [never summed]")
    run_assumptions(b, "  ")
    for kind, title, steps in (
            ("verified", "Verified Exposure Ranking (default, observed paths only)", rep.verified_ranking),
            ("conditional", "Conditional Exposure Ranking (modeled paths; holds only if the assumptions hold)",
             rep.conditional_ranking)):
        incomplete = rep.ranking_evidence.get(kind) == "incomplete"
        typer.echo(f"{title}{' [INCOMPLETE: evidence missing]' if incomplete else ''}:")
        if not steps:
            typer.echo("  (incomplete: no control reduced the measured exposure; this is not a complete result)"
                       if incomplete else "  (no control reduces this exposure)")
        cum = 0
        for i, s in enumerate(steps, 1):
            cum += s.effort
            extra = f"  assumes: {', '.join(s.assumptions)}" if s.assumptions else ""
            amount = (f"measured delta {fmt_vnd(s.removed_vnd)} (incomplete evidence)"
                      if s.evidence != "complete" else f"removes {fmt_vnd(s.removed_vnd)}")
            typer.echo(f"  {i}. {s.control:<24} effort={s.effort} (cum {cum})  "
                       f"{amount}  blocks: {', '.join(s.hops_blocked) or '-'}{extra}")
            run_assumptions(s.residual, "       ")
            for m in s.reclassified:
                typer.echo(f"       reclassified {m['hop']}: {m['from']} -> {m['to']} "
                           f"({fmt_vnd(m['vnd'])}, not credited)")
    for x in rep.rejected:
        typer.echo(f"Rejected (business regression): {x.control} - {x.reason}")
    typer.echo(f"Combined regression with recommended set: {'pass' if rep.combined_regression_passed else 'FAIL'}")
    if rep.unmeasured_controls:
        typer.echo(f"Not measurable (re-run lacked evidence): {', '.join(rep.unmeasured_controls)}")
    r = rep.residual_all
    typer.echo(f"Residual with all controls: verified {fig(r, 'verified_realized_vnd')}, "
               f"conditional {fig(r, 'conditional_realized_vnd')}, {r['verified_hops']} verified hops "
               f"({SCOPE_CAVEAT})")
    run_assumptions(r, "  ")
    typer.echo(CONDITIONAL_SCOPE)
    # Legend: what each assumption means (affected paths are per run, listed above).
    legend: dict[str, str] = {}
    for e in [b, r] + [s.residual for s in rep.verified_ranking + rep.conditional_ranking]:
        for aid, a in (e.get("assumptions") or {}).items():
            legend.setdefault(aid, a["rationale"])
    if legend:
        typer.echo("Assumptions:")
        for aid, why in sorted(legend.items()):
            typer.echo(f"  {aid}: {why}")

    out = Path(root) / "artifacts" / "chain"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{rep.breach_id}-whatif.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"artifacts -> {out / (rep.breach_id + '-whatif.json')}")


_CTX = "config/ecosystem/context/superapp_ops_notes.md"


@app.command("ecosystem-reason")
def ecosystem_reason(
    context: str = typer.Option(_CTX, help="Free-text ecosystem context document."),
    truth: str = typer.Option(_CTX.replace(".md", ".truth.yaml"), help="Held-out truth (scoring only)."),
    ecosystem: str = typer.Option(_ECO, help="Ecosystem trust model YAML."),
    no_llm: bool = typer.Option(False, help="Run the deterministic baselines only."),
    root: str = ".",
):
    """LLM proposes trust edges with source quotes; code validates; scored vs baselines."""
    from .ecosystem import load_ecosystem
    from .ecosystem_reasoner import reason

    rep = reason(load_ecosystem(Path(root) / ecosystem), Path(root) / context, Path(root) / truth,
                 use_llm=not no_llm)
    for r in rep.results:
        if not r.available:
            typer.echo(f"[{r.proposer}] unavailable: {r.note}")
            continue
        m = r.metrics
        typer.echo(f"[{r.proposer}] precision {m.precision} recall {m.recall} f1 {m.f1} "
                   f"(accepted {len(r.accepted)}, rejected {len(r.rejected)})")
        for e in r.accepted:
            typer.echo(f"    {e.primitive} -> {e.grant}  [{e.status}]")
        for x in r.rejected:
            typer.echo(f"    REJECTED {x.proposal.primitive} {x.proposal.grants}: {x.reason}")
    out = Path(root) / "artifacts" / "ecosystem"
    out.mkdir(parents=True, exist_ok=True)
    (out / "reasoning.json").write_text(rep.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(f"Edges are hypotheses until a human approves them. artifacts -> {out / 'reasoning.json'}")


@app.command()
def dashboard(
    port: int = typer.Option(8050, envvar="MINIRED_DASHBOARD_PORT", help="Port to serve on."),
):
    """Launch the campaign dashboard web UI (http://127.0.0.1:PORT)."""
    import uvicorn  # heavy deps imported here so `run` stays light

    from dashboard.app import app as dash_app

    typer.echo(f"MiniRed dashboard -> http://127.0.0.1:{port}")
    uvicorn.run(dash_app, host="127.0.0.1", port=port)


sentinel_app = typer.Typer(help="Closed purple-team loop: detect -> exploit -> raise -> retest.")
app.add_typer(sentinel_app, name="sentinel")


@sentinel_app.command("run")
def sentinel_run(playbook: str, root: str = "."):
    """Detect + exploit + raise one case (e.g. P6); print the loop status + finding id."""
    import asyncio  # heavy deps imported here so `run` stays light

    from .sentinel import Sentinel

    finding = asyncio.run(Sentinel(root=root).run_case(playbook))
    typer.echo(
        f"[{finding.status}] {finding.playbook} invariant={finding.invariant} "
        f"id={finding.id}  (exploit={finding.exploit_trace.get('method_used', '-')})"
    )
    typer.echo(f"remediation: {finding.remediation}")


@sentinel_app.command("retest")
def sentinel_retest(finding_id: str, root: str = "."):
    """Re-run the deterministic playbook + oracle on the CURRENT code; print PASS / NOT-FIXED."""
    import asyncio

    from .sentinel import RETEST_PASS, Sentinel

    sent = Sentinel(root=root)
    finding = sent.load(finding_id)
    status = asyncio.run(sent.retest(finding))
    label = "PASS (fixed)" if status == RETEST_PASS else "NOT-FIXED (chua)"
    typer.echo(f"[{status}] {label}  {finding.playbook} {finding.invariant}")


if __name__ == "__main__":
    app()
