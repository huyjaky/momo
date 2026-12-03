"""Financial Impact Extractor — observed (not modelled) VND impact from two state snapshots.

Each playbook registers ``@register_impact(<invariant>)`` extractors next to its oracle
checks; an extractor reads ONE snapshot and returns the impact items present in it.
:func:`extract_impact` runs them on ``before`` and ``after`` and keeps only what this
run added (per ``asset_key``), so a breach already present before the run is never
credited to it — the same delta rule as ``LLMExploitAgent._caused``.

Rules (see docs/strategy/REPOSITIONING_PROPOSAL.md):
* the kinds in :class:`~minired.contracts.ImpactKind` are totalled SEPARATELY, never
  summed into one "loss" number;
* items are deduplicated by ``(kind, asset_key)``;
* every amount comes from the synthetic sandbox state — it is not a production estimate.
"""
from __future__ import annotations

import logging
from collections.abc import Iterable

from .attacks import IMPACTS
from .contracts import FinancialImpact, ImpactItem, ImpactKind

log = logging.getLogger(__name__)


def items_in(invariant_ids: Iterable[str], state: dict,
             errors: set[str] | None = None) -> dict[tuple[str, str], ImpactItem]:
    """All impact items the registered extractors see in one snapshot, keyed by (kind, asset).
    A crashed extractor is skipped; its invariant id is added to ``errors`` when given."""
    out: dict[tuple[str, str], ImpactItem] = {}
    for inv in dict.fromkeys(invariant_ids):  # de-dup ids, keep order
        for fn in IMPACTS.get(inv, []):
            try:
                found = fn(inv, state or {})
            except Exception as exc:  # a broken extractor must not hide the others
                log.warning("impact extractor for %s crashed: %r", inv, exc)
                if errors is not None:
                    errors.add(inv)
                continue
            for item in found:
                key = (item.kind.value, item.asset_key)
                prev = out.get(key)
                if prev is None or item.amount_vnd > prev.amount_vnd:
                    out[key] = item
    return out


def _merge(out: dict[tuple[str, str], ImpactItem], items: Iterable[ImpactItem]) -> None:
    for item in items:
        key = (item.kind.value, item.asset_key)
        prev = out.get(key)
        if prev is None or item.amount_vnd > prev.amount_vnd:
            out[key] = item


def extract_impact(invariant_ids: Iterable[str], before: dict, after: dict,
                   errors: set[str] | None = None) -> FinancialImpact:
    """The impact this run caused: items in ``after`` minus what ``before`` already held.

    A delta is only supported when the SAME extractor read both snapshots: an extractor that
    crashes on either one contributes nothing (a failed ``before`` read must not turn an
    unchanged asset into new money), and its invariant id is added to ``errors`` when given.
    Items from healthy extractors are kept."""
    prior: dict[tuple[str, str], ImpactItem] = {}
    current: dict[tuple[str, str], ImpactItem] = {}
    for inv in dict.fromkeys(invariant_ids):  # de-dup ids, keep order
        for fn in IMPACTS.get(inv, []):
            try:
                seen_before = list(fn(inv, before or {}))
                seen_after = list(fn(inv, after or {}))
            except Exception as exc:  # unmeasured, never credited
                log.warning("impact extractor for %s crashed: %r", inv, exc)
                if errors is not None:
                    errors.add(inv)
                continue
            _merge(prior, seen_before)
            _merge(current, seen_after)
    added: list[ImpactItem] = []
    for key, item in current.items():
        old = prior.get(key)
        if old is None:
            added.append(item)
        elif item.amount_vnd > old.amount_vnd:  # the same asset got worse during the run
            added.append(item.model_copy(update={"amount_vnd": item.amount_vnd - old.amount_vnd}))
    return summarize(added)


def summarize(items: Iterable[ImpactItem]) -> FinancialImpact:
    """Dedupe by (kind, asset_key), total per kind, and union the affected entities."""
    uniq: dict[tuple[str, str], ImpactItem] = {}
    for it in items:
        key = (it.kind.value, it.asset_key)
        if key not in uniq or it.amount_vnd > uniq[key].amount_vnd:
            uniq[key] = it
    kept = list(uniq.values())
    totals = {k.value: 0 for k in ImpactKind}
    affected: dict[str, set[str]] = {}
    for it in kept:
        totals[it.kind.value] += it.amount_vnd
        for cat, names in it.entities.items():
            affected.setdefault(cat, set()).update(names)
    return FinancialImpact(
        items=sorted(kept, key=lambda i: (i.kind.value, i.asset_key)),
        totals_vnd=totals,
        affected={k: sorted(v) for k, v in sorted(affected.items())},
    )


def prefixed(impact: FinancialImpact, prefix: str) -> list[ImpactItem]:
    """Namespace asset keys (e.g. by playbook) so separate runs that reuse ids like
    ``ord_1`` after a sandbox reset are not merged by the dedupe."""
    return [i.model_copy(update={"asset_key": f"{prefix}:{i.asset_key}"}) for i in impact.items]


def fmt_vnd(amount: int) -> str:
    """``2500000`` -> ``2.500.000 VND`` (Vietnamese grouping, ASCII-safe for any console)."""
    return f"{amount:,}".replace(",", ".") + " VND"
