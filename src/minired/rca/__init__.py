"""RCA subsystem: rank candidate root-cause endpoints for a detected anomaly and
score the methods with RCAEval/BARO metrics (AC@k, Avg@5, MRR, MAP@5).

    from minired.rca import score_methods, render_table, RCACase
"""
from .candidates import candidates_from_log, endpoint_of
from .methods import (INVARIANT_MAP, Anomaly, CorrelationRCA, InvariantMapRCA,
                      LLMRCA, RCAMethod, RecencyRCA)
from .metrics import ac_at_k, avg_at_k, map_at_k, mrr
from .run_rca import (RCACase, default_methods, load_root_causes, render_table,
                      score_methods)

__all__ = [
    "candidates_from_log",
    "endpoint_of",
    "Anomaly",
    "RCAMethod",
    "RecencyRCA",
    "InvariantMapRCA",
    "CorrelationRCA",
    "LLMRCA",
    "INVARIANT_MAP",
    "ac_at_k",
    "avg_at_k",
    "mrr",
    "map_at_k",
    "RCACase",
    "score_methods",
    "render_table",
    "default_methods",
    "load_root_causes",
]
