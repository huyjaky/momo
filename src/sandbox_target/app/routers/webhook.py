"""Payment-settlement webhook endpoints (the seeded P5 webhook-forgery surface).

A plugin router auto-discovered by ``routers/all_routers()``: it namespaces its
state under ``STATE["webhook"]`` and registers an ``on_reset`` hook, so the shared
``POST /admin/reset`` clears it and the shared ``GET /state`` snapshots it — zero
edit to main.py / state.py. NOT a real system — every value is fake.
"""
from __future__ import annotations

import hashlib
import hmac

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()

_GATEWAY_SECRET = b"synthetic-sandbox-gateway-secret"   # fake; used only by the control


def expected_signature(order_id: str, amount: int) -> str:
    """HMAC the (fake) payment gateway would attach; checked only with webhook_signature on."""
    return hmac.new(_GATEWAY_SECRET, f"{order_id}:{amount}".encode(), hashlib.sha256).hexdigest()

# Server-side catalog prices — the source of truth settlement MUST re-derive from,
# never the amount a webhook caller claims.
CATALOG = {"prime": 500_000, "topup_pack": 200_000}

STATE.setdefault("webhook", {"orders": {}, "seq": 0})   # init at import


@on_reset
def _reset_webhook() -> None:
    STATE["webhook"] = {"orders": {}, "seq": 0}          # back to clean slate


class OrderIn(BaseModel):
    user: str
    product: str


class WebhookIn(BaseModel):
    order_id: str
    amount: int
    signature: str = ""
    callback_url: str = ""          # SSRF-flavored: accepted, never validated/allowlisted


@router.post("/pay/order")
def create_order(body: OrderIn):
    if body.product not in CATALOG:
        raise HTTPException(404, "unknown product")
    wh = STATE["webhook"]
    server_price = CATALOG[body.product]
    wh["seq"] += 1
    oid = f"pw_{wh['seq']}"
    wh["orders"][oid] = {
        "user": body.user,
        "product": body.product,
        "server_price": server_price,
        "settled_amount": None,
        "status": "pending",
    }
    return {"order_id": oid, "server_price": server_price}


@router.post("/webhook/payment")
def settle(body: WebhookIn):
    o = STATE["webhook"]["orders"].get(body.order_id)
    if o is None:
        raise HTTPException(404, "order not found")
    if enabled("webhook_signature") and not hmac.compare_digest(
        body.signature, expected_signature(body.order_id, body.amount)
    ):  # CONTROL: only gateway-signed settlements are accepted
        raise HTTPException(401, "invalid webhook signature")
    # SEEDED VULN (P5): the settlement trusts an UNSIGNED, source-unverified
    # callback body — no HMAC check, no source allowlist, and the SSRF-flavored
    # callback_url would be blind-fetched — so it settles at the attacker-chosen
    # amount instead of re-deriving o["server_price"].
    o["settled_amount"] = body.amount
    o["status"] = "paid"
    o["callback_url"] = body.callback_url
    return o


@router.get("/webhook/state")
def webhook_state():
    """The webhook namespace (also inside the shared GET /state the oracle reads)."""
    return STATE["webhook"]
