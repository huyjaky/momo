"""Failure-cascade data: what one injected fault does to the system, stage by stage.

For each executed hop: the fault that was triggered (playbook + claim), where it entered
(endpoint), the microservices and datastores it actually hit (gateway spans), the business
invariants the oracle saw break, the money/data damage it caused, and the capabilities it
handed the attacker, plus which later hops those capabilities unlocked. The console plays
these stages back as an animated collapse.

Everything comes from the run itself or from config (registry / invariants); nothing is
drawn that did not happen. "Compromised" means an invariant broke through that service,
NOT that the process crashed: the sandbox never takes services down.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Iterable

from pydantic import BaseModel, Field

from sandbox_target.app import services as svc_mod

from .config_loader import read_structured
from .contracts import ImpactItem

_ROOT = Path(__file__).resolve().parents[2]


class BrokenRule(BaseModel):
    id: str
    description: str = ""
    severity: str = ""
    category: str = ""


class CascadeStep(BaseModel):
    order: int
    playbook: str
    name: str = ""
    claim: str = ""                  # the fault hypothesis being triggered
    entry: str = ""                  # endpoint the fault enters through
    cause: str = ""                  # root cause in the target
    boundary: str = ""
    status: str                      # verified | blocked
    evidence: str = ""               # fully_verified | locally_verified | blocked
    spans: list[dict] = Field(default_factory=list)
    broken: list[BrokenRule] = Field(default_factory=list)
    impact: list[ImpactItem] = Field(default_factory=list)
    enabled_by: list[str] = Field(default_factory=list)
    granted: list[str] = Field(default_factory=list)
    unlocks: list[str] = Field(default_factory=list)


class ServiceNode(BaseModel):
    name: str
    store: str


@lru_cache(maxsize=1)
def _playbooks() -> dict[str, dict]:
    reg = read_structured(_ROOT / "config" / "playbooks" / "registry.yaml") or {}
    return {p["id"]: p for p in reg.get("playbooks", [])}


@lru_cache(maxsize=1)
def _invariants() -> dict[str, dict]:
    inv = read_structured(_ROOT / "config" / "invariants" / "invariants.example.yaml") or {}
    return {i["id"]: i for i in inv.get("invariants", [])}


def services() -> list[ServiceNode]:
    return [ServiceNode(name=s.name, store=s.store) for s in svc_mod.SERVICES.values()]


def step(order: int, playbook: str, status: str, spans: list[dict], violated: Iterable[str],
         impact: list[ImpactItem], *, evidence: str = "", boundary: str = "",
         enabled_by: Iterable[str] = (), granted: Iterable[str] = ()) -> CascadeStep:
    pb = _playbooks().get(playbook, {})
    hyp, rc = pb.get("hypothesis") or {}, pb.get("root_cause") or {}
    invs = _invariants()
    return CascadeStep(
        order=order, playbook=playbook, name=pb.get("name", playbook), claim=hyp.get("claim", ""),
        entry=rc.get("endpoint", ""), cause=rc.get("cause", ""),
        boundary=boundary or hyp.get("trust_boundary", ""), status=status, evidence=evidence,
        spans=[{k: s[k] for k in ("service", "store", "method", "path", "status", "ms")} for s in spans],
        broken=[BrokenRule(id=i, description=invs.get(i, {}).get("description", ""),
                           severity=invs.get(i, {}).get("severity", ""),
                           category=invs.get(i, {}).get("category", "")) for i in violated],
        impact=[i for i in impact if i.amount_vnd or i.kind.value == "data_exposure"],
        enabled_by=list(enabled_by), granted=list(granted),
    )


def link(steps: list[CascadeStep]) -> list[CascadeStep]:
    """Fill ``unlocks``: the later stages each stage's grants made reachable."""
    for s in steps:
        s.unlocks = [t.playbook for t in steps if s.playbook in t.enabled_by]
    return steps
