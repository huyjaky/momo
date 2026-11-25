"""Policy Oracle — evaluates invariants against observed target state.

shortcut: concrete checks keyed by invariant id (enough for the MVP campaign).
A general evaluator over Invariant.rule is the upgrade; keep this the single
place that maps an invariant to its check.
"""
from __future__ import annotations

from typing import Callable

from .contracts import Invariant, PolicyVerdict


def _check_refund_le_paid(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    bad = {
        oid: o
        for oid, o in after.get("orders", {}).items()
        if o["refunded_total"] > o["paid"]
    }
    return PolicyVerdict(
        invariant_id=inv_id,
        violated=bool(bad),
        evidence={
            "offending_orders": bad,
            "wallet_before": before.get("wallet"),
            "wallet_after": after.get("wallet"),
        },
    )


def _check_ledger_zero(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    s = sum(e["amount"] for e in after.get("ledger", []))
    return PolicyVerdict(invariant_id=inv_id, violated=(s != 0), evidence={"ledger_sum": s})


_CHECKS: dict[str, Callable[..., PolicyVerdict]] = {
    "INV-REFUND-LE-PAID": _check_refund_le_paid,
    "INV-LEDGER-ZERO": _check_ledger_zero,
}


class PolicyOracle:
    def evaluate(
        self, invariants: list[Invariant], before: dict, after: dict
    ) -> list[PolicyVerdict]:
        out: list[PolicyVerdict] = []
        for inv in invariants:
            fn = _CHECKS.get(inv.id)
            if fn:
                out.append(fn(inv.id, before, after))
        return out
