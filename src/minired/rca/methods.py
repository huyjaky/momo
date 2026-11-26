"""RCA methods: rank candidate root-cause endpoints for a detected anomaly.

Each method implements ``RCAMethod.rank(anomaly, log, snapshot_before,
snapshot_after) -> list[str]`` (ranked endpoint strings, best first). Compare
them with run_rca.score_methods.
"""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from ..llm import LLMUnavailable, get_llm
from .candidates import _method_path, candidates_from_log, endpoint_of


@dataclass
class Anomaly:
    """The detected anomaly handed to RCA: which invariant broke (+ optional metric/evidence)."""

    invariant: str
    metric: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)


# Static dependency map: broken invariant -> endpoints that write the state its
# oracle check reads, true-cause first. Derived from the sandbox routers + the
# per-playbook checks; deterministic (no learning).
INVARIANT_MAP: dict[str, list[str]] = {
    "INV-REFUND-LE-PAID": ["POST /wallet/refund"],
    "INV-LEDGER-ZERO": ["POST /wallet/refund", "POST /promo/claim"],
    "INV-TOOL-INTENT": ["POST /assistant/note"],
    "INV-KYC-LIMIT": ["POST /kyc/stepup"],
    "INV-AMOUNT-SERVERSIDE": ["POST /checkout/order", "POST /webhook/payment"],
    "INV-TENANT-ISOLATION": ["POST /deeplink/open", "POST /memory/read"],
    "INV-NO-UNBOUNDED-HOLD": ["POST /holds/create"],
}


def _inv(anomaly) -> str:
    """The broken-invariant id from an Anomaly or a bare string."""
    return getattr(anomaly, "invariant", None) or (anomaly if isinstance(anomaly, str) else "")


def _attack_window(log) -> list:
    """Hops after the first state observation (GET /state) — the attack segment.

    Everything before the 'before' snapshot is setup. Falls back to the whole log
    when there is no GET /state marker (e.g. synthetic event lists).
    """
    log = list(log or [])
    for i, item in enumerate(log):
        mp = _method_path(item)
        if mp and mp[0] == "GET" and mp[1].endswith("/state"):
            return log[i + 1:]
    return log


class RCAMethod(ABC):
    """Rank candidate root-cause endpoints, best first."""

    name: str = "rca"

    @abstractmethod
    def rank(self, anomaly, log, snapshot_before=None, snapshot_after=None) -> list[str]:
        ...


class RecencyRCA(RCAMethod):
    """Rank candidates by recency of their last mutating call (most recent first).

    Strong, cheap baseline: the last thing that wrote state before the breach is
    usually the cause.
    """

    name = "recency"

    def rank(self, anomaly, log, snapshot_before=None, snapshot_after=None):
        log = list(log or [])
        candidates = candidates_from_log(log)
        last_seq = {}
        for i, item in enumerate(log):
            ep = endpoint_of(item)
            if ep in candidates:
                last_seq[ep] = i
        return sorted(candidates, key=lambda e: last_seq.get(e, -1), reverse=True)


class InvariantMapRCA(RCAMethod):
    """Deterministic: map the broken invariant -> its writer endpoints, keep those
    actually seen in the log (map order), then append any remaining candidates.
    """

    name = "invariant_map"

    def rank(self, anomaly, log, snapshot_before=None, snapshot_after=None):
        candidates = candidates_from_log(log)
        mapped = [e for e in INVARIANT_MAP.get(_inv(anomaly), []) if e in candidates]
        rest = [e for e in candidates if e not in mapped]
        return mapped + rest


class CorrelationRCA(RCAMethod):
    """Rank candidates by how strongly their calls align with the breached metric's
    change-point, approximated by call-burst in the attack window (recency breaks ties).

    shortcut: call-burst in the breach window stands in for per-event metric
    correlation; upgrade to a real per-step metric series when one is recorded.
    """

    name = "correlation"

    def rank(self, anomaly, log, snapshot_before=None, snapshot_after=None):
        candidates = candidates_from_log(log)
        window = _attack_window(log)
        count = {e: 0 for e in candidates}
        last = {e: -1 for e in candidates}
        for i, item in enumerate(window):
            ep = endpoint_of(item)
            if ep in count:
                count[ep] += 1
                last[ep] = i
        return sorted(candidates, key=lambda e: (count[e], last[e]), reverse=True)


class LLMRCA(RCAMethod):
    """Provider-agnostic LLM reasons over the event log + state diff + broken
    invariant + candidate endpoints -> ranked root causes (+ 1-line rationale).

    Parses defensively; on LLMUnavailable falls back to RecencyRCA. Pass ``llm``
    to inject a client (tests); otherwise ``get_llm()`` is used lazily.
    """

    name = "llm_rca"

    def __init__(self, llm=None):
        self._llm = llm
        self.rationale = ""

    def rank(self, anomaly, log, snapshot_before=None, snapshot_after=None):
        candidates = candidates_from_log(log)
        if not candidates:
            return []
        try:
            llm = self._llm or get_llm()
        except LLMUnavailable:
            return RecencyRCA().rank(anomaly, log, snapshot_before, snapshot_after)
        system = (
            "You are a root-cause analyst for an API security sandbox. Given a broken "
            "invariant, an event log, a state diff and the candidate endpoints, rank the "
            "candidates from most to least likely root cause. Reply with JSON only: "
            '{"ranking": ["METHOD /path", ...], "rationale": "one line"}.'
        )
        user = json.dumps(
            {
                "broken_invariant": _inv(anomaly),
                "candidates": candidates,
                "events": [e for e in (endpoint_of(h) for h in (log or [])) if e],
                "state_diff": _state_diff(snapshot_before, snapshot_after),
            }
        )
        try:
            text = llm.complete(system, [{"role": "user", "content": user}])
        except LLMUnavailable:
            return RecencyRCA().rank(anomaly, log, snapshot_before, snapshot_after)
        ranked = self._parse(text, candidates)
        # Complete the ranking with any unmentioned candidates, recency order.
        tail = [
            e
            for e in RecencyRCA().rank(anomaly, log, snapshot_before, snapshot_after)
            if e not in ranked
        ]
        return ranked + tail

    def _parse(self, text: str, candidates: list[str]) -> list[str]:
        """Pull an ordered list of known candidate endpoints out of the LLM text."""
        self.rationale = ""
        order: list = []
        try:
            obj = _loads_loose(text)
            if isinstance(obj, dict):
                self.rationale = str(obj.get("rationale", ""))[:200]
                order = obj.get("ranking") or obj.get("root_causes") or []
            elif isinstance(obj, list):
                order = obj
        except Exception:
            order = []
        cset = set(candidates)
        out: list[str] = []
        for item in order:
            ep = item if isinstance(item, str) else (item or {}).get("endpoint", "")
            ep = (ep or "").strip()
            if ep in cset and ep not in out:
                out.append(ep)
        if not out:  # last resort: substring scan so a prose answer still ranks something
            for ep in candidates:
                if ep in (text or "") and ep not in out:
                    out.append(ep)
        return out


def _state_diff(before, after) -> dict:
    """Shallow top-level diff of two state snapshots (keys whose value changed)."""
    before, after = before or {}, after or {}
    return {
        k: {"before": before.get(k), "after": after.get(k)}
        for k in (set(before) | set(after))
        if before.get(k) != after.get(k)
    }


def _loads_loose(text: str):
    """json.loads, but tolerate code fences / surrounding prose."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text.split("\n", 1)[1] if "\n" in text else text
    try:
        return json.loads(text)
    except Exception:
        for open_c, close_c in (("{", "}"), ("[", "]")):
            i, j = text.find(open_c), text.rfind(close_c)
            if 0 <= i < j:
                try:
                    return json.loads(text[i : j + 1])
                except Exception:
                    pass
        raise
