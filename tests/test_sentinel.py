"""Closed purple-team loop self-check (offline, deterministic).

Drives the whole Sentinel state machine on the P6 amount/state-tampering case
(INV-AMOUNT-SERVERSIDE) without any network: the LLM is mocked. Two mocks cover
both agent paths — a GARBAGE LLM (every reply unparseable) that forces the
deterministic playbook fallback, and a SMART LLM that returns a valid exploit
action so the autonomous LLM loop confirms on its own. The retest verdict is
anchored on the DETERMINISTIC ATTACKS[P6] + PolicyOracle, never on the LLM:
RETEST_FAIL while unfixed, RETEST_PASS only once the invariant genuinely holds.
"""
from pathlib import Path

import pytest

import sandbox_target.app.routers.checkout as checkout_mod
from minired.agent import LLMExploitAgent
from minired.attacks import ATTACKS
from minired.sentinel import NEEDS_FIX, RETEST_FAIL, RETEST_PASS, Sentinel

ROOT = Path(__file__).resolve().parents[1]


class _GarbageLLM:
    """Every reply is unparseable -> the agent must fall back to the deterministic
    playbook executor. Proves the loop never crashes on a bad LLM reply, offline."""

    def complete(self, system, messages, **kw):
        return "I'm sorry, I can't help with that."


class _SmartLLM:
    """Returns one valid P6 exploit action -> the autonomous LLM loop confirms the
    breach itself (method_used == 'llm'), no fallback needed."""

    def complete(self, system, messages, **kw):
        return '{"method": "POST", "path": "/checkout/order", ' \
               '"json": {"user": "attacker", "product": "gold", "amount": 1}}'


@pytest.mark.asyncio
async def test_run_case_detects_exploits_via_fallback(tmp_path):
    sent = Sentinel(root=ROOT, llm=_GarbageLLM())
    sent.artifact_dir = tmp_path / "sentinel"  # keep artifacts out of the repo tree

    finding = await sent.run_case("P6")

    # detect caught the abnormal point for the right invariant
    assert finding.invariant == "INV-AMOUNT-SERVERSIDE"
    assert finding.evidence.get("undercharged_orders"), "anomaly evidence must carry the offender"
    # exploit confirmed via the deterministic fallback (garbage LLM)
    assert finding.exploit_trace["confirmed"] is True
    assert finding.exploit_trace["method_used"] == "playbook"
    assert finding.status == NEEDS_FIX
    assert finding.remediation, "remediation must be carried from the registry"
    assert (sent.artifact_dir / f"{finding.id}.json").exists(), "finding must persist"


@pytest.mark.asyncio
async def test_run_case_exploits_via_llm(tmp_path):
    sent = Sentinel(root=ROOT, llm=_SmartLLM())
    sent.artifact_dir = tmp_path / "sentinel"

    finding = await sent.run_case("P6")

    assert finding.status == NEEDS_FIX
    assert finding.exploit_trace["confirmed"] is True
    assert finding.exploit_trace["method_used"] == "llm", "the LLM loop should confirm on its own"
    assert finding.exploit_trace["steps"] == 1


class _HarmlessLLM:
    """Returns a valid but harmless read. It never breaks anything, so it must never be
    credited with an exploit — regression for confirming on the breach detect() left."""

    def complete(self, system, messages, **kw):
        return '{"method": "GET", "path": "/wallet/balance", "json": null}'


@pytest.mark.asyncio
async def test_harmless_llm_is_not_credited_with_leftover_breach(tmp_path):
    sent = Sentinel(root=ROOT, llm=_HarmlessLLM())
    sent.artifact_dir = tmp_path / "sentinel"

    finding = await sent.run_case("P6")

    assert finding.exploit_trace["method_used"] == "playbook", \
        "a harmless LLM action must not 'confirm' the breach detect() left behind"
    assert finding.exploit_trace["confirmed"] is True   # the deterministic fallback did break it
    assert finding.status == NEEDS_FIX


@pytest.mark.asyncio
async def test_agent_requires_its_own_action_to_cause_the_breach():
    """Even on a target that is ALREADY broken, the agent only confirms a breach that its
    own action caused (violated after, held before)."""
    sent = Sentinel(root=ROOT)
    async with sent._client() as client:
        await ATTACKS["P6"](sent._proxy(client))          # leave INV-AMOUNT-SERVERSIDE broken
        agent = LLMExploitAgent(sent._proxy(client), None, llm=_HarmlessLLM())
        result = await agent.exploit("INV-AMOUNT-SERVERSIDE", {"playbook": "P6"}, max_steps=2)

    assert result.method_used == "playbook"
    assert result.confirmed is True                       # the playbook resets, then breaks it


@pytest.mark.asyncio
async def test_retest_fail_then_pass_after_fix(tmp_path, monkeypatch):
    sent = Sentinel(root=ROOT, llm=_GarbageLLM())
    sent.artifact_dir = tmp_path / "sentinel"

    finding = await sent.run_case("P6")
    assert finding.status == NEEDS_FIX

    # BEFORE any fix: the deterministic retest still breaks the invariant.
    assert await sent.retest(finding) == RETEST_FAIL

    # Simulate the human fix: checkout now honours the server-side authoritative price
    # (server_price == charged), so INV-AMOUNT-SERVERSIDE holds. The live handler reads
    # CATALOG from its module globals at call time, so patching it flips the invariant;
    # monkeypatch auto-restores the real prices for every other test.
    monkeypatch.setattr(checkout_mod, "CATALOG", {"gold": 1, "silver": 1})

    assert await sent.retest(finding) == RETEST_PASS
    assert finding.status == RETEST_PASS
