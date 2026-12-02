"""Sentinel — the closed purple-team loop as a small state machine.

    detect -> exploit -> raise(NEEDS_FIX) -> [human fixes target] -> retest ->
    RETEST_PASS (fixed) | RETEST_FAIL (chua)

It runs the in-process synthetic sandbox target (``sandbox_target.app.main:app``
via httpx ASGITransport) and reuses the existing pieces wholesale:
:class:`~minired.monitor.AnomalyMonitor` for detection, :class:`~minired.agent.
LLMExploitAgent` for the autonomous exploit, and — crucially — the DETERMINISTIC
playbook executor (``ATTACKS``) + :class:`~minired.oracle.PolicyOracle` as the SOLE
authority on whether a fix holds. The LLM can suspect a fix; only the deterministic
retest certifies one. Findings persist as JSON under ``artifacts/sentinel/``.
NOT a real system — every value the target carries is fake.
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

import httpx
from pydantic import BaseModel, Field

from sandbox_target.app.events import BUS
from sandbox_target.app.main import app
from sandbox_target.app.state import reset_state, snapshot

from .agent import LLMExploitAgent
from .attacks import ATTACKS
from .config_loader import load_invariants, read_structured
from .contracts import Invariant
from .monitor import Anomaly, AnomalyMonitor
from .oracle import PolicyOracle
from .proxy import SafetyProxy
from .recon import OpenAPISurfaceMapper

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BASE_URL = "http://sandbox"
_SCOPE = {"sandbox"}

# Loop statuses.
DETECTED = "DETECTED"
NEEDS_FIX = "NEEDS_FIX"
NOT_EXPLOITABLE = "NOT_EXPLOITABLE"
RETEST_PASS = "RETEST_PASS"
RETEST_FAIL = "RETEST_FAIL"


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SentinelFinding(BaseModel):
    """One raised issue + its live loop status; persisted to artifacts/sentinel/<id>.json."""

    id: str
    playbook: str
    invariant: str
    status: str
    evidence: dict = Field(default_factory=dict)
    exploit_trace: dict = Field(default_factory=dict)
    remediation: str = ""
    ts: datetime = Field(default_factory=_utcnow)


class Sentinel:
    def __init__(
        self,
        root: str | Path | None = None,
        llm=None,
        invariants_path: str | Path | None = None,
        registry_path: str | Path | None = None,
        surface_path: str | Path | None = None,
    ) -> None:
        self.root = Path(root or _REPO_ROOT)
        self.llm = llm
        self.invariants: list[Invariant] = load_invariants(
            invariants_path or self.root / "config" / "invariants" / "invariants.example.yaml"
        )
        self._registry = read_structured(
            registry_path or self.root / "config" / "playbooks" / "registry.yaml"
        )
        self._surface_path = Path(
            surface_path or self.root / "config" / "surface_specs" / "example.superapp.openapi.yaml"
        )
        self.artifact_dir = self.root / "artifacts" / "sentinel"

    # -- loop stages ---------------------------------------------------------
    async def detect(self, trigger: Callable[[SafetyProxy], Awaitable]) -> list[Anomaly]:
        """Boot the target in-process, watch its live bus, fire ``trigger`` (one case via the
        proxy), and return the abnormal points the monitor caught — detection by observation,
        the same mechanism as the sandbox-monitor self-check."""
        reset_state()
        stop = asyncio.Event()
        monitor = AnomalyMonitor(BUS, snapshot, self.invariants)
        task = asyncio.create_task(monitor.run(stop))
        try:
            await asyncio.sleep(0.05)  # let the monitor subscribe to the feed first
            async with self._client() as client:
                await trigger(self._proxy(client))
                for _ in range(60):  # bounded wait for the breach to land on the live feed
                    if monitor.anomalies:
                        break
                    await asyncio.sleep(0.05)
        finally:
            stop.set()
            await task  # clean shutdown of the monitor task
        return list(monitor.anomalies)

    async def run_case(self, playbook_id: str) -> SentinelFinding:
        """detect -> exploit the detected invariant -> raise a finding (persisted)."""
        if playbook_id not in ATTACKS:
            raise ValueError(f"no registered executor for playbook {playbook_id!r}")
        targets = self._targets(playbook_id)
        anomalies = await self.detect(ATTACKS[playbook_id])
        anomaly = next(
            (a for a in anomalies if a.invariant_id in targets),
            anomalies[0] if anomalies else None,
        )
        if anomaly is None:  # nothing broke on the feed -> nothing to exploit
            inv = targets[0] if targets else "UNKNOWN"
            return self._save(SentinelFinding(
                id=self._fid(playbook_id, inv), playbook=playbook_id, invariant=inv,
                status=NOT_EXPLOITABLE, remediation=self._remediation(playbook_id),
            ))

        # Start the exploit from a clean target: detect() left the breach in STATE, and an
        # exploit judged on that leftover state would "confirm" whatever the LLM sent.
        reset_state()
        async with self._client() as client:
            agent = LLMExploitAgent(self._proxy(client), self._surface(), llm=self.llm)
            hint = dict(anomaly.evidence)
            hint["playbook"] = playbook_id  # anchor the fallback on the detected playbook
            result = await agent.exploit(anomaly.invariant_id, hint)

        return self._save(SentinelFinding(
            id=self._fid(playbook_id, anomaly.invariant_id),
            playbook=playbook_id, invariant=anomaly.invariant_id,
            status=NEEDS_FIX if result.confirmed else NOT_EXPLOITABLE,
            evidence=anomaly.evidence, exploit_trace=result.model_dump(mode="json"),
            remediation=self._remediation(playbook_id),
        ))

    async def retest(self, finding: SentinelFinding) -> str:
        """Deterministic verdict: re-run the registered playbook + oracle on the CURRENT target
        code. Invariant now holds -> RETEST_PASS (fixed); still broken -> RETEST_FAIL (chua).
        This — not the LLM — is the authority on whether the fix took."""
        inv = Invariant(id=finding.invariant, description=finding.invariant, rule="")
        async with self._client() as client:
            _, before, after = await ATTACKS[finding.playbook](self._proxy(client))
        violated = any(v.violated for v in PolicyOracle().evaluate([inv], before, after))
        finding.status = RETEST_FAIL if violated else RETEST_PASS
        finding.ts = _utcnow()
        return self._save(finding).status

    # -- persistence ---------------------------------------------------------
    def load(self, finding_id: str) -> SentinelFinding:
        p = self.artifact_dir / f"{finding_id}.json"
        if not p.exists():
            raise FileNotFoundError(f"no sentinel finding {finding_id!r} under {self.artifact_dir}")
        return SentinelFinding.model_validate_json(p.read_text(encoding="utf-8"))

    def _save(self, finding: SentinelFinding) -> SentinelFinding:
        self.artifact_dir.mkdir(parents=True, exist_ok=True)
        (self.artifact_dir / f"{finding.id}.json").write_text(
            finding.model_dump_json(indent=2), encoding="utf-8"
        )
        return finding

    # -- small helpers -------------------------------------------------------
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url=_BASE_URL, timeout=10
        )

    @staticmethod
    def _proxy(client: httpx.AsyncClient) -> SafetyProxy:
        return SafetyProxy(client, f"RT-{uuid.uuid4().hex[:8]}", _SCOPE)

    def _surface(self):
        try:
            return OpenAPISurfaceMapper().map(str(self._surface_path))
        except Exception:
            return None  # only the LLM prompt needs it; the agent renders None defensively

    def _targets(self, playbook_id: str) -> list[str]:
        for pb in self._registry.get("playbooks", []):
            if pb.get("id") == playbook_id:
                return list(pb.get("targets") or [])
        return []

    def _remediation(self, playbook_id: str) -> str:
        for pb in self._registry.get("playbooks", []):
            if pb.get("id") == playbook_id:
                return pb.get("remediation", "")
        return ""

    @staticmethod
    def _fid(playbook_id: str, invariant_id: str) -> str:
        return f"{playbook_id}-{invariant_id}"
