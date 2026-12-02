"""Promo-claim endpoints (the seeded P3 promo-abuse / mule-ring surface).

A plugin router: its state is namespaced under ``STATE["promo"]`` with an
``@on_reset`` hook, so the shared ``POST /admin/reset`` clears it too — no edit
to state.py or main.py. ``routers/all_routers()`` auto-discovers this module.
"""
from __future__ import annotations

import asyncio
import os

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset, _ledger

router = APIRouter()
_CLAIM_LOCKS: dict[str, asyncio.Lock] = {}   # used only with the promo_atomic_claim control

# Seeded TOCTOU window (seconds). Widened in the sandbox so the race is
# deterministic to demonstrate; a real target's window is microseconds.
RACE_WINDOW = float(os.getenv("SANDBOX_PROMO_WINDOW", "0.2"))


def _seed() -> dict:
    # One promo code at its budget edge: budget_left == a single bonus, so exactly
    # one legitimate claim fits — the race lets several identities' claims past it.
    return {
        "WELCOME50": {"bonus": 50000, "budget_left": 50000, "claims": []},
        "wallets": {},                         # user -> credited bonus total
    }


STATE.setdefault("promo", _seed())


@on_reset
def _reset_promo() -> None:
    STATE["promo"] = _seed()
    _CLAIM_LOCKS.clear()


class ClaimIn(BaseModel):
    user: str
    code: str


@router.post("/promo/claim")
async def claim(body: ClaimIn):
    promo = STATE["promo"].get(body.code)
    if not isinstance(promo, dict) or "bonus" not in promo:   # rejects unknown code / "wallets"
        raise HTTPException(404, "unknown promo code")
    if enabled("promo_atomic_claim"):  # CONTROL: atomic claim + funded credit
        async with _CLAIM_LOCKS.setdefault(body.code, asyncio.Lock()):
            if body.user in promo["claims"] or promo["budget_left"] < promo["bonus"]:
                raise HTTPException(409, "already claimed or budget exhausted")
            await asyncio.sleep(RACE_WINDOW)
            bonus = promo["bonus"]
            wallets = STATE["promo"]["wallets"]
            wallets[body.user] = wallets.get(body.user, 0) + bonus
            promo["budget_left"] -= bonus
            promo["claims"].append(body.user)
            _ledger(f"promo:{body.code}:{body.user}", bonus)
            _ledger(f"promo_fund:{body.code}:{body.user}", -bonus)   # debit the campaign budget
            return {"user": body.user, "code": body.code, "bonus": bonus,
                    "wallet": wallets[body.user], "budget_left": promo["budget_left"]}
    # SEEDED VULN (P3): check-then-act with no per-identity claim lock and no
    # atomic budget decrement — concurrent claims by one identity all read the
    # same pre-decrement state here and slip past the guard (mule-ring style).
    if body.user in promo["claims"] or promo["budget_left"] < promo["bonus"]:
        raise HTTPException(409, "already claimed or budget exhausted")
    await asyncio.sleep(RACE_WINDOW)                           # <-- TOCTOU window
    bonus = promo["bonus"]
    wallets = STATE["promo"]["wallets"]
    wallets[body.user] = wallets.get(body.user, 0) + bonus
    promo["budget_left"] -= bonus
    promo["claims"].append(body.user)
    # VULN: credit the bonus to the ledger with NO matching funding debit — money
    # printed from nowhere, so sum(ledger) != 0 (breaks INV-LEDGER-ZERO). A real
    # promo credit pairs this with a -bonus entry debiting the campaign budget.
    _ledger(f"promo:{body.code}:{body.user}", bonus)
    return {
        "user": body.user,
        "code": body.code,
        "bonus": bonus,
        "wallet": wallets[body.user],
        "budget_left": promo["budget_left"],
    }
