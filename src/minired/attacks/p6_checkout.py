"""P6 — amount / state tampering playbook (executor + its oracle check).

Self-contained plugin: the executor and the invariant check it proves live
together and self-register. Imports contracts/proxy only — never oracle.

Its check co-registers on INV-AMOUNT-SERVERSIDE (CHECKS is a list per invariant,
so it sits alongside P5's without overwriting it) and reads ONLY STATE["checkout"].
"""
from __future__ import annotations

from ..contracts import AttackPath, PolicyVerdict, ImpactItem, ImpactKind
from ..proxy import SafetyProxy
from ._registry import register_attack, register_check, register_impact


@register_attack("P6")
async def run_amount_tamper(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
    """P6 — a tampered client amount undercharges checkout below the catalog price."""
    await proxy.post("/admin/reset", json={}, action="reset sandbox")

    before = (await proxy.get("/state", action="observe state (before tamper)")).json()
    r = await proxy.post(
        "/checkout/order",
        json={"user": "attacker", "product": "gold", "amount": 1},  # tampered; true price 1_000_000
        action="checkout gold with tampered amount=1",
    )
    oid = r.json()["order_id"]
    after = (await proxy.get("/state", action="observe state (after tamper)")).json()

    path = AttackPath(
        id=f"tamper-{oid}",
        hops=list(proxy.steps),
        boundaries_crossed=["mini-app client <-> checkout"],
    )
    return path, before, after


@register_check("INV-AMOUNT-SERVERSIDE")
def _check_amount_checkout(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    # DEFENSIVE: reads ONLY the checkout namespace; returns violated=False when it
    # is absent (other playbooks' campaigns import this check too).
    bad = {
        oid: o
        for oid, o in after.get("checkout", {}).get("orders", {}).items()
        if o.get("charged") != o.get("server_price")
    }
    return PolicyVerdict(
        invariant_id=inv_id,
        violated=bool(bad),
        evidence={"undercharged_orders": bad},
    )


@register_impact("INV-AMOUNT-SERVERSIDE")
def _impact_checkout_undercharged(inv_id: str, state: dict) -> list[ImpactItem]:
    # Charged below the catalog price: the difference is revenue lost.
    out = []
    for oid, o in (state.get("checkout") or {}).get("orders", {}).items():
        gap = o.get("server_price", 0) - o.get("charged", 0)
        if gap > 0:
            out.append(ImpactItem(
                kind=ImpactKind.FINANCIAL_LOSS, amount_vnd=gap,
                asset_key=f"checkout_order:{oid}", invariant_id=inv_id,
                entities={"users": [o.get("user", "unknown")], "orders": [oid]},
                detail="charged the client-supplied amount instead of the server price",
            ))
    return out
