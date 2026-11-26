"""Evaluate AD detectors + RCA methods over REAL labeled runs and write the reports.

For each case x seed: ``run_case`` (real sandbox run) -> feed the labeled runs to
``minired.ad.score_detectors`` and ``minired.rca.score_methods`` (no scoring is
reimplemented here) -> add a per-seed mean+/-std consistency view -> write
``ad_report.{json,md}``, ``rca_report.{json,md}`` and ``leaderboard.md``.
Benign-only control runs (one per seed) feed the detectors' FPR.
"""
from __future__ import annotations

import json
import statistics
from pathlib import Path

from .. import ad, rca
from ..config_loader import load_invariants
from .harness import INVARIANTS, ROOT, playbooks, run_case

OUT_DIR = ROOT / "artifacts" / "eval"
QUICK_CASES = ["P1", "P6"]   # one concurrent race + one single-request tamper


def _ms(xs: list[float]) -> dict:
    return {"mean": statistics.fmean(xs) if xs else 0.0,
            "std": statistics.pstdev(xs) if len(xs) > 1 else 0.0}


def evaluate(cases=None, seeds: int = 10, pre: int = 8, tail: int = 6, out_dir=OUT_DIR,
             detectors=None, methods=None) -> dict:
    cases = list(cases or sorted(playbooks()))
    invariants = load_invariants(INVARIANTS)
    kw = {"pre": pre, "tail": tail, "invariants": invariants}
    runs = [run_case(c, s, **kw) for c in cases for s in range(seeds)]
    runs += [run_case(None, s, **kw) for s in range(seeds)]   # benign controls (FPR)

    # --- Subsystem A: Abnormal Detection ---
    ad_res = ad.score_detectors([r.ad_run() for r in runs], detectors, invariants)
    per_seed = [ad.score_detectors([r.ad_run() for r in runs if r.seed == s], detectors, invariants)
                for s in range(seeds)]
    for name, d in ad_res["detectors"].items():
        d["f1_seeds"] = _ms([p["detectors"][name]["f1"] for p in per_seed])

    # --- Subsystem B: RCA ---
    attack_runs = [r for r in runs if r.rca_case() is not None]
    rca_res = rca.score_methods([r.rca_case() for r in attack_runs], methods)
    for res in rca_res.values():
        res["seeds"] = {}
        for k in ("AC@1", "Avg@5", "MRR"):
            by_seed = [statistics.fmean(res["cases"][f"{r.case}#s{r.seed}"][k]
                                        for r in attack_runs if r.seed == s)
                       for s in range(seeds) if any(r.seed == s for r in attack_runs)]
            res["seeds"][k] = _ms(by_seed)

    meta = {"cases": cases, "seeds": seeds, "pre": pre, "tail": tail,
            "runs": [r.summary() for r in runs]}
    report = {"meta": meta, "ad": ad_res, "rca": rca_res}
    if out_dir:
        _write(Path(out_dir), report)
    return report


def _ad_md(res: dict) -> str:
    rows = ["| Detector | F1 mean +/- std (across seeds) |", "|---|---|"]
    rows += [f"| {n} | {d['f1_seeds']['mean']:.3f} +/- {d['f1_seeds']['std']:.3f} |"
             for n, d in res["detectors"].items()]
    return ad.render_table(res) + "\n\nConsistency:\n\n" + "\n".join(rows)


def _rca_md(res: dict) -> str:
    rows = ["| method | AC@1 | Avg@5 | MRR |", "|---|---|---|---|"]
    rows += ["| " + n + " | " + " | ".join(f"{r['seeds'][k]['mean']:.3f} +/- {r['seeds'][k]['std']:.3f}"
                                          for k in ("AC@1", "Avg@5", "MRR")) + " |"
             for n, r in res.items()]
    return rca.render_table(res) + "\n\nConsistency (mean +/- std across seeds):\n\n" + "\n".join(rows)


def headlines(report: dict) -> tuple[str, str]:
    dets = report["ad"]["detectors"]
    under_test = {n: d for n, d in dets.items() if n != "oracle" and not d.get("skipped")}
    ad_line = "AD: no detectors under test"
    if under_test:
        best = max(under_test, key=lambda n: under_test[n]["f1"])
        b = under_test[best]
        ad_line = (f"AD: best detector under test = {best} (F1 {b['f1']:.3f}, FPR {b['fpr']:.3f}); "
                   f"oracle reference F1 {dets.get('oracle', {}).get('f1', 0.0):.3f}")
    r = report["rca"]
    best = max(r, key=lambda n: (r[n]["macro"]["Avg@5"], r[n]["macro"]["AC@1"]))
    m = r[best]["macro"]
    rca_line = f"RCA: best method = {best} (AC@1 {m['AC@1']:.3f}, Avg@5 {m['Avg@5']:.3f}, MRR {m['MRR']:.3f})"
    return ad_line, rca_line


def _write(out: Path, report: dict) -> None:
    out.mkdir(parents=True, exist_ok=True)
    meta = report["meta"]
    scope = (f"{len(meta['cases'])} cases ({', '.join(meta['cases'])}) x {meta['seeds']} seeds, "
             f"+ {meta['seeds']} benign controls; real in-process sandbox_target runs")
    for key, md in (("ad", _ad_md), ("rca", _rca_md)):
        (out / f"{key}_report.json").write_text(
            json.dumps({"meta": meta, key: report[key]}, indent=2, default=str), encoding="utf-8")
        (out / f"{key}_report.md").write_text(
            f"# {key.upper()} report\n\n{scope}\n\n{md(report[key])}\n", encoding="utf-8")
    ad_line, rca_line = headlines(report)
    (out / "leaderboard.md").write_text(
        f"# MiniRed eval leaderboard\n\n{scope}\n\n- {ad_line}\n- {rca_line}\n\n"
        f"## Abnormal Detection\n\n{ad.render_table(report['ad'])}\n\n"
        f"## Root Cause Analysis\n\n{rca.render_table(report['rca'])}\n", encoding="utf-8")
