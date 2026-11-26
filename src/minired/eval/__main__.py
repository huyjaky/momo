"""python -m minired.eval [--quick] [--seeds N] [--out DIR]"""
from __future__ import annotations

import argparse
import logging

from .. import ad, rca
from .evaluate import OUT_DIR, QUICK_CASES, evaluate, headlines


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="python -m minired.eval",
                                description="AD + RCA evaluation over real sandbox_target runs")
    p.add_argument("--quick", action="store_true", help="2 cases x 2 seeds")
    p.add_argument("--seeds", type=int, default=None, help="seeds per case (default 10, quick 2)")
    p.add_argument("--out", default=str(OUT_DIR), help="artifact directory")
    a = p.parse_args(argv)
    logging.getLogger("minired.monitor").setLevel(logging.ERROR)  # per-run ANOMALY lines are noise here

    seeds = a.seeds or (2 if a.quick else 10)
    report = evaluate(cases=QUICK_CASES if a.quick else None, seeds=seeds, out_dir=a.out)
    ad_line, rca_line = headlines(report)
    print(f"== Abnormal Detection ==\n{ad.render_table(report['ad'])}\n{ad_line}\n")
    print(f"== Root Cause Analysis ==\n{rca.render_table(report['rca'])}\n{rca_line}\n")
    print(f"artifacts -> {a.out}")


if __name__ == "__main__":
    main()
