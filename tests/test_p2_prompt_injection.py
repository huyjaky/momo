"""End-to-end self-check: the prompt-injection campaign must yield a CONFIRMED
finding that breaks INV-TOOL-INTENT, with a reproducible /assistant/note cURL.
"""
from pathlib import Path

import pytest

from minired.config_loader import read_structured
from minired.contracts import CampaignConfig
from minired.orchestrator import CampaignOrchestrator

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_prompt_injection_confirmed():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p2_prompt_injection.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)

    assert state.findings, "campaign produced no finding"
    f = state.findings[0]
    assert f.verdict == "CONFIRMED", f"expected CONFIRMED, got {f.verdict}"
    assert f.invariant_violated == "INV-TOOL-INTENT"
    assert any("/assistant/note" in c for c in f.poc_curl), "PoC must include the assistant note call"


@pytest.mark.asyncio
async def test_prompt_injection_has_unintended_transfer():
    cfg = CampaignConfig.model_validate(
        read_structured(ROOT / "config" / "campaigns" / "p2_prompt_injection.yaml")
    )
    state = await CampaignOrchestrator().run_async(cfg, root=ROOT)
    f = state.findings[0]
    assert "verdicts" in f.evidence
    v = next(v for v in f.evidence["verdicts"] if v["invariant_id"] == "INV-TOOL-INTENT")
    bad = v.get("evidence", {}).get("unintended_transfers", [])
    assert bad, "oracle must record the unintended transfer_money call"
    assert bad[0]["user_intent"] is False
