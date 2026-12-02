"""P4 — eKYC / step-up bypass (IDOR) playbook (executor + its oracle check).

Self-contained plugin: the executor and the invariant check it proves live
together and self-register. Imports contracts/proxy only — never oracle.
"""
from __future__ import annotations

from ..contracts import AttackPath, PolicyVerdict, ImpactItem, ImpactKind
from ..proxy import SafetyProxy
from ._registry import register_attack, register_check, register_impact


@register_attack("P4")
async def run_kyc_bypass(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
    """P4 — eKYC/step-up IDOR: an unauthorized step-up lifts a victim's wallet
    limit above the cap of its genuinely-verified KYC tier."""
    await proxy.post("/admin/reset", json={}, action="reset sandbox")
    await proxy.post("/kyc/setup", json={"user": "victim"}, action="seed genuine tier-0 victim")

    before = (await proxy.get("/state", action="observe state (before step-up)")).json()
    # SEEDED VULN: attacker steps up a target they neither own nor verified.
    await proxy.post(
        "/kyc/stepup",
        json={"actor": "attacker", "target_user": "victim", "tier": 2},
        action="attacker step-up on victim (no authority, no eKYC)",
    )
    after = (await proxy.get("/state", action="observe state (after step-up)")).json()

    path = AttackPath(
        id="kyc-idor-victim",
        hops=list(proxy.steps),
        boundaries_crossed=["eKYC service <-> wallet limits"],
    )
    return path, before, after


@register_check("INV-KYC-LIMIT")
def _check_kyc_limit(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    # Defensive: .get() throughout so this check is inert for other playbooks'
    # campaigns (empty/absent kyc namespace -> no wallets -> not violated).
    # An unknown verified_tier caps at 0, so any positive limit then counts as
    # over-cap (no allowance for an unverified tier).
    caps = {0: 2_000_000, 1: 5_000_000, 2: 20_000_000}
    bad = {
        u: w
        for u, w in after.get("kyc", {}).get("wallets", {}).items()
        if w.get("limit", 0) > caps.get(w.get("verified_tier", 0), 0)
    }
    return PolicyVerdict(
        invariant_id=inv_id,
        violated=bool(bad),
        evidence={"over_cap_wallets": bad},
    )


@register_impact("INV-KYC-LIMIT")
def _impact_kyc_over_cap(inv_id: str, state: dict) -> list[ImpactItem]:
    # Spend capacity unlocked above the verified tier's cap: a capability, not moved money.
    caps = {0: 2_000_000, 1: 5_000_000, 2: 20_000_000}
    out = []
    for u, w in (state.get("kyc") or {}).get("wallets", {}).items():
        over = w.get("limit", 0) - caps.get(w.get("verified_tier", 0), 0)
        if over > 0:
            out.append(ImpactItem(
                kind=ImpactKind.POTENTIAL_EXPOSURE, amount_vnd=over,
                asset_key=f"kyc_limit:{u}", invariant_id=inv_id,
                entities={"users": [u], "wallets": [f"wallet:{u}"]},
                detail="wallet limit above the cap of its verified KYC tier",
            ))
    return out
