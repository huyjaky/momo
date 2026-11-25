"""Deterministic PoC Verifier — adjudicates with code (not an LLM) and packages
the reproducible cURL. CONFIRMED only when an invariant is provably broken.
"""
from __future__ import annotations

from .contracts import AttackPath, Finding, PolicyVerdict, Severity, Verdict
from .planner import Plan
from .proxy import to_curl


class PoCVerifier:
    def verify(self, path: AttackPath, verdicts: list[PolicyVerdict], plan: Plan) -> Finding:
        broken = [v for v in verdicts if v.violated]
        confirmed = bool(broken)
        return Finding(
            id=f"F-{plan.playbook}-{path.id}",
            title=plan.title,
            category=plan.playbook,
            severity=Severity.CRITICAL if confirmed else Severity.INFO,
            verdict=Verdict.CONFIRMED if confirmed else Verdict.FAILED,
            cwe=plan.cwe,
            invariant_violated=broken[0].invariant_id if broken else None,
            attack_path_id=path.id,
            poc_curl=[to_curl(h) for h in path.hops],
            evidence={"verdicts": [v.model_dump() for v in verdicts]},
            remediation=plan.remediation,
        )
