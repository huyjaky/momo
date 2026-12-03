"""AI ecosystem reasoning slice: LLM proposes trust edges, the validator adjudicates (offline stubs)."""
import json
from pathlib import Path

from minired.ecosystem import load_ecosystem
from minired.ecosystem_reasoner import apply_approved, reason
from minired.llm import LLMUnavailable

ROOT = Path(__file__).resolve().parents[1]
ECO = load_ecosystem(ROOT / "config" / "ecosystem" / "superapp.yaml")
CTX = ROOT / "config" / "ecosystem" / "context" / "superapp_ops_notes.md"
TRUTH = ROOT / "config" / "ecosystem" / "context" / "superapp_ops_notes.truth.yaml"


class _StubLLM:
    """A careful reader plus three mistakes the validator must catch."""

    def complete(self, system, messages, **kw):
        assert "truth" not in messages[-1]["content"].lower(), "held-out truth must never reach the LLM"
        edges = [
            {"primitive": "P7", "grants": ["merchant:tenantB:credentials"],
             "quote": "The private merchant payload that the deeplink hijack (P7) exposes embeds tenant B's ops API key"},
            {"primitive": "P7", "grants": ["wallet:refund"],
             "quote": "so whoever holds it can call the refund API"},
            {"primitive": "P4", "grants": ["promo:claim"],
             "quote": "fully verified accounts are eligible for the welcome promotion campaign"},
            {"primitive": "P5", "grants": ["payments:hold"],
             "quote": "trusted settlers may place holds on customer balances"},
            # mistakes:
            {"primitive": "P8", "grants": ["wallet:refund"], "quote": "P8 leaks refund tokens to attackers"},
            {"primitive": "P9", "grants": ["ledger:admin"],
             "quote": "writes through the ledger with a service account"},
            {"primitive": "P42", "grants": ["wallet:refund"], "quote": "The same ops key is scoped for customer refunds"},
        ]
        return "Here you go:\n" + json.dumps({"edges": edges})


class _NoProvider:
    def complete(self, *a, **kw):
        raise LLMUnavailable("set ANTHROPIC_API_KEY")


def _row(rep, name):
    return next(r for r in rep.results if r.proposer == name)


def test_validator_keeps_only_grounded_known_edges():
    llm = _row(reason(ECO, CTX, TRUTH, llm=_StubLLM()), "llm")
    got = {(e.primitive, e.grant) for e in llm.accepted}
    assert got == {("P7", "merchant:tenantB:credentials"), ("P7", "wallet:refund"),
                   ("P4", "promo:claim"), ("P5", "payments:hold")}
    assert all(e.status == "hypothesized" and not e.approved for e in llm.accepted)
    reasons = sorted(r.reason for r in llm.rejected)
    assert reasons[0].startswith("quote not found")          # invented quote
    assert reasons[1].startswith("unknown capability")       # ledger:admin
    assert reasons[2].startswith("unknown primitive")        # P42
    assert llm.metrics.precision == 1.0 and llm.metrics.recall == 0.8   # missed P8 -> user context


def test_deterministic_baselines_are_scored_on_the_same_truth():
    rep = reason(ECO, CTX, TRUTH, use_llm=False)
    lexical, static = _row(rep, "lexical"), _row(rep, "static")
    # Lexical falls for the negated sentence (P8 -> wallet:refund) and misses paraphrases.
    assert ("P8", "wallet:refund") in {(e.primitive, e.grant) for e in lexical.accepted}
    assert any("ledger:admin" in r.reason for r in lexical.rejected)
    assert lexical.metrics.false_positives == 1 and lexical.metrics.recall < 1
    # Static model: P7 -> payments:hold has no evidence here; P5 -> payments:hold is missing.
    assert static.metrics.false_positives >= 1 and static.metrics.false_negatives >= 1
    assert [r.proposer for r in rep.results] == ["static", "lexical"]


def test_no_provider_is_reported_not_faked():
    llm = _row(reason(ECO, CTX, TRUTH, llm=_NoProvider()), "llm")
    assert llm.available is False and "ANTHROPIC_API_KEY" in llm.note and llm.accepted == []


def test_only_human_approved_edges_enter_the_model_as_modeled():
    edges = _row(reason(ECO, CTX, TRUTH, llm=_StubLLM()), "llm").accepted
    p5 = next(e for e in edges if e.primitive == "P5")
    assert "payments:hold" not in apply_approved(ECO, edges).by_id("P5").grants   # none approved yet
    p5.approved = True
    new = apply_approved(ECO, edges).by_id("P5")
    assert "payments:hold" in new.grants and new.grant_basis == "modeled"
    assert "payments:hold" not in ECO.by_id("P5").grants, "the loaded model is never mutated"
