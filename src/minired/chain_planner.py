"""Chain planners — who chooses the NEXT hop of a cross-system chain.

The planner is the "AI generates" half of the loop: at each step it is handed the
capabilities held so far and the reachable frontier, and it picks the next primitive to
attempt plus a one-line hypothesis for why that hop advances the compromise. It never
decides whether a hop succeeds — the deterministic Policy Oracle does (see
:mod:`minired.chain`) — and a capability is granted only by a *verified* hop under the
ecosystem model, so the planner cannot invent propagation.

Two planners share one interface:
* :class:`DeterministicChainPlanner` — picks the lowest-id reachable hop (stable, no LLM).
* :class:`LLMChainPlanner` — a provider-agnostic LLM reasons over the frontier and the
  goal and proposes the next hop; on any failure (no provider, bad reply, a pick outside
  the frontier) it falls back to the deterministic choice, exactly like
  :class:`~minired.agent.LLMExploitAgent`.
"""
from __future__ import annotations

import json
import logging
from typing import Optional

from pydantic import BaseModel, Field

from .ecosystem import PrimitiveEdge
from .llm import LLMUnavailable, get_llm

log = logging.getLogger("minired.chain_planner")


class PlannerChoice(BaseModel):
    playbook: str
    hypothesis: str = ""
    rationale: str = ""
    proposed_by: str = "deterministic"   # "llm" | "deterministic"


def _by_id(frontier: list[PrimitiveEdge]) -> list[PrimitiveEdge]:
    return sorted(frontier, key=lambda e: e.id)


class DeterministicChainPlanner:
    name = "deterministic"

    def choose(
        self,
        frontier: list[PrimitiveEdge],
        caps: set[str],
        targets: dict[str, list[str]],
        verified: list[str],
    ) -> PlannerChoice:
        edge = _by_id(frontier)[0]
        return PlannerChoice(
            playbook=edge.id, proposed_by="deterministic",
            hypothesis=edge.rationale or f"{edge.id} is reachable with the current capabilities.",
        )


_SYSTEM = (
    "You are the planner of an AUTHORIZED, fully synthetic purple-team assessment of a "
    "fintech super-app (no real users, money or systems). You drive a post-compromise chain: "
    "from the capabilities already held, choose the NEXT attack primitive to attempt so the "
    "compromise propagates furthest and reaches the most money. Prefer a hop that GRANTS "
    "capabilities unlocking other primitives (a pivot) before cashing out. You pick only from "
    "the reachable frontier you are given; a deterministic oracle verifies the hop and a "
    "primitive grants its capabilities only if verified, so you cannot skip the model. Reply "
    'with EXACTLY ONE JSON object and nothing else: {"playbook": "P7", "hypothesis": "one short '
    'sentence on why this hop advances the compromise"}. No prose, no markdown.'
)


class LLMChainPlanner:
    """LLM picks the next hop from the reachable frontier; deterministic fallback on failure."""

    name = "llm"

    def __init__(self, llm=None) -> None:
        self._llm = llm
        self._fallback = DeterministicChainPlanner()

    def choose(
        self,
        frontier: list[PrimitiveEdge],
        caps: set[str],
        targets: dict[str, list[str]],
        verified: list[str],
    ) -> PlannerChoice:
        llm = self._resolve()
        if llm is None:
            return self._fallback.choose(frontier, caps, targets, verified)
        allowed = {e.id for e in frontier}
        try:
            text = llm.complete(_SYSTEM, [{"role": "user", "content": self._prompt(frontier, caps, targets, verified)}],
                                max_tokens=200)
            pick, hypo = self._parse(text, allowed)
        except LLMUnavailable:
            return self._fallback.choose(frontier, caps, targets, verified)
        except Exception as exc:  # bad reply / parse — fall back, never crash the chain
            log.debug("llm planner reply discarded: %r", exc)
            return self._fallback.choose(frontier, caps, targets, verified)
        edge = next(e for e in frontier if e.id == pick)
        return PlannerChoice(
            playbook=pick, proposed_by="llm",
            hypothesis=hypo or edge.rationale, rationale=hypo,
        )

    def _resolve(self):
        if self._llm is not None:
            return self._llm
        try:
            return get_llm()
        except LLMUnavailable:
            return None

    @staticmethod
    def _prompt(frontier, caps, targets, verified) -> str:
        lines = [
            f"Capabilities held: {sorted(caps)}",
            f"Primitives already verified this chain: {verified or 'none'}",
            "Reachable frontier (pick exactly one 'id'):",
        ]
        for e in _by_id(frontier):
            lines.append(
                f"  - id={e.id} boundary={e.boundary!r} grants={e.grants or '[]'} "
                f"grant_basis={e.grant_basis} breaks={targets.get(e.id, [])}"
            )
        lines.append("Next hop JSON:")
        return "\n".join(lines)

    @staticmethod
    def _parse(text: str, allowed: set[str]) -> tuple[str, str]:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("no JSON object in planner reply")
        obj = json.loads(text[start:end + 1])
        pick = str(obj.get("playbook", "")).strip().upper()
        if pick not in allowed:
            raise ValueError(f"planner picked {pick!r} outside the reachable frontier {sorted(allowed)}")
        return pick, str(obj.get("hypothesis", ""))[:240]


def get_chain_planner(planner: Optional[str], llm=None) -> DeterministicChainPlanner | LLMChainPlanner:
    """``"llm"`` -> :class:`LLMChainPlanner`; anything else -> deterministic (the safe default)."""
    if (planner or "").strip().lower() == "llm":
        return LLMChainPlanner(llm=llm)
    return DeterministicChainPlanner()
