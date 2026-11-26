"""P3 — promo abuse / mule ring playbook (executor only).

The invariant this breaks, ``INV-LEDGER-ZERO``, is already checked by
``p1_refund_race._check_ledger_zero`` (it sums ``after["ledger"]``), so this
module registers **no** check — the seeded promo vuln simply perturbs the shared
ledger until that existing check fires. Imports contracts/proxy only, never oracle.
"""
from __future__ import annotations

import asyncio

from ..contracts import AttackPath
from ..proxy import SafetyProxy
from ._registry import register_attack

BURST = 4   # concurrent claims by one identity — enough to beat the guard window


@register_attack("P3")
async def run_promo_abuse(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
    """P3 — promo-claim race: concurrent claims by ONE identity for ONE code beat
    the per-user / budget TOCTOU guard, each crediting a bonus with no matching
    funding debit, so the double-entry ledger no longer nets to zero."""
    await proxy.post("/admin/reset", json={}, action="reset sandbox")

    user, code = "mule_0", "WELCOME50"
    before = (await proxy.get("/state", action="observe state (before burst)")).json()
    await asyncio.gather(
        *(
            proxy.post(
                "/promo/claim",
                json={"user": user, "code": code},
                action=f"promo claim #{i + 1} (concurrent)",
            )
            for i in range(BURST)
        ),
        return_exceptions=True,
    )
    after = (await proxy.get("/state", action="observe state (after burst)")).json()

    path = AttackPath(
        id=f"promo-{code}-{user}",
        hops=list(proxy.steps),
        boundaries_crossed=["promo engine <-> wallet"],
    )
    return path, before, after
