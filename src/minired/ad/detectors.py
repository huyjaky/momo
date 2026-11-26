"""Detectors under test for Abnormal Detection (Subsystem A).

Common interface: ``detect(series) -> list[int]`` returns the timestep indices a
detector flags as anomalous. The statistical detectors see ONLY the metric
``vectors`` (never the oracle); :class:`OracleDetector` is the ground-truth
reference / upper bound and re-runs the real Policy Oracle over the raw snapshots.

Design note (research): GNNs do not reliably beat flat statistical baselines
in-distribution, so these are deliberately SIMPLE strong baselines — EWMA
z-score (predictive residual) and two-sided CUSUM (change-point), plus a vote
ensemble (PulseX-style).
"""
from __future__ import annotations

import math
from collections import Counter

from ..contracts import Invariant
from ..oracle import PolicyOracle
from .features import MetricSeries

_EPS = 1e-9  # variance/sigma floor: a benign-constant metric has 0 spread


class Detector:
    """Flag anomalous timesteps in a :class:`MetricSeries`."""

    name = "detector"

    def detect(self, series: MetricSeries) -> list[int]:
        raise NotImplementedError


class OracleDetector(Detector):
    """GROUND-TRUTH REFERENCE / upper bound — NOT a detector under test.

    Re-runs the real minired :class:`PolicyOracle` over each step's raw STATE
    snapshot (exactly as ``AnomalyMonitor`` does) and flags every step on which an
    invariant is violated. Perfect by construction; the statistical detectors must
    never consult it. Returns ``[]`` when the series carries no snapshots or no
    invariants were supplied (graceful, so the harness still runs)."""

    name = "oracle"

    def __init__(self, invariants: list[Invariant] | None = None) -> None:
        self.invariants = list(invariants or [])
        self.oracle = PolicyOracle()

    def detect(self, series: MetricSeries) -> list[int]:
        snaps = getattr(series, "snapshots", None) or []
        if not self.invariants or not snaps:
            return []
        flagged: list[int] = []
        for t, snap in enumerate(snaps):
            verdicts = self.oracle.evaluate(self.invariants, snap, snap)
            if any(v.violated and not v.errored for v in verdicts):
                flagged.append(t)
        return flagged


class ZScoreDetector(Detector):
    """Predictive EWMA z-score. Per metric, the EWMA mean is the one-step
    forecast; flag a step when its residual exceeds ``k`` EWMA std-devs. A step is
    flagged if ANY metric's residual breaches the band. Sensitive to the *instant*
    of change (a spike detector)."""

    name = "zscore"

    def __init__(self, k: float = 3.0, alpha: float = 0.3, warmup: int = 2,
                 keys: list[str] | None = None) -> None:
        self.k = k
        self.alpha = alpha
        self.warmup = warmup
        self.keys = keys

    def detect(self, series: MetricSeries) -> list[int]:
        flagged: set[int] = set()
        for key in (self.keys or series.keys()):
            mean = 0.0
            var = 0.0
            for t, x in enumerate(series.column(key)):
                if t >= self.warmup:
                    sigma = math.sqrt(var)
                    if abs(x - mean) > self.k * max(sigma, _EPS):
                        flagged.add(t)
                # EWMA mean + incremental variance (update AFTER scoring).
                if t == 0:
                    mean, var = x, 0.0
                else:
                    diff = x - mean
                    mean += self.alpha * diff
                    var = (1 - self.alpha) * (var + self.alpha * diff * diff)
        return sorted(flagged)


class CusumDetector(Detector):
    """Two-sided tabular CUSUM change-point. Baseline mean/std come from the first
    ``warmup`` (assumed-benign) steps; the cumulative sums accumulate drift beyond
    a slack and trip at ``threshold`` std-devs. Flags the change-point ONWARD
    (a sustained-shift detector), so it catches a persistent anomaly with high
    recall.

    shortcut: fixed baseline from the warmup window — slow benign drift can
    accumulate false flags; upgrade to a rolling/adaptive baseline if benign
    traffic is non-stationary."""

    name = "cusum"

    def __init__(self, threshold: float = 5.0, slack: float = 0.5, warmup: int = 3,
                 keys: list[str] | None = None) -> None:
        self.threshold = threshold
        self.slack = slack
        self.warmup = warmup
        self.keys = keys

    def detect(self, series: MetricSeries) -> list[int]:
        flagged: set[int] = set()
        for key in (self.keys or series.keys()):
            col = series.column(key)
            base = col[:self.warmup] or col[:1]
            mu = sum(base) / len(base) if base else 0.0
            sigma = max(_pstdev(base, mu), _EPS)
            slack, h = self.slack * sigma, self.threshold * sigma
            s_hi = s_lo = 0.0
            for t, x in enumerate(col):
                s_hi = max(0.0, s_hi + (x - mu) - slack)
                s_lo = max(0.0, s_lo + (mu - x) - slack)
                if s_hi > h or s_lo > h:
                    flagged.add(t)
        return sorted(flagged)


class EnsembleDetector(Detector):
    """Combine statistical detectors by vote (PulseX-style). ``vote="any"`` flags a
    step raised by >=1 member (recall-biased union); ``vote="majority"`` needs more
    than half (precision-biased)."""

    name = "ensemble"

    def __init__(self, detectors: list[Detector], vote: str = "any") -> None:
        self.detectors = detectors
        self.vote = vote

    def detect(self, series: MetricSeries) -> list[int]:
        flags = [set(d.detect(series)) for d in self.detectors]
        if not flags:
            return []
        if self.vote == "any":
            return sorted(set().union(*flags))
        need = len(self.detectors) // 2 + 1
        counts = Counter(i for f in flags for i in f)
        return sorted(i for i, c in counts.items() if c >= need)


_LLM_SYS = (
    "You are an anomaly detector for a payments sandbox. You are given a time "
    "series of numeric metric vectors, one per step. Reply with ONLY the integer "
    "index of the first step where anomalous behavior begins, or -1 if none."
)


class LLMDetector(Detector):
    """Optional, best-effort. Feeds the recent metric window to a provider-agnostic
    LLM (``minired.llm.get_llm``). Graceful: if the provider is unavailable (no
    key / unreachable) or anything goes wrong it sets ``available=False`` and
    returns ``[]`` — so a run never crashes and never blocks on the network when
    no provider is configured."""

    name = "llm"

    def __init__(self, provider: str | None = None, window: int = 12, **overrides) -> None:
        self.provider = provider
        self.window = window
        self.overrides = overrides
        self.available = True
        self.error: str | None = None

    def detect(self, series: MetricSeries) -> list[int]:
        n = len(series)
        try:
            from ..llm import get_llm  # lazy: import only when actually used
            llm = get_llm(self.provider, **self.overrides)
            text = llm.complete(_LLM_SYS, [{"role": "user", "content": self._prompt(series)}],
                                max_tokens=16)
            onset = self._parse(text, n)
            self.available = True
            return list(range(onset, n)) if onset is not None else []
        except Exception as exc:  # LLMUnavailable, network, SDK, parse — skip, don't crash
            self.available = False
            self.error = repr(exc)
            return []

    def _prompt(self, series: MetricSeries) -> str:
        keys = series.keys()
        lines = [f"metrics: {','.join(keys)}"]
        for t, v in enumerate(series.vectors[-self.window:]):
            lines.append(f"step {t}: " + ",".join(f"{v.get(k, 0.0):g}" for k in keys))
        return "\n".join(lines)

    @staticmethod
    def _parse(text: str, n: int):
        tok = ""
        for ch in text or "":
            if ch.isdigit() or (ch == "-" and not tok):
                tok += ch
            elif tok:
                break
        try:
            idx = int(tok)
        except ValueError:
            return None
        return idx if 0 <= idx < n else None


def _pstdev(values: list[float], mean: float) -> float:
    if len(values) < 2:
        return 0.0
    return math.sqrt(sum((v - mean) ** 2 for v in values) / len(values))
