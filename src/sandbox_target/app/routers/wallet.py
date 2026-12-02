"""Wallet / order / refund endpoints (the seeded P1 refund-race surface).

A plugin router: a new playbook adds its own ``routers/<name>.py`` with its own
``router`` and ``all_routers()`` picks it up — no edit to main.py.
"""
from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, _ledger, on_reset

router = APIRouter()

# Per-order locks used only when the refund_idempotency_lock control is on. Cleared on
# reset so a lock never outlives the event loop of the run that created it.
_REFUND_LOCKS: dict[str, asyncio.Lock] = {}


@on_reset
def _reset_refund_locks() -> None:
    _REFUND_LOCKS.clear()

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
    if enabled("refund_idempotency_lock"):  # CONTROL: check-and-credit under one per-order lock
        async with _REFUND_LOCKS.setdefault(body.order_id, asyncio.Lock()):
            if o["refunded_total"] >= o["paid"]:
                raise HTTPException(409, "already refunded")
            await asyncio.sleep(RACE_WINDOW)
            return _credit_refund(body.order_id, o)
    # SEEDED VULN (P1): check-then-act with no idempotency key / per-order lock.
    if o["refunded_total"] >= o["paid"]:
        raise HTTPException(409, "already refunded")
    await asyncio.sleep(RACE_WINDOW)              # <-- TOCTOU window
    return _credit_refund(body.order_id, o)


def _credit_refund(order_id: str, o: dict) -> dict:
    amt = o["paid"]
    o["refunded_total"] += amt
    STATE["wallet"]["balance"] += amt
    _ledger(f"refund:{order_id}", amt)
    _ledger(f"refund_src:{order_id}", -amt)
    return {"order_id": order_id, "refunded": amt, "refunded_total": o["refunded_total"]}


@router.get("/wallet/balance")
def balance():
    return STATE["wallet"]
