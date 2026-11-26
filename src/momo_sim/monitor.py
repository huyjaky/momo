"""Continuous invariant monitor for the live MoMo-sim target (synthetic).

Subscribes to the realtime event feed (:data:`momo_sim.events.BUS`) and, on every
self-generated event, re-reads live state and runs the SAME minired Policy Oracle
the red-team engine uses — a reuse, not a reimplementation. The moment an invariant
breaks in the live data it raises a :class:`~minired.contracts.Finding`; there is no
pre-scripted assertion. NOT a real system — every value is fake.

A thin domain wrapper over the reusable :class:`~minired.monitor.AnomalyMonitor`: it
reuses the event loop (``run``), the evaluate-on-event + de-dup + errored-surfacing of
``_inspect``, and overrides only the domain output (emit a ``Finding`` + artifact) and
the refund-race breach signature.

Manual demo (boots the app + traffic generator + monitor in-process)::

    python -m momo_sim.monitor            # runs until Ctrl-C
    MOMO_SIM_MONITOR_SECONDS=5 python -m momo_sim.monitor   # bounded run
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

import minired.attacks  # noqa: F401  -- import side-effect: self-registers CHECKS
from minired.config_loader import load_invariants
from minired.contracts import Finding, PolicyVerdict, Verdict
from minired.monitor import AnomalyMonitor

from . import state
from .events import BUS, Event

log = logging.getLogger("momo_sim.monitor")

# Resolve relative to the repo root (src/momo_sim/../..), not the CWD, so the
# monitor loads the invariants no matter which directory it is launched from.
DEFAULT_INVARIANTS = Path(__file__).resolve().parents[2] / "config" / "invariants" / "invariants.example.yaml"
DEFAULT_ARTIFACT_DIR = "artifacts/momo-sim-monitor"


class ContinuousMonitor(AnomalyMonitor):
    """Watches the live feed and raises a Finding the moment an invariant breaks."""

    def __init__(self, invariants_path: str | None = None, artifact_dir: str | None = None) -> None:
        super().__init__(
            bus=BUS,
            snapshot_fn=state.snapshot,
            invariants=load_invariants(invariants_path or DEFAULT_INVARIANTS),
            artifact_dir=artifact_dir or DEFAULT_ARTIFACT_DIR,
        )
        self.findings: list[Finding] = []

    def _record(self, verdict: PolicyVerdict, event: Event) -> None:
        """AnomalyMonitor per-breach hook: emit a domain Finding (not a generic Anomaly)."""
        inv = next(i for i in self.invariants if i.id == verdict.invariant_id)
        n = len(self.findings) + 1
        finding = Finding(
            id=f"momo-sim-monitor-{n}",
            title=f"{inv.id} violated by live traffic: {inv.description}",
            category="continuous-monitor",
            severity=inv.severity,
            verdict=Verdict.CONFIRMED,
            invariant_violated=inv.id,
            evidence={**verdict.evidence, "triggering_event": event.model_dump(mode="json")},
            remediation="Make the mutation atomic (per-entity lock or idempotency key) so "
                        "concurrent requests cannot straddle the invariant check.",
        )
        self.findings.append(finding)
        self._artifact_dir.mkdir(parents=True, exist_ok=True)
        (self._artifact_dir / f"finding-{n}.json").write_text(
            finding.model_dump_json(indent=2), encoding="utf-8"
        )
        log.warning("FINDING %s — %s [%s] via live %s event",
                    finding.id, inv.id, finding.severity.value, event.kind)

    @staticmethod
    def _signature(verdict: PolicyVerdict) -> str:
        """Stable key per distinct breach (per offending order when available)."""
        offenders = verdict.evidence.get("offending_orders")
        if offenders:
            body = ",".join(
                f"{oid}:{o['refunded_total']}/{o['paid']}" for oid, o in sorted(offenders.items())
            )
        else:
            body = json.dumps(verdict.evidence, sort_keys=True, default=str)
        return f"{verdict.invariant_id}|{body}"


async def _demo(seconds: float) -> None:
    from .app import app  # local import: importing app is cheap; lifespan does the work

    stop = asyncio.Event()
    monitor = ContinuousMonitor()
    async with app.router.lifespan_context(app):  # starts the self-driving traffic generator
        task = asyncio.create_task(monitor.run(stop))
        try:
            if seconds > 0:
                await asyncio.sleep(seconds)
            else:
                await stop.wait()  # until Ctrl-C cancels us
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
        finally:
            stop.set()
            await task
    print(f"monitor stopped — {len(monitor.findings)} finding(s): "
          f"{[f.invariant_violated for f in monitor.findings]}")


def run_monitor() -> None:
    seconds = float(os.getenv("MOMO_SIM_MONITOR_SECONDS", "0"))  # 0 => run until Ctrl-C
    try:
        asyncio.run(_demo(seconds))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    run_monitor()
