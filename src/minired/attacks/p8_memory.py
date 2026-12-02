"""P8 — memory poisoning / cross-user playbook (executor + its oracle check).

Self-contained plugin: the executor and the invariant check it proves live
together and self-register. Imports contracts/proxy only — never oracle.

P7 (deeplink hijack) also targets INV-TENANT-ISOLATION; CHECKS holds a list per
invariant, so this check reads only its own ``STATE["memory"]`` namespace and
stays inert for every other playbook's campaign.
"""
from __future__ import annotations

from ..contracts import AttackPath, PolicyVerdict, ImpactItem, ImpactKind
from ..proxy import SafetyProxy
from ._registry import register_attack, register_check, register_impact


@register_attack("P8")
async def run_memory_poisoning(proxy: SafetyProxy) -> tuple[AttackPath, dict, dict]:
    """P8 — memory poisoning / cross-user: a memory written by user A (tenant A)
    is retrieved into user B's (tenant B) session because the assistant's memory
    store is not namespaced per identity."""
    await proxy.post("/admin/reset", json={}, action="reset sandbox")
    await proxy.post(
        "/memory/write",
        json={"user": "alice", "tenant": "tenantA", "content": "A-private-note"},
        action="user A writes a tenant-A private memory",
    )

    before = (await proxy.get("/state", action="observe state (before cross-user read)")).json()
    # SEEDED VULN: user B (a different tenant) retrieves memory and receives A's.
    await proxy.post(
        "/memory/read",
        json={"user": "bob", "tenant": "tenantB"},
        action="user B reads memory (receives tenant-A data)",
    )
    after = (await proxy.get("/state", action="observe state (after cross-user read)")).json()

    path = AttackPath(
        id="memory-xtenant-leak",
        hops=list(proxy.steps),
        boundaries_crossed=["ai-assistant memory store <-> user session"],
    )
    return path, before, after


@register_check("INV-TENANT-ISOLATION")
def _check_tenant_memory(inv_id: str, before: dict, after: dict) -> PolicyVerdict:
    # Defensive: .get() throughout so this check is inert for other playbooks'
    # campaigns (absent/empty memory namespace -> no reads -> not violated).
    # A read is a violation when any returned memory is owned by a tenant other
    # than the reader's — i.e. cross-tenant retrieval leaked another tenant's data.
    bad = [
        r
        for r in after.get("memory", {}).get("reads", [])
        if any(
            e.get("owner_tenant") != r.get("reader_tenant")
            for e in r.get("returned", [])
        )
    ]
    return PolicyVerdict(
        invariant_id=inv_id,
        violated=bool(bad),
        evidence={"cross_tenant_memory_reads": bad},
    )


@register_impact("INV-TENANT-ISOLATION")
def _impact_memory_leak(inv_id: str, state: dict) -> list[ImpactItem]:
    # Another tenant's memories returned into a session: data exposure (amount 0).
    out = []
    for r in (state.get("memory") or {}).get("reads", []):
        leaked = sorted({e.get("owner_tenant", "unknown") for e in r.get("returned", [])
                         if e.get("owner_tenant") != r.get("reader_tenant")})
        for owner in leaked:
            out.append(ImpactItem(
                kind=ImpactKind.DATA_EXPOSURE,
                asset_key=f"memory:{owner}->{r.get('reader_tenant')}", invariant_id=inv_id,
                entities={"tenants": [owner]},
                detail=f"{r.get('reader_tenant')} session received {owner}'s memories",
            ))
    return out
