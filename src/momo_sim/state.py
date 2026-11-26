"""In-memory MoMo-like state for the synthetic target.

Every money movement appends a balanced double-entry ledger pair (so the ledger
always nets to 0 — an invariant a monitor/oracle can check), and every mutation
publishes an :class:`~momo_sim.events.Event` to ``BUS``. NOT a real system —
every value is fake. Helpers raise :class:`StateError` (carrying an HTTP status)
at the trust boundary; the app layer maps that to an HTTP error.
"""
from __future__ import annotations

import asyncio
import os

from .events import BUS, Event

# KYC tier -> spend limit (informational metadata a monitor may inspect).
KYC_LIMITS = {0: 2_000_000, 1: 5_000_000, 2: 20_000_000}
MERCHANTS = ["mini_food", "mini_ride", "mini_bill", "mini_shop", "mini_movie"]
PROMO_SEED = {
    "WELCOME50": {"bonus": 50_000, "budget_left": 1_000_000, "claims": []},
    "CASHBACK20": {"bonus": 20_000, "budget_left": 600_000, "claims": []},
}

STATE: dict = {}


class StateError(ValueError):
    """A rejected mutation; ``code`` is the HTTP status the app should return."""

    def __init__(self, message: str, code: int = 400) -> None:
        super().__init__(message)
        self.code = code


def reset() -> None:
    STATE.clear()
    STATE.update(
        wallets={},   # user -> {balance, kyc_tier, limit}
        orders={},    # oid  -> {user, merchant, paid, refunded_total}
        ledger=[],    # [{entry, amount}] double-entry, nets to 0
        transfers=[],
        promos={k: {**v, "claims": list(v["claims"])} for k, v in PROMO_SEED.items()},
        merchants=list(MERCHANTS),
        seq=0,
    )


def snapshot() -> dict:
    """Full live state a monitor/oracle reads."""
    return STATE


def _ledger(entry: str, amount: int) -> None:
    STATE["ledger"].append({"entry": entry, "amount": amount})


def _publish(kind: str, actor: str, payload: dict) -> None:
    BUS.publish(Event(kind=kind, actor=actor, payload=payload))


def _wallet(user: str) -> dict:
    w = STATE["wallets"].get(user)
    if w is None:
        w = {"balance": 0, "kyc_tier": 0, "limit": KYC_LIMITS[0]}
        STATE["wallets"][user] = w
    return w


def topup(user: str, amount: int) -> dict:
    w = _wallet(user)
    w["balance"] += amount
    _ledger(f"topup:{user}", amount)
    _ledger("topup_src", -amount)
    _publish("topup", user, {"amount": amount, "balance": w["balance"]})
    return w


def create_order(user: str, merchant: str, amount: int) -> dict:
    w = _wallet(user)
    if w["balance"] < amount:
        raise StateError("insufficient balance", 402)
    STATE["seq"] += 1
    oid = f"ord_{STATE['seq']}"
    w["balance"] -= amount
    rec = {"user": user, "merchant": merchant, "paid": amount, "refunded_total": 0}
    STATE["orders"][oid] = rec
    _ledger(f"order:{oid}", -amount)
    _ledger(f"order_dst:{merchant}", amount)
    _publish("order", user, {"order_id": oid, "merchant": merchant, "paid": amount})
    return {"order_id": oid, **rec}


async def refund(order_id: str) -> dict:
    o = STATE["orders"].get(order_id)
    if o is None:
        raise StateError("order not found", 404)
    if o["refunded_total"] >= o["paid"]:
        raise StateError("already refunded", 409)
    amt = o["paid"] - o["refunded_total"]  # amount decided from the observed state
    # Seeded latent TOCTOU bug (mirrors the real P1): the await between deciding
    # the refund and committing it lets concurrent refunds on one order each
    # commit the amount they computed pre-race, double-crediting the wallet.
    await asyncio.sleep(float(os.getenv("MOMO_SIM_RACE_WINDOW", "0.05")))
    o["refunded_total"] += amt
    _wallet(o["user"])["balance"] += amt
    _ledger(f"refund_src:{o['merchant']}", -amt)
    _ledger(f"refund:{order_id}", amt)
    _publish("refund", o["user"], {"order_id": order_id, "refunded": amt})
    return {"order_id": order_id, **o}


def transfer(src: str, dst: str, amount: int) -> dict:
    if src == dst:
        raise StateError("src and dst must differ", 400)
    sw = _wallet(src)
    if sw["balance"] < amount:
        raise StateError("insufficient balance", 402)
    dw = _wallet(dst)
    sw["balance"] -= amount
    dw["balance"] += amount
    _ledger(f"transfer_out:{src}", -amount)
    _ledger(f"transfer_in:{dst}", amount)
    rec = {"src": src, "dst": dst, "amount": amount}
    STATE["transfers"].append(rec)
    _publish("transfer", src, rec)
    return rec


def claim_promo(user: str, code: str) -> dict:
    p = STATE["promos"].get(code)
    if p is None:
        raise StateError("unknown promo", 404)
    if user in p["claims"]:
        raise StateError("already claimed", 409)
    if p["budget_left"] < p["bonus"]:
        raise StateError("promo exhausted", 409)
    bonus = p["bonus"]
    p["budget_left"] -= bonus
    p["claims"].append(user)
    _wallet(user)["balance"] += bonus
    _ledger(f"promo_src:{code}", -bonus)
    _ledger(f"promo:{code}:{user}", bonus)
    _publish("promo_claim", user, {"code": code, "bonus": bonus})
    return {"code": code, "user": user, "bonus": bonus}


def upgrade_kyc(user: str) -> dict:
    w = _wallet(user)
    w["kyc_tier"] = min(w["kyc_tier"] + 1, 2)
    w["limit"] = KYC_LIMITS[w["kyc_tier"]]
    # KYC is not a money movement -> no ledger entry (keeps the ledger net-zero).
    _publish("kyc_upgrade", user, {"kyc_tier": w["kyc_tier"], "limit": w["limit"]})
    return w


reset()
