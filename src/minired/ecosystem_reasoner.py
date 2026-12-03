"""AI ecosystem reasoning slice — an LLM proposes trust edges; code decides what survives.

Input: a free-text context document about the (synthetic) ecosystem. The LLM proposes
edges ``(primitive, grants, quote)`` meaning "once this primitive is verified, the attacker
plausibly holds these capabilities, because the document says <quote>". It never sees the
held-out truth file.

The validator accepts an edge only if the primitive exists in the ecosystem model, every
capability is one the model already knows, and the quote occurs VERBATIM in the document.
Survivors are labelled ``hypothesized`` and are NOT used by the chain until a human
approves them (:func:`apply_approved`, which adds them as ``modeled`` grants). Every
proposer, LLM or deterministic, goes through the same validator and the same metrics:

* ``static``  — the hand-written ecosystem model's grants (what MiniRed assumes today);
* ``lexical`` — a sentence names a primitive id and a backticked capability (fooled by
  negation, blind to paraphrase);
* ``llm``     — the configured provider via :func:`minired.llm.get_llm`.

No provider configured -> the LLM row is reported as unavailable, never faked.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from .config_loader import read_structured
from .ecosystem import Ecosystem
from .llm import LLMUnavailable, get_llm

HYPOTHESIZED = "hypothesized"
_MIN_QUOTE = 20


class EdgeProposal(BaseModel):
    primitive: str
    grants: list[str] = Field(default_factory=list)
    quote: str = ""
    reason: str = ""
    proposed_by: str = ""


class ValidatedEdge(BaseModel):
    primitive: str
    grant: str
    quote: str
    proposed_by: str
    status: str = HYPOTHESIZED         # hypothesized until a human approves it
    approved: bool = False


class Rejection(BaseModel):
    proposal: EdgeProposal
    reason: str


class Metrics(BaseModel):
    precision: float
    recall: float
    f1: float
    true_positives: int
    false_positives: int
    false_negatives: int


class ProposerResult(BaseModel):
    proposer: str
    available: bool = True
    note: str = ""
    accepted: list[ValidatedEdge] = Field(default_factory=list)
    rejected: list[Rejection] = Field(default_factory=list)
    metrics: Optional[Metrics] = None


class ReasoningReport(BaseModel):
    context: str
    results: list[ProposerResult]
    notes: list[str] = Field(default_factory=list)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def known_capabilities(eco: Ecosystem) -> set[str]:
    return {c for p in eco.primitives for c in (*p.requires, *p.grants)}


def validate(proposals: list[EdgeProposal], eco: Ecosystem, doc: str,
             ) -> tuple[list[ValidatedEdge], list[Rejection]]:
    """Code adjudicates: known primitive, known capabilities, verbatim quote."""
    prims, caps, text = {p.id for p in eco.primitives}, known_capabilities(eco), _norm(doc)
    accepted, rejected, seen = [], [], set()
    for p in proposals:
        q = _norm(p.quote)
        unknown = [g for g in p.grants if g not in caps]
        if p.primitive not in prims:
            rejected.append(Rejection(proposal=p, reason=f"unknown primitive {p.primitive!r}"))
        elif not p.grants:
            rejected.append(Rejection(proposal=p, reason="no capability proposed"))
        elif unknown:
            rejected.append(Rejection(proposal=p, reason=f"unknown capability {unknown}"))
        elif len(q) < _MIN_QUOTE or q not in text:
            rejected.append(Rejection(proposal=p, reason="quote not found verbatim in the context"))
        else:
            for g in p.grants:
                if (p.primitive, g) not in seen:
                    seen.add((p.primitive, g))
                    accepted.append(ValidatedEdge(primitive=p.primitive, grant=g, quote=q,
                                                  proposed_by=p.proposed_by))
    return accepted, rejected


def score(edges: list[ValidatedEdge], truth: set[tuple[str, str]]) -> Metrics:
    got = {(e.primitive, e.grant) for e in edges}
    tp, fp, fn = len(got & truth), len(got - truth), len(truth - got)
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return Metrics(precision=round(p, 3), recall=round(r, 3),
                   f1=round(2 * p * r / (p + r), 3) if p + r else 0.0,
                   true_positives=tp, false_positives=fp, false_negatives=fn)


# ── proposers ───────────────────────────────────────────────────────────────
def lexical_proposals(doc: str) -> list[EdgeProposal]:
    out = []
    for sent in re.split(r"(?<=[.!?])\s+|\n", doc):
        caps = re.findall(r"`([a-z]\w*(?::\w+)+)`", sent)
        for pid in sorted(set(re.findall(r"\bP\d+\b", sent))) if caps else []:
            out.append(EdgeProposal(primitive=pid, grants=caps, quote=sent, proposed_by="lexical"))
    return out


_SYSTEM = (
    "You analyse the trust relationships of a FULLY SYNTHETIC fintech super-app for an "
    "authorized assessment. From the context document, extract trust edges: once a listed "
    "primitive is exploited, which listed capabilities does the attacker plausibly hold? Use "
    "ONLY primitive ids and capability strings from the lists given. Every edge must carry a "
    "quote copied VERBATIM from the document that supports it; skip anything the document "
    "negates or does not support. Reply with EXACTLY ONE JSON object and nothing else: "
    '{"edges": [{"primitive": "P7", "grants": ["cap"], "quote": "verbatim sentence", '
    '"reason": "short"}]}'
)


def _prompt(eco: Ecosystem, doc: str) -> str:
    prims = "\n".join(f"  - {p.id}: {p.boundary}" for p in eco.primitives)
    caps = ", ".join(sorted(known_capabilities(eco)))
    return f"Primitives:\n{prims}\nCapabilities: {caps}\n\nContext document:\n{doc}\n\nEdges JSON:"


def llm_proposals(eco: Ecosystem, doc: str, llm) -> list[EdgeProposal]:
    text = llm.complete(_SYSTEM, [{"role": "user", "content": _prompt(eco, doc)}], max_tokens=1500)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("LLM reply contained no JSON object")
    edges = json.loads(m.group(0)).get("edges") or []
    return [EdgeProposal(primitive=str(e.get("primitive", "")), grants=[str(g) for g in e.get("grants") or []],
                         quote=str(e.get("quote", "")), reason=str(e.get("reason", "")), proposed_by="llm")
            for e in edges if isinstance(e, dict)]


# ── runner ──────────────────────────────────────────────────────────────────
def load_truth(path: str | Path) -> set[tuple[str, str]]:
    return {(e["primitive"], e["grant"]) for e in (read_structured(path) or {}).get("edges", [])}


def reason(eco: Ecosystem, context_path: str | Path, truth_path: str | Path, llm=None,
           use_llm: bool = True) -> ReasoningReport:
    doc = Path(context_path).read_text(encoding="utf-8")
    truth = load_truth(truth_path)
    results = []

    # The static model carries no document evidence: scored, not quote-validated.
    static = [ValidatedEdge(primitive=p.id, grant=g, quote="", proposed_by="static", status="static")
              for p in eco.primitives for g in p.grants]
    results.append(ProposerResult(proposer="static", accepted=static, metrics=score(static, truth),
                                  note="hand-written model; no document evidence"))

    acc, rej = validate(lexical_proposals(doc), eco, doc)
    results.append(ProposerResult(proposer="lexical", accepted=acc, rejected=rej, metrics=score(acc, truth)))

    if use_llm:
        try:
            acc, rej = validate(llm_proposals(eco, doc, llm or get_llm()), eco, doc)
            results.append(ProposerResult(proposer="llm", accepted=acc, rejected=rej,
                                          metrics=score(acc, truth)))
        except LLMUnavailable as exc:
            results.append(ProposerResult(proposer="llm", available=False, note=str(exc)))
        except Exception as exc:  # malformed reply: report it, never invent edges
            results.append(ProposerResult(proposer="llm", available=False, note=f"unusable reply: {exc!r}"))

    return ReasoningReport(context=str(context_path), results=results, notes=[
        "Accepted edges are HYPOTHESES: the chain uses one only after a human approves it, "
        "and it then enters as a modeled grant (its hops stay 'locally verified').",
        "Metrics compare against a held-out truth file the reasoner never sees; one small "
        "synthetic document, so they show the method, not a benchmark.",
    ])


def apply_approved(eco: Ecosystem, edges: list[ValidatedEdge]) -> Ecosystem:
    """Human-approved edges -> a NEW ecosystem with them added as modeled grants."""
    out = eco.model_copy(deep=True)
    for e in edges:
        prim = out.by_id(e.primitive) if e.approved else None
        if prim is not None and e.grant not in prim.grants:
            prim.grants.append(e.grant)
            # shortcut: basis is per primitive, so one modeled grant marks all its grants modeled
            prim.grant_basis = "modeled"
            prim.rationale = f"{prim.rationale} [approved hypothesis] {e.quote}".strip()
    return out
