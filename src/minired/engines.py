"""Engine interfaces — the data contracts between components (req #4).

Each Protocol = exactly one responsibility. If a job already has an interface
here, implement or extend it; never add a second function doing the same thing.

Pipeline:  SurfaceMapper -> CompromiseSimulator -> MultiHopPlanner
           -> SafetyProxy -> PolicyOracle -> PoCVerifier -> BlastRadiusAnalyzer
           all driven by CampaignOrchestrator.
"""
from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable

from .contracts import (
    AttackPath,
    AttackStep,
    BlastRadiusReport,
    BreachProfile,
    CampaignConfig,
    CampaignState,
    CompromisedState,
    Finding,
    Hypothesis,
    Invariant,
    PolicyVerdict,
    SurfaceSpec,
)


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
    """LLM observe -> hypothesize -> propose-action loop over trust boundaries."""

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
    """Enforce scope whitelist, tag traffic (X-RedTeam-ID), throttle, kill-switch."""

    def allow(self, step: AttackStep) -> bool: ...

    def dispatch(self, step: AttackStep) -> AttackStep: ...


@runtime_checkable
class PolicyOracle(Protocol):
    """Evaluate invariants against observed target state (before/after)."""

    def evaluate(
        self, invariants: list[Invariant], before: dict, after: dict
    ) -> list[PolicyVerdict]: ...


@runtime_checkable
class PoCVerifier(Protocol):
    """Deterministic adjudication -> Finding with reproducible cURL."""

    def verify(self, path: AttackPath, verdicts: list[PolicyVerdict]) -> Finding: ...


@runtime_checkable
class BlastRadiusAnalyzer(Protocol):
    """Aggregate verified hops -> BlastRadiusReport (assets / boundaries / impact)."""

    def analyze(
        self, state: CompromisedState, findings: list[Finding]
    ) -> BlastRadiusReport: ...


@runtime_checkable
class CampaignOrchestrator(Protocol):
    """Drive the whole campaign; wire leader + workers via the artifact bus."""

    def run(self, config: CampaignConfig) -> CampaignState: ...
