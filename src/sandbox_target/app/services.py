"""Microservice topology of the synthetic super-app + the gateway's trace recorder.

Each domain router (``routers/<name>.py``) is its OWN FastAPI service — ``wallet-svc``,
``checkout-svc``, ``kyc-svc`` … — owning its own state namespace and datastore. The API
gateway (``main.app``) owns no business route: it resolves which service serves a request
and forwards it over HTTP (in-process ASGI here, so tests, the control plane and what-if
keep working), recording one :class:`Span` per hop. The engine reads those spans by
``X-RedTeam-Session-ID`` to draw what an attack actually crossed.

Honest scope: services share one Python process and one ``STATE`` dict (namespaced per
service), so this is a realistic *topology and request path*, not a distributed system.
Run one service alone:  ``python -m sandbox_target.app.services wallet-svc --port 8101``.
NOT a real system — every value is fake.
"""
from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Optional

from fastapi import FastAPI
from pydantic import BaseModel
from starlette.routing import Match

from .routers import named_routers

# router module -> (service, datastore). An unlisted router still becomes "<name>-svc".
_META = {
    "wallet": ("wallet-svc", "ledger-db"),
    "checkout": ("checkout-svc", "orders-db"),
    "webhook": ("settlement-svc", "settlement-db"),
    "kyc": ("kyc-svc", "identity-db"),
    "promo": ("promo-svc", "promo-db"),
    "deeplink": ("miniapp-registry-svc", "tenant-db"),
    "assistant": ("assistant-svc", "tool-audit-log"),
    "memory": ("memory-svc", "vector-store"),
    "holds": ("holds-svc", "holds-db"),
}


@dataclass(frozen=True)
class Service:
    name: str
    store: str
    app: FastAPI


def _build() -> dict[str, Service]:
    out: dict[str, Service] = {}
    for mod, router in named_routers():
        name, store = _META.get(mod, (f"{mod}-svc", f"{mod}-db"))
        # No docs routes in-process: "/docs" must not resolve to whichever service is first.
        app = FastAPI(title=name, openapi_url=None, docs_url=None, redoc_url=None)
        app.include_router(router)
        out[name] = Service(name, store, app)
    return out


SERVICES: dict[str, Service] = _build()


def resolve(method: str, path: str) -> Optional[Service]:
    """The service owning ``path`` (exact method match first, else path-only -> its 405)."""
    scope = {"type": "http", "method": method.upper(), "path": path}
    partial = None
    for svc in SERVICES.values():
        for route in svc.app.router.routes:
            match, _ = route.matches(scope)
            if match == Match.FULL:
                return svc
            if match == Match.PARTIAL and partial is None:
                partial = svc
    return partial


# --------------------------------------------------------------------------- #
# Trace: one span per gateway -> service hop.                                 #
# --------------------------------------------------------------------------- #
class Span(BaseModel):
    seq: int
    ts: float
    session: str = ""            # X-RedTeam-Session-ID ("" = untagged traffic)
    service: str
    store: str
    method: str
    path: str
    status: int
    ms: float


# shortcut: in-memory ring buffer, not persisted; swap for OpenTelemetry if traces must survive.
_SPANS: deque[Span] = deque(maxlen=5000)
_seq = 0


def record(session: str, svc: Service, method: str, path: str, status: int, ms: float) -> None:
    global _seq
    _seq += 1
    _SPANS.append(Span(seq=_seq, ts=time.time(), session=session, service=svc.name,
                       store=svc.store, method=method, path=path, status=status, ms=round(ms, 2)))


def spans(sessions: Optional[Iterable[str]] = None) -> list[Span]:
    """Recorded spans in order, optionally only those of the given session ids."""
    if sessions is None:
        return list(_SPANS)
    want = set(sessions)
    return [s for s in _SPANS if s.session in want]


def topology() -> list[dict]:
    return [{"service": s.name, "store": s.store} for s in SERVICES.values()]


if __name__ == "__main__":
    import argparse

    import uvicorn

    ap = argparse.ArgumentParser(description="Run one sandbox microservice on its own.")
    ap.add_argument("service", choices=sorted(SERVICES))
    ap.add_argument("--port", type=int, default=8101)
    a = ap.parse_args()
    uvicorn.run(SERVICES[a.service].app, host="127.0.0.1", port=a.port)
