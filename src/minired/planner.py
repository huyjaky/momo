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
        forced: Optional[str] = None,
    ) -> Plan:
        reg = read_structured(registry_path)
        inv_ids = {i.id for i in invariants}
        by_id = {pb["id"]: pb for pb in reg["playbooks"]}
        # Honor an explicit campaign playbook; else pick the first whose target
        # invariants are in scope. Both are data-driven — no attack logic here.
        if forced and forced in by_id:
            chosen = by_id[forced]
        else:
            chosen = next(
                (pb for pb in reg["playbooks"] if set(pb.get("targets", [])) & inv_ids),
                reg["playbooks"][0],
            )
        target_inv = next(
            iter(set(chosen.get("targets", [])) & inv_ids),
            (chosen.get("targets") or [""])[0],
        )
        # Hypothesis + remediation are data (registry.yaml), not code: adding a
        # playbook is a registry entry + isolated files, never an edit here.
        h = chosen.get("hypothesis") or {}
        default_boundary = (surface.trust_boundaries or ["unspecified"])[0]
        hypothesis = Hypothesis(
            id=f"H-{chosen['id']}",
            trust_boundary=h.get("trust_boundary", default_boundary),
            claim=h.get("claim", f"{chosen['name']} may violate {target_inv}."),
            target_invariant=target_inv,
            test_action=h.get("test_action", f"Execute playbook {chosen['id']} against the target."),
        )
        return Plan(
            playbook=chosen["id"],
            title=chosen["name"],
            cwe=chosen.get("cwe"),
            targets=chosen.get("targets", []),
            hypothesis=hypothesis,
            remediation=chosen.get("remediation") or _REMEDIATION.get(chosen["id"], ""),
        )
