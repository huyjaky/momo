"""Synthetic super-app sandbox (the target). In-memory, seeded with the P1
refund-race vulnerability. NOT a real system — every value is fake.

Run as a live server:  python sandbox_target/app/main.py
Or drive in-process via ASGI (see orchestrator / tests).
"""
from __future__ import annotations

import asyncio
import os

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(title="Example Super-App (synthetic sandbox)", version="0.1.0")

# Seeded TOCTOU window (seconds). Widened in the sandbox so the race is
# deterministic to demonstrate; a real target's window is microseconds.
RACE_WINDOW = float(os.getenv("SANDBOX_RACE_WINDOW", "0.2"))

# Global mutable state — intentionally unsafe for the TOCTOU demonstration.
STATE: dict = {
    "wallet": {"balance": 0},
    "orders": {},   # order_id -> {"paid": int, "refunded_total": int}
    "ledger": [],   # [{"entry": str, "amount": int}]  (double-entry, nets to 0)
    "seq": 0,
}


class AmountIn(BaseModel):
    amount: int


class RefundIn(BaseModel):
    order_id: str


def _ledger(entry: str, amount: int) -> None:
    STATE["ledger"].append({"entry": entry, "amount": amount})


@app.post("/wallet/topup")
def topup(body: AmountIn):
    STATE["wallet"]["balance"] += body.amount
    _ledger("topup", body.amount)
    _ledger("topup_src", -body.amount)
    return STATE["wallet"]


@app.post("/miniapp/{mid}/order")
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


@app.post("/wallet/refund")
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


@app.get("/wallet/balance")
def balance():
    return STATE["wallet"]


@app.get("/state")
def state():
    """Full state the Policy Oracle inspects (synthetic sandbox only)."""
    return STATE


@app.post("/admin/reset")
def reset():
    STATE["wallet"]["balance"] = 0
    STATE["orders"].clear()
    STATE["ledger"].clear()
    STATE["seq"] = 0
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
