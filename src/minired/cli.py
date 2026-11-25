"""MiniRed CLI.  Run a campaign:

    python -m minired.cli run config/campaigns/refund_race.yaml
"""
from __future__ import annotations

from pathlib import Path

import typer

from .config_loader import read_structured
from .contracts import CampaignConfig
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
    f = state.findings[0]
    typer.echo(f"[{f.verdict.value}] {f.title}  (sev={f.severity.value}, invariant={f.invariant_violated})")
    typer.echo(f"hops={state.steps}  artifacts -> {Path(root) / 'artifacts' / cfg.name}")


if __name__ == "__main__":
    app()
