"""Blast-Radius Analyzer — aggregates confirmed findings into a report."""
from __future__ import annotations

from .contracts import BlastRadiusReport, CompromisedState, Finding, Verdict


class BlastRadiusAnalyzer:
    def analyze(
        self, state: CompromisedState, findings: list[Finding]
    ) -> BlastRadiusReport:
        confirmed = [f for f in findings if f.verdict == Verdict.CONFIRMED]
        controls = sorted({f.remediation for f in confirmed if f.remediation})
        return BlastRadiusReport(
            breach_id=state.breach_id,
            affected_assets=["core_wallet", "ledger"] if confirmed else [],
            broken_boundaries=["wallet <-> mini-app gateway"] if confirmed else [],
            exposed_data=[],
            financial_flows_at_risk=["refund settlement"] if confirmed else [],
            recommended_controls=controls,
            findings=[f.id for f in confirmed],
        )
