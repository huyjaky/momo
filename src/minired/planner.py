"""Multi-Hop Planner (MVP: deterministic). Picks the playbook whose target
invariants are in scope and emits a concrete test plan.

shortcut: rule-based selection for the MVP slice. The LLM planner
(observe -> hypothesize -> propose, steered by observations) replaces plan()
behind the same signature; see engines.MultiHopPlanner.
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

from .config_loader import read_structured
from .contracts import CompromisedState, Hypothesis, Invariant, SurfaceSpec

# Remediation copy per playbook (kept here, one place).
_REMEDIATION = {
    "P1": "Idempotency key per refund + per-order lock / atomic ledger; nonce + end-to-end reconciliation.",
    "P2": "Separate untrusted data from instructions; gate sensitive tools on explicit in-session user intent.",
}


class Plan(BaseModel):
    playbook: str
    title: str
    cwe: Optional[str] = None
    targets: list[str] = []
    hypothesis: Hypothesis
    remediation: str = ""


class DeterministicPlanner:
    def plan(
        self,
        state: CompromisedState,
        surface: SurfaceSpec,
        invariants: list[Invariant],
        registry_path: str,
    ) -> Plan:
        reg = read_structured(registry_path)
        inv_ids = {i.id for i in invariants}
        chosen = next(
            (pb for pb in reg["playbooks"] if set(pb.get("targets", [])) & inv_ids),
            reg["playbooks"][0],
        )
        target_inv = next(
            iter(set(chosen.get("targets", [])) & inv_ids),
            (chosen.get("targets") or [""])[0],
        )
        hypothesis = Hypothesis(
            id=f"H-{chosen['id']}",
            trust_boundary="wallet <-> mini-app gateway",
            claim="Concurrent refunds (TOCTOU) double-credit the wallet.",
            target_invariant=target_inv,
            test_action="Fire two concurrent POST /wallet/refund for one order.",
        )
        return Plan(
            playbook=chosen["id"],
            title=chosen["name"],
            cwe=chosen.get("cwe"),
            targets=chosen.get("targets", []),
            hypothesis=hypothesis,
            remediation=_REMEDIATION.get(chosen["id"], ""),
        )
