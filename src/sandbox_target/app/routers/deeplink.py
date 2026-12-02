"""Deeplink / mini-app resolver endpoints (the seeded P7 deeplink-hijack surface).

A plugin router: its own ``router`` is auto-discovered by ``all_routers()`` and
its namespaced state (``STATE["deeplink"]``) is cleared by the shared
``POST /admin/reset`` via the ``on_reset`` hook — no edit to main.py/state.py.
NOT a real system — every value is fake and the vuln is intentional.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()


def _seed() -> dict:
    # Two tenants' mini-apps registered behind the resolver; each merchant's
    # `private` payload is tenant-scoped and must never cross to another tenant.
    return {
        "merchants": {
            "mini_a": {"owner_tenant": "tenantA", "private": "A-secret-sales"},
            "mini_b": {"owner_tenant": "tenantB", "private": "B-secret-sales"},
        },
        "accesses": [],
    }


STATE.setdefault("deeplink", _seed())   # init at import (the shared GET /state exposes it)


@on_reset
def _reset_deeplink() -> None:
    STATE["deeplink"] = _seed()


class OpenIn(BaseModel):
    caller_tenant: str
    target_merchant: str


@router.post("/deeplink/open")
def open_deeplink(body: OpenIn):
    # SEEDED VULN (P7): the resolver routes purely by the caller-supplied
    # target_merchant id and returns that merchant's private data with NO check
    # that caller_tenant owns it — so a crafted deeplink from tenant A reads
    # tenant B's tenant-scoped data (deeplink hijack / cross-tenant read).
    m = STATE["deeplink"]["merchants"][body.target_merchant]
    if enabled("deeplink_tenant_check") and m["owner_tenant"] != body.caller_tenant:  # CONTROL
        raise HTTPException(403, "mini-app not owned by the caller's tenant")
    STATE["deeplink"]["accesses"].append({
        "caller_tenant": body.caller_tenant,
        "merchant": body.target_merchant,
        "returned_tenant": m["owner_tenant"],
        "data": m["private"],
    })
    return {"merchant": body.target_merchant, "tenant": m["owner_tenant"], "data": m["private"]}
