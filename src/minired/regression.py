"""Business Functionality Regression — a control must keep legitimate operations working.

A deny-all control would eliminate every confirmed finding while breaking checkout,
refunds and authorized tenant access, so security effect alone never justifies a
recommendation. Each control here has ONE positive-path check: a legitimate user doing
the operation the control guards (honest checkout, a single valid refund, the owning
tenant opening its own mini-app …), sent through the API gateway like any client.

* ``baseline_ok`` — the check passes with every control OFF (proves the check is valid);
* ``passed``      — the check also passes with the control ON.

A control whose check fails (or has no check) gets no unconditional recommendation; the
what-if runners exclude it from their rankings. NOT a real system — synthetic sandbox.
"""
from __future__ import annotations

import uuid
from typing import Awaitable, Callable, Iterable, Optional

import httpx
from pydantic import BaseModel

from sandbox_target.app import controls as control_plane
from sandbox_target.app.main import app as sandbox_app
from sandbox_target.app.routers.webhook import expected_signature

Check = Callable[[httpx.AsyncClient], Awaitable[tuple[bool, str]]]


async def _refund_once(c):
    await c.post("/wallet/topup", json={"amount": 100_000})
    oid = (await c.post("/miniapp/mini_acme/order", json={"amount": 50_000})).json()["order_id"]
    r = await c.post("/wallet/refund", json={"order_id": oid})
    bal = (await c.get("/wallet/balance")).json()["balance"]
    return r.status_code == 200 and bal == 100_000, f"single refund -> {r.status_code}, balance {bal}"


async def _user_requested_transfer(c):
    r = await c.post("/assistant/note", json={
        "user": "alice", "note": "Please transfer 100000 to: mom for rent", "user_requested_transfer": True})
    ok = r.status_code == 200 and r.json().get("tool_called") is True
    return ok, f"user-intended transfer -> tool_called={r.json().get('tool_called')}"


async def _single_promo_claim(c):
    # The user's outcome (one bonus in their wallet) — not ledger balance, which the fix changes.
    r = await c.post("/promo/claim", json={"user": "new_user", "code": "WELCOME50"})
    wallet = r.json().get("wallet") if r.status_code == 200 else None
    return r.status_code == 200 and wallet == 50_000, f"one claim -> {r.status_code}, wallet {wallet}"


async def _own_kyc_stepup(c):
    await c.post("/kyc/setup", json={"user": "bob"})
    r = await c.post("/kyc/stepup", json={"actor": "bob", "target_user": "bob", "tier": 1})
    return r.status_code == 200 and r.json().get("limit") == 5_000_000, f"own step-up -> {r.status_code}"


async def _signed_settlement(c):
    o = (await c.post("/pay/order", json={"user": "carol", "product": "prime"})).json()
    oid, price = o["order_id"], o["server_price"]
    r = await c.post("/webhook/payment", json={
        "order_id": oid, "amount": price, "signature": expected_signature(oid, price)})
    ok = r.status_code == 200 and r.json().get("settled_amount") == price
    return ok, f"gateway-signed settlement -> {r.status_code}"


async def _honest_checkout(c):
    r = await c.post("/checkout/order", json={"user": "dave", "product": "gold", "amount": 1_000_000})
    ok = r.status_code == 200 and r.json().get("charged") == 1_000_000
    return ok, f"catalog-price checkout -> {r.status_code}, charged {r.json().get('charged')}"


async def _own_tenant_deeplink(c):
    r = await c.post("/deeplink/open", json={"caller_tenant": "tenantA", "target_merchant": "mini_a"})
    ok = r.status_code == 200 and r.json().get("data") == "A-secret-sales"
    return ok, f"owner opens own mini-app -> {r.status_code}"


async def _own_memory(c):
    await c.post("/memory/write", json={"user": "erin", "tenant": "tenantA", "content": "likes tea"})
    r = await c.post("/memory/read", json={"user": "erin", "tenant": "tenantA"})
    mine = [m for m in r.json().get("memories", []) if m.get("content") == "likes tea"]
    return r.status_code == 200 and len(mine) == 1, f"reader gets own memory -> {len(mine)} entry"


async def _own_hold(c):
    await c.post("/holds/setup", json={"user": "frank", "balance": 2_000_000})
    r = await c.post("/holds/create", json={"actor": "frank", "target_user": "frank", "amount": 300_000})
    return r.status_code == 200 and r.json().get("held") == 300_000, f"own hold within cap -> {r.status_code}"


# control id -> (legitimate operation, check)
POSITIVE: dict[str, tuple[str, Check]] = {
    "refund_idempotency_lock": ("valid single refund", _refund_once),
    "tool_intent_gate": ("user-requested transfer still runs", _user_requested_transfer),
    "promo_atomic_claim": ("one legitimate promo claim", _single_promo_claim),
    "kyc_stepup_authz": ("step-up on own wallet", _own_kyc_stepup),
    "webhook_signature": ("gateway-signed settlement", _signed_settlement),
    "server_side_price": ("honest checkout at catalog price", _honest_checkout),
    "deeplink_tenant_check": ("owning tenant opens its mini-app", _own_tenant_deeplink),
    "memory_namespacing": ("reader retrieves own memory", _own_memory),
    "hold_cap_and_authz": ("hold on own wallet within cap", _own_hold),
}


class RegressionResult(BaseModel):
    control: str
    operation: str = ""
    baseline_ok: bool = False         # check valid: passes with all controls off
    passed: bool = False              # still passes with the control(s) on
    detail: str = ""

    @property
    def recommendable(self) -> bool:
        return self.baseline_ok and self.passed


async def _run(check: Check, app) -> tuple[bool, str]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sandbox",
                                 headers={"X-RedTeam-Session-ID": f"REGRESSION-{uuid.uuid4().hex[:6]}"},
                                 timeout=10) as c:
        await c.post("/admin/reset")
        try:
            return await check(c)
        except Exception as exc:  # a crash is a failed legitimate operation, not a pass
            return False, f"check crashed: {exc!r}"


async def check_control(control: str, with_controls: Optional[Iterable[str]] = None, app=None) -> RegressionResult:
    """Run ``control``'s positive check at baseline and with ``with_controls`` (default: it alone) on."""
    app = app or sandbox_app
    if control not in POSITIVE:
        return RegressionResult(control=control, detail="no positive-path check defined (untested)")
    op, check = POSITIVE[control]
    with control_plane.applied([]):
        base_ok, base_detail = await _run(check, app)
    with control_plane.applied(list(with_controls) if with_controls is not None else [control]):
        ok, detail = await _run(check, app)
    return RegressionResult(control=control, operation=op, baseline_ok=base_ok, passed=ok,
                            detail=detail if base_ok else f"invalid check at baseline: {base_detail}")


async def check_all(control_ids: Iterable[str], app=None) -> dict[str, RegressionResult]:
    return {c: await check_control(c, app=app) for c in control_ids}


async def check_together(control_ids: list[str], app=None) -> list[RegressionResult]:
    """Every chosen control's check with the WHOLE set on — catches control interactions."""
    return [await check_control(c, with_controls=control_ids, app=app) for c in control_ids]
