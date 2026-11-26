"""Abnormal Detection (Subsystem A) — measurable, benchmarked detectors.

The invariant oracle is the ground truth; detectors under test (zscore, cusum,
ensemble, optional llm) never read it. Score them over labeled runs and render a
comparison table::

    from minired.ad import score_detectors, render_table, default_detectors
    results = score_detectors(runs, invariants=invariants)
    print(render_table(results))
"""
from .detectors import (
    CusumDetector,
    Detector,
    EnsembleDetector,
    LLMDetector,
    OracleDetector,
    ZScoreDetector,
)
from .features import METRIC_KEYS, MetricSeries, extract_metrics, metric_series
from .metrics import (
    detection_latency,
    f1,
    false_positive_rate,
    point_adjusted_f1,
    precision,
    recall,
)
from .run_ad import Run, default_detectors, render_table, score_detectors

__all__ = [
    # features
    "extract_metrics", "metric_series", "MetricSeries", "METRIC_KEYS",
    # detectors
    "Detector", "OracleDetector", "ZScoreDetector", "CusumDetector",
    "EnsembleDetector", "LLMDetector",
    # metrics
    "precision", "recall", "f1", "point_adjusted_f1",
    "detection_latency", "false_positive_rate",
    # harness
    "Run", "default_detectors", "score_detectors", "render_table",
]
