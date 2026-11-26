"""Reusable continuous anomaly monitor — target-agnostic (synthetic).

Generalizes ``momo_sim.monitor.ContinuousMonitor``: inject an event ``bus``, a
``snapshot_fn`` and the ``invariants``, and it detects the *abnormal point* — which
invariant breaks — the moment any mutation lands on the observed target, by
re-running the SAME minired Policy Oracle against the live snapshot (a reuse, not a
reimplementation). Works for any target whose bus exposes ``subscribe()`` (an async
generator) and whose state ``snapshot_fn()`` returns. The target-specific
``momo_sim.monitor`` stays as-is. NOT a real system — every value is fake.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from .contracts import Invariant, PolicyVerdict
from .oracle import PolicyOracle

log = logging.getLogger("minired.monitor")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Anomaly(BaseModel):
    """One detected abnormal point: the invariant that broke + why + the trigger."""

    invariant_id: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    triggering_event: Any = None          # the live event that preceded the breach
    ts: datetime = Field(default_factory=_utcnow)


class AnomalyMonitor:
    """Watches a target's live feed; records an :class:`Anomaly` when an invariant breaks."""

    def __init__(
        self,
        bus: Any,
        snapshot_fn: Callable[[], dict],
        invariants: list[Invariant],
        artifact_dir: str | Path | None = None,
    ) -> None:
        self.bus = bus
        self.snapshot_fn = snapshot_fn
        self.invariants = invariants
        self.oracle = PolicyOracle()
        self.anomalies: list[Anomaly] = []
        self._artifact_dir = Path(artifact_dir) if artifact_dir else None
        self._seen: set[str] = set()  # breach signatures already recorded (de-dup)

    async def run(self, stop: asyncio.Event) -> None:
        """Observe the live feed until *stop* is set (runs continuously)."""
        feed = self.bus.subscribe()
        nxt = asyncio.ensure_future(feed.__anext__())
        stopped = asyncio.ensure_future(stop.wait())
        log.info("anomaly monitor watching %d invariant(s)", len(self.invariants))
        try:
            while True:
                done, _ = await asyncio.wait({nxt, stopped}, return_when=asyncio.FIRST_COMPLETED)
                if nxt in done:
                    self._inspect(nxt.result())
                    nxt = asyncio.ensure_future(feed.__anext__())
                if stopped in done:
                    break
        finally:
            nxt.cancel()
            stopped.cancel()
            for fut in (nxt, stopped):  # let the cancellations unwind (closes the feed)
                try:
                    await fut
                except (asyncio.CancelledError, StopAsyncIteration):
                    pass

    def _inspect(self, event: Any) -> None:
        """Run every invariant against the live snapshot; record one Anomaly per new breach."""
        snap = self.snapshot_fn()  # the live "after"; the oracle's checks read `after`
        for verdict in self.oracle.evaluate(self.invariants, snap, snap):
            if verdict.errored:  # a crashed check must not masquerade as "no anomaly"
                log.warning("check for %s crashed: %s",
                            verdict.invariant_id, verdict.evidence.get("error"))
                continue
            if not verdict.violated:
                continue
            sig = self._signature(verdict)
            if sig in self._seen:
                continue  # one ongoing breach must not be recorded thousands of times
            self._seen.add(sig)
            self._record(verdict, event)

    def _record(self, verdict: PolicyVerdict, event: Any) -> None:
        anomaly = Anomaly(
            invariant_id=verdict.invariant_id,
            evidence=verdict.evidence,
            triggering_event=event.model_dump(mode="json") if hasattr(event, "model_dump") else event,
        )
        self.anomalies.append(anomaly)
        if self._artifact_dir:
            self._artifact_dir.mkdir(parents=True, exist_ok=True)
            (self._artifact_dir / f"anomaly-{len(self.anomalies)}.json").write_text(
                anomaly.model_dump_json(indent=2), encoding="utf-8"
            )
        log.warning("ANOMALY %s broke on live %s",
                    verdict.invariant_id, getattr(event, "kind", "event"))

    def latest(self) -> Anomaly | None:
        return self.anomalies[-1] if self.anomalies else None

    def by_invariant(self, invariant_id: str) -> list[Anomaly]:
        return [a for a in self.anomalies if a.invariant_id == invariant_id]

    @staticmethod
    def _signature(verdict: PolicyVerdict) -> str:
        """Stable key per distinct breach: invariant id + the offender *keys* carried in
        evidence (sorted ids of each dict/list collection), NOT the full evidence blob.
        Re-observing the same offenders de-dups; a new offender raises a new anomaly.
        When evidence carries no collection (e.g. a scalar ledger sum) it collapses to
        one anomaly per invariant."""
        parts: list[str] = []
        for k, v in sorted(verdict.evidence.items()):
            if isinstance(v, dict):
                parts.append(f"{k}:{sorted(map(str, v.keys()))}")
            elif isinstance(v, list):
                parts.append(f"{k}:n={len(v)}")
        return f"{verdict.invariant_id}|{'|'.join(parts)}"
