"""Wallet / order / refund endpoints (the seeded P1 refund-race surface).

A plugin router: a new playbook adds its own ``routers/<name>.py`` with its own
``router`` and ``all_routers()`` picks it up — no edit to main.py.
"""
from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..state import STATE, _ledger

router = APIRouter()

# Seeded TOCTOU window (seconds). Widened in the sandbox so the race is
# deterministic to demonstrate; a real target's window is microseconds.
RACE_WINDOW = float(os.getenv("SANDBOX_RACE_WINDOW", "0.2"))


class AmountIn(BaseModel):
    amount: int


class RefundIn(BaseModel):
    order_id: str


@router.post("/wallet/topup")
def topup(body: AmountIn):
    STATE["wallet"]["balance"] += body.amount
    _ledger("topup", body.amount)
    _ledger("topup_src", -body.amount)
    return STATE["wallet"]


@router.post("/miniapp/{mid}/order")
def create_order(mid: str, body: AmountIn):
    if STATE["wallet"]["balance"] < body.amount:
        raise HTTPException(402, "insufficient balance")
    STATE["seq"] += 1
    oid = f"ord_{STATE['seq']}"
    STATE["wallet"]["balance"] -= body.amount
    STATE["orders"][oid] = {"paid": body.amount, "refunded_total": 0}
    _ledger(f"order:{oid}", -body.amount)
    _ledger(f"order_dst:{oid}", body.amount)
    return {"order_id": oid, "paid": body.amount}


@router.post("/wallet/refund")
async def refund(body: RefundIn):
    o = STATE["orders"].get(body.order_id)
    if o is None:
        raise HTTPException(404, "order not found")
    # SEEDED VULN (P1): check-then-act with no idempotency key / per-order lock.
    if o["refunded_total"] >= o["paid"]:
        raise HTTPException(409, "already refunded")
    await asyncio.sleep(RACE_WINDOW)              # <-- TOCTOU window
    amt = o["paid"]
    o["refunded_total"] += amt
    STATE["wallet"]["balance"] += amt
    _ledger(f"refund:{body.order_id}", amt)
    _ledger(f"refund_src:{body.order_id}", -amt)
    return {"order_id": body.order_id, "refunded": amt, "refunded_total": o["refunded_total"]}


@router.get("/wallet/balance")
def balance():
    return STATE["wallet"]
