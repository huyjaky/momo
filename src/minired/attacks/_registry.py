"""Plugin registry — the one place playbooks self-register (DRY).

A new playbook adds a sibling module that decorates its executor with
``@register_attack(<id>)`` and its oracle checks with ``@register_check(<id>)``;
no shared file is edited. Must NOT import oracle (oracle imports us).
"""
from __future__ import annotations

from typing import Callable

# One executor per playbook id. Many checks per invariant id: an invariant can be
# attacked by several playbooks (P5/P6 -> INV-AMOUNT-SERVERSIDE, P7/P8 ->
# INV-TENANT-ISOLATION), each contributing a check without overwriting the others.
ATTACKS: dict[str, Callable] = {}
CHECKS: dict[str, list[Callable]] = {}
# Financial impact extractors, keyed like CHECKS: fn(inv_id, state) -> list[ImpactItem].
# They read ONE state snapshot; minired.financial turns two snapshots into a delta.
IMPACTS: dict[str, list[Callable]] = {}


def register_attack(playbook_id: str):
    def deco(fn):
        ATTACKS[playbook_id] = fn
        return fn

    return deco


def register_check(invariant_id: str):
    def deco(fn):
        CHECKS.setdefault(invariant_id, []).append(fn)
        return fn

    return deco


def register_impact(invariant_id: str):
    def deco(fn):
        IMPACTS.setdefault(invariant_id, []).append(fn)
        return fn

    return deco
