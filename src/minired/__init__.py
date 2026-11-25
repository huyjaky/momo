"""MiniRed — scenario-agnostic AI red-team platform.

Two pillars (v1.2):
  * Blast-Radius Simulator   — Post-Social-Engineering (assume-breach) assessment.
  * Multi-Hop Attack Planner — Lateral-movement / trust-boundary discovery.

The engine is data-driven: it consumes three plugin contracts
(breach_profile, surface_spec, invariants) and needs no per-target code.
"""
__version__ = "1.2.0"

from .contracts import (  # noqa: F401
    Severity,
    Verdict,
    BreachProfile,
    SurfaceSpec,
    Endpoint,
    AITool,
    Invariant,
    CompromisedState,
    Hypothesis,
    AttackStep,
    AttackPath,
    PolicyVerdict,
    Finding,
    BlastRadiusReport,
    CampaignConfig,
    CampaignState,
)
