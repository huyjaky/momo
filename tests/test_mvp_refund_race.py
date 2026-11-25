"""End-to-end self-check: the refund-race campaign must yield a CONFIRMED
finding that breaks INV-REFUND-LE-PAID, with a reproducible refund cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_refund_race_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "refund_race.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-REFUND-LE-PAID"
    assert any("/wallet/refund" in c for c in f.poc_curl), "PoC must include the refund call"


@pytest.mark.asyncio
async def test_refund_race_has_evidence():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "refund_race.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)
    f = state.findings[0]
    assert "verdicts" in f.evidence
    refund_v = next(v for v in f.evidence["verdicts"] if v["invariant_id"] == "INV-REFUND-LE-PAID")
    assert "wallet_before" in refund_v.get("evidence", {})
