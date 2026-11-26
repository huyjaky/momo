"""Evaluation harness: real sandbox_target runs -> AD + RCA comparison reports.

    from minired.eval import run_case, evaluate
    report = evaluate(cases=["P1", "P6"], seeds=2)
"""
from .benign import BenignDriver
from .evaluate import evaluate, headlines
from .harness import LabeledRun, run_case

__all__ = ["BenignDriver", "LabeledRun", "run_case", "evaluate", "headlines"]
