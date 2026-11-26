"""End-to-end self-check: the P7 deeplink-hijack campaign must yield a CONFIRMED
finding that breaks INV-TENANT-ISOLATION, with a reproducible deeplink cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_deeplink_hijack_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p7_deeplink.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-TENANT-ISOLATION"
    assert any("/deeplink/open" in c for c in f.poc_curl), "PoC must include the deeplink open call"

    # The recorded cross-tenant read: tenantA's deeplink returned tenantB's data.
    inv_v = next(
        v for v in f.evidence["verdicts"]
        if v["invariant_id"] == "INV-TENANT-ISOLATION" and v["violated"]
    )
    bad = inv_v["evidence"]["cross_tenant_reads"]
    assert bad, "cross_tenant_reads evidence must not be empty"
    assert bad[0]["caller_tenant"] == "tenantA"
    assert bad[0]["returned_tenant"] == "tenantB"
