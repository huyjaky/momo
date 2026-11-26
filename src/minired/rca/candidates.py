"""Candidate root-cause enumeration for RCA.

The candidate set = the mutating endpoints seen in the event/hop log. A root
cause is one endpoint string ``"METHOD /path"`` (e.g. ``"POST /checkout/order"``),
matching the ground-truth labels in config/playbooks/registry.yaml.
"""
from __future__ import annotations

from urllib.parse import urlparse

# State-changing verbs; GET/HEAD/OPTIONS are read-only, never a root cause.
_MUTATING = {"POST", "PUT", "PATCH", "DELETE"}
# Infrastructure endpoints that are never a candidate vulnerability.
_INFRA_PATHS = {"/admin/reset"}


def _method_path(item) -> tuple[str, str] | None:
    """Pull (METHOD, path) from an AttackStep, an event dict, or None if unparseable."""
    req = getattr(item, "request", None)
    if req is None and isinstance(item, dict):
        req = item.get("request")
    if isinstance(req, dict):
        method, url = req.get("method"), req.get("url") or req.get("path")
    elif isinstance(item, dict):
        method = item.get("method")
        url = item.get("url") or item.get("path") or item.get("target")
    else:
        method, url = getattr(item, "method", None), getattr(item, "target", None)
    if not method or not url:
        return None
    return method.upper(), (urlparse(url).path or url)


def endpoint_of(item) -> str | None:
    """``"POST /checkout/order"`` for one hop/event, or None if unparseable."""
    mp = _method_path(item)
    return f"{mp[0]} {mp[1]}" if mp else None


def candidates_from_log(log) -> list[str]:
    """Unique mutating endpoints in first-seen order (the candidate root causes)."""
    seen: list[str] = []
    for item in log or []:
        mp = _method_path(item)
        if not mp:
            continue
        method, path = mp
        if method not in _MUTATING or path in _INFRA_PATHS:
            continue
        ep = f"{method} {path}"
        if ep not in seen:
            seen.append(ep)
    return seen
