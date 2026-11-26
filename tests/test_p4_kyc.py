"""End-to-end self-check: the P4 eKYC/step-up-bypass campaign must yield a
CONFIRMED finding that breaks INV-KYC-LIMIT, with a reproducible step-up cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_kyc_bypass_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p4_kyc.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-KYC-LIMIT"
    assert any("/kyc/stepup" in c for c in f.poc_curl), "PoC must include the step-up call"

    # The violated wallet is the victim, lifted above its verified-tier cap.
    kyc_v = next(v for v in f.evidence["verdicts"] if v["invariant_id"] == "INV-KYC-LIMIT")
    assert "victim" in kyc_v["evidence"]["over_cap_wallets"]
