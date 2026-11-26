"""Run ONE labeled episode against the REAL sandbox_target (in-process ASGI).

``run_case(playbook_id, seed)`` boots ``sandbox_target.app.main:app``, attaches the
AnomalyMonitor to the live BUS, and lets the playbook's real executor run through a
recording SafetyProxy. When the executor resets the sandbox, benign ambient traffic
runs first (so the attack lands on a lived-in target), then the attack, then a benign
tail. Every event, snapshot and label comes from that real run - nothing is written
by hand. ``playbook_id=None`` is a benign-only control run (for FPR).
"""
from __future__ import annotations

import asyncio
import copy
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from sandbox_target.app.events import BUS
from sandbox_target.app.state import snapshot

from ..ad import OracleDetector, Run, metric_series
from ..attacks import ATTACKS
from ..config_loader import load_invariants, read_structured
from ..monitor import AnomalyMonitor
from ..oracle import PolicyOracle
from ..orchestrator import _import_app
from ..proxy import SafetyProxy
from ..rca import RCACase
from .benign import BenignDriver

ROOT = Path(__file__).resolve().parents[3]
INVARIANTS = ROOT / "config" / "invariants" / "invariants.example.yaml"
REGISTRY = ROOT / "config" / "playbooks" / "registry.yaml"
APP_SPEC = "sandbox_target.app.main:app"


def playbooks() -> dict[str, dict]:
    """{id: registry entry} for every playbook with an executor + a root_cause label."""
    reg = read_structured(REGISTRY)
    return {pb["id"]: pb for pb in reg.get("playbooks", [])
            if pb["id"] in ATTACKS and "root_cause" in pb}


@dataclass
class LabeledRun:
    """One real episode + its ground truth. Steps = successful state mutations
    (``/admin/reset`` excluded); ``snapshots[i]`` is STATE right after ``events[i]``."""

    case: str                       # playbook id, or "benign" for a control run
    seed: int
    events: list[dict]              # ordered BUS events of this run (server-side feed)
    snapshots: list[dict]
    phases: list[str]               # "benign" | "attack" per step
    onset: int | None               # first step the oracle sees any invariant violated
    onset_invariants: list[str]     # invariants violated at onset (AD "which")
    invariant: str | None           # label invariant (onset & playbook targets)
    root_cause: str | None          # registry endpoint (RCA label)
    monitor: list[str] = field(default_factory=list)  # AnomalyMonitor invariant ids, in order
    n_hops: int = 0

    def ad_run(self) -> Run:
        return Run(case=self.case, series=metric_series(self.events, self.snapshots),
                   onset=self.onset, seed=self.seed)

    def rca_case(self) -> RCACase | None:
        if self.onset is None or not self.root_cause:
            return None
        before = self.snapshots[self.onset - 1] if self.onset > 0 else {}
        # RCA sees the server-side event log (not the attacker's own trace).
        return RCACase(name=f"{self.case}#s{self.seed}", invariant=self.invariant or "",
                       log=self.events, true_endpoint=self.root_cause,
                       before=before, after=self.snapshots[-1])

    def summary(self) -> dict:
        return {"case": self.case, "seed": self.seed, "steps": len(self.snapshots),
                "events": len(self.events), "hops": self.n_hops, "onset": self.onset,
                "onset_phase": self.phases[self.onset] if self.onset is not None else None,
                "invariant": self.invariant, "onset_invariants": self.onset_invariants,
                "root_cause": self.root_cause, "monitor": self.monitor}


class _RecordingProxy(SafetyProxy):
    """SafetyProxy that snapshots STATE after each successful mutation and runs a
    one-shot hook right after the sandbox reset (where benign warm-up traffic goes)."""

    def __init__(self, *a, **kw) -> None:
        super().__init__(*a, **kw)
        self.snapshots: list[dict] = []
        self.phases: list[str] = []
        self.phase = "benign"
        self.after_reset = None

    async def request(self, method, path, json=None, **kw):
        resp = await super().request(method, path, json=json, **kw)
        if method == "POST" and 200 <= resp.status_code < 300:
            if path == "/admin/reset":
                hook, self.after_reset = self.after_reset, None
                if hook:
                    await hook()
            else:
                self.snapshots.append(copy.deepcopy(snapshot()))
                self.phases.append(self.phase)
        return resp


def _events_since(marker) -> list:
    log = BUS.log
    if marker is None:
        return list(log)
    for i in range(len(log) - 1, -1, -1):
        if log[i] is marker:
            return log[i + 1:]
    raise RuntimeError("BUS log rolled past the run start; lower the run volume")


async def run_case_async(playbook_id: str | None, seed: int = 0, pre: int = 8, tail: int = 6,
                         invariants=None, app=None) -> LabeledRun:
    invariants = invariants if invariants is not None else load_invariants(INVARIANTS)
    pb = playbooks()[playbook_id] if playbook_id else None
    app = app or _import_app(APP_SPEC)
    marker = BUS.log[-1] if BUS.log else None

    monitor = AnomalyMonitor(BUS, snapshot, invariants)
    stop = asyncio.Event()
    mon_task = asyncio.create_task(monitor.run(stop))
    await asyncio.sleep(0)  # let the monitor subscribe before the first mutation

    async with httpx.AsyncClient(base_url="http://test", transport=httpx.ASGITransport(app=app),
                                 timeout=10) as client:
        # in-process sandbox: no throttle / kill-switch, but still scoped + tagged
        proxy = _RecordingProxy(client, f"EVAL-{playbook_id or 'benign'}-s{seed}", {"test"})
        driver = BenignDriver(proxy, seed)

        async def warm_up():
            proxy.phase = "benign"
            await driver.run(pre)
            proxy.phase = "attack"

        proxy.after_reset = warm_up
        if pb:
            await ATTACKS[playbook_id](proxy)   # the real executor; its reset -> warm_up
        else:
            await proxy.post("/admin/reset", json={}, action="reset sandbox")
        proxy.phase = "benign"
        await driver.run(tail)

    for _ in range(5):  # let the monitor drain the last events
        await asyncio.sleep(0)
    stop.set()
    await mon_task

    events = [e.model_dump(mode="json") for e in _events_since(marker) if e.path != "/admin/reset"]
    if len(events) != len(proxy.snapshots):
        raise RuntimeError(f"event/snapshot misalignment: {len(events)} != {len(proxy.snapshots)}")

    flagged = OracleDetector(invariants).detect(metric_series(None, proxy.snapshots))
    onset = flagged[0] if flagged else None
    onset_invs: list[str] = []
    if onset is not None:
        snap = proxy.snapshots[onset]
        onset_invs = sorted({v.invariant_id for v in PolicyOracle().evaluate(invariants, snap, snap)
                             if v.violated and not v.errored})
    targets = (pb or {}).get("targets", [])
    label = next((i for i in targets if i in onset_invs), onset_invs[0] if onset_invs else None)

    return LabeledRun(
        case=playbook_id or "benign", seed=seed, events=events, snapshots=proxy.snapshots,
        phases=proxy.phases, onset=onset, onset_invariants=onset_invs, invariant=label,
        root_cause=(pb or {}).get("root_cause", {}).get("endpoint"),
        monitor=[a.invariant_id for a in monitor.anomalies], n_hops=len(proxy.steps),
    )


def run_case(playbook_id: str | None, seed: int = 0, **kw) -> LabeledRun:
    return asyncio.run(run_case_async(playbook_id, seed, **kw))
