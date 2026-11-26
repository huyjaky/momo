"""Scoring harness for Abnormal Detection — score every detector over labeled runs.

A :class:`Run` is one booted episode: a :class:`MetricSeries` plus its ground-truth
``onset`` (``None`` = benign control) and a ``seed``. :func:`score_detectors` runs
each detector over every run, computes the metrics per case, macro-averages across
cases, and reports consistency (F1 std across seeds) plus FPR from the benign
controls. :func:`render_table` renders the comparison table.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import metrics as M
from .detectors import CusumDetector, Detector, EnsembleDetector, OracleDetector, ZScoreDetector
from .features import MetricSeries


@dataclass
class Run:
    """One labeled episode. ``onset is None`` marks a benign control run."""

    case: str
    series: MetricSeries
    onset: int | None
    seed: int = 0


def default_detectors(invariants=None) -> list[Detector]:
    """Reference + the simple strong baselines + their any-vote ensemble."""
    z, c = ZScoreDetector(), CusumDetector()
    return [OracleDetector(invariants), z, c, EnsembleDetector([z, c], vote="any")]


def _mean(xs) -> float:
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def _pstdev(xs) -> float:
    xs = list(xs)
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return (sum((x - m) ** 2 for x in xs) / len(xs)) ** 0.5


def score_detectors(runs, detectors: list[Detector] | None = None, invariants=None) -> dict:
    """Score each detector over ``runs``; return a results dict (per-case + macro)."""
    runs = list(runs)
    if detectors is None:
        detectors = default_detectors(invariants)
    cases = sorted({r.case for r in runs if r.onset is not None})
    out: dict = {"cases": cases, "n_runs": len(runs), "detectors": {}}

    for d in detectors:
        per_case: dict[str, dict[str, list]] = {}
        fprs: list[float] = []
        for r in runs:
            flagged = d.detect(r.series)
            n = len(r.series)
            if r.onset is None:  # benign control -> FPR only
                fprs.append(M.false_positive_rate(flagged, n))
                continue
            pc = per_case.setdefault(r.case, {"f1": [], "p": [], "r": [], "paf1": [], "lat": []})
            pc["f1"].append(M.f1(flagged, r.onset, n))
            pc["p"].append(M.precision(flagged, r.onset, n))
            pc["r"].append(M.recall(flagged, r.onset, n))
            pc["paf1"].append(M.point_adjusted_f1(flagged, r.onset, n))
            lat = M.detection_latency(flagged, r.onset)
            if lat is not None:
                pc["lat"].append(lat)

        case_means = {c: {k: _mean(v) for k, v in pc.items()} for c, pc in per_case.items()}
        all_lat = [x for pc in per_case.values() for x in pc["lat"]]
        out["detectors"][d.name] = {
            "f1": _mean(cm["f1"] for cm in case_means.values()),
            "precision": _mean(cm["p"] for cm in case_means.values()),
            "recall": _mean(cm["r"] for cm in case_means.values()),
            "pa_f1": _mean(cm["paf1"] for cm in case_means.values()),
            "latency": (_mean(all_lat) if all_lat else None),
            "fpr": _mean(fprs),
            # consistency: mean over cases of the F1 spread across that case's seeds.
            "f1_std": _mean(_pstdev(pc["f1"]) for pc in per_case.values() if len(pc["f1"]) > 1),
            "skipped": getattr(d, "available", True) is False,
            "per_case": case_means,
        }
    return out


# Reference first, then increasingly deep detectors, then anything unexpected.
_ROW_ORDER = ["oracle", "ensemble", "cusum", "zscore", "llm"]


def render_table(results: dict) -> str:
    """Markdown comparison table: detector x {F1, P, R, Latency, FPR, F1-std}."""
    dets = results.get("detectors", {})
    names = [n for n in _ROW_ORDER if n in dets] + [n for n in dets if n not in _ROW_ORDER]
    lines = [
        "| Detector | F1 | P | R | Latency | FPR | F1-std |",
        "|---|---|---|---|---|---|---|",
    ]
    for name in names:
        d = dets[name]
        tag = " (ref)" if name == "oracle" else (" (skipped)" if d.get("skipped") else "")
        lat = "-" if d.get("latency") is None else f"{d['latency']:.1f}"
        lines.append(
            f"| {name}{tag} | {d['f1']:.3f} | {d['precision']:.3f} | {d['recall']:.3f} "
            f"| {lat} | {d['fpr']:.3f} | {d['f1_std']:.3f} |"
        )
    return "\n".join(lines)
