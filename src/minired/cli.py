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
    typer.echo(f"total={len(state.findings)}  artifacts -> {Path(root) / 'artifacts' / cfg.name}")
    if any(f.verdict == Verdict.FAILED for f in state.findings):
        raise typer.Exit(code=1)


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
