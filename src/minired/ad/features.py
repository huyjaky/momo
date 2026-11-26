"""Feature extraction for Abnormal Detection (Subsystem A).

Turns a sandbox_target ``STATE`` snapshot into a small numeric vector of the
*derived metrics* the research design lists (ledger sum, wallet balance, held,
refund overage, settled-vs-price gap, promo budget, tool-call intent, cross-tenant
reads, event rate). Detectors run statistical change-detection over these metrics;
NONE of them reads the invariant oracle (that is the ground-truth reference only).

Every reader is defensive: ``.get()`` throughout, an absent namespace counts as 0,
so a vector is well-formed for any target or partial snapshot. NOT a real system.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Stable column order — the metric vector's schema (detectors iterate this).
METRIC_KEYS: list[str] = [
    "ledger_sum",             # sum(ledger.amount); 0 in a balanced double-entry ledger
    "wallet_balance",         # total balance across wallet namespaces
    "max_held",               # max per-wallet held funds (denial-of-wallet signal)
    "refund_overage",         # refunded beyond paid; the design's "refund count" signal
    "mispriced_count",        # #orders where settled/charged != server_price
    "promo_consumed",         # promo bonus credited (budget drained)
    "unintended_transfers",   # #transfer_money tool calls with user_intent False
    "cross_tenant_reads",     # #cross-tenant reads (deeplink + memory)
    "event_rate",             # requests/events attributed to this step (series-level)
]


def _num(x: object) -> float:
    """Coerce to float; non-numeric / None -> 0.0 (defensive at the trust boundary)."""
    if isinstance(x, bool):
        return float(x)
    try:
        return float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def extract_metrics(snapshot: dict) -> dict[str, float]:
    """Numeric feature vector from one STATE snapshot (all keys but ``event_rate``,
    which is cross-time and added by :func:`metric_series`)."""
    s = snapshot or {}

    ledger = s.get("ledger") or []
    ledger_sum = sum(_num(e.get("amount", 0)) for e in ledger if isinstance(e, dict))

    total_balance = _num((s.get("wallet") or {}).get("balance", 0))
    holds = s.get("holds") or {}
    hold_wallets = holds.get("wallets") or {}
    for w in hold_wallets.values():
        if isinstance(w, dict):
            total_balance += _num(w.get("balance", 0))
    max_held = max(
        (_num(w.get("held", 0)) for w in hold_wallets.values() if isinstance(w, dict)),
        default=0.0,
    )

    # Refund race (P1): refunds stay double-entry (ledger nets to 0), so the signal
    # is the amount refunded beyond what was paid, not the ledger sum.
    orders = s.get("orders") or {}
    refund_overage = sum(
        max(0.0, _num(o.get("refunded_total", 0)) - _num(o.get("paid", 0)))
        for o in orders.values()
        if isinstance(o, dict)
    )

    # settled/charged != server_price, over webhook (P5) and checkout (P6) namespaces.
    mispriced = 0
    for o in (s.get("webhook") or {}).get("orders", {}).values():
        if isinstance(o, dict) and o.get("settled_amount") is not None \
                and _num(o.get("settled_amount")) != _num(o.get("server_price")):
            mispriced += 1
    for o in (s.get("checkout") or {}).get("orders", {}).values():
        if isinstance(o, dict) and _num(o.get("charged")) != _num(o.get("server_price")):
            mispriced += 1

    promo = s.get("promo") or {}
    promo_consumed = sum(_num(v) for v in (promo.get("wallets") or {}).values())

    assistant = s.get("assistant") or {}
    unintended = sum(
        1
        for c in (assistant.get("tool_calls") or [])
        if isinstance(c, dict) and c.get("tool") == "transfer_money" and not c.get("user_intent")
    )

    xtenant = 0
    for a in (s.get("deeplink") or {}).get("accesses", []):
        if isinstance(a, dict) and a.get("returned_tenant") != a.get("caller_tenant"):
            xtenant += 1
    for r in (s.get("memory") or {}).get("reads", []):
        if isinstance(r, dict) and any(
            isinstance(e, dict) and e.get("owner_tenant") != r.get("reader_tenant")
            for e in (r.get("returned") or [])
        ):
            xtenant += 1

    return {
        "ledger_sum": float(ledger_sum),
        "wallet_balance": float(total_balance),
        "max_held": float(max_held),
        "refund_overage": float(refund_overage),
        "mispriced_count": float(mispriced),
        "promo_consumed": float(promo_consumed),
        "unintended_transfers": float(unintended),
        "cross_tenant_reads": float(xtenant),
    }


@dataclass
class MetricSeries:
    """A run's observations over time: per-step metric ``vectors`` (what the
    statistical detectors see) and the raw ``snapshots`` (what the OracleDetector
    reference re-evaluates). Keeps the two aligned by index."""

    vectors: list[dict[str, float]]
    snapshots: list[dict] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.vectors)

    def keys(self) -> list[str]:
        return METRIC_KEYS

    def column(self, key: str) -> list[float]:
        """The metric's value at each step (missing -> 0.0, defensive)."""
        return [float(v.get(key, 0.0)) for v in self.vectors]


def _event_rates(event_log: object, n: int) -> list[float]:
    """Per-step event rate. Preferred input: a per-snapshot count list (len == n).
    A flat event stream has no step alignment, so it is spread evenly (defensive,
    uninformative); anything else / None -> zeros."""
    if n <= 0:
        return []
    if not event_log:
        return [0.0] * n
    seq = list(event_log)  # type: ignore[arg-type]
    if len(seq) == n and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in seq):
        return [float(x) for x in seq]
    return [float(len(seq)) / n] * n


def metric_series(event_log: object, snapshots: list[dict]) -> MetricSeries:
    """Build a :class:`MetricSeries` from a run's ``snapshots`` and ``event_log``.

    ``event_log`` supplies the ``event_rate`` column (see :func:`_event_rates`);
    pass ``None`` when unavailable. Snapshots travel with the series so the
    OracleDetector reference can re-evaluate them."""
    snaps = list(snapshots or [])
    rates = _event_rates(event_log, len(snaps))
    vectors: list[dict[str, float]] = []
    for i, snap in enumerate(snaps):
        m = extract_metrics(snap)
        m["event_rate"] = rates[i]
        vectors.append(m)
    return MetricSeries(vectors=vectors, snapshots=snaps)
