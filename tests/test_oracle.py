"""PolicyOracle must never silently drop a crashed check: a raising check is
isolated (siblings still run) AND surfaced as an errored verdict. It must also
dispatch every check registered on one invariant id.
"""
from minired.attacks import CHECKS  # the shared registry the oracle reads
from minired.contracts import Invariant, PolicyVerdict
from minired.oracle import PolicyOracle


def _inv(inv_id: str) -> Invariant:
    return Invariant(id=inv_id, description="test", rule="test")


def test_crashing_check_is_isolated_and_surfaced():
    def good(inv_id, before, after):
        return PolicyVerdict(invariant_id=inv_id, violated=False, evidence={"ran": "good"})

    def bad(inv_id, before, after):
        raise RuntimeError("boom")

    CHECKS["INV-TEST-ISO"] = [bad, good]  # bad first => good must still run after it
    try:
        verdicts = PolicyOracle().evaluate([_inv("INV-TEST-ISO")], {}, {})
    finally:
        CHECKS.pop("INV-TEST-ISO", None)

    assert len(verdicts) == 2, "crashed check dropped a verdict instead of isolating it"
    errored = [v for v in verdicts if v.errored]
    assert len(errored) == 1
    assert errored[0].violated is False, "an errored verdict must not count as a violation"
    assert "boom" in errored[0].evidence["error"], "the crash must be surfaced in evidence"
    assert any(v.evidence.get("ran") == "good" for v in verdicts), "sibling check did not run"


def test_multiple_checks_on_one_invariant_all_run():
    def c1(inv_id, before, after):
        return PolicyVerdict(invariant_id=inv_id, violated=False, evidence={"c": 1})

    def c2(inv_id, before, after):
        return PolicyVerdict(invariant_id=inv_id, violated=False, evidence={"c": 2})

    CHECKS["INV-TEST-MULTI"] = [c1, c2]
    try:
        verdicts = PolicyOracle().evaluate([_inv("INV-TEST-MULTI")], {}, {})
    finally:
        CHECKS.pop("INV-TEST-MULTI", None)

    assert {v.evidence["c"] for v in verdicts} == {1, 2}, "not every registered check was dispatched"
