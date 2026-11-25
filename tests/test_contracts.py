"""Smoke self-check for the shared contracts + config loader (no network)."""
from pathlib import Path

from minired.config_loader import load_breach_profile, load_invariants
from minired.contracts import BreachProfile, Finding, Severity, Verdict

CONFIG = Path(__file__).resolve().parents[1] / "config"


def test_breach_profile_roundtrip():
    bp = BreachProfile(
        id="b1", role="junior_miniapp_developer", granted_scopes=["miniapp:write"]
    )
    assert BreachProfile.model_validate(bp.model_dump()) == bp


def test_finding_enum_values():
    f = Finding(
        id="F1",
        title="x",
        category="race",
        severity=Severity.CRITICAL,
        verdict=Verdict.CONFIRMED,
    )
    assert f.verdict == "CONFIRMED" and f.severity == "critical"


def test_example_invariants_load():
    inv = load_invariants(CONFIG / "invariants" / "invariants.example.yaml")
    assert inv and all(i.id and i.rule for i in inv)


def test_example_breach_profile_load():
    bp = load_breach_profile(
        CONFIG / "breach_profiles" / "junior_miniapp_dev.example.yaml"
    )
    assert bp.role == "junior_miniapp_developer" and bp.granted_scopes
