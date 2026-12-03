"""Synthetic super-app sandbox (the target): the API GATEWAY in front of its
microservices. In-memory, seeded vulnerabilities. NOT a real system — every value is fake.

Pluggable: each ``routers/<name>.py`` becomes its own microservice (``services.py``);
the gateway forwards to whichever service owns a route and traces every hop. Add a
playbook's endpoints = drop in ``routers/<name>.py`` — no edit here.

Run as a live server:  python sandbox_target/app/main.py
Or drive in-process via ASGI (see orchestrator / tests).
"""
from __future__ import annotations

import time

import httpx
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import StreamingResponse

from . import services
from .events import BUS, Event
from .state import STATE, reset_state

# API gateway: owns no business route — every domain request is forwarded to the
# microservice that serves it (see services.py) and traced per hop.
app = FastAPI(title="Example Super-App API Gateway (synthetic sandbox)", version="0.2.0")
_FWD_HEADERS = ("content-type", "x-redteam-session-id")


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


@app.get("/topology")
def topology():
    """Which microservice and datastore sit behind the gateway (synthetic sandbox only)."""
    return {"gateway": "api-gateway", "services": services.topology()}


# Declared LAST so the gateway's own routes above win.
@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
               include_in_schema=False)
async def forward(path: str, request: Request):
    svc = services.resolve(request.method, request.url.path)
    if svc is None:
        raise HTTPException(404, "no service owns this route")
    headers = {k: v for k, v in request.headers.items() if k.lower() in _FWD_HEADERS}
    t0 = time.perf_counter()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=svc.app),
                                 base_url=f"http://{svc.name}") as client:
        r = await client.request(request.method, request.url.path, params=request.query_params,
                                 content=await request.body(), headers=headers)
    services.record(request.headers.get("x-redteam-session-id", ""), svc, request.method,
                    request.url.path, r.status_code, (time.perf_counter() - t0) * 1e3)
    return Response(r.content, r.status_code, media_type=r.headers.get("content-type"),
                    headers={"x-served-by": svc.name})


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
