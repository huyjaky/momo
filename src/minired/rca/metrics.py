"""RCAEval/BARO ranking metrics over (ranked_list, true_root_cause).

Each is a pure per-case function; macro-averaging across cases happens in
run_rca.score_methods.
"""
from __future__ import annotations


def _rank_of(ranked: list[str], true: str) -> int | None:
    """1-indexed position of ``true`` in ``ranked``; None if absent."""
    for i, c in enumerate(ranked, start=1):
        if c == true:
            return i
    return None


def ac_at_k(ranked: list[str], true: str, k: int) -> float:
    """AC@k: 1.0 if the true root cause is in the top-k, else 0.0."""
    return 1.0 if true in ranked[:k] else 0.0


def avg_at_k(ranked: list[str], true: str, k: int = 5) -> float:
    """Avg@k = mean of AC@1..AC@k (RCAEval)."""
    if k < 1:
        return 0.0
    return sum(ac_at_k(ranked, true, i) for i in range(1, k + 1)) / k


def mrr(ranked: list[str], true: str) -> float:
    """Mean reciprocal rank (single case): 1/rank, 0 if absent."""
    r = _rank_of(ranked, true)
    return 1.0 / r if r else 0.0


def map_at_k(ranked: list[str], true: str, k: int = 5) -> float:
    """MAP@k with a single relevant item = 1/rank if rank<=k, else 0."""
    r = _rank_of(ranked, true)
    return 1.0 / r if (r and r <= k) else 0.0
