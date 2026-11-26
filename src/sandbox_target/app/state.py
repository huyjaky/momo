"""Shared in-memory state for the synthetic sandbox (the target).

Every router imports the same ``STATE`` object; ``reset_state`` mutates it in
place so those references stay valid. NOT a real system — every value is fake.
"""
from __future__ import annotations

from typing import Callable

# Global mutable state — intentionally unsafe for the TOCTOU demonstration.
STATE: dict = {
    "wallet": {"balance": 0},
    "orders": {},   # order_id -> {"paid": int, "refunded_total": int}
    "ledger": [],   # [{"entry": str, "amount": int}]  (double-entry, nets to 0)
    "seq": 0,
}

# Playbook routers register a cleanup hook here so the shared POST /admin/reset
# clears their namespaced state too — add a playbook = add a router that calls
# on_reset, never an edit to reset_state (pluggable, like the attacks registry).
_RESET_HOOKS: list[Callable[[], None]] = []


def on_reset(fn: Callable[[], None]) -> Callable[[], None]:
    _RESET_HOOKS.append(fn)
    return fn


def _ledger(entry: str, amount: int) -> None:
    STATE["ledger"].append({"entry": entry, "amount": amount})


def reset_state() -> None:
    STATE["wallet"]["balance"] = 0
    STATE["orders"].clear()
    STATE["ledger"].clear()
    STATE["seq"] = 0
    for hook in _RESET_HOOKS:
        hook()


def snapshot() -> dict:
    """Full live state a monitor/oracle reads (the sandbox 'after'); same object /state serves."""
    return STATE
