"""End-to-end self-check: the P3 promo-abuse campaign must yield a CONFIRMED
finding that breaks INV-LEDGER-ZERO, with a reproducible /promo/claim cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_promo_abuse_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p3_promo.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-LEDGER-ZERO"
    assert any("/promo/claim" in c for c in f.poc_curl), "PoC must include the promo claim call"


@pytest.mark.asyncio
async def test_promo_abuse_ledger_imbalanced():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p3_promo.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)
    f = state.findings[0]

    assert "verdicts" in f.evidence
    ledger_v = next(
        v for v in f.evidence["verdicts"] if v["invariant_id"] == "INV-LEDGER-ZERO"
    )
    assert ledger_v["violated"] is True
    # Bonuses credited with no matching funding debit -> ledger no longer nets to 0.
    assert ledger_v["evidence"]["ledger_sum"] != 0
