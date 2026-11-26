"""Router auto-discovery — add a playbook endpoint set = drop in a sibling module.

``all_routers()`` imports every sibling module and collects its ``router``, so
main.py includes them generically with zero edits per new playbook.
"""
from __future__ import annotations

import importlib
import pkgutil
import warnings

from fastapi import APIRouter


def all_routers() -> list[APIRouter]:
    routers: list[APIRouter] = []
    for _m in pkgutil.iter_modules(__path__):
        if _m.name.startswith("_"):
            continue
        try:
            mod = importlib.import_module(f"{__name__}.{_m.name}")
        except Exception as exc:  # a broken/in-progress router must not break the target
            warnings.warn(f"sandbox_target: skipped router {_m.name!r}: {exc}")
            continue
        router = getattr(mod, "router", None)
        if router is not None:
            routers.append(router)
    return routers
