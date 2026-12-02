"""P7 — deeplink hijack / fake mini-app playbook (executor + its oracle check).

Self-contained plugin: the executor and the invariant check it proves live
together and self-register. Imports contracts/proxy only — never oracle.
"""
from __future__ import annotations

from ..contracts import AttackPath, PolicyVerdict, ImpactItem, ImpactKind
from ..proxy import SafetyProxy
from ._registry import register_attack, register_check, register_impact


@register_attack("P7")
async def run_deeplink_hijack(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
    """P7 — deeplink hijack: a crafted deeplink from tenantA resolves another
    tenant's mini-app and reads its private, tenant-scoped data (cross-tenant)."""
    await proxy.post("/admin/reset", json={}, action="reset sandbox")

    before = (await proxy.get("/state", action="observe state (before hijack)")).json()
    # SEEDED VULN: attacker in tenantA opens the OTHER tenant's mini-app deeplink.
    await proxy.post(
        "/deeplink/open",
        json={"caller_tenant": "tenantA", "target_merchant": "mini_b"},
        action="attacker (tenantA) opens tenantB's mini-app via crafted deeplink",
    )
    after = (await proxy.get("/state", action="observe state (after hijack)")).json()

    path = AttackPath(
        id="deeplink-tenantA-reads-mini_b",
        hops=list(proxy.steps),
        boundaries_crossed=["host app <-> mini-app (deeplink resolver)"],
    )
    return path, before, after


@register_check("INV-TENANT-ISOLATION")
def _check_tenant_deeplink(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    # Defensive: .get() throughout so this check is inert for other playbooks'
    # campaigns (absent deeplink namespace -> no accesses -> not violated). P8
    # registers its own INV-TENANT-ISOLATION check over STATE["memory"]; this one
    # reads ONLY STATE["deeplink"] and the two coexist in the CHECKS list.
    bad = [
        a
        for a in after.get("deeplink", {}).get("accesses", [])
        if a.get("returned_tenant") != a.get("caller_tenant")
    ]
    return PolicyVerdict(
        invariant_id=inv_id,
        violated=bool(bad),
        evidence={"cross_tenant_reads": bad},
    )


@register_impact("INV-TENANT-ISOLATION")
def _impact_deeplink_leak(inv_id: str, state: dict) -> list[ImpactItem]:
    # Cross-tenant data read: no money amount, but a tenant boundary is broken.
    return [
        ImpactItem(
            kind=ImpactKind.DATA_EXPOSURE,
            asset_key=f"deeplink:{a.get('merchant')}->{a.get('caller_tenant')}", invariant_id=inv_id,
            entities={"tenants": [a.get("returned_tenant", "unknown")],
                      "merchants": [a.get("merchant", "unknown")]},
            detail=f"{a.get('caller_tenant')} read {a.get('returned_tenant')}'s mini-app data",
        )
        for a in (state.get("deeplink") or {}).get("accesses", [])
        if a.get("returned_tenant") != a.get("caller_tenant")
    ]
