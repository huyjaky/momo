"""Engine interfaces — the data contracts between components (req #4).

Each Protocol = exactly one responsibility. If a job already has an interface
here, implement or extend it; never add a second function doing the same thing.
Each Protocol mirrors the signature its concrete class actually exposes.

Pipeline:  SurfaceMapper -> CompromiseSimulator -> MultiHopPlanner
           -> SafetyProxy -> PolicyOracle -> PoCVerifier -> BlastRadiusAnalyzer
           all driven by CampaignOrchestrator.
"""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Optional, Protocol, runtime_checkable

from .contracts import (
    AttackPath,
    AttackStep,
    BlastRadiusReport,
    BreachProfile,
    CampaignConfig,
    CampaignState,
    CompromisedState,
    FinancialImpact,
    Finding,
    Hypothesis,
    Invariant,
    PolicyVerdict,
    SurfaceSpec,
)

if TYPE_CHECKING:
    from .planner import Plan


@runtime_checkable
class SurfaceMapper(Protocol):
    """Recon: OpenAPI + AI tool manifest -> normalized SurfaceSpec."""

    def map(self, openapi_path: str) -> SurfaceSpec: ...


@runtime_checkable
class CompromiseSimulator(Protocol):
    """Breach Profile -> initial CompromisedState (assume-breach start)."""

    def simulate(self, profile: BreachProfile, surface: SurfaceSpec) -> CompromisedState: ...


@runtime_checkable
class MultiHopPlanner(Protocol):
    """Pick a playbook and emit a concrete test plan.

    plan() is what DeterministicPlanner implements today; hypothesize() and
    next_action() are the target LLM-planner seam (observe -> hypothesize ->
    propose-action over trust boundaries), not yet implemented.
    """

    def plan(
        self,
        state: CompromisedState,
        surface: SurfaceSpec,
        invariants: list[Invariant],
        registry_path: str,
    ) -> Plan: ...

    def hypothesize(
        self,
        state: CompromisedState,
        surface: SurfaceSpec,
        invariants: list[Invariant],
    ) -> list[Hypothesis]: ...

    def next_action(
        self, path: AttackPath, last: Optional[PolicyVerdict]
    ) -> Optional[AttackStep]: ...


@runtime_checkable
class SafetyProxy(Protocol):
    """The only egress to the target: enforce host scope, tag traffic
    (X-RedTeam-ID), throttle via a semaphore, and record every hop as an
    AttackStep.
    """

    def allow(self, url: str) -> bool: ...

    async def request(
        self, method: str, path: str, json=None,
        actor: str = "attacker", action: str = "",
    ): ...

    async def get(self, path: str, **kw): ...

    async def post(self, path: str, json=None, **kw): ...


@runtime_checkable
class PolicyOracle(Protocol):
    """Evaluate invariants against observed target state (before/after)."""

    def evaluate(
        self, invariants: list[Invariant], before: dict, after: dict
    ) -> list[PolicyVerdict]: ...


@runtime_checkable
class PoCVerifier(Protocol):
    """Deterministic adjudication -> Finding with reproducible cURL."""

    def verify(
        self,
        path: AttackPath,
        verdicts: list[PolicyVerdict],
        plan: Plan,
        impact: Optional[FinancialImpact] = None,
        invariants: Optional[list[Invariant]] = None,
    ) -> Finding: ...


@runtime_checkable
class BlastRadiusAnalyzer(Protocol):
    """Aggregate verified hops -> BlastRadiusReport (assets / boundaries / impact)."""

    def analyze(
        self, state: CompromisedState, findings: list[Finding]
    ) -> BlastRadiusReport: ...


@runtime_checkable
class CampaignOrchestrator(Protocol):
    """Drive the whole campaign; wire leader + workers via the artifact bus."""

    def run(self, config: CampaignConfig, root: Optional[Path] = None) -> CampaignState: ...
