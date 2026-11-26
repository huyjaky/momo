"""Self-checks for the Abnormal Detection subsystem (minired.ad).

Covers: metric scoring on toy inputs (known P/R/F1/latency/FPR); the feature
extractor against the real sandbox STATE shape; that the statistical detectors
flag a clear injected step-change (recall>0) while OracleDetector is the perfect
reference; that score_detectors separates the reference from a trivial never-flag
baseline; and that the optional LLM detector skips (no network) when no provider
is configured.
"""
from pathlib import Path

import pytest

from minired.ad import (
    CusumDetector,
    Detector,
    LLMDetector,
    OracleDetector,
    Run,
    ZScoreDetector,
    default_detectors,
    detection_latency,
    extract_metrics,
    f1,
    false_positive_rate,
    metric_series,
    point_adjusted_f1,
    precision,
    recall,
    render_table,
    score_detectors,
)
from minired.config_loader import load_invariants

INVARIANTS = Path(__file__).resolve().parents[1] / "config" / "invariants" / "invariants.example.yaml"


# --------------------------------------------------------------------------- #
# Synthetic snapshots: a clean STATE vs one whose checkout order is mispriced   #
# (charged != server_price) -> breaks INV-AMOUNT-SERVERSIDE in the real oracle. #
# --------------------------------------------------------------------------- #
def _clean() -> dict:
    return {"checkout": {"orders": {}}, "ledger": [], "wallet": {"balance": 0}}


def _mispriced() -> dict:
    return {
        "checkout": {"orders": {"ord_1": {"charged": 1, "server_price": 1_000_000}}},
        "ledger": [],
        "wallet": {"balance": 0},
    }


def _run(case: str, onset: int, n: int = 12, seed: int = 0, benign: bool = False) -> Run:
    snaps = [
        _mispriced() if (not benign and t >= onset) else _clean()
        for t in range(n)
    ]
    series = metric_series(None, snaps)  # event_log None -> event_rate 0 (benign-flat)
    return Run(case=case, series=series, onset=(None if benign else onset), seed=seed)


# --------------------------------------------------------------------------- #
# 1. metrics.py — exact values on toy flagged-vs-onset inputs.                  #
# --------------------------------------------------------------------------- #
def test_metrics_on_toy_inputs():
    # window = {2,3}; flag 0 is a false positive, 2 & 3 are true positives.
    assert precision([0, 2, 3], 2, 4) == pytest.approx(2 / 3)
    assert recall([0, 2, 3], 2, 4) == pytest.approx(1.0)
    assert f1([0, 2, 3], 2, 4) == pytest.approx(0.8)

    # Point-adjust: one in-segment flag credits the whole [2,5) window.
    assert f1([3], 2, 5) == pytest.approx(0.5)
    assert point_adjusted_f1([3], 2, 5) == pytest.approx(1.0)

    # Latency = steps from onset to first correct flag.
    assert detection_latency([4], 2) == 2
    assert detection_latency([2, 3], 2) == 0
    assert detection_latency([0, 1], 2) is None  # never flagged at/after onset

    # FPR over the normal region.
    assert false_positive_rate([0, 1], 5) == pytest.approx(0.4)          # benign: all 5 normal
    assert false_positive_rate([0, 1], 5, onset=3) == pytest.approx(2 / 3)  # normal = {0,1,2}


# --------------------------------------------------------------------------- #
# 2. features.py — defensive, and reads every namespace of the real STATE.     #
# --------------------------------------------------------------------------- #
def test_extract_metrics_defensive_empty():
    m = extract_metrics({})
    assert set(m.values()) == {0.0}  # absent namespaces -> 0 everywhere


def test_extract_metrics_reads_namespaces():
    snap = {
        "ledger": [{"amount": 50000}],                       # unbalanced -> !=0
        "wallet": {"balance": 1000},
        "holds": {"wallets": {"victim": {"balance": 1_000_000, "held": 2_500_000}}},
        "orders": {"o1": {"paid": 100, "refunded_total": 250}},  # refunded 150 beyond paid
        "webhook": {"orders": {"w1": {"settled_amount": 1, "server_price": 500000}}},
        "checkout": {"orders": {"c1": {"charged": 1, "server_price": 1_000_000}}},
        "promo": {"wallets": {"mule_0": 50000, "mule_1": 50000}},
        "assistant": {"tool_calls": [
            {"tool": "transfer_money", "user_intent": False},
            {"tool": "transfer_money", "user_intent": True},   # intended -> not counted
        ]},
        "deeplink": {"accesses": [{"caller_tenant": "A", "returned_tenant": "B"}]},
        "memory": {"reads": [{"reader_tenant": "B", "returned": [{"owner_tenant": "A"}]}]},
    }
    m = extract_metrics(snap)
    assert m["ledger_sum"] == 50000
    assert m["wallet_balance"] == 1_000_000 + 1000   # base + holds balance
    assert m["max_held"] == 2_500_000
    assert m["refund_overage"] == 150
    assert m["mispriced_count"] == 2                 # webhook + checkout
    assert m["promo_consumed"] == 100000
    assert m["unintended_transfers"] == 1
    assert m["cross_tenant_reads"] == 2              # deeplink + memory


# --------------------------------------------------------------------------- #
# 3. detectors — statistical flag the step-change; oracle is the reference.     #
# --------------------------------------------------------------------------- #
def test_statistical_detectors_flag_injected_step_change():
    snaps = [_mispriced() if t >= 6 else _clean() for t in range(12)]
    series = metric_series(None, snaps)

    assert recall(ZScoreDetector().detect(series), 6, 12) > 0
    assert recall(CusumDetector().detect(series), 6, 12) > 0

    # OracleDetector is the ground-truth reference: perfect, no pre-onset flags.
    oref = OracleDetector(load_invariants(INVARIANTS)).detect(series)
    assert recall(oref, 6, 12) == 1.0
    assert all(i >= 6 for i in oref)


def test_oracle_detector_silent_on_benign():
    benign = metric_series(None, [_clean() for _ in range(8)])
    assert OracleDetector(load_invariants(INVARIANTS)).detect(benign) == []


# --------------------------------------------------------------------------- #
# 4. run_ad — reference F1 separates from a trivial never-flag baseline.        #
# --------------------------------------------------------------------------- #
class _NeverFlag(Detector):
    name = "neverflag"

    def detect(self, series):
        return []


def test_score_detectors_separates_reference_from_trivial_baseline():
    inv = load_invariants(INVARIANTS)
    runs = [
        _run("P6", onset=6, seed=0),
        _run("P6", onset=6, seed=1),       # 2nd seed -> consistency (F1-std)
        _run("benign", onset=0, benign=True),  # control -> FPR
    ]
    detectors = default_detectors(inv) + [_NeverFlag()]
    results = score_detectors(runs, detectors=detectors, invariants=inv)

    table = render_table(results)
    assert "| Detector |" in table
    for name in ("oracle", "cusum", "zscore", "ensemble", "neverflag"):
        assert name in table

    oracle_f1 = results["detectors"]["oracle"]["f1"]
    never_f1 = results["detectors"]["neverflag"]["f1"]
    assert never_f1 == 0.0
    assert oracle_f1 >= never_f1
    assert oracle_f1 > never_f1              # separation exists
    assert oracle_f1 == pytest.approx(1.0)   # perfect reference on these snapshots

    # Statistical baselines detect the injected change, and the benign control
    # produces no false positives for the ensemble.
    assert results["detectors"]["cusum"]["recall"] > 0
    assert results["detectors"]["ensemble"]["fpr"] == 0.0
    # Consistency is reported (identical seeds here -> zero spread).
    assert results["detectors"]["oracle"]["f1_std"] == 0.0


# --------------------------------------------------------------------------- #
# 5. Optional LLM detector — skips cleanly (no network) when unavailable.       #
# --------------------------------------------------------------------------- #
def test_llm_detector_skips_without_provider():
    d = LLMDetector(provider="definitely_not_a_provider")  # unknown -> LLMUnavailable, no network
    series = metric_series(None, [_clean(), _mispriced()])
    assert d.detect(series) == []
    assert d.available is False
    assert d.error  # records why it skipped
