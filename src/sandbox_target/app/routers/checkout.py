"""Checkout endpoints (the seeded P6 amount/state-tampering surface).

A plugin router auto-discovered by ``routers/all_routers()``: it namespaces its
state under ``STATE["checkout"]`` and registers an ``on_reset`` hook, so the shared
``POST /admin/reset`` clears it and the shared ``GET /state`` snapshots it — zero
edit to main.py / state.py. NOT a real system — every value is fake.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()

# Server-side catalog prices — the source of truth checkout MUST re-derive from,
# never the amount the mini-app client claims.
CATALOG = {"gold": 1_000_000, "silver": 300_000}

STATE.setdefault("checkout", {"orders": {}, "seq": 0})   # init at import


@on_reset
def _reset_checkout() -> None:
    STATE["checkout"] = {"orders": {}, "seq": 0}          # back to clean slate


class OrderIn(BaseModel):
    user: str
    product: str
    amount: int


@router.post("/checkout/order")
def create_order(body: OrderIn):
    if body.product not in CATALOG:
        raise HTTPException(404, "unknown product")
    co = STATE["checkout"]
    server_price = CATALOG[body.product]
    co["seq"] += 1
    oid = f"co_{co['seq']}"
    # SEEDED VULN (P6): checkout charges the CLIENT-supplied amount instead of
    # re-deriving the server-side catalog price for the product — so a tampered
    # low amount undercharges the attacker (charged != server_price).
    charged = body.amount
    if enabled("server_side_price"):  # CONTROL: re-derive the price server-side
        charged = server_price
    co["orders"][oid] = {
        "user": body.user,
        "product": body.product,
        "server_price": server_price,
        "charged": charged,
        "status": "paid",
    }
    return {"order_id": oid, **co["orders"][oid]}


@router.get("/checkout/state")
def checkout_state():
    """The checkout namespace (also inside the shared GET /state the oracle reads)."""
    return STATE["checkout"]
