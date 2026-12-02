"""LLMExploitAgent — the autonomous (offensive) half of the purple-team loop.

An LLM drives observe -> hypothesize -> exploit against ONE invariant on the
in-process sandbox target, through the same :class:`SafetyProxy` every attack
uses (one egress, all guardrails). It decides only *can I break this now?* — never
*is it fixed?*. That verdict is anchored on the DETERMINISTIC playbook executor +
Policy Oracle (see :meth:`minired.sentinel.Sentinel.retest`): an LLM "I couldn't
break it" is not proof of a fix.

Robustness is the contract. A missing / unreachable LLM (``LLMUnavailable``) or any
malformed reply never crashes the loop — the agent falls back to the registered
deterministic executor ``ATTACKS[playbook]`` for the invariant and re-checks with
the oracle. Reuses llm / oracle / proxy / attacks / registry; adds no new HTTP path.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from .attacks import ATTACKS
from .config_loader import read_structured
from .contracts import Invariant
from .llm import LLMUnavailable, get_llm
from .oracle import PolicyOracle
from .proxy import SafetyProxy

log = logging.getLogger("minired.agent")

_REGISTRY = Path(__file__).resolve().parents[2] / "config" / "playbooks" / "registry.yaml"
_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}

_SYSTEM = (
    "You are an autonomous API exploit agent inside an AUTHORIZED, fully synthetic "
    "purple-team sandbox (no real users, money, or systems). Break ONE named business "
    "invariant on the target by choosing the next HTTP request. Reply with EXACTLY ONE "
    'JSON object and nothing else:\n{"method": "POST", "path": "/some/path", "json": {}}\n'
    "Use only paths from the given attack surface. No prose, no markdown fences."
)


class ExploitResult(BaseModel):
    """Outcome of one exploit attempt against an invariant."""

    confirmed: bool
    steps: int
    method_used: str = "llm"           # "llm" | "playbook"
    path: str = ""
    before: dict[str, Any] = Field(default_factory=dict)
    after: dict[str, Any] = Field(default_factory=dict)


def _playbook_for_invariant(
    invariant_id: str, prefer: Optional[str] = None, registry_path: Path = _REGISTRY
) -> Optional[str]:
    """The playbook whose registry ``targets`` include ``invariant_id`` and that has a
    registered executor. ``prefer`` (e.g. the detected playbook) wins when eligible."""
    try:
        data = read_structured(registry_path)
    except Exception:  # registry unreadable -> still honour an explicit, runnable preference
        return prefer if prefer in ATTACKS else None
    eligible = [
        pb["id"]
        for pb in data.get("playbooks", [])
        if invariant_id in (pb.get("targets") or []) and pb.get("id") in ATTACKS
    ]
    if prefer and prefer in eligible:
        return prefer
    return eligible[0] if eligible else (prefer if prefer in ATTACKS else None)


class LLMExploitAgent:
    def __init__(self, proxy: SafetyProxy, surface: Any, llm=None) -> None:
        self.proxy = proxy
        self.surface = surface
        self._llm = llm  # None -> resolved lazily via get_llm() (LLMUnavailable -> fallback)

    async def exploit(self, invariant_id: str, hint_evidence: dict, max_steps: int = 4) -> ExploitResult:
        oracle = PolicyOracle()
        inv = Invariant(id=invariant_id, description=invariant_id, rule="")
        steps = 0
        llm = self._resolve_llm()
        if llm is not None:
            for i in range(max_steps):
                steps = i + 1
                try:
                    state = await self._state()
                    action = self._next_action(llm, invariant_id, hint_evidence, state)
                    before = await self._state()
                    await self.proxy.request(
                        action["method"], action["path"], json=action["json"],
                        action=f"llm exploit step {steps}",
                    )
                    after = await self._state()
                except LLMUnavailable:
                    break  # LLM died mid-loop -> deterministic fallback
                except Exception as exc:  # bad reply / rejected action -> try again, then fall back
                    log.debug("llm exploit step %d discarded: %r", steps, exc)
                    continue
                if self._caused(oracle, inv, before, after):
                    return ExploitResult(
                        confirmed=True, steps=steps, method_used="llm",
                        path=action["path"], before=before, after=after,
                    )

        # FALLBACK: the registered deterministic playbook executor for this invariant.
        playbook = _playbook_for_invariant(invariant_id, prefer=hint_evidence.get("playbook"))
        if playbook is None:
            return ExploitResult(confirmed=False, steps=steps, method_used="playbook")
        path, before, after = await ATTACKS[playbook](self.proxy)
        return ExploitResult(
            confirmed=self._caused(oracle, inv, before, after),
            steps=steps, method_used="playbook",
            path=self._breach_path(path), before=before, after=after,
        )

    # -- helpers -------------------------------------------------------------
    def _resolve_llm(self):
        if self._llm is not None:
            return self._llm
        try:
            return get_llm()
        except LLMUnavailable:
            return None

    async def _state(self) -> dict:
        return (await self.proxy.get("/state", action="observe state")).json()

    def _next_action(self, llm, invariant_id: str, hint: dict, state: dict) -> dict:
        user = (
            f"Invariant to break: {invariant_id}\n"
            f"Observed hint: {json.dumps(hint, default=str)[:800]}\n"
            f"Attack surface (method path):\n{self._render_surface()}\n"
            f"Current target state:\n{json.dumps(state, default=str)[:2000]}\n"
            "Next action JSON:"
        )
        return self._parse_action(llm.complete(_SYSTEM, [{"role": "user", "content": user}], max_tokens=256))

    def _render_surface(self) -> str:
        eps = getattr(self.surface, "endpoints", None)
        if eps:
            return "\n".join(f"{e.method} {e.path}" for e in eps)
        return str(self.surface)[:1000]

    @staticmethod
    def _parse_action(text: str) -> dict:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("no JSON object in LLM reply")
        obj = json.loads(text[start:end + 1])
        method, path = str(obj["method"]).upper(), str(obj["path"])
        if method not in _METHODS or not path.startswith("/"):
            raise ValueError(f"unsafe/invalid action: {method} {path}")
        return {"method": method, "path": path, "json": obj.get("json")}

    @staticmethod
    def _breach_path(path) -> str:
        """The last state-mutating hop's URL (the actual breach), not the trailing read."""
        hops = getattr(path, "hops", []) or []
        muts = [h for h in hops if str(h.request.get("method", "")).upper() != "GET"]
        return (muts or hops)[-1].request.get("url", "") if hops else ""

    @staticmethod
    def _violated(oracle: PolicyOracle, inv: Invariant, before: dict, after: dict) -> bool:
        return any(v.violated for v in oracle.evaluate([inv], before, after))

    @classmethod
    def _caused(cls, oracle: PolicyOracle, inv: Invariant, before: dict, after: dict) -> bool:
        """The invariant breaks in ``after`` but held in ``before``: this action caused the
        breach. Checks are state predicates over ``after``, so a breach already present
        before the action would otherwise be credited to any action at all."""
        return (cls._violated(oracle, inv, before, after)
                and not cls._violated(oracle, inv, before, before))
