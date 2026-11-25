"""Policy Oracle — evaluates invariants against observed target state.

shortcut: concrete checks keyed by invariant id (enough for the MVP campaign).
A general evaluator over Invariant.rule is the upgrade; keep this the single
place that maps an invariant to its check.
"""
from __future__ import annotations

from .contracts import Invariant, PolicyVerdict


class PolicyOracle:
    def evaluate(
        self, invariants: list[Invariant], before: dict, after: dict
    ) -> list[PolicyVerdict]:
        out: list[PolicyVerdict] = []
        for inv in invariants:
            if inv.id == "INV-REFUND-LE-PAID":
                bad = {
                    oid: o
                    for oid, o in after.get("orders", {}).items()
                    if o["refunded_total"] > o["paid"]
                }
                out.append(
                    PolicyVerdict(
                        invariant_id=inv.id,
                        violated=bool(bad),
                        evidence={
                            "offending_orders": bad,
                            "wallet_before": before.get("wallet"),
                            "wallet_after": after.get("wallet"),
                        },
                    )
                )
            elif inv.id == "INV-LEDGER-ZERO":
                s = sum(e["amount"] for e in after.get("ledger", []))
                out.append(
                    PolicyVerdict(invariant_id=inv.id, violated=(s != 0),
                                  evidence={"ledger_sum": s})
                )
            # else: invariant not applicable to this campaign (add a check to cover it).
        return out
