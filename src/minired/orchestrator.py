"""Campaign Orchestrator — wires the pipeline and writes the artifact bus.

Pipeline: recon -> compromise -> plan -> execute (via Safety Proxy)
          -> policy oracle -> PoC verify -> blast-radius analyze -> artifacts.
"""
from __future__ import annotations

import asyncio
import importlib
import uuid
from pathlib import Path
from typing import Optional

import httpx

from . import cascade, diagram
from .analyzer import BlastRadiusAnalyzer
from .attacks import ATTACKS
from .config_loader import load_breach_profile, load_invariants
from .contracts import CampaignConfig, CampaignState, Verdict
from .financial import extract_impact
from .oracle import PolicyOracle
from .planner import DeterministicPlanner
from .proxy import SafetyProxy
from .recon import CompromiseSimulator, OpenAPISurfaceMapper
from .settings import get_settings
from .verifier import PoCVerifier


def _import_app(spec: str):
    mod, attr = spec.split(":")
    return getattr(importlib.import_module(mod), attr)


class CampaignOrchestrator:
    async def run_async(
        self, config: CampaignConfig, root: Optional[Path] = None, app=None
    ) -> CampaignState:
        root = Path(root or ".")
        s = get_settings()
        surface = OpenAPISurfaceMapper().map(str(root / config.surface_spec))
        profile = load_breach_profile(root / config.breach_profile)
        invariants = load_invariants(root / config.invariants)

        compromised = CompromiseSimulator().simulate(profile, surface)
        plan = DeterministicPlanner().plan(
            compromised, surface, invariants,
            str(root / "config" / "playbooks" / "registry.yaml"),
            forced=config.playbook,
        )
        if plan.playbook not in ATTACKS:
            raise NotImplementedError(
                f"No executor registered for playbook {plan.playbook}."
            )

        target = config.target or {}
        if app is None and target.get("asgi_app"):
            app = _import_app(target["asgi_app"])
        base_url = "http://test" if app is not None else target.get("base_url", s.sandbox_base_url)
        scope_hosts = set(config.scope.get("hosts", [])) | set(s.scope_hosts) | {"test"}
        redteam_id = f"RT-{uuid.uuid4().hex[:8]}"

        transport = httpx.ASGITransport(app=app) if app is not None else None
        async with httpx.AsyncClient(base_url=base_url, transport=transport, timeout=10) as client:
            proxy = SafetyProxy(client, redteam_id, scope_hosts, s.redteam_id_header,
                                max_concurrent=s.max_concurrent_requests,
                                max_rps=s.max_rps, kill_5xx_pct=s.kill_5xx_pct,
                                kill_latency_pct=s.kill_latency_pct)
            try:
                path, before, after = await ATTACKS[plan.playbook](proxy)
            except Exception as exc:
                raise RuntimeError(f"Attack {plan.playbook!r} failed: {exc}") from exc

        verdicts = PolicyOracle().evaluate(invariants, before, after)
        impact = extract_impact([i.id for i in invariants], before, after)
        finding = PoCVerifier().verify(path, verdicts, plan, impact=impact, invariants=invariants)
        report = BlastRadiusAnalyzer().analyze(compromised, [finding])
        self._write_artifacts(root, config.name, surface, path, finding, report)
        status = diagram.VERIFIED if finding.verdict == Verdict.CONFIRMED else diagram.BLOCKED
        groups = [(f"{plan.playbook} · {finding.verdict.value} · {finding.invariant_violated or ''}",
                   status, diagram.session_spans(redteam_id))]
        stage = cascade.step(1, plan.playbook, status, groups[0][2],
                             sorted({v.invariant_id for v in verdicts if v.violated}), impact.items,
                             evidence="fully_verified" if status == diagram.VERIFIED else diagram.BLOCKED)
        return CampaignState(
            campaign=config.name, status="done", steps=len(path.hops), findings=[finding],
            sequence_mermaid=diagram.sequence(groups, actor=f"Attacker ({profile.id})"),
            topology_mermaid=diagram.topology(groups),
            cascade=[stage.model_dump(mode="json")],
            services=[s.model_dump() for s in cascade.services()],
        )

    def run(self, config: CampaignConfig, root: Optional[Path] = None, app=None) -> CampaignState:
        return asyncio.run(self.run_async(config, root=root, app=app))

    @staticmethod
    def _write_artifacts(root, name, surface, path, finding, report) -> None:
        out = Path(root) / "artifacts" / name
        out.mkdir(parents=True, exist_ok=True)
        (out / "surface_map.json").write_text(surface.model_dump_json(indent=2), encoding="utf-8")
        with (out / "attack_trace.jsonl").open("w", encoding="utf-8") as f:
            for h in path.hops:
                f.write(h.model_dump_json() + "\n")
        (out / "finding.json").write_text(finding.model_dump_json(indent=2), encoding="utf-8")
        (out / "blast_radius.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
