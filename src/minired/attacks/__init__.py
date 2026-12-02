"""Attacks package — plugin registry + auto-discovery of playbook modules.

Importing this package imports every sibling ``p*`` module, so each playbook
self-registers its executor (ATTACKS) and oracle checks (CHECKS) with zero edits
to any shared file. Add playbook Pn = drop in ``pN_<name>.py``; nothing else.
"""
from __future__ import annotations

import importlib
import pkgutil
import warnings

from ._registry import ATTACKS, CHECKS, IMPACTS, register_attack, register_check, register_impact

for _m in pkgutil.iter_modules(__path__):
    if _m.name.startswith("p") and not _m.name.startswith("_"):
        try:
            importlib.import_module(f"{__name__}.{_m.name}")
        except Exception as exc:  # a broken/in-progress playbook must not break the engine
            warnings.warn(f"minired: skipped playbook module {_m.name!r}: {exc}")

__all__ = ["ATTACKS", "CHECKS", "IMPACTS", "register_attack", "register_check", "register_impact"]
