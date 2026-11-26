"""End-to-end self-check: the P5 webhook-forgery campaign must yield a CONFIRMED
finding that breaks INV-AMOUNT-SERVERSIDE, with a reproducible /webhook/payment cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_webhook_forgery_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p5_webhook.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-AMOUNT-SERVERSIDE"
    assert any("/webhook/payment" in c for c in f.poc_curl), "PoC must include the webhook call"


@pytest.mark.asyncio
async def test_webhook_forgery_has_evidence():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p5_webhook.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)
    f = state.findings[0]
    assert "verdicts" in f.evidence
    # Match our own check by its evidence shape (INV-AMOUNT-SERVERSIDE may carry
    # P6's check too); ours lists the mispriced settlement.
    v = next(
        x for x in f.evidence["verdicts"]
        if x["invariant_id"] == "INV-AMOUNT-SERVERSIDE"
        and "mispriced_settlements" in x.get("evidence", {})
    )
    assert v["violated"] is True
    assert v["evidence"]["mispriced_settlements"], "evidence must list the mispriced settlement"
