"""Scoring metrics for Abnormal Detection — pure functions.

Every function takes ``flagged`` (timestep indices a detector raised), the
ground-truth ``onset`` (first anomalous step; ``None`` for a benign series) and
``n`` (series length). The anomaly window is ``[onset, n)``; steps before onset
are the normal region. No detector state, no I/O — just arithmetic, so the
numbers are reproducible and unit-testable on toy inputs.
"""
from __future__ import annotations


def _sets(flagged, onset, n):
    """(flagged-in-range, anomaly-window) as index sets."""
    f = {i for i in flagged if 0 <= i < n}
    window = set(range(max(0, onset), n)) if onset is not None else set()
    return f, window


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    p = tp / (tp + fp) if (tp + fp) else 0.0
    r = tp / (tp + fn) if (tp + fn) else 0.0
    f = 2 * p * r / (p + r) if (p + r) else 0.0
    return p, r, f


def precision(flagged, onset, n) -> float:
    f, window = _sets(flagged, onset, n)
    return _prf(len(f & window), len(f - window), len(window - f))[0]


def recall(flagged, onset, n) -> float:
    f, window = _sets(flagged, onset, n)
    return _prf(len(f & window), len(f - window), len(window - f))[1]


def f1(flagged, onset, n) -> float:
    f, window = _sets(flagged, onset, n)
    return _prf(len(f & window), len(f - window), len(window - f))[2]


def point_adjusted_f1(flagged, onset, n) -> float:
    """Point-adjusted F1 (Xu et al. 2018): one flag inside the true anomaly
    segment credits the whole segment as detected; flags in the normal region
    still count as false positives."""
    f, window = _sets(flagged, onset, n)
    detected = bool(f & window)
    tp = len(window) if detected else 0
    fn = 0 if detected else len(window)
    return _prf(tp, len(f - window), fn)[2]


def detection_latency(flagged, onset):
    """Steps from true onset to the first correct flag (0 = caught immediately);
    ``None`` if the anomaly was never flagged or the series is benign."""
    if onset is None:
        return None
    hits = [i for i in flagged if i >= onset]
    return (min(hits) - onset) if hits else None


def false_positive_rate(flagged, n, onset=None) -> float:
    """Fraction of NORMAL steps flagged. Normal region = steps before onset, or
    the whole series when benign (``onset is None``)."""
    normal = set(range(0, onset)) if onset is not None else set(range(n))
    if not normal:
        return 0.0
    fp = len({i for i in flagged if 0 <= i < n} & normal)
    return fp / len(normal)
