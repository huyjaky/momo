"""Policy Oracle — thin dispatcher over the plugin-registered CHECKS.

Each invariant's check lives with its playbook (self-registered in
``attacks``); the oracle just routes invariant id -> check. oracle imports
attacks; attacks must NOT import oracle (no cycle).
"""
from __future__ import annotations

import logging

from .attacks import CHECKS
from .contracts import Invariant, PolicyVerdict

log = logging.getLogger(__name__)


class PolicyOracle:
    def evaluate(self, invariants: list[Invariant], before: dict, after: dict) -> list[PolicyVerdict]:
        out: list[PolicyVerdict] = []
        for inv in invariants:
            for fn in CHECKS.get(inv.id, []):
                try:
                    out.append(fn(inv.id, before, after))
                except Exception as exc:  # isolate a bad check — but never swallow it silently
                    log.warning("check for %s crashed: %r", inv.id, exc)
                    out.append(PolicyVerdict(
                        invariant_id=inv.id, violated=False,
                        evidence={"error": repr(exc)}, errored=True,
                    ))
        return out
