"""Tests for the RCA subsystem: metrics correctness, per-method top-1 on a clear
synthetic case (incl. a MOCKED LLM), and method separation via score_methods.

No network: the LLM is mocked / forced unavailable.
"""
from __future__ import annotations

import json

import pytest

from minired.llm import LLMUnavailable
from minired.rca import (Anomaly, CorrelationRCA, InvariantMapRCA, LLMRCA,
                         RCACase, RCAMethod, RecencyRCA, ac_at_k, avg_at_k,
                         candidates_from_log, map_at_k, mrr, render_table,
                         score_methods)


def _ev(method: str, path: str) -> dict:
    return {"method": method, "path": path}


# A clear case: /checkout/order is the obvious last mutator and the invariant
# (INV-AMOUNT-SERVERSIDE) maps to it. /checkout/cart is an earlier setup mutator.
X = "POST /checkout/order"
LOG_X = [
    _ev("POST", "/admin/reset"),   # infra — excluded from candidates
    _ev("POST", "/checkout/cart"),  # earlier mutator (setup)
    _ev("GET", "/state"),           # the 'before' snapshot marker
    _ev("POST", "/checkout/order"),  # X — last mutator
    _ev("GET", "/state"),           # the 'after' snapshot marker
]
ANOM_X = Anomaly(invariant="INV-AMOUNT-SERVERSIDE")


# --------------------------------------------------------------------------- #
# 1. Metric correctness on toy ranked lists.                                   #
# --------------------------------------------------------------------------- #
def test_metrics_true_at_rank_3():
    ranked, true = ["a", "b", "c", "d", "e"], "c"
    assert ac_at_k(ranked, true, 1) == 0.0
    assert ac_at_k(ranked, true, 3) == 1.0
    assert ac_at_k(ranked, true, 5) == 1.0
    assert mrr(ranked, true) == pytest.approx(1 / 3)
    assert map_at_k(ranked, true, 5) == pytest.approx(1 / 3)
    # Avg@5 = mean(AC@1..AC@5) = mean(0,0,1,1,1) = 0.6
    assert avg_at_k(ranked, true, 5) == pytest.approx(0.6)


def test_metrics_true_at_rank_2():
    ranked, true = ["x", "c"], "c"
    assert ac_at_k(ranked, true, 1) == 0.0
    assert mrr(ranked, true) == pytest.approx(0.5)
    assert map_at_k(ranked, true, 5) == pytest.approx(0.5)
    # mean(0,1,1,1,1) = 0.8
    assert avg_at_k(ranked, true, 5) == pytest.approx(0.8)


def test_metrics_true_absent_is_zero():
    ranked, true = ["a", "b"], "z"
    assert ac_at_k(ranked, true, 5) == 0.0
    assert avg_at_k(ranked, true, 5) == 0.0
    assert mrr(ranked, true) == 0.0
    assert map_at_k(ranked, true, 5) == 0.0


def test_candidates_exclude_reads_and_infra():
    cands = candidates_from_log(LOG_X)
    assert cands == ["POST /checkout/cart", "POST /checkout/order"]
    assert "POST /admin/reset" not in cands
    assert "GET /state" not in cands


# --------------------------------------------------------------------------- #
# 2. Each method ranks the obvious root cause X at top-1 (AC@1 == 1.0).         #
# --------------------------------------------------------------------------- #
def test_recency_ranks_last_mutator_top1():
    ranked = RecencyRCA().rank(ANOM_X, LOG_X)
    assert ranked[0] == X
    assert ac_at_k(ranked, X, 1) == 1.0


def test_invariant_map_ranks_mapped_endpoint_top1():
    ranked = InvariantMapRCA().rank(ANOM_X, LOG_X)
    assert ranked[0] == X
    assert ac_at_k(ranked, X, 1) == 1.0


def test_correlation_ranks_breach_window_endpoint_top1():
    ranked = CorrelationRCA().rank(ANOM_X, LOG_X)
    assert ranked[0] == X


class _MockLLM:
    """Returns a fixed JSON ranking — no network."""

    def __init__(self, ranking):
        self._ranking = ranking

    def complete(self, system, messages, **kw):
        return json.dumps({"ranking": self._ranking, "rationale": "mock"})


class _UnavailableLLM:
    def complete(self, system, messages, **kw):
        raise LLMUnavailable("test: no provider")


def test_llm_rca_uses_mocked_ranking_top1():
    ranked = LLMRCA(llm=_MockLLM([X])).rank(ANOM_X, LOG_X, {}, {})
    assert ranked[0] == X
    assert ac_at_k(ranked, X, 1) == 1.0


def test_llm_rca_falls_back_to_recency_when_unavailable():
    # complete() raises LLMUnavailable -> fall back to recency (last mutator = X).
    ranked = LLMRCA(llm=_UnavailableLLM()).rank(ANOM_X, LOG_X, {}, {})
    assert ranked[0] == X


# --------------------------------------------------------------------------- #
# 3. score_methods over 2 tiny labeled cases: good method's Avg@5 > trivial's.  #
# --------------------------------------------------------------------------- #
CASE_REFUND = RCACase(
    name="refund",
    invariant="INV-REFUND-LE-PAID",
    true_endpoint="POST /wallet/refund",
    log=[
        _ev("POST", "/admin/reset"),
        _ev("POST", "/wallet/topup"),
        _ev("POST", "/miniapp/mini_acme/order"),
        _ev("GET", "/state"),
        _ev("POST", "/wallet/refund"),
        _ev("POST", "/wallet/refund"),
        _ev("GET", "/state"),
    ],
)
CASE_CHECKOUT = RCACase(
    name="checkout",
    invariant="INV-AMOUNT-SERVERSIDE",
    true_endpoint="POST /checkout/order",
    log=LOG_X,
)


class _OldestFirstRCA(RCAMethod):
    """Trivial baseline: ranks the oldest mutator first (true cause ends up last)."""

    name = "oldest"

    def rank(self, anomaly, log, snapshot_before=None, snapshot_after=None):
        return list(reversed(RecencyRCA().rank(anomaly, log, snapshot_before, snapshot_after)))


def test_score_methods_table_and_separation():
    cases = [CASE_REFUND, CASE_CHECKOUT]
    methods = {"invariant_map": InvariantMapRCA(), "oldest": _OldestFirstRCA()}
    results = score_methods(cases, methods=methods)

    # Both cases + macro present per method.
    assert set(results) == {"invariant_map", "oldest"}
    assert set(results["invariant_map"]["cases"]) == {"refund", "checkout"}

    good = results["invariant_map"]["macro"]["Avg@5"]
    trivial = results["oldest"]["macro"]["Avg@5"]
    assert good == pytest.approx(1.0)
    assert good > trivial  # separation exists

    table = render_table(results)
    assert isinstance(table, str)
    assert "Avg@5" in table
    assert "invariant_map" in table and "oldest" in table


def test_default_score_methods_runs_over_cases():
    # Default (deterministic) methods all run with no network and return a table.
    results = score_methods([CASE_REFUND, CASE_CHECKOUT])
    assert {"recency", "invariant_map", "correlation"} <= set(results)
    # The deterministic methods find the true cause at top-1 on these clear cases.
    assert results["recency"]["macro"]["AC@1"] == pytest.approx(1.0)
    assert results["invariant_map"]["macro"]["AC@1"] == pytest.approx(1.0)
