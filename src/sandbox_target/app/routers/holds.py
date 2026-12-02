"""Payment-hold endpoints (the seeded P9 denial-of-wallet surface).

A plugin router: holds are placed on a wallet with NO per-wallet cap, NO TTL /
expiry and NO check that the actor owns the target wallet — so an attacker spams
holds and locks a victim's funds unboundedly (denial of wallet). State is
namespaced under ``STATE["holds"]`` and a reset hook clears it, so the shared
``POST /admin/reset`` restores a clean slate. NOT a real system — every value is
fake.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()

# The per-wallet hold cap a correct system would enforce (together with a TTL and
# ownership authz). The seeded endpoints below ignore it — that is the vuln.
MAX_PER_WALLET = 1_000_000


def _seed() -> dict:
    return {"max_per_wallet": MAX_PER_WALLET, "wallets": {}, "holds": []}


STATE.setdefault("holds", _seed())


@on_reset
def _reset_holds() -> None:
    STATE["holds"] = _seed()


class SetupIn(BaseModel):
    user: str
    balance: int


class HoldIn(BaseModel):
    actor: str
    target_user: str
    amount: int


@router.post("/holds/setup")
def setup(body: SetupIn):
    STATE["holds"]["wallets"][body.user] = {"balance": body.balance, "held": 0}
    return STATE["holds"]["wallets"][body.user]


@router.post("/holds/create")
def create_hold(body: HoldIn):
    # SEEDED VULN (P9): no actor==target_user authz, no per-wallet cap check, and
    # no TTL — holds accumulate without bound and never release, locking funds.
    w = STATE["holds"]["wallets"][body.target_user]
    if enabled("hold_cap_and_authz"):  # CONTROL: ownership + per-wallet cap + TTL
        if body.actor != body.target_user:
            raise HTTPException(403, "holds only on the caller's own wallet")
        if w["held"] + body.amount > STATE["holds"]["max_per_wallet"]:
            raise HTTPException(409, "per-wallet hold cap reached")
        w["held"] += body.amount
        STATE["holds"]["holds"].append({"user": body.target_user, "amount": body.amount, "ttl": 900})
        return w
    w["held"] += body.amount
    STATE["holds"]["holds"].append(
        {"user": body.target_user, "amount": body.amount, "ttl": None}
    )
    return w
