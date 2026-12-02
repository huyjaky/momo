"""Deterministic PoC Verifier — adjudicates with code (not an LLM) and packages
the reproducible cURL. CONFIRMED only when an invariant is provably broken.
"""
from __future__ import annotations

from typing import Optional

from .contracts import AttackPath, FinancialImpact, Finding, Invariant, PolicyVerdict, Severity, Verdict
from .planner import Plan
from .proxy import to_curl


class PoCVerifier:
    def verify(
        self,
        path: AttackPath,
        verdicts: list[PolicyVerdict],
        plan: Plan,
        impact: Optional[FinancialImpact] = None,
        invariants: Optional[list[Invariant]] = None,
    ) -> Finding:
        broken = [v for v in verdicts if v.violated]
        confirmed = bool(broken)
        # Attribute to a violated invariant the plan actually targeted (hardens against
        # two checks firing); fall back to the first violated in invariants-file order.
        chosen = next((v for v in broken if v.invariant_id in plan.targets), None) or (
            broken[0] if broken else None
        )
        severity = Severity.INFO
        if chosen:  # the violated invariant's declared severity (invariants.yaml)
            severity = next((i.severity for i in invariants or [] if i.id == chosen.invariant_id),
                            Severity.CRITICAL)
        return Finding(
            id=f"F-{plan.playbook}-{path.id}",
            title=plan.title,
            category=plan.playbook,
            severity=severity,
            verdict=Verdict.CONFIRMED if confirmed else Verdict.FAILED,
            cwe=plan.cwe,
            invariant_violated=chosen.invariant_id if chosen else None,
            attack_path_id=path.id,
            poc_curl=[to_curl(h) for h in path.hops],
            evidence={"verdicts": [v.model_dump() for v in verdicts]},
            remediation=plan.remediation,
            boundaries_crossed=list(path.boundaries_crossed),
            financial_impact=impact if confirmed else None,
        )
