"""eKYC / step-up endpoints (the seeded P4 IDOR / step-up-bypass surface).

A plugin router: its own ``router`` is auto-discovered by ``all_routers()`` and
its namespaced state (``STATE["kyc"]``) is cleared by the shared
``POST /admin/reset`` via the ``on_reset`` hook — no edit to main.py/state.py.
NOT a real system — every value is fake and the vuln is intentional.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()

# KYC tier -> the max wallet limit that tier is genuinely allowed (server-side cap).
CAPS = {0: 2_000_000, 1: 5_000_000, 2: 20_000_000}

STATE.setdefault("kyc", {"wallets": {}})   # init at import (the shared GET /state exposes it)


@on_reset
def _reset_kyc() -> None:
    STATE["kyc"] = {"wallets": {}}


class SetupIn(BaseModel):
    user: str


class StepUpIn(BaseModel):
    actor: str
    target_user: str
    tier: int


@router.post("/kyc/setup")
def setup(body: SetupIn):
    # A genuine tier-0 wallet (the victim): limit matches its verified tier.
    STATE["kyc"]["wallets"][body.user] = {"verified_tier": 0, "limit": CAPS[0]}
    return STATE["kyc"]["wallets"][body.user]


@router.post("/kyc/stepup")
def stepup(body: StepUpIn):
    if enabled("kyc_stepup_authz") and body.actor != body.target_user:  # CONTROL: no IDOR
        raise HTTPException(403, "step-up allowed only on the caller's own wallet")
    # SEEDED VULN (P4): no authorization of `actor` against `target_user` (IDOR)
    # and no real eKYC proof — the spoofable request `tier` alone lifts the limit.
    # `verified_tier` is the separately-tracked ground truth and is NOT advanced
    # (no verification ran), so the limit now exceeds the cap of the victim's
    # genuinely-verified tier.
    w = STATE["kyc"]["wallets"].setdefault(
        body.target_user, {"verified_tier": 0, "limit": CAPS[0]}
    )
    w["limit"] = CAPS[body.tier]
    return w
