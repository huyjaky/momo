"""Eval harness self-checks over REAL in-process sandbox_target runs (no fabricated logs).

(a) a LabeledRun carries a real event log + the oracle onset/invariant of the injected case;
(b) the OracleDetector reference scores F1~1.0 and a trivial never-flag baseline strictly lower;
(c) the report files are written with the expected keys.
"""
import json

from minired.ad import Detector, default_detectors
from minired.config_loader import load_invariants
from minired.eval import evaluate, run_case
from minired.eval.harness import INVARIANTS, playbooks


class NeverDetector(Detector):
    name = "never"

    def detect(self, series):
        return []


def test_labeled_run_is_real_and_labeled():
    r = run_case("P6", seed=0, pre=5, tail=3)
    assert r.events and all(e["method"] == "POST" for e in r.events)
    assert len(r.events) == len(r.snapshots) == len(r.phases)
    assert r.onset is not None and r.phases[r.onset] == "attack"
    assert all(p == "benign" for p in r.phases[:r.onset])          # benign region is clean
    assert r.invariant == "INV-AMOUNT-SERVERSIDE" in playbooks()["P6"]["targets"]
    assert r.events[r.onset]["path"] == "/checkout/order"
    assert r.root_cause == "POST /checkout/order"
    assert "INV-AMOUNT-SERVERSIDE" in r.monitor                     # live monitor agrees
    control = run_case(None, seed=0, pre=5, tail=3)
    assert control.onset is None and control.events and not control.monitor


def test_evaluate_scores_and_writes_reports(tmp_path):
    dets = default_detectors(load_invariants(INVARIANTS)) + [NeverDetector()]
    rep = evaluate(cases=["P6"], seeds=2, pre=5, tail=3, out_dir=tmp_path, detectors=dets)

    d = rep["ad"]["detectors"]
    assert d["oracle"]["f1"] > 0.99 and d["oracle"]["fpr"] == 0.0
    assert d["never"]["f1"] < d["oracle"]["f1"]
    assert rep["rca"]["invariant_map"]["macro"]["AC@1"] == 1.0

    for name in ("ad_report.json", "ad_report.md", "rca_report.json", "rca_report.md", "leaderboard.md"):
        assert (tmp_path / name).stat().st_size > 0
    ad_json = json.loads((tmp_path / "ad_report.json").read_text(encoding="utf-8"))
    assert {"meta", "ad"} <= ad_json.keys() and "oracle" in ad_json["ad"]["detectors"]
    assert {"f1", "precision", "recall", "fpr", "f1_std", "f1_seeds"} <= ad_json["ad"]["detectors"]["oracle"].keys()
    rca_json = json.loads((tmp_path / "rca_report.json").read_text(encoding="utf-8"))
    assert {"meta", "rca"} <= rca_json.keys()
    assert {"AC@1", "Avg@5", "MRR", "MAP@5"} <= rca_json["rca"]["recency"]["macro"].keys()
    assert len(ad_json["meta"]["runs"]) == 4                      # 1 case x 2 seeds + 2 controls
    board = (tmp_path / "leaderboard.md").read_text(encoding="utf-8")
    assert "AD: best detector" in board and "RCA: best method" in board
