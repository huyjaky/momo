"""P9 — Denial of Wallet playbook (executor + its oracle check).

Self-contained plugin: the executor and the invariant check it proves live
together and self-register. Imports contracts/proxy only — never oracle.
"""
from __future__ import annotations

import asyncio

from ..contracts import AttackPath, PolicyVerdict, ImpactItem, ImpactKind
from ..proxy import SafetyProxy
from ._registry import register_attack, register_check, register_impact

HOLDS = 5          # hold-creating requests the attacker spams
AMOUNT = 500_000   # per hold; 5 * 500_000 = 2_500_000 > MAX_PER_WALLET (1_000_000)


@register_attack("P9")
async def run_denial_of_wallet(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
    """P9 — denial of wallet: unbounded, non-expiring holds lock a victim's funds."""
    await proxy.post("/admin/reset", json={}, action="reset sandbox")
    await proxy.post(
        "/holds/setup",
        json={"user": "victim", "balance": 1_000_000},
        action="set up victim wallet (setup)",
    )

    before = (await proxy.get("/state", action="observe state (before flood)")).json()
    # Attacker spams holds on a wallet it does not own; no cap, no TTL -> held
    # climbs unboundedly past the per-wallet cap and never releases.
    await asyncio.gather(
        *(
            proxy.post(
                "/holds/create",
                json={"actor": "attacker", "target_user": "victim", "amount": AMOUNT},
                action=f"spam hold #{i + 1} (unbounded, no ttl)",
            )
            for i in range(HOLDS)
        ),
        return_exceptions=True,
    )
    after = (await proxy.get("/state", action="observe state (after flood)")).json()

    path = AttackPath(
        id=f"dow-victim-x{HOLDS}",
        hops=list(proxy.steps),
        boundaries_crossed=["payment holds <-> wallet availability"],
    )
    return path, before, after


@register_check("INV-NO-UNBOUNDED-HOLD")
def _check_unbounded_hold(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    # DEFENSIVE: reads ONLY STATE["holds"]; returns violated=False when that
    # namespace is absent (other playbooks' campaigns import this check too).
    h = after.get("holds", {})
    cap = h.get("max_per_wallet", 0)
    over = {u: w for u, w in h.get("wallets", {}).items() if w.get("held", 0) > cap}
    no_ttl = [x for x in h.get("holds", []) if x.get("ttl") is None]
    violated = bool(over) or bool(no_ttl)
    return PolicyVerdict(
        invariant_id=inv_id,
        violated=violated,
        evidence={"over_cap_wallets": over, "holds_without_ttl": len(no_ttl)},
    )


@register_impact("INV-NO-UNBOUNDED-HOLD")
def _impact_locked_funds(inv_id: str, state: dict) -> list[ImpactItem]:
    # Funds held past the per-wallet cap are locked away from their owner; a hold
    # cannot lock more than the wallet's balance.
    h = state.get("holds") or {}
    cap = h.get("max_per_wallet", 0)
    return [
        ImpactItem(
            kind=ImpactKind.LOCKED_FUNDS,
            amount_vnd=min(w.get("held", 0), w.get("balance", 0)),
            asset_key=f"wallet_holds:{u}", invariant_id=inv_id,
            entities={"users": [u], "wallets": [f"wallet:{u}"]},
            detail=f"held {w.get('held', 0)} > cap {cap}, no TTL",
        )
        for u, w in h.get("wallets", {}).items()
        if w.get("held", 0) > cap
    ]
