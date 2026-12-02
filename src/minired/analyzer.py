"""Financial Blast-Radius Analyzer — aggregates confirmed findings into a report.

Everything is derived from the findings themselves (no literals): broken boundaries
from each finding's attack path, affected assets and exposed data from its observed
:class:`~minired.contracts.FinancialImpact`. Impact items are merged with the same
dedupe rule as ``minired.financial.summarize`` so two findings that hit one asset
count it once, and the impact kinds stay separate totals.
"""
from __future__ import annotations

from .contracts import (
    BlastRadiusReport,
    CompromisedState,
    Finding,
    ImpactKind,
    Verdict,
)
from .financial import prefixed, summarize

_MONEY_FLOW = {
    ImpactKind.UNAUTHORIZED_TRANSFER.value: "unauthorized transfer",
    ImpactKind.FINANCIAL_LOSS.value: "revenue / unfunded credit",
    ImpactKind.LOCKED_FUNDS.value: "fund availability",
    ImpactKind.POTENTIAL_EXPOSURE.value: "unauthorized capability (not executed)",
}


class BlastRadiusAnalyzer:
    def analyze(
        self, state: CompromisedState, findings: list[Finding]
    ) -> BlastRadiusReport:
        confirmed = [f for f in findings if f.verdict == Verdict.CONFIRMED]
        items = []
        for f in confirmed:
            if f.financial_impact:
                # Findings from separate runs may reuse sandbox ids (ord_1 after a reset).
                items += prefixed(f.financial_impact, f.attack_path_id or f.id)
        impact = summarize(items)

        assets = sorted({f"{cat}:{name}" for cat, names in impact.affected.items()
                         for name in names if cat != "tenants"})
        exposed = sorted(i.detail for i in impact.items if i.kind == ImpactKind.DATA_EXPOSURE)
        flows = [label for kind, label in _MONEY_FLOW.items() if impact.totals_vnd.get(kind)]
        return BlastRadiusReport(
            breach_id=state.breach_id,
            affected_assets=assets,
            broken_boundaries=sorted({b for f in confirmed for b in f.boundaries_crossed}),
            exposed_data=exposed,
            financial_flows_at_risk=flows,
            recommended_controls=sorted({f.remediation for f in confirmed if f.remediation}),
            findings=[f.id for f in confirmed],
            financial_impact=impact,
        )
