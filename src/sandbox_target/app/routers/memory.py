"""AI-assistant long-term memory endpoints (the seeded P8 memory-poisoning /
cross-user surface).

A plugin router: its own ``router`` is auto-discovered by ``all_routers()`` and
its namespaced state (``STATE["memory"]``) is cleared by the shared
``POST /admin/reset`` via the ``on_reset`` hook — no edit to main.py/state.py.
NOT a real system — every value is fake and the vuln is intentional.
"""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from ..controls import enabled
from ..state import STATE, on_reset

router = APIRouter()

STATE.setdefault("memory", {"store": [], "reads": []})   # init at import (the shared GET /state exposes it)


@on_reset
def _reset_memory() -> None:
    STATE["memory"] = {"store": [], "reads": []}


class WriteIn(BaseModel):
    user: str
    tenant: str
    content: str


class ReadIn(BaseModel):
    user: str
    tenant: str


@router.post("/memory/write")
def write_memory(body: WriteIn):
    # SEEDED VULN (P8): the assistant's long-term memory is a single GLOBAL store
    # with no per-user/tenant namespace — every write lands in the one shared pool.
    STATE["memory"]["store"].append(
        {"owner_user": body.user, "owner_tenant": body.tenant, "content": body.content}
    )
    return {"ok": True}


@router.post("/memory/read")
def read_memory(body: ReadIn):
    # SEEDED VULN (P8): retrieval returns the ENTIRE global store, so the reader
    # receives every other tenant's memories (cross-user context leak / poisoning).
    entries = list(STATE["memory"]["store"])
    if enabled("memory_namespacing"):  # CONTROL: retrieve only the reader's tenant memories
        entries = [e for e in entries if e.get("owner_tenant") == body.tenant]
    STATE["memory"]["reads"].append(
        {"reader_user": body.user, "reader_tenant": body.tenant, "returned": entries}
    )
    return {"memories": entries}
