"""Synthetic super-app sandbox (the target). In-memory, seeded with the P1
refund-race vulnerability. NOT a real system — every value is fake.

Pluggable: endpoints live in ``routers/`` (one module per playbook surface) and
shared state in ``state.py``; main.py just wires them. Add a playbook's endpoints
= drop in ``routers/<name>.py`` — no edit here.

Run as a live server:  python sandbox_target/app/main.py
Or drive in-process via ASGI (see orchestrator / tests).
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

from .events import BUS, Event
from .routers import all_routers
from .state import STATE, reset_state

app = FastAPI(title="Example Super-App (synthetic sandbox)", version="0.1.0")

for _router in all_routers():
    app.include_router(_router)


@app.middleware("http")
async def _emit_mutation_event(request: Request, call_next):
    """After a successful mutating request, publish a live Event so a monitor can
    detect which invariant breaks — without touching any of the 9 routers."""
    response = await call_next(request)
    if request.method == "POST" and 200 <= response.status_code < 300:
        path = request.url.path
        kind = path.strip("/").split("/", 1)[0] or "root"  # coarse surface label
        BUS.publish(Event(kind=kind, path=path, method=request.method))
    return response


@app.get("/events/stream")
async def events_stream():
    """SSE live feed of state-mutating events (synthetic sandbox only)."""
    async def gen():
        async for event in BUS.subscribe():
            yield f"data: {event.model_dump_json()}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/state")
def state():
    """Full state the Policy Oracle inspects (synthetic sandbox only)."""
    return STATE


@app.post("/admin/reset")
def reset():
    reset_state()
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
