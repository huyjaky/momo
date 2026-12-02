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
