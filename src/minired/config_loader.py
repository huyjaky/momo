"""Load the plugin config contracts. One structured-file reader for all (DRY).

Every component that needs a breach_profile / surface_spec / invariants calls
these helpers — nobody parses YAML/JSON on their own.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from .contracts import BreachProfile, Invariant, SurfaceSpec


def read_structured(path: str | Path) -> Any:
    """Read a .yaml/.yml/.json file into Python data. The only file parser."""
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    if p.suffix in (".yaml", ".yml"):
        return yaml.safe_load(text)
    if p.suffix == ".json":
        return json.loads(text)
    raise ValueError(f"Unsupported config format: {p.suffix} ({p})")


def load_breach_profile(path: str | Path) -> BreachProfile:
    return BreachProfile.model_validate(read_structured(path))


def load_surface_spec(path: str | Path) -> SurfaceSpec:
    return SurfaceSpec.model_validate(read_structured(path))


def load_invariants(path: str | Path) -> list[Invariant]:
    data = read_structured(path)
    items = data.get("invariants", data) if isinstance(data, dict) else data
    return [Invariant.model_validate(i) for i in items]
