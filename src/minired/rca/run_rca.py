"""Score and compare RCA methods against registry ground truth.

score_methods(cases) runs each method over the labeled cases, scores the ranked
output with the RCAEval/BARO metrics, and macro-averages. render_table prints a
markdown comparison table.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from .candidates import candidates_from_log  # noqa: F401 (re-exported convenience)
from .methods import (Anomaly, CorrelationRCA, InvariantMapRCA, RCAMethod,
                      RecencyRCA)
from .metrics import ac_at_k, avg_at_k, map_at_k, mrr

# src/minired/rca/run_rca.py -> repo root is parents[3].
_REGISTRY = Path(__file__).resolve().parents[3] / "config" / "playbooks" / "registry.yaml"

_METRIC_KEYS = ("AC@1", "AC@3", "AC@5", "Avg@5", "MRR", "MAP@5", "latency")


@dataclass
class RCACase:
    """One labeled RCA case: the anomaly + evidence and its true root-cause endpoint."""

    name: str
    invariant: str
    log: list
    true_endpoint: str
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    metric: str | None = None


def load_root_causes(registry_path=None) -> dict[str, dict]:
    """{playbook_id: root_cause block} from registry.yaml (the RCA ground truth)."""
    from ..config_loader import read_structured

    reg = read_structured(registry_path or _REGISTRY)
    return {pb["id"]: pb["root_cause"] for pb in reg.get("playbooks", []) if "root_cause" in pb}


def default_methods() -> dict[str, RCAMethod]:
    """The deterministic, network-free methods. Add ``LLMRCA()`` when a provider is set."""
    return {m.name: m for m in (RecencyRCA(), InvariantMapRCA(), CorrelationRCA())}


def _score_case(method: RCAMethod, case: RCACase) -> dict:
    anomaly = Anomaly(invariant=case.invariant, metric=case.metric)
    t0 = time.perf_counter()
    ranked = method.rank(anomaly, case.log, case.before, case.after)
    latency = time.perf_counter() - t0
    t = case.true_endpoint
    return {
        "ranked": ranked,
        "AC@1": ac_at_k(ranked, t, 1),
        "AC@3": ac_at_k(ranked, t, 3),
        "AC@5": ac_at_k(ranked, t, 5),
        "Avg@5": avg_at_k(ranked, t, 5),
        "MRR": mrr(ranked, t),
        "MAP@5": map_at_k(ranked, t, 5),
        "latency": latency,
    }


def score_methods(cases, methods=None) -> dict:
    """Per-case + macro-avg metrics for each method over the labeled cases."""
    methods = methods if methods is not None else default_methods()
    cases = list(cases)
    n = max(1, len(cases))
    results = {}
    for name, method in methods.items():
        per_case = {c.name: _score_case(method, c) for c in cases}
        macro = {k: sum(pc[k] for pc in per_case.values()) / n for k in _METRIC_KEYS}
        results[name] = {"macro": macro, "cases": per_case}
    return results


def render_table(results) -> str:
    """Markdown table: method x {AC@1, AC@3, Avg@5, MRR, MAP@5, latency(ms)}."""
    cols = ("AC@1", "AC@3", "Avg@5", "MRR", "MAP@5")
    rows = [
        "| method | " + " | ".join(cols) + " | latency(ms) |",
        "|" + "---|" * (len(cols) + 2),
    ]
    for name, r in results.items():
        m = r["macro"]
        cells = " | ".join(f"{m[c]:.3f}" for c in cols)
        rows.append(f"| {name} | {cells} | {m['latency'] * 1e3:.2f} |")
    return "\n".join(rows)
