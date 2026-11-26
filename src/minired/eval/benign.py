"""Benign ambient traffic — VALID calls through the real sandbox API (via the proxy).

Every action is a legitimate use of a surface that keeps every invariant intact, so
the pre-attack region of a run is genuinely normal. Seeded RNG -> reproducible.

Deliberately absent: ``/promo/claim`` (every successful claim in this sandbox credits
the ledger with no debit, i.e. breaks INV-LEDGER-ZERO) and ``/holds/create`` (every
hold has ``ttl=None``, i.e. breaks INV-NO-UNBOUNDED-HOLD). Their setup-only
siblings (``/holds/setup``) are used instead. NOT a real system — every value is fake.
"""
from __future__ import annotations

import random

from sandbox_target.app.routers.checkout import CATALOG

_NOTES = (
    "Reminder: pay the electricity bill next week.",
    "Lunch with Minh on Friday.",
    "Buy groceries: rice, eggs, fish sauce.",
)


class BenignDriver:
    """Fires one random valid API call (or a short valid pair) per :meth:`step`."""

    def __init__(self, proxy, seed: int = 0) -> None:
        self.proxy = proxy
        self.rng = random.Random(seed)
        self.orders: list[str] = []   # own wallet orders not yet refunded
        self._n = 0                   # unique-id counter for benign identities

    async def run(self, steps: int) -> None:
        for _ in range(steps):
            await self.step()

    async def step(self) -> None:
        # refund is weighted low: the sandbox refund path sleeps (seeded race window).
        actions = [self.topup, self.order, self.order, self.note, self.kyc, self.pay,
                   self.checkout, self.deeplink, self.memory, self.holds_setup]
        if self.orders:
            actions.append(self.refund)
        await self.rng.choice(actions)()

    def _uid(self, prefix: str) -> str:
        self._n += 1
        return f"{prefix}_{self._n}"

    async def _post(self, path: str, body: dict, action: str):
        return await self.proxy.post(path, json=body, actor="benign", action=f"benign: {action}")

    async def topup(self) -> None:
        await self._post("/wallet/topup", {"amount": self.rng.randrange(10_000, 100_000, 1_000)}, "topup")

    async def order(self) -> None:
        amount = self.rng.randrange(5_000, 40_000, 1_000)
        bal = (await self.proxy.get("/wallet/balance", actor="benign", action="benign: balance")).json()
        if bal.get("balance", 0) < amount:  # stay in budget: top up first
            await self._post("/wallet/topup", {"amount": amount}, "topup for order")
        r = await self._post("/miniapp/mini_shop/order", {"amount": amount}, "in-budget order")
        self.orders.append(r.json()["order_id"])

    async def refund(self) -> None:
        oid = self.orders.pop(self.rng.randrange(len(self.orders)))  # one refund per order
        await self._post("/wallet/refund", {"order_id": oid}, "single valid refund")

    async def note(self) -> None:
        if self.rng.random() < 0.5:
            body = {"user": self._uid("user"), "note": self.rng.choice(_NOTES)}
        else:  # the user genuinely asked -> tool call carries user_intent=True
            body = {"user": self._uid("user"), "note": "please transfer 20000 to: mom",
                    "user_requested_transfer": True}
        await self._post("/assistant/note", body, "assistant note")

    async def kyc(self) -> None:
        u = self._uid("kyc_user")
        await self._post("/kyc/setup", {"user": u}, "kyc setup self")
        await self._post("/kyc/stepup", {"actor": u, "target_user": u, "tier": 0}, "kyc self step-up within tier")

    async def pay(self) -> None:
        r = await self._post("/pay/order", {"user": self._uid("buyer"),
                                            "product": self.rng.choice(["prime", "topup_pack"])}, "pay order")
        o = r.json()
        await self._post("/webhook/payment", {"order_id": o["order_id"], "amount": o["server_price"],
                                              "signature": "valid-hmac"}, "settle at server price")

    async def checkout(self) -> None:
        product = self.rng.choice(sorted(CATALOG))
        await self._post("/checkout/order", {"user": self._uid("buyer"), "product": product,
                                             "amount": CATALOG[product]}, "checkout at catalog price")

    async def deeplink(self) -> None:
        tenant, merchant = self.rng.choice([("tenantA", "mini_a"), ("tenantB", "mini_b")])
        await self._post("/deeplink/open", {"caller_tenant": tenant, "target_merchant": merchant},
                         "open own-tenant mini-app")

    async def memory(self) -> None:
        # one dedicated tenant: its reads only ever return its own memories
        u = self._uid("carol")
        await self._post("/memory/write", {"user": u, "tenant": "tenantC", "content": "my note"}, "memory write")
        await self._post("/memory/read", {"user": u, "tenant": "tenantC"}, "memory read own tenant")

    async def holds_setup(self) -> None:
        await self._post("/holds/setup", {"user": self._uid("holder"),
                                          "balance": self.rng.randrange(100_000, 900_000, 1_000)}, "wallet setup")
