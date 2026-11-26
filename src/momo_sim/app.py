"""MoMo-sim (synthetic) — a continuously-running MoMo-like super-app target.

The richer HTTP surface over :mod:`momo_sim.state`; every write endpoint calls a
state helper (so it emits a realtime :class:`~momo_sim.events.Event`). The
traffic generator auto-starts via lifespan, so the system drives its own data
the moment it boots. NOT a real system — every value is fake.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import state
from .events import BUS
from .state import StateError
from .traffic import TrafficGenerator

generator = TrafficGenerator()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.reset()
    await generator.start(app.state)
    try:
        yield
    finally:
        await generator.stop()


app = FastAPI(title="MoMo-sim (synthetic)", version="1.0.0", lifespan=lifespan)


class TopupIn(BaseModel):
    user: str
    amount: int


class TransferIn(BaseModel):
    src: str
    dst: str
    amount: int


class RefundIn(BaseModel):
    order_id: str


class OrderIn(BaseModel):
    user: str
    amount: int


class UserIn(BaseModel):
    user: str


class PromoIn(BaseModel):
    user: str
    code: str


def _run(fn, *args):
    try:
        return fn(*args)
    except StateError as e:
        raise HTTPException(e.code, str(e))


@app.post("/wallet/topup")
async def topup(body: TopupIn):
    return _run(state.topup, body.user, body.amount)


@app.post("/wallet/transfer")
async def transfer(body: TransferIn):
    return _run(state.transfer, body.src, body.dst, body.amount)


@app.post("/wallet/refund")
async def refund(body: RefundIn):
    try:  # state.refund is async (seeded TOCTOU window); _run is sync-only
        return await state.refund(body.order_id)
    except StateError as e:
        raise HTTPException(e.code, str(e))


@app.post("/miniapp/{mid}/order")
async def order(mid: str, body: OrderIn):
    return _run(state.create_order, body.user, mid, body.amount)


@app.post("/kyc/upgrade")
async def kyc_upgrade(body: UserIn):
    return _run(state.upgrade_kyc, body.user)


@app.post("/promo/claim")
async def promo_claim(body: PromoIn):
    return _run(state.claim_promo, body.user, body.code)


@app.get("/telemetry")
async def telemetry():
    return state.snapshot()


@app.get("/events/stream")
async def events_stream():
    async def gen():
        async for event in BUS.subscribe():
            yield f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.post("/admin/reset")
async def reset():
    state.reset()
    return {"ok": True}
