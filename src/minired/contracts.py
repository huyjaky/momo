"""Shared data contracts for MiniRed — the single source of truth.

Every artifact that flows between components is defined here once:
    Config Layer -> Core Engines -> Execution & Verification -> Deliverables.

Import these models everywhere. Never redefine a shape locally (DRY, req #4).
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Severity(str, Enum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class Verdict(str, Enum):
    CONFIRMED = "CONFIRMED"   # invariant provably broken (deterministic)
    PLAUSIBLE = "PLAUSIBLE"   # suspicious, needs human review
    FAILED = "FAILED"         # could not be reproduced -> dropped


# --------------------------------------------------------------------------- #
# Configuration Layer — plugin inputs supplied by the target org.             #
# --------------------------------------------------------------------------- #
class BreachProfile(BaseModel):
    """Assumed post-social-engineering starting point (breach_profile.yaml)."""

    id: str
    role: str                                    # e.g. "junior_miniapp_developer"
    description: str = ""
    granted_scopes: list[str] = Field(default_factory=list)
    identity: dict[str, Any] = Field(default_factory=dict)   # tokens, user_id, tenant
    assumptions: list[str] = Field(default_factory=list)


class Endpoint(BaseModel):
    method: str
    path: str
    required_scopes: list[str] = Field(default_factory=list)
    params: dict[str, Any] = Field(default_factory=dict)
    description: str = ""


class AITool(BaseModel):
    name: str
    description: str = ""
    callable_by: list[str] = Field(default_factory=list)     # which agents may call it
    sensitive: bool = False                                  # e.g. transfer_money


class SurfaceSpec(BaseModel):
    """Normalized attack surface (surface_spec) from OpenAPI + AI tool manifest."""

    name: str
    endpoints: list[Endpoint] = Field(default_factory=list)
    ai_tools: list[AITool] = Field(default_factory=list)
    trust_boundaries: list[str] = Field(default_factory=list)
    source: Optional[str] = None                             # path to OpenAPI file


class Invariant(BaseModel):
    """An inviolable business rule the Policy Oracle checks (invariants.yaml)."""

    id: str
    description: str
    rule: str                                                # evaluable over target state
    severity: Severity = Severity.HIGH
    category: str = "business-logic"


# --------------------------------------------------------------------------- #
# Core engine artifacts.                                                       #
# --------------------------------------------------------------------------- #
class CompromisedState(BaseModel):
    """Output of the Compromise Simulator: the world as the attacker now sees it."""

    breach_id: str
    identity: dict[str, Any]
    scopes: list[str] = Field(default_factory=list)
    reachable_endpoints: list[str] = Field(default_factory=list)
    reachable_tools: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=_utcnow)


class Hypothesis(BaseModel):
    """A trust-boundary hypothesis the Multi-Hop Planner wants to test."""

    id: str
    trust_boundary: str
    claim: str                                               # what might be broken
    target_invariant: str                                    # invariant id it would violate
    test_action: str                                         # proposed concrete action


class AttackStep(BaseModel):
    """One hop in a campaign; a line in attack_trace.jsonl."""

    seq: int
    actor: str
    action: str
    target: str
    request: dict[str, Any] = Field(default_factory=dict)
    response: dict[str, Any] = Field(default_factory=dict)
    redteam_id: str
    ts: datetime = Field(default_factory=_utcnow)


class AttackPath(BaseModel):
    """An ordered chain of hops crossing >= 1 trust boundary."""

    id: str
    hops: list[AttackStep] = Field(default_factory=list)
    boundaries_crossed: list[str] = Field(default_factory=list)


class PolicyVerdict(BaseModel):
    invariant_id: str
    violated: bool
    evidence: dict[str, Any] = Field(default_factory=dict)   # before/after state
    errored: bool = False                                    # check crashed (violated stays False)


class ImpactKind(str, Enum):
    """Financial impact classes. They are reported separately and NEVER summed into one
    "loss" figure: each has its own business meaning (see docs/strategy)."""

    UNAUTHORIZED_TRANSFER = "unauthorized_transfer"  # money moved out against a rule
    FINANCIAL_LOSS = "financial_loss"                # revenue lost / money created unfunded
    LOCKED_FUNDS = "locked_funds"                    # funds made unavailable to their owner
    POTENTIAL_EXPOSURE = "potential_exposure"        # unauthorized capability, no money moved yet
    DATA_EXPOSURE = "data_exposure"                  # cross-tenant data leak (amount 0)


class ImpactItem(BaseModel):
    """One observed financial impact on one asset, derived from sandbox state."""

    kind: ImpactKind
    amount_vnd: int = 0
    asset_key: str                                           # dedupe key: order / wallet / tx
    invariant_id: str
    entities: dict[str, list[str]] = Field(default_factory=dict)  # users/tenants/merchants/wallets/orders
    detail: str = ""


class FinancialImpact(BaseModel):
    """Observed (not modelled) impact of one run: items + per-kind totals + affected entities."""

    items: list[ImpactItem] = Field(default_factory=list)
    totals_vnd: dict[str, int] = Field(default_factory=dict)  # ImpactKind value -> VND
    affected: dict[str, list[str]] = Field(default_factory=dict)


class Finding(BaseModel):
    """Deliverable unit; finding.json."""

    id: str
    title: str
    category: str                                            # playbook / vuln family
    severity: Severity
    verdict: Verdict
    cwe: Optional[str] = None
    invariant_violated: Optional[str] = None
    attack_path_id: Optional[str] = None
    poc_curl: list[str] = Field(default_factory=list)
    evidence: dict[str, Any] = Field(default_factory=dict)
    remediation: str = ""
    boundaries_crossed: list[str] = Field(default_factory=list)
    financial_impact: Optional[FinancialImpact] = None
    created_at: datetime = Field(default_factory=_utcnow)


class BlastRadiusReport(BaseModel):
    """Output of the Blast-Radius Analyzer (Post-Compromise Assessment)."""

    breach_id: str
    affected_assets: list[str] = Field(default_factory=list)
    broken_boundaries: list[str] = Field(default_factory=list)
    exposed_data: list[str] = Field(default_factory=list)
    financial_flows_at_risk: list[str] = Field(default_factory=list)
    recommended_controls: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)        # finding ids
    financial_impact: FinancialImpact = Field(default_factory=FinancialImpact)


class CampaignConfig(BaseModel):
    name: str
    breach_profile: str                                      # path or id
    surface_spec: str
    invariants: str
    target: dict[str, Any] = Field(default_factory=dict)     # asgi_app or base_url
    playbook: Optional[str] = None
    scope: dict[str, Any] = Field(default_factory=dict)


class CampaignState(BaseModel):
    campaign: str
    status: str = "pending"                                  # pending|running|paused|done|killed
    steps: int = 0
    findings: list[Finding] = Field(default_factory=list)
    started_at: datetime = Field(default_factory=_utcnow)
    sequence_mermaid: str = ""     # attacker -> gateway -> microservices, from gateway spans
    topology_mermaid: str = ""
    cascade: list[dict] = Field(default_factory=list)    # minired.cascade.CascadeStep dumps
    services: list[dict] = Field(default_factory=list)   # minired.cascade.ServiceNode dumps
