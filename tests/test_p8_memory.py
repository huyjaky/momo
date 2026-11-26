"""End-to-end self-check: the P8 memory-poisoning campaign must yield a CONFIRMED
finding that breaks INV-TENANT-ISOLATION, with a reproducible memory-read cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_memory_poisoning_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p8_memory.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-TENANT-ISOLATION"
    assert any("/memory/read" in c for c in f.poc_curl), "PoC must include the memory-read call"

    # INV-TENANT-ISOLATION also carries P7's check; pick the memory verdict by its
    # own evidence key so coexistence never makes this assertion brittle.
    mem_v = next(
        v for v in f.evidence["verdicts"]
        if v["invariant_id"] == "INV-TENANT-ISOLATION"
        and "cross_tenant_memory_reads" in v.get("evidence", {})
    )
    bad = mem_v["evidence"]["cross_tenant_memory_reads"]
    assert any(r["reader_tenant"] == "tenantB" for r in bad), "tenant-B read must be flagged"
