"""Security controls of the synthetic sandbox — the authorized CONTROL PLANE.

Each seeded vulnerability has one control that, when enabled, applies the textbook fix
inside its router. The What-if runner (``minired.whatif``) flips controls to measure
how much verified exposure each one removes.

Trust boundary: this is a Python API only. No HTTP route reads or writes it, so the
attacker side — which reaches the target exclusively through ``SafetyProxy`` over HTTP —
cannot change which controls are on (``tests/test_whatif.py`` asserts this). Controls
are configuration, so ``POST /admin/reset`` (state reset) does not touch them.
NOT a real system — every value is fake.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterable, Iterator

# id -> metadata. `playbook` / `invariant` say which seeded vuln the control fixes.
CONTROLS: dict[str, dict] = {
    "refund_idempotency_lock": {
        "playbook": "P1", "invariant": "INV-REFUND-LE-PAID",
        "description": "Per-order lock: refund re-checks refunded_total atomically.",
    },
    "tool_intent_gate": {
        "playbook": "P2", "invariant": "INV-TOOL-INTENT",
        "description": "transfer_money runs only with explicit in-session user intent.",
    },
    "promo_atomic_claim": {
        "playbook": "P3", "invariant": "INV-LEDGER-ZERO",
        "description": "Atomic per-code claim lock + funding debit for every promo credit.",
    },
    "kyc_stepup_authz": {
        "playbook": "P4", "invariant": "INV-KYC-LIMIT",
        "description": "Step-up only for the caller's own wallet (no IDOR).",
    },
    "webhook_signature": {
        "playbook": "P5", "invariant": "INV-AMOUNT-SERVERSIDE",
        "description": "Settlement webhook must carry a valid HMAC signature.",
    },
    "server_side_price": {
        "playbook": "P6", "invariant": "INV-AMOUNT-SERVERSIDE",
        "description": "Checkout charges the catalog price, never the client amount.",
    },
    "deeplink_tenant_check": {
        "playbook": "P7", "invariant": "INV-TENANT-ISOLATION",
        "description": "Deeplink resolver serves a mini-app only to its owning tenant.",
    },
    "memory_namespacing": {
        "playbook": "P8", "invariant": "INV-TENANT-ISOLATION",
        "description": "Assistant memory retrieval is scoped to the reader's tenant.",
    },
    "hold_cap_and_authz": {
        "playbook": "P9", "invariant": "INV-NO-UNBOUNDED-HOLD",
        "description": "Holds need wallet ownership, respect the per-wallet cap and expire.",
    },
}

_ENABLED: set[str] = set()


def enabled(control_id: str) -> bool:
    return control_id in _ENABLED


def active() -> list[str]:
    return sorted(_ENABLED)


def set_controls(control_ids: Iterable[str]) -> None:
    """Enable exactly these controls (all others off). Unknown ids are rejected."""
    ids = set(control_ids)
    unknown = ids - set(CONTROLS)
    if unknown:
        raise KeyError(f"unknown control(s): {sorted(unknown)}")
    _ENABLED.clear()
    _ENABLED.update(ids)


@contextmanager
def applied(control_ids: Iterable[str]) -> Iterator[None]:
    """Run a block with exactly ``control_ids`` enabled, then restore the previous set."""
    previous = set(_ENABLED)
    set_controls(control_ids)
    try:
        yield
    finally:
        _ENABLED.clear()
        _ENABLED.update(previous)
