"""Ecosystem trust model — how a verified hop PROPAGATES into new capabilities.

Loads ``config/ecosystem/*.yaml`` (see that file's header for the schema). The model is
pure data: each primitive declares the capabilities it ``requires`` and the ones it
``grants`` once verified, plus whether a grant is ``observed`` (the sandbox response
hands it over) or ``modeled`` (an assumption about the real ecosystem). The planner in
:mod:`minired.chain` consumes this; nothing here executes an attack or decides a verdict.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field

from .config_loader import read_structured


class PrimitiveEdge(BaseModel):
    """One primitive as a propagation edge in the trust model."""

    id: str
    boundary: str = ""
    requires: list[str] = Field(default_factory=list)
    grants: list[str] = Field(default_factory=list)
    grant_basis: str = "observed"           # "observed" | "modeled"
    rationale: str = ""


class ControlMeta(BaseModel):
    effort: str = "M"                        # S | M | L

    @property
    def points(self) -> int:
        return {"S": 1, "M": 2, "L": 3}.get(str(self.effort).upper(), 2)


class Ecosystem(BaseModel):
    name: str = "ecosystem"
    primitives: list[PrimitiveEdge] = Field(default_factory=list)
    controls: dict[str, ControlMeta] = Field(default_factory=dict)

    def by_id(self, primitive_id: str) -> Optional[PrimitiveEdge]:
        return next((p for p in self.primitives if p.id == primitive_id), None)

    def effort(self, control_id: str) -> int:
        meta = self.controls.get(control_id)
        return meta.points if meta else 2


def load_ecosystem(path: str | Path) -> Ecosystem:
    return Ecosystem.model_validate(read_structured(path))
