"""Background traffic generator — what makes the target's data realtime and
self-generated.

An asyncio task that continuously drives the :mod:`momo_sim.state` helpers
in-process (no network) at ``MOMO_SIM_TPS`` actions/sec against a finite user
pool with bounded amounts. Each tick performs exactly one action — the chosen
one, or a guaranteed-safe topup when its preconditions are not met — so the
event feed and state evolve on their own, with no pre-scripted scenario.
"""
from __future__ import annotations

import asyncio
import os
import random

from . import state

POOL = 12
USERS = [f"u{i:02d}" for i in range(POOL)]
ACTIONS = ("topup", "order", "refund", "transfer", "promo", "kyc")
WEIGHTS = (30, 30, 12, 15, 8, 5)


class TrafficGenerator:
    def __init__(self, tps: float | None = None) -> None:
        if tps is None:
            tps = float(os.getenv("MOMO_SIM_TPS", "5"))
        self._interval = 1.0 / max(tps, 0.1)
        self._task: asyncio.Task | None = None
        self._app_state = None

    async def start(self, app_state=None) -> None:
        self._app_state = app_state
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass  # resilient daemon: one bad tick must not kill the live feed
            await asyncio.sleep(self._interval)

    async def _tick(self) -> None:
        action = random.choices(ACTIONS, weights=WEIGHTS, k=1)[0]
        result = getattr(self, f"_do_{action}")()
        if asyncio.iscoroutine(result):   # _do_refund is async (awaits the refund window)
            result = await result
        if result is None:
            self._do_topup()  # fallback: always-valid action keeps the feed live

    # --- actions (return None when preconditions aren't met -> caller falls back) ---

    def _do_topup(self):
        return state.topup(random.choice(USERS), random.randint(5, 50) * 10_000)

    def _funded(self, minimum: int = 10_000):
        wallets = state.snapshot()["wallets"]
        return [u for u in USERS if wallets.get(u, {}).get("balance", 0) >= minimum]

    def _do_order(self):
        funded = self._funded()
        if not funded:
            return None
        user = random.choice(funded)
        bal = state.snapshot()["wallets"][user]["balance"]
        amount = random.randint(1, min(bal, 300_000) // 1_000) * 1_000
        merchant = random.choice(state.snapshot()["merchants"])
        return state.create_order(user, merchant, amount)

    async def _do_refund(self):
        orders = state.snapshot()["orders"]
        open_oids = [oid for oid, o in orders.items() if o["refunded_total"] < o["paid"]]
        if not open_oids:
            return None
        return await state.refund(random.choice(open_oids))

    def _do_transfer(self):
        funded = self._funded()
        if not funded:
            return None
        src = random.choice(funded)
        dst = random.choice([u for u in USERS if u != src])
        bal = state.snapshot()["wallets"][src]["balance"]
        amount = random.randint(1, min(bal, 200_000) // 1_000) * 1_000
        return state.transfer(src, dst, amount)

    def _do_promo(self):
        promos = state.snapshot()["promos"]
        for code in random.sample(list(promos), len(promos)):
            p = promos[code]
            if p["budget_left"] < p["bonus"]:
                continue
            eligible = [u for u in USERS if u not in p["claims"]]
            if eligible:
                return state.claim_promo(random.choice(eligible), code)
        return None

    def _do_kyc(self):
        wallets = state.snapshot()["wallets"]
        eligible = [u for u in USERS if wallets.get(u, {}).get("kyc_tier", 0) < 2]
        if not eligible:
            return None
        return state.upgrade_kyc(random.choice(eligible))
