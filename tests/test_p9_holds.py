"""End-to-end self-check: the P9 denial-of-wallet campaign must yield a CONFIRMED
finding that breaks INV-NO-UNBOUNDED-HOLD, with a reproducible hold-create cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


def _run():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p9_holds.yaml")
    )
    return CampaignOrchestrator().run_async(cfg, root=ROOT)


@pytest.mark.asyncio
async def test_denial_of_wallet_confirmed():
    state = await _run()

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-NO-UNBOUNDED-HOLD"
    assert any("/holds/create" in c for c in f.poc_curl), "PoC must include the hold-create call"


@pytest.mark.asyncio
async def test_denial_of_wallet_has_evidence():
    state = await _run()
    f = state.findings[0]
    assert "verdicts" in f.evidence
    hold_v = next(
        v for v in f.evidence["verdicts"] if v["invariant_id"] == "INV-NO-UNBOUNDED-HOLD"
    )
    ev = hold_v.get("evidence", {})
    # The victim wallet is over the cap and every placed hold lacks a TTL.
    assert "victim" in ev.get("over_cap_wallets", {})
    assert ev.get("holds_without_ttl", 0) > 0
